# l2-cluster Specification

## Purpose
TBD - created by archiving change add-l2-cluster. Update Purpose after archive.
## Requirements
### Requirement: 輸入取自最新定稿的 L1
系統 SHALL 對語料庫中每份文件，只讀取其最新定稿 `releases/v<n>/` 中的 `L1_facts.json`。最新定稿沒有 `L1_facts.json` 的文件 SHALL 略過，並列在 `L2_assign.json` 的 `skipped`。每個區塊提供給 LLM 的內容 SHALL 只有區塊 id、summary、事實文字，以及所在文件名稱與頁標題。

#### Scenario: 文件有兩個定稿
- **WHEN** 文件有 `v1`（無 L1）與 `v2`（含 L1）
- **THEN** L2 使用 `v2` 的 L1，`L2_assign.json` 記錄該文件 `release` 為 `v2`

#### Scenario: 尚未含 L1 的定稿
- **WHEN** 文件的最新定稿沒有 `L1_facts.json`
- **THEN** 該文件不歸類，且列在 `skipped`

### Requirement: 全域主題清單與版本
主題清單 SHALL 存於語料庫根目錄的 `L2_topics.json`，包含 `version`、`topics`（`id`、`name`、`description`、`status`）、`proposals`、`history`。主題 id SHALL 為 `t<n>` 且永不重用；停用的主題 SHALL 保留並標記 `status: retired`。主題清單為空且存在 `topics.yaml` 時，系統 SHALL 以其內容建立 version 1；`L2_topics.json` 已存在後 SHALL NOT 再讀取 `topics.yaml`。

#### Scenario: 種子清單
- **WHEN** 語料庫沒有 `L2_topics.json`，且 `topics.yaml` 列了 3 個主題
- **THEN** 建立 version 1 的清單，含 `t1`～`t3`，不產生提議

#### Scenario: 沒有種子清單
- **WHEN** 語料庫沒有 `L2_topics.json`，也沒有 `topics.yaml`
- **THEN** 系統讀取全部區塊摘要並產生 `add` 提議，主題清單維持空白、不進行歸類，直到有提議被核准

### Requirement: 主題變動須經人工核准
LLM SHALL 只能產生提議，種類為 `add`、`merge`、`split`、`rename`、`retire`。只有核准提議才能改變主題清單。核准與駁回 SHALL 都讓 `version` 加一，並在 `history` 記錄版本、時間與動作；駁回的提議 SHALL 從 `proposals` 移除，其名稱 SHALL 寫入之後的歸類、擬草案與整理提示詞（「不要再提議」），且歸類時與這些名稱相同的提議 SHALL 視為不合法。`merge` 被併入的主題 SHALL 停用並記錄 `merged_into`；`split` 的原主題 SHALL 停用。

#### Scenario: 核准新增主題
- **WHEN** 使用者核准提議「新增主題：晶圓廠建廠成本」
- **THEN** 清單多一個 active 主題，`version` 加一，`history` 有一筆 approve

#### Scenario: 駁回提議
- **WHEN** 使用者駁回「新增主題：封裝」
- **THEN** 提議移除，`version` 加一，之後的提示詞列出「封裝」為已駁回名稱，所有頁重新歸類

#### Scenario: 核准合併
- **WHEN** 使用者核准「t3 併入 t1」
- **THEN** `t3` 的 `status` 為 `retired`、`merged_into` 為 `t1`，`version` 加一

#### Scenario: 同時有人核准
- **WHEN** 頁面載入後清單已被其他人改版，再按下核准
- **THEN** 回應 409，清單不變

### Requirement: 以頁為單位歸類區塊
系統 SHALL 對每份文件的每一頁呼叫一次 LLM，輸入該頁所有區塊與目前所有 active 主題，輸出每個區塊的 `topics`，以及零或多個 `add` 提議。每個區塊 SHALL 有 1～2 個主題，恰好一個 `role: primary`，第二個為 `secondary`；沒有合適主題的區塊 `topics` 可為空，但 SHALL 列在某個 `add` 提議的 `blocks` 中。結果寫入 `L2_assign.json`，每頁記錄 `input_hash` 與 `topics_version`。

#### Scenario: 區塊同時屬於兩個主題
- **WHEN** 區塊摘要為「N3 本季良率與缺陷密度」，清單有「良率」與「N3 製程」
- **THEN** 該區塊有一個 primary 與一個 secondary 主題

#### Scenario: 找不到合適主題
- **WHEN** 區塊講的是建廠成本，清單沒有相關主題
- **THEN** 該區塊 `topics` 為空，且 `proposals` 多一個列出該區塊的 `add` 提議

### Requirement: 合併同義提議
一次歸類執行中若產生了新的提議，且待核准的 `add` 提議有兩筆以上，系統 SHALL 再呼叫一次 LLM，把同義或高度重疊的 `add` 提議分組合併：合併後的提議 SHALL 包含所有成員的 `blocks`，並以 `merged_from` 記錄原提議 id。LLM 的分組 SHALL 恰好涵蓋每個待核准的 `add` 提議一次，否則系統 SHALL 不合併、保留原提議。

#### Scenario: 各頁提出同義主題
- **WHEN** 不同頁各自提議「文獻與出版資訊」「文件來源與版權資訊」「參考文獻與來源資訊」
- **THEN** 合併為一筆提議，`blocks` 含三者的區塊，`merged_from` 列出三個原 id

#### Scenario: 分組不完整
- **WHEN** LLM 回傳的分組漏掉某個提議
- **THEN** 不合併，原提議全部保留

### Requirement: 程式驗證歸類輸出
系統 SHALL 驗證：(1) 輸出是符合格式的 JSON；(2) 本頁每個區塊恰好出現一次；(3) 主題 id 存在且為 active；(4) 每個區塊最多 2 個主題，非空時恰好一個 primary；(5) `topics` 為空的區塊 SHALL 出現在某個 `add` 提議中；(6) `add` 提議的名稱 SHALL NOT 與現有主題重複。任一項未通過時，系統 SHALL 附上問題說明重試一次；仍未通過時 SHALL 移除不合法的部分，並把問題記入該頁 `warnings`。

#### Scenario: 不存在的主題
- **WHEN** 模型輸出 `t99`，但清單沒有 `t99`，重試後仍是如此
- **THEN** 結果中移除 `t99`，`warnings` 有一筆 `unknown_topic`

#### Scenario: 漏掉區塊後重試成功
- **WHEN** 第一次輸出漏了 `p3-k2`，重試後補上
- **THEN** 該頁 `warnings` 為空

### Requirement: 增量歸類與快取
同一頁的模型、完整提示詞（含主題清單與區塊內容）與 max_tokens 都沒變時，系統 SHALL 沿用上次結果、不呼叫 LLM；失敗的頁 SHALL 不進快取。`topics_version` 不等於目前版本的頁 SHALL 視為過期。

#### Scenario: 新增一份文件
- **WHEN** 已歸類 A 文件後，B 文件定稿並執行 L2
- **THEN** 只有 B 文件的頁呼叫 LLM

#### Scenario: 主題清單改版
- **WHEN** 核准一個提議後執行 L2
- **THEN** 所有頁重新歸類，且 `topics_version` 等於新版本

### Requirement: 整理建議
使用者 SHALL 能要求系統提出整理建議。系統 SHALL 把每個 active 主題的名稱、說明、區塊數與部分區塊摘要提供給 LLM，並把回傳的 `merge`、`split`、`rename`、`retire` 提議加入 `proposals`，不直接改變清單。

#### Scenario: 兩個主題重疊
- **WHEN** 清單同時有「良率」與「良率趨勢」，執行整理
- **THEN** `proposals` 可能出現一筆 `merge`，清單本身不變

### Requirement: 設定與模型
提示詞（`assign`、`draft`、`reorganize`）與 `max_tokens` SHALL 定義在 `cluster.yaml`；提示詞使用不存在的變數時，載入即報錯。模型 SHALL 讀取 `.env` 的 `CLUSTER_MODEL`，未設時使用 `DENSIFY_MODEL`；兩者都沒設時，L2 SHALL 不執行。

#### Scenario: 沒設 CLUSTER_MODEL
- **WHEN** `.env` 只有 `DENSIFY_MODEL=gpt-oss-120b`
- **THEN** L2 使用 `gpt-oss-120b`

### Requirement: 服務整合與主題頁
服務 SHALL 在定稿完成、提議被核准或駁回後，於背景排入 L2；連續觸發 SHALL 只執行一次。L2 進度 SHALL 記在 `$KE_DATA/L2_status.json`，首頁 SHALL 顯示其狀態與主題頁連結。系統 SHALL 產生 `l2.html`：
- 上方列出待核准的提議，每個有核准／駁回按鈕，另有「提出整理建議」按鈕。
- 下方依主題列出各文件的區塊：主要歸類在前、次要歸類在後，每個區塊附 summary 與事實，並連到該文件的 `l1.html`。
- 未歸類的區塊另外列出。

L2 失敗 SHALL NOT 影響文件的 L0、L1 狀態。

#### Scenario: 定稿後自動歸類
- **WHEN** 使用者對一份已有 L1 的文件按下「確認送出」
- **THEN** 背景執行 L2，完成後 `l2.html` 列出該文件的區塊

#### Scenario: 在主題頁核准提議
- **WHEN** 使用者在 `l2.html` 按下某個 add 提議的「核准」
- **THEN** 主題清單改版，並重新排入 L2；完成後原本未歸類的區塊出現在新主題下

