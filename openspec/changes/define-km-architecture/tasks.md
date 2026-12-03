## 1. 規格驗證

- [x] 1.1 `openspec validate define-km-architecture --strict` 通過
- [x] 1.2 交叉檢查：每份規格引用到的概念，例如審核後視圖、指紋、裁決、段落單位、快照、標籤，都在某一份規格中有定義，而且各規格之間的定義一致
- [x] 1.3 用實際案例逐一走過規格，確認每個案例都有對應的需求與情境：paper 第 20 頁兩張圖、第 19 頁註解、sample 的 92.5/92.1 良率、草案期間新文件定稿、SOP 改版、週報趨勢、機密文件與公開實體、RAG 回饋

## 2. 文件

- [x] 2.1 新增 `docs/architecture.html`：五個階段與合約、三條不變量、審核與裁決、候選版流程、快照與 Compose、出處與標籤、回饋與監控，以及後續的重建順序
- [x] 2.2 `docs/pipeline-slides.html` 加入架構總覽頁並更新下一步；`docs/quickstart.html` 加上架構文件的連結
- [x] 2.3 用瀏覽器檢查 HTML：沒有版面溢出，連結都正確

## 3. 收尾

- [x] 3.1 檢查 diff 中沒有金鑰或真實資料，然後 commit 並 push 分支
