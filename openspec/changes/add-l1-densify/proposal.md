## Why

知識萃取採五個階段：Extract（L0）→ Densify（L1）→ Cluster（L2）→ Synthesize（L3）→ Compose（artifacts）。目前只完成 L0。L0 忠於原檔，但內容離開原頁就看不懂（例如「良率 92.5%」沒有主詞），無法直接拿來跨頁、跨檔分群與綜整。L1 要把每頁改寫成可獨立成立、可追溯出處的原子事實，作為 L2 分群的輸入。

另外，現有檔名 `L1.json`（區塊）、`L2.json`（頁索引）與新的處理階段 L1、L2 撞名，必須先改掉，否則同一個詞會有兩種意思。

## What Changes

- **BREAKING**：Extract 產物統一改用 `L0_` 前綴：`L0.json`→`L0_document.json`、`L1.json`→`L0_blocks.json`、`L2.json`→`L0_pages.json`、`VLM.json`→`L0_images.json`、`REVIEW.json`→`L0_review.json`。定稿 `releases/v<n>/` 內的快照與 manifest 同步改名；既有資料（`data/`、`out/`、`examples/paper/`）一併遷移。
- 新增 L1 Densify：以頁為單位呼叫純文字 LLM，輸出主題區塊（每個有一句 summary）、原子事實（kind + 結構化 data + refs）、被捨棄的元素、頁內矛盾。
- 新增程式驗證：refs 存在、每個元素都有交代（被引用或列入捨棄）、事實中的數字能在引用元素中找到；未通過就重試一次，仍未通過記為警告。
- 新增 `densify.yaml`（提示詞、事實類型與欄位，工程師可調整）與 `.env` 設定 `DENSIFY_MODEL`、`DENSIFY_CONCURRENCY`、`DENSIFY_TIMEOUT`。
- 處理流程與服務加入 densify 階段；定稿版本包含 L1；閱讀頁可檢視 L1 供抽查。

## Capabilities

### New Capabilities
- `layer-artifacts`：各處理階段產物的命名規則、存放位置、只讀上一層的相依原則，以及定稿版本的內容。
- `l1-densify`：L1 的輸入、輸出格式、事實補全與出處規則、程式驗證、快取、模型設定與錯誤處理。

### Modified Capabilities
（無，目前沒有既有的 spec）

## Impact

- 程式：`blocks.py`、`vlm.py`、`view.py`、`pipeline.py`、`serve.py`、`parse.py`、`remote/pdf_l0.sh`、`remote/run_l0.py`（改名）；新增 `densify.py`、`densify.yaml`；`vlm.Client` 支援純文字與指定模型、逾時。
- 資料：既有輸出資料夾的檔名遷移；舊版程式讀不到新檔名。
- 設定：`.env` 新增 `DENSIFY_MODEL` 等；需 LiteLLM 上有 `gpt-oss-120b`。
- 文件：`docs/quickstart.html`、`docs/pipeline-slides.html`、`examples/paper/README.md`。
- 外部：LiteLLM（81.11）多一個模型的呼叫量；每份文件每頁約一次呼叫（加上最多一次重試）。
