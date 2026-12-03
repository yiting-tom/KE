## Why

L2 已把語料庫中所有定稿的 L1 區塊歸到全域主題，但同一主題下的事實仍是一條條分散在各文件、各頁：同一個指標在不同文件可能數字不同，同一個做法可能在多份簡報重複出現。下游（RAG、OKF、SOP 等 Compose 產物）需要的是「每個主題經過整理、可追溯、經人確認」的結論。L3 Synthesize 以主題為單位綜整事實，並且是五階段中第二個必須人工審核的層（L0 與 L3 必審）。

## What Changes

- 新增 L3 Synthesize：每個 active 主題呼叫一次 LLM（主題過大時分批後再合併），輸入該主題所有區塊（主要與次要歸類）的事實，輸出**洞見（insight）**清單。
- 洞見四種：
  - `summary`：主題綜述。
  - `rule`：跨文件一致的做法、規則或結論（golden rule）。
  - `trend`：同一指標隨時間或製程的變化。
  - `conflict`：不同文件或頁面之間互相矛盾的說法，**只標記、不裁決**，兩邊都列出處。
- 每條洞見 SHALL 引用支持它的 L1 事實（文件＋事實 id），出處可一路追到 L0 元素。
- 程式驗證：
  - 引用的事實必須存在，且屬於該主題。
  - 洞見中的數字必須出現在引用的事實中（沿用 L1 的數字比對：千分位、量詞）。
  - `conflict` 至少引用兩個不同出處。
  - `rule` 至少引用兩條事實。

  未通過時重試一次，仍未通過記為警告。
- **人工審核（必審）**：新增審核頁 `l3.html`，每條洞見可以核准、修改文字或駁回。下游只讀已核准（含修改後）的洞見。
  - 輸入變動導致洞見內容改變時，舊的審核結果標為過期，需要重新審核。
  - 內容沒變的洞見保留原本的審核結果。
- 快取：主題的事實、提示詞、模型都沒變就不重打。L2 歸類完成後，在背景只重跑輸入有變的主題。
- 新增 `synthesize.yaml`（提示詞、洞見類型）與 `.env` 的 `SYNTH_MODEL`（未設時沿用 `DENSIFY_MODEL`）。

## Capabilities

### New Capabilities
- `l3-synthesize`：L3 的輸入（L2 主題＋定稿 L1 事實）、洞見格式與類型、引用與數字驗證、矛盾標記、快取、人工審核狀態與過期判定、服務整合與審核頁。

### Modified Capabilities
（無）

## Impact

- 程式：新增 `synthesize.py`、`synthesize.yaml`；`serve.py` 加 L3 背景工作（接在 L2 之後）、審核 API 與首頁 L3 列；`Dockerfile` 複製新檔。
- 資料：語料庫根目錄新增 `L3_insights.json`、`L3_review.json`、`l3.html`、`L3_status.json`。
- 設定：`.env` 新增 `SYNTH_MODEL`（選填）。
- 文件：`docs/quickstart.html`、`docs/pipeline-slides.html`、`examples/` 的 L3 示範。
- 外部：LiteLLM 呼叫量為每個主題一次（大主題多次），加上最多一次重試。
