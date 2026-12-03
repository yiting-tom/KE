## 1. 輸入與設定

- [ ] 1.1 `synthesize.yaml`：synthesize / merge 提示詞、kinds 說明、batch_chars、max_tokens；`load_config` 驗證變數
- [ ] 1.2 `topic_inputs(root)`：讀 L2_topics、L2_assign 與各文件定稿 L1，組出每個 active 主題的事實（全域 id、文件、頁、區塊 summary、次要標記）

## 2. 綜整與驗證

- [ ] 2.1 `render_prompt`、`parse`（沿用 JSON 取出方式）
- [ ] 2.2 `check`：support 存在且屬本主題、數字比對（沿用 `densify._tokens`）、rule/conflict 的最少支持、conflict 的不同出處、無內部編號、每條事實被引用或 unused、summary 最多一條；重試一次，仍不合法記 warnings
- [ ] 2.3 洞見 id = `<topic>-<雜湊>`
- [ ] 2.4 分批：超過 batch_chars 依文件分批，再呼叫 merge 合併；合併結果同樣驗證
- [ ] 2.5 快取（每主題一鍵）、併發、失敗主題不進快取；停用主題移到 retired_topics
- [ ] 2.6 自我檢查（假 client）：驗證各情境、重試、id 穩定、分批合併、快取只重跑變動主題

## 3. 審核

- [ ] 3.1 `L3_review.json`：approve / reject / edit；重跑後保留同 id、新 id 待審、消失的移入 orphaned
- [ ] 3.2 `approved_insights(root)`：只回傳 approved / edited，附出處鏈（事實、文件、定稿版本、頁、L0 refs）
- [ ] 3.3 自我檢查：審核保留與過期、approved_insights 過濾與出處鏈

## 4. 檢視與 CLI

- [ ] 4.1 `l3.html`：依主題列洞見（類型、狀態、警告）、核准／修改／駁回、展開引用事實並連到 l1.html、unused、待審數
- [ ] 4.2 CLI：`synthesize.py <root> [--refresh] [--approve ID ...] [--reject ID ...]`

## 5. 服務整合

- [ ] 5.1 `serve.py`：`("synthesize", "")` 工作、pending 去重、`L3_status.json`；L2 完成後排入
- [ ] 5.2 `POST /api/insights`：審核 API，lock 內檢查 updated_at（409）
- [ ] 5.3 首頁 L3 列（待審、已核准、警告）；重啟時恢復卡住的工作
- [ ] 5.4 `.env.example` 加 `SYNTH_MODEL`；`Dockerfile` 複製新檔

## 6. 驗證與文件

- [ ] 6.1 實跑 `examples/`：記錄各主題洞見數、各類型分布、conflict 是否合理、警告數、耗時；人工檢查幾條洞見的出處鏈
- [ ] 6.2 服務端對端：定稿 → L2 → L3 → 審核（核准、修改、駁回）→ 重新定稿後審核保留／過期
- [ ] 6.3 `examples/` 加上 L3 結果；更新 `docs/quickstart.html`、`docs/pipeline-slides.html`
- [ ] 6.4 commit 並 push
