## 1. L0 產物改名（本變更前已完成，待驗證後 commit）

- [x] 1.1 程式改用 `L0_document/blocks/pages/images/review.json`，變數 `l1`/`l2` 改為 `l0_blocks`/`l0_pages`
- [x] 1.2 遷移既有 `data/`、`out/`、`examples/paper/` 與 `releases/*/` 的檔名與 manifest
- [x] 1.3 `pipeline.process` 處理 PDF 時沿用既有 `L0_document.json`
- [x] 1.4 docs 與 `examples/paper/README.md` 的檔名更新
- [x] 1.5 blocks / vlm / view / pipeline 自我檢查通過，服務重啟後首頁與校正頁正常

## 2. 共用基礎（本變更前已完成）

- [x] 2.1 `view.prepare()`：從 `render_markdown` 拆出套用校正、圖片描述、儲存格圖片的邏輯，供 densify 共用
- [x] 2.2 `vlm.Client` 支援純文字（不帶圖片）、指定模型、max_tokens 與逾時
- [x] 2.3 `.env` / `.env.example` 加入 `DENSIFY_MODEL`、`DENSIFY_CONCURRENCY`、`DENSIFY_TIMEOUT`

## 3. Densify 核心（原型已完成，需補齊設計決策）

- [x] 3.1 `densify.yaml`：提示詞、事實類型與欄位；`load_config` 驗證變數、欄位、必須有 statement
- [x] 3.2 `page_inputs`：每頁頂層元素（ref、類型、文字、涵蓋的子 ref 與圖說）、講者備註、箭頭流程
- [x] 3.3 `render_prompt`：文件資訊、前一頁（截斷）、本頁元素、事實類型、輸出格式
- [x] 3.4 `parse`：從模型輸出取出 JSON 並檢查結構，未知 kind 改為 statement
- [x] 3.5 `check`：refs 存在、元素涵蓋、事實數字在引用元素中；未通過重試一次，剩下的記入 warnings
- [x] 3.6 id 重新編號（`p<頁>-k<n>`、`p<頁>-f<n>`），issues 與 warnings 的事實 id 同步換算
- [x] 3.7 快取（模型＋提示詞＋max_tokens）、`--refresh`、併發、單頁失敗不中斷
- [x] 3.8 頁標題為隱含出處：數字只出現在本頁標題時自動補上標題 ref、不記警告（只限本頁）
- [x] 3.9 summary 的數字必須出現在本頁元素中，否則列為問題
- [x] 3.10 自我檢查補上 3.8、3.9 的案例，以及「數字來自前一頁仍為警告」的案例
- [x] 3.11 sample.pptx 實跑：確認第 6 頁標題補全不再產生警告、表格每廠一條、矛盾有標記；記錄警告數
  - 結果：9 頁、57 條事實、0 個警告、53 秒（4 併發）。標題補全與每廠一條符合。
  - 未符合：第 6 頁「本季」矛盾這次沒有標記（前一輪有），模型不穩定 → 頁內矛盾偵測不能只靠 L1，L3 仍需處理。
  - 副作用：流程被加上標題的「N3」，因數字 3 在標題中而自動補標題 ref、未報警告（design 風險「非數字的過度補全」的變形）。
  - 另修：快取鍵加入 `CHECK_VERSION`，驗證邏輯改變時快取失效（原本改了檢查不會重跑）。

## 4. 檢視

- [x] 4.1 `L1_facts.md` 轉成唯讀 `l1.html`（沿用 markdown-it 與校正頁樣式）
- [x] 4.2 校正頁頁首加上「L1 事實」連結（有 `l1.html` 時才顯示）

## 5. 流程與服務整合

- [x] 5.1 `parse.py` 加 `--densify` 選項，處理完 L0 後執行 densify
- [x] 5.2 `serve.py`：L0 處理完成後在背景執行 densify（狀態 `densify`），失敗不改變 ready 狀態
- [x] 5.3 `serve.py`：儲存校正後重新排入 densify（快取使只有變動頁重跑）
- [x] 5.4 `pipeline.publish`：有 `L1_facts.json` 時複製進定稿，manifest 加 `l1`（頁數、事實數、警告數、`stale_pages`）
- [x] 5.5 pipeline 自我檢查補上定稿含 L1 與 stale_pages 的案例
- [x] 5.6 Dockerfile 複製 `densify.py`、`densify.yaml`

## 6. 驗證與文件

- [x] 6.1 paper.pdf（`examples/paper/`）實跑 densify，記錄頁數、事實數、警告類型分布、耗時
  - 第一輪：28 頁、357 條事實、17 個警告、3 分 45 秒。警告多為真問題：只引用頁標題而沒引用數據圖表（p19、p21、p25）、自行換算單位（p25）、自行推論（p22）；1 種誤報（「1 000」千位空格）、1 個漏掉的整頁截圖元素。
  - 修正千位空格誤報（CHECK_VERSION 3）後第二輪：28 頁、349 條事實、16 個警告（全為 number_not_in_source）、2 個頁內矛盾、0 錯誤頁、3 分 32 秒。
  - 新發現的待決問題：事實語言中英混雜（已列入 design Open Questions）。
- [x] 6.2 服務端對端：上傳 → ready → L1 產生 → 校正儲存後只重跑該頁 → 定稿含 L1
- [x] 6.3 更新 `docs/quickstart.html`（L1 設定、指令、輸出檔）與 `docs/pipeline-slides.html`（五階段架構與 L1）
- [x] 6.4 `examples/paper/` 加入 L1 結果並更新 README
- [x] 6.5 commit（經使用者同意後 push）— 已在本機 commit，push 待使用者同意

## 7. 沿用原文語言（使用者決定，2026-12-02）

- [x] 7.1 `densify.yaml` 規則加上「事實與 summary 使用原文語言、不要翻譯、術語保留原寫法」
- [x] 7.2 重跑 sample.pptx 與 `examples/paper/`（與 8.6 一起做），確認語言一致並記錄事實數、警告數
  - sample（中文）事實皆為中文；paper 投影片文字的事實為英文。
  - 發現：paper 的圖片描述（L0_images）是中文（image_prompts.yaml 以中文撰寫），模型對圖片內容的事實多半跟著投影片用英文。「原文」對圖片而言是圖上的英文，所以這是預期行為；若要一致，應改 L0 的圖片提示詞（例如「描述使用圖上文字的語言」），不在本變更範圍。
- [x] 7.3 更新 `examples/paper/README.md` 的統計與 docs 中的實測數字
- [x] 7.4 commit 並 push

## 8. 減少誤報警告（paper.pdf 警告分析後，使用者同意，2026-12-02）

- [x] 8.1 同頁元素隱含出處：缺少的數字全部在本頁同一元素、且至少一個兩位數以上 → 自動補 ref；所有自動補的 ref（含頁標題）記在事實的 `auto_refs`
- [x] 8.2 內部編號：比對數字前移除 `#/…/N`；事實或 summary 含編號列為 `ref_in_text` 問題觸發重試；`densify.yaml` 規則加上禁止寫編號、不要寫頁碼
- [x] 8.3 量詞換算：萬、億、thousand、million、billion 的原值與換算值都納入比對
- [x] 8.4 `CHECK_VERSION` 加一；自我檢查補上 spec 的情境（圖表標題、只有一位數、前一頁、內部編號、量詞）
- [x] 8.5 `l1.html` / `L1_facts.md` 標示自動補的出處（例如在 ref 後加「*」）
- [x] 8.6 與第 7 組一起重跑 sample.pptx 與 `examples/paper/`，逐一檢查剩下的警告是否都是真問題，記錄結果
  - 重跑時發現並修正一個 bug（CHECK_VERSION 5）：千分位規則把「Q1 120」併成 1120，改為前面緊接英數字時不合併。
  - paper：28 頁、344 條事實、1 個警告（原 16）、15 條自動補出處、0 錯誤頁。剩下的警告是 summary 寫了「15 sequential relationships」——模型自己數出來的，屬於自行計算，是真問題。
  - sample：9 頁、69 條事實、6 個警告、1 條自動補出處。6 個都在第 2 頁：事實只引用頁標題「晶圓缺陷分布圖」，數字 5 與 1 其實在晶圓圖描述裡；因為都是一位數，依規則不自動補 → 出處標錯是真問題，警告正確。
  - 可再改進（未做，需使用者決定）：把「至少一個兩位數」換成「這些數字在本頁只出現在這一個元素」，以唯一性判斷取代位數，第 2 頁這類情況也能自動補。

## 9. 自動補出處改用唯一性判斷（使用者同意，2026-12-02）

- [x] 9.1 `check`：移除「至少一個兩位數」門檻，改為本頁只有一個元素含全部缺少的數字才補；多個符合不補
- [x] 9.2 `CHECK_VERSION` 加一；自我檢查改為「2 在兩個元素 → 警告」並新增「一位數但出處唯一 → 補」
- [x] 9.2a 頁碼例外：缺少的數字等於本頁頁碼時不自動補（重跑 paper 發現「section header of page 3」被唯一性規則背書），CHECK_VERSION 7
- [x] 9.3 重跑 sample.pptx 與 `examples/paper/`，檢查剩下的警告並記錄
  - 第一次重跑（CHECK_VERSION 6）：sample 0 警告（這次模型第 2 頁引用正確，未觸發新規則）；paper 0 警告但有 2 條「section header of page 3」被唯一性規則背書 → 加頁碼例外（9.2a）。
  - CHECK_VERSION 7：sample 9 頁、81 條、0 警告、1 條自動補（p6 N3 標題，已知風險）；paper 28 頁、334 條、1 警告（p22 模型漏掉 #/texts/300、#/groups/8，uncovered，真問題）、10 條自動補、0 錯誤頁。
- [x] 9.4 更新 `examples/paper/README.md`、docs 的實測數字，commit 並 push
