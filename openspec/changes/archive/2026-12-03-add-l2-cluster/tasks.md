## 1. 主題清單

- [x] 1.1 `cluster.py`：讀寫 `L2_topics.json`（version、topics、proposals、history）；空清單時讀 `topics.yaml` 建 version 1
- [x] 1.2 `apply_proposal(topics, pid, approve)`：add / merge / split / rename / retire，version 加一並記入 history；駁回也改版（否則快取的頁會把被駁回的提議加回來），名稱寫入提示詞
- [x] 1.3 自我檢查：五種提議的核准結果、id 不重用、駁回

## 2. 輸入與歸類

- [x] 2.1 `cluster.yaml`：assign / draft / reorganize 提示詞、max_tokens；`load_config` 驗證變數
- [x] 2.2 `corpus_inputs(root)`：找出每份文件最新含 L1 的定稿，收集各頁區塊（id、summary、事實文字、檔名、頁標題）；沒有的列入 skipped
- [x] 2.3 `render_assign_prompt`、`parse`（沿用 densify 的 JSON 取出方式）
- [x] 2.4 `check`：區塊恰好一次、主題存在且 active、≤2 且恰好一個 primary、空的必須在 add 提議中、提議名稱不重複；重試一次，仍不合法則移除並記 warnings
- [x] 2.5 快取（模型＋提示詞＋max_tokens＋CHECK_VERSION）、併發、失敗頁不進快取、`topics_version`
- [x] 2.6 新的 add 提議併入 `L2_topics.json` 的 proposals（同名合併 blocks）
- [x] 2.6a 同義提議合併（實跑發現各頁平行提出「文獻資訊」「文件來源」等 10 個同義提議）：這次有新提議時多一次 LLM 呼叫分組，每個提議必須恰好分到一組，否則不合併
- [x] 2.7 自我檢查（假 client）：驗證各情境、重試、快取、增量（新文件只跑新頁）、改版後全部重跑

## 3. 擬草案與整理

- [x] 3.1 `draft`：清單空且無種子清單時，讀全部摘要（分批）產生 add 提議，不歸類
- [x] 3.2 `reorganize`：每個主題的區塊數與部分摘要 → merge / split / rename / retire 提議
- [x] 3.3 自我檢查：草案分批合併、整理只產生提議不改清單

## 4. 檢視與 CLI

- [x] 4.1 `l2.html`：提議（核准／駁回／提出整理建議）、依主題列出區塊（主要、次要）、未歸類、連到各文件 `l1.html`
- [x] 4.2 CLI：`cluster.py <root> [--reorganize] [--approve ID ...] [--reject ID ...] [--refresh]`（擬草案在清單空時自動執行，不需 `--draft`）

## 5. 服務整合

- [x] 5.1 `serve.py`：`("cluster", "")` 工作、pending 去重、`L2_status.json`；定稿後排入
- [x] 5.2 `POST /api/topics`：核准／駁回／整理，lock 內檢查 version（409），完成後排入 L2
- [x] 5.3 首頁顯示 L2 狀態與 `l2.html` 連結；重啟時恢復卡住的 L2 工作
- [x] 5.4 `.env.example` 加 `CLUSTER_MODEL`；`Dockerfile` 複製 `cluster.py`、`cluster.yaml`

## 6. 驗證與文件

- [x] 6.1 實跑：sample 與 paper 定稿（含 L1）→ 擬草案 → 核准 → 歸類；記錄主題數、未歸類數、警告數、耗時
  - 語料庫 `examples/`（paper v2、sample v1）：擬草案 9 個主題（14 秒）→ 全部核准 → 109 個區塊歸類、0 警告、0 失敗頁（47 秒）。
  - 發現各頁平行提出 10 個同義的「文獻／來源資訊」提議 → 加 2.6a 合併，重跑後 10 → 2。核准一筆、駁回一筆後：10 個主題、1 個未歸類（只有頁標題的區塊）。
  - 模型會用近義詞重提被駁回的主題（駁回「文件與版面資訊」後又提「文件標題與說明」）：只擋完全相同的名稱，近義的留給人駁回。
  - 整理建議（7 秒）：merge、split、rename、retire 各一筆，合理。
  - 觀察：「文獻書目與來源資訊」有 13 個區塊，是 L1 沒捨棄的作者、出處等後設資料；是否該在 L1 捨棄，留待之後決定。
- [x] 6.2 服務端對端：定稿 → L2 → 在 l2.html 核准提議 → 重新歸類
  - 暫存 KE_DATA、port 8001：定稿 → 擬草案 7 個提議 → 舊 version 回 409、錯的 action 回 400 → 連續核准 7 筆 → 最後歸類在 version 7（期間改版的那次被丟棄重排）、28 個區塊 0 未歸類 → 首頁 L2 列與 l2.html 正常。
- [x] 6.3 `examples/` 加上 L2 示範結果與說明；更新 `docs/quickstart.html`、`docs/pipeline-slides.html`
- [x] 6.4 commit 並 push（bd47c3d）
