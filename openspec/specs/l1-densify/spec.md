# l1-densify Specification

## Purpose
TBD - created by archiving change add-l1-densify. Update Purpose after archive.
## Requirements
### Requirement: 以頁為單位產生主題區塊與原子事實
系統 SHALL 對每一頁呼叫一次純文字 LLM，輸出 `L1_facts.json`。每頁 SHALL 包含 `blocks`（每個有 `id`、一句 `summary`、`facts`）、`dropped`（被捨棄的元素與原因）、`issues`（頁內矛盾）、`warnings`（驗證未通過的項目）。每條事實 SHALL 有 `id`、`kind`、`fact`、`data`、`refs`。區塊 id 格式為 `p<頁>-k<序號>`，事實 id 為 `p<頁>-f<序號>`。沒有任何元素的頁 SHALL 不呼叫 LLM，輸出空結果。

#### Scenario: 處理 sample.pptx 第 6 頁
- **WHEN** 對 sample.pptx 執行 densify
- **THEN** 第 6 頁的輸出有多個 block，每條事實的 id 形如 `p6-f1`，且 refs 指向 L0 元素（例如 `#/tables/1`）

### Requirement: 事實可獨立成立且出處可追溯
每條事實 SHALL 能脫離原頁理解（補上主詞、時間、單位），且 SHALL 只補文件中明確寫出的資訊。補全用到的元素 SHALL 列入該事實的 refs。表格與圖表數據 SHALL 每一列（或每個系列）寫成一條事實。

#### Scenario: 用頁標題補主詞
- **WHEN** 頁標題為「N3 季度總覽」，條列寫「良率 92.5%」
- **THEN** 產生的事實包含「N3」與「92.5%」，且 refs 同時含條列與頁標題的 ref

#### Scenario: 表格每廠一條
- **WHEN** 頁面有「廠區 × Q1/Q2/Q3」良率表
- **THEN** 每個廠區一條事實，同一廠的三季數值在同一句

### Requirement: 沿用原文語言
事實與 summary SHALL 使用其依據內容的原文語言，SHALL NOT 翻譯；專有名詞與術語 SHALL 保留原文寫法。

#### Scenario: 英文講義
- **WHEN** 頁面內容為英文（例如 paper.pdf 的「Price Decrease of Semiconductor Chips」）
- **THEN** 該頁的事實與 summary 為英文

#### Scenario: 中文投影片
- **WHEN** 頁面內容為中文（例如 sample.pptx 第 6 頁）
- **THEN** 該頁的事實與 summary 為中文，「FAB12」「N3」等術語維持原寫法

### Requirement: 頁內矛盾只標記不判斷
頁內內容互相矛盾或指涉不明時，系統 SHALL 在 `issues` 記錄相關事實 id 與說明，且 SHALL NOT 修改或刪除任一方的事實。

#### Scenario: 「本季」對不上季別
- **WHEN** 條列寫「本季缺陷密度降至 0.06」，而表格只到 Q3、圖表的 0.06 是 Q4
- **THEN** `issues` 有一筆引用相關事實的說明，兩邊的事實都保留

### Requirement: 程式驗證輸出
系統 SHALL 以程式驗證每頁輸出：(1) refs 必須是文件中存在的元素，不存在的 SHALL 被移除；(2) 本頁每個頂層元素 SHALL 被某條事實引用或列入 dropped；(3) 事實中的每個數字 SHALL 出現在其引用元素的文字中；(4) summary 中的每個數字 SHALL 出現在本頁元素中；(5) 輸出 SHALL 是符合格式的 JSON；(6) 事實與 summary SHALL NOT 含內部編號（`#/texts/3` 這類字串），比對數字前 SHALL 先移除這些編號。數字比對 SHALL 把千分位（逗號、空格）合併，並把「數字＋量詞」（萬、億、thousand、million、billion）同時視為原值與換算值。任一項未通過時，系統 SHALL 附上問題說明重試一次；仍未通過的項目 SHALL 記入 `warnings`，結果仍保留。

#### Scenario: 漏掉元素後重試成功
- **WHEN** 第一次輸出沒有引用某個元素也沒有列入 dropped，重試後補上
- **THEN** 該頁 `warnings` 為空

#### Scenario: 數字來自前一頁
- **WHEN** 事實寫「2026 年」，但 2026 只出現在前一頁的「異常通報 #2026-118」
- **THEN** 重試後仍未修正時，`warnings` 有一筆 `number_not_in_source` 指出該事實與數字 2026

#### Scenario: 事實含內部編號
- **WHEN** 事實寫「圖 #/pictures/2 顯示早期電晶體裝置」
- **THEN** 系統要求重試；仍含編號時 `warnings` 有一筆 `ref_in_text`，且編號中的「2」不會被當成缺少的數字

#### Scenario: 量詞換算
- **WHEN** 原文寫「2000 萬個電晶體」，事實寫「20000000 個電晶體」
- **THEN** 數字檢查通過

#### Scenario: 格式錯誤
- **WHEN** 模型輸出不是合法 JSON
- **THEN** 系統重試一次；仍失敗則該頁記為錯誤，不進快取

### Requirement: 同頁元素為隱含出處
事實中的數字若不在其引用元素中，系統 SHALL 依序嘗試：(1) 這些數字出現在本頁標題元素中 → 把標題 ref 加入 refs；(2) 剩下的數字**全部**出現在本頁某個元素中、且本頁只有這一個元素符合 → 把該元素加入 refs；多個元素符合、或缺少的數字等於本頁頁碼時 SHALL NOT 自動補。補上的 ref SHALL 記在該事實的 `auto_refs`，且 SHALL NOT 記為警告。此規則 SHALL 只適用本頁，不適用其他頁。

#### Scenario: 模型沒列標題 ref
- **WHEN** 事實「N3 本季良率為 92.5%」只引用條列 `#/groups/8`，而「N3」來自本頁標題 `#/texts/16`
- **THEN** 輸出的 refs 為 `#/groups/8` 與 `#/texts/16`，`auto_refs` 為 `["#/texts/16"]`，且沒有對應的警告

#### Scenario: 引用了圖表標題而非圖表
- **WHEN** 事實「1975 年建廠成本 $50,000,000」只引用標題元素 `#/texts/349`，而 1975 與 50,000,000 都在本頁的 `#/pictures/37`
- **THEN** refs 加入 `#/pictures/37`，`auto_refs` 記下它，沒有警告

#### Scenario: 多個元素都符合不自動補
- **WHEN** 找不到的數字只有「2」，且它出現在本頁兩個元素中
- **THEN** 不自動補出處，記為 `number_not_in_source` 警告

#### Scenario: 頁碼不自動補
- **WHEN** 事實寫「The section header of page 3 is …」（第 3 頁），且 3 只出現在本頁某張圖的描述中
- **THEN** 不自動補出處，記為 `number_not_in_source` 警告

#### Scenario: 一位數但出處唯一
- **WHEN** 事實只引用頁標題「晶圓缺陷分布圖」，數字 5 與 1 只出現在本頁的晶圓圖描述中
- **THEN** refs 加入晶圓圖元素，`auto_refs` 記下它，沒有警告

#### Scenario: 數字在前一頁
- **WHEN** 找不到的數字 2026 只出現在前一頁
- **THEN** 不自動補出處，記為警告

### Requirement: 設定與模型
提示詞、事實類型（名稱、說明、data 欄位）SHALL 定義在 `densify.yaml`，類型清單 SHALL 包含 `statement`，提示詞只能使用 `doc_context`、`prev_page`、`page_no`、`elements`、`kinds` 變數，違反時載入即報錯。模型 SHALL 由 `.env` 的 `DENSIFY_MODEL` 指定；`DENSIFY_CONCURRENCY`（預設 4）與 `DENSIFY_TIMEOUT`（預設 600 秒）可調。

#### Scenario: 提示詞用了不存在的變數
- **WHEN** `densify.yaml` 的 prompt 含 `{slide_title}`
- **THEN** 載入設定時丟出錯誤，指出不存在的變數與可用的變數

### Requirement: 快取與重跑
同一頁的模型、完整提示詞（含內容）與 max_tokens 都沒變時，系統 SHALL 沿用上次結果不呼叫 LLM；失敗的頁 SHALL 不進快取。使用者 SHALL 能指定頁碼或 `all` 強制重跑。

#### Scenario: 內容沒變重跑
- **WHEN** 連續執行兩次 densify，中間沒有任何變動
- **THEN** 第二次不呼叫 LLM

#### Scenario: 指定頁重跑
- **WHEN** 執行 `densify.py out/sample --refresh 6`
- **THEN** 只有第 6 頁呼叫 LLM

### Requirement: 服務整合與檢視
服務 SHALL 在 L0 處理完成後於背景執行 densify，並在每次儲存校正後重新排入 densify。文件狀態 SHALL 維持 `ready`（校正頁在 densify 期間照常可用），L1 進度 SHALL 記在 `status.json` 的 `l1` 欄位（queued / running / done / error）並顯示在首頁的 L1 欄。densify 失敗 SHALL NOT 讓文件狀態變成 error（L0 仍可校正）。系統 SHALL 產生 `L1_facts.md` 與唯讀的 `l1.html`，校正頁頁首 SHALL 有連到 `l1.html` 的連結。

#### Scenario: 上傳後自動產生 L1
- **WHEN** 上傳一份 pptx 並處理完成
- **THEN** 輸出資料夾有 `L1_facts.json` 與 `l1.html`，校正頁可點連結開啟

#### Scenario: LiteLLM 無法連線
- **WHEN** densify 時 LiteLLM 無法連線
- **THEN** 文件狀態仍為 ready，各頁 L1 記錄錯誤，下次重跑會再試

