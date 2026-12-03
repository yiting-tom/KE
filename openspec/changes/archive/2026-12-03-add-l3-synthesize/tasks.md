## 1. 輸入與設定

- [x] 1.1 `synthesize.yaml`：synthesize / merge 提示詞、kinds 說明、batch_chars、max_tokens；`load_config` 驗證變數
- [x] 1.2 `topic_inputs(root)`：讀 L2_topics、L2_assign 與各文件定稿 L1，組出每個 active 主題的事實（全域 id、文件、頁、區塊 summary、次要標記）

## 2. 綜整與驗證

- [x] 2.1 `render_prompt`、`parse`（沿用 JSON 取出方式）
- [x] 2.2 `check`：support 存在且屬本主題、數字比對（沿用 `densify._tokens`）、rule/conflict 的最少支持、conflict 的不同出處、無內部編號、每條事實被引用或 unused、summary 最多一條；重試一次，仍不合法記 warnings
- [x] 2.3 洞見 id = `<topic>-<雜湊>`
- [x] 2.4 分批：超過 batch_chars 依文件分批，再呼叫 merge 合併；合併結果同樣驗證
- [x] 2.5 快取（每主題一鍵）、併發、失敗主題不進快取；停用主題移到 retired_topics
- [x] 2.6 自我檢查（假 client）：驗證各情境、重試、id 穩定、分批合併、快取只重跑變動主題

## 3. 審核

- [x] 3.1 `L3_review.json`：approve / reject / edit；重跑後保留同 id、新 id 待審、消失的移入 orphaned
- [x] 3.2 `approved_insights(root)`：只回傳 approved / edited，附出處鏈（事實、文件、定稿版本、頁、L0 refs）
- [x] 3.3 自我檢查：審核保留與過期、approved_insights 過濾與出處鏈

## 4. 檢視與 CLI

- [x] 4.1 `l3.html`：依主題列洞見（類型、狀態、警告）、核准／修改／駁回、展開引用事實並連到 l1.html、unused、待審數
- [x] 4.2 CLI：`synthesize.py <root> [--refresh] [--approve ID ...] [--reject ID ...]`

## 5. 服務整合

- [x] 5.1 `serve.py`：`("synthesize", "")` 工作、pending 去重、`L3_status.json`；L2 完成後排入
- [x] 5.2 `POST /api/insights`：審核 API，lock 內檢查 updated_at（409）
- [x] 5.3 首頁 L3 列（待審、已核准、警告）；重啟時恢復卡住的工作
- [x] 5.4 `.env.example` 加 `SYNTH_MODEL`；`Dockerfile` 複製新檔

## 6. 驗證與文件

- [x] 6.1 實跑 `examples/`：記錄各主題洞見數、各類型分布、conflict 是否合理、警告數、耗時；人工檢查幾條洞見的出處鏈
  - 第一輪（CHECK_VERSION 1）：10 個主題、59 條洞見、5 個 conflict（3 個不是矛盾：不同晶圓的缺陷位置、不同文件的來源、籠統與具體）、13 個警告、2 分 40 秒。模型在 conflict 的 note 用事實 id 標出處，重試也不改。
  - 修正（6.1a）：已知事實 id 由程式換成「文件名 第 N 頁」；conflict 定義收緊為「同一對象」。
  - 第二輪（CHECK_VERSION 2）：71 條洞見、3 個 conflict（含 sample 刻意埋的 N3 Q3 良率 92.5% vs 92.1%；1 個是籠統與詳細的誤判）、14 個警告（rule 只有一條支持 5、自行計算的數字 4、大主題漏交代 3、同頁 conflict 1、模型寫錯文件前綴的 id 1），全是真問題、0 失敗主題、2 分 29 秒。
  - 出處鏈：approved_insights 回傳事實 → 文件 → 定稿版本 → 頁 → L0 refs，修改過的洞見帶修改後文字。
- [x] 6.2 服務端對端：定稿 → L2 → L3 → 審核（核准、修改、駁回）→ 重新定稿後審核保留／過期
  - 19/19 通過：L2 完成後自動跑 L3；409／404／400；核准、修改、駁回；下游只拿到核准與修改；校正第 6 頁 0.06 → 0.05 → L1 → 再定稿 → L3 只重跑 4/7 個主題；審核紀錄依 id 保留或移入 orphaned（附當時內容）。
  - 發現：被重跑的主題 t1 裡 3 條已審洞見全部改寫 → 全部回到待審。主題輸入一變，模型就重寫整個主題，即使與變動無關。列入 design Open Questions，不在本變更處理。
- [x] 6.3 `examples/` 加上 L3 結果；更新 `docs/quickstart.html`、`docs/pipeline-slides.html`
- [x] 6.4 commit 並 push
