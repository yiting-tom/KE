# l3-synthesize Specification

## Purpose
TBD - created by archiving change add-l3-synthesize. Update Purpose after archive.
## Requirements
### Requirement: 以主題為單位綜整
系統 SHALL 對 `L2_topics.json` 中每個 active 主題呼叫 LLM。輸入為 `L2_assign.json` 中歸到該主題的所有區塊，其事實文字 SHALL 取自各文件定稿 `releases/v<n>/L1_facts.json`。每條事實 SHALL 以 `<doc>:<fact_id>` 標識，並附文件名稱、頁碼、所屬區塊 summary，以及是否為次要歸類。結果寫入語料庫根目錄的 `L3_insights.json`。

#### Scenario: 兩份文件歸到同一主題
- **WHEN** 主題「良率」包含 sample 第 6 頁與 paper 第 26 頁的區塊
- **THEN** 該主題的 LLM 輸入同時包含兩份文件的事實，且洞見可同時引用兩邊

### Requirement: 洞見格式與類型
每個主題的輸出 SHALL 包含 `insights` 與 `unused`。每條洞見 SHALL 有 `id`、`kind`、`statement`、`support`（事實全域 id 清單），`conflict` 另有 `note`。`kind` SHALL 為 `summary`、`rule`、`trend`、`conflict` 之一，且每個主題最多一條 `summary`。洞見 id SHALL 為 `<topic>-<雜湊>`，雜湊由 kind、statement 與排序後的 support 計算。

#### Scenario: 洞見內容沒變
- **WHEN** 重跑後某條洞見的 kind、statement、support 完全相同
- **THEN** 其 id 與前次相同

### Requirement: 矛盾只標記不裁決
不同出處對同一個對象（同一產品、製程、晶圓、廠區、期間）的說法互相矛盾時，系統 SHALL 產生 `conflict` 洞見，引用雙方事實並在 `note` 說明各方說法；系統 SHALL NOT 刪除或改寫任一方的事實，也 SHALL NOT 在其他洞見中採信其中一方。

#### Scenario: 不同對象的數值不同
- **WHEN** 文件 A 的晶圓缺陷集中在邊緣，文件 B 另一片晶圓的缺陷集中在中心
- **THEN** 不產生 conflict

#### Scenario: 兩份文件良率不同
- **WHEN** 文件 A 寫「N3 Q3 良率 92.3%」，文件 B 寫「N3 Q3 良率 91.0%」
- **THEN** 產生一條 `conflict`，support 含兩邊的事實

### Requirement: 程式驗證洞見
系統 SHALL 驗證：
1. support 的事實存在且屬於本主題，不合法的 SHALL 移除；
2. statement 中每個數字 SHALL 出現在其 support 事實中，比對規則同 L1（千分位、量詞）；
3. `rule` 至少 2 條 support，`conflict` 至少 2 條、且來自至少 2 個不同出處（不同文件，或同文件不同頁）；
4. statement 與 note SHALL NOT 含內部編號；本主題已知的事實 id SHALL 先由程式換成「文件名 第 N 頁」，換不掉的才算問題；
5. 本主題每條事實 SHALL 被某條洞見引用或列入 `unused`；
6. 輸出 SHALL 為符合格式的 JSON。

任一項未通過時，系統 SHALL 附上問題重試一次；仍未通過的項目 SHALL 記入該主題的 `warnings`，洞見保留供審核。

#### Scenario: 洞見數字不在引用事實中
- **WHEN** 洞見寫「良率平均 91.6%」，但 91.6 不在任何 support 事實中，重試後仍是如此
- **THEN** `warnings` 有一筆 `number_not_in_support`，洞見仍顯示於審核頁並標示警告

#### Scenario: 只有一條支持的規則
- **WHEN** `rule` 只引用一條事實
- **THEN** 列為問題並重試

### Requirement: 大主題分批
主題事實文字超過 `synthesize.yaml` 的 `batch_chars` 時，系統 SHALL 依文件分批產生洞見，再以一次合併呼叫合併、去重。合併結果 SHALL 經同樣的驗證，且 SHALL NOT 遺失任何事實（每條仍須被引用或列入 unused）。

#### Scenario: 主題超過上限
- **WHEN** 主題事實總長超過 `batch_chars`
- **THEN** 系統呼叫多次分批與一次合併，最終輸出涵蓋全部事實

### Requirement: 人工審核
系統 SHALL 提供審核頁 `l3.html`，對每條洞見提供核准、修改文字、駁回三種操作，結果存於 `L3_review.json`（以洞見 id 為鍵，記錄狀態、修改後文字、時間）。重跑後：
- id 仍存在的洞見 SHALL 保留審核結果；
- 新 id SHALL 為待審；
- 不再出現的 id SHALL 移入 `orphaned` 保留。

儲存時 SHALL 檢查 `L3_review.json` 的 `updated_at`，與頁面載入時不同就回 409。

#### Scenario: 事實變動後
- **WHEN** 某份文件重新定稿，使某條已核准洞見的 statement 改變
- **THEN** 新洞見為待審，舊的審核結果移入 `orphaned`

#### Scenario: 修改文字
- **WHEN** 審核者修改洞見文字並儲存
- **THEN** 狀態為 `edited`，下游讀到修改後的文字

### Requirement: 下游只讀已核准洞見
系統 SHALL 提供 `approved_insights(root)`，只回傳狀態為 approved 或 edited 的洞見；edited 的洞見使用修改後的文字。每條洞見 SHALL 附出處鏈：事實文字、文件名稱、定稿版本、頁碼與 L0 refs。

#### Scenario: 待審與駁回的洞見
- **WHEN** 主題有 3 條洞見，1 條核准、1 條待審、1 條駁回
- **THEN** `approved_insights` 只回傳核准的那 1 條

### Requirement: 快取與觸發
同一主題的模型、完整提示詞與 max_tokens 都沒變時，系統 SHALL 沿用上次結果。服務 SHALL 在 L2 每次完成後於背景排入 L3，連續觸發 SHALL 只執行一次，進度記於 `L3_status.json`。停用主題的洞見 SHALL 移到 `retired_topics` 保留。模型 SHALL 由 `SYNTH_MODEL` 指定，未設時用 `DENSIFY_MODEL`；兩者都未設時 SHALL 不執行 L3。

#### Scenario: 只有一個主題的輸入變動
- **WHEN** 新文件定稿後只改變了主題 t3 的區塊
- **THEN** L3 只對 t3 呼叫 LLM

#### Scenario: 主題被合併停用
- **WHEN** t6 併入 t1 並重新歸類
- **THEN** t6 的洞見移到 `retired_topics`，t1 重新綜整

