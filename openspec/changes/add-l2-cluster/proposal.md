## Why

L1 已把每頁改寫成主題區塊與原子事實，但每份文件各自獨立：同一個主題（例如「N3 良率」）散在不同頁、不同檔。L3 綜整需要先把講同一件事的內容收在一起。L2 Cluster 把語料庫中所有定稿的 L1 區塊歸到一份全域主題清單，作為 L3 的輸入。

## What Changes

- 新增 L2 Cluster：以 L1 區塊為單位（summary 決定主題，附上該區塊的事實），用 LLM 歸到全域主題清單；每個區塊最多 2 個主題（1 個主要、最多 1 個次要）。不用 embedding。
- 主題清單由人掌握：
  - 可選的種子清單 `topics.yaml`，有的話直接成為第一版。
  - 沒有種子清單時，由 LLM 讀全部區塊摘要擬一份草案，**人核准後才生效**。
  - 歸類時找不到合適主題，LLM 可以提議新主題，同樣要人核准。
  - 累積後可要求 LLM 提出整理建議（合併、拆分、改名、停用），也要人核准。
- 主題清單有版本號；每次核准都產生新版本，用舊版本歸類的結果標記為過期並重新歸類。
- 輸入只取每份文件**最新定稿**（`releases/v<n>/`）中的 `L1_facts.json`；沒有含 L1 的定稿就略過。
- 程式驗證：主題 id 必須存在、每個區塊都要有交代（歸類或附在新主題提議中）、最多 2 個主題且恰好一個主要；未通過重試一次，仍未通過記為警告。
- 快取：同一頁的區塊、主題清單、模型、提示詞都沒變就不重打。
- 新增 `cluster.yaml`（歸類、擬草案、整理三組提示詞）與 `.env` 的 `CLUSTER_MODEL`（未設時沿用 `DENSIFY_MODEL`）。
- 服務：定稿後在背景重新歸類；新增主題頁 `l2.html`，可檢視每個主題的區塊與事實，並核准或駁回提議。

## Capabilities

### New Capabilities
- `l2-cluster`：L2 的輸入來源、主題清單與版本、歸類輸出格式、提議與人工核准、驗證、快取、服務整合與檢視。

### Modified Capabilities
（無）

## Impact

- 程式：新增 `cluster.py`、`cluster.yaml`、選填的 `topics.yaml`；`serve.py` 加上 cluster 背景工作、主題頁與核准 API；`Dockerfile` 複製新檔。
- 資料：語料庫根目錄（服務為 `$KE_DATA`）新增 `L2_topics.json`、`L2_assign.json`、`l2.html`。
- 設定：`.env` 新增 `CLUSTER_MODEL`（選填）。
- 文件：`docs/quickstart.html`、`docs/pipeline-slides.html`；`examples/` 加上 L2 示範。
- 外部：LiteLLM 呼叫量為每份文件每頁一次（加上最多一次重試）；主題清單每次改版，全部頁面都要重新歸類。
