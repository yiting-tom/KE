# 示範：paper.pdf（28 頁講義，2005 VLSI Tech. 第 1 章）

完整跑過一次的結果（L0 Extract 與 L1 Densify），沒有經過人工校正。L2 主題見上一層的 `examples/README.md`。

| 檔案 | 內容 |
|---|---|
| `source.pdf` | 原檔 |
| `view.html` | 校正頁：瀏覽器直接開，左邊原始頁面、右邊萃取結果，滑過互相對照（從檔案開啟沒有儲存按鈕） |
| `view.md` | 閱讀版 Markdown，每段標註來源 L0 與頁面圖 |
| `L0_document.json` | docling 解析結果（版面與表格模型在 81.18 執行） |
| `L0_pages.json` | 每頁標題與索引；PDF 沒有 L0_blocks（箭頭與儲存格圖片是 pptx 專屬） |
| `L0_images.json` | 42 張圖的分類與描述（aird-35b） |
| `slides/`、`images/` | 每頁圖片、切出的原圖 |
| `L1_facts.json` / `L1_facts.md` / `l1.html` | L1 Densify（gpt-oss-120b）：每頁的主題區塊與原子事實，每條附 L0 出處；28 頁、334 條事實、1 個驗證警告（10 條出處由程式自動補上，以 * 標示）；事實沿用原文語言 |
| `releases/v1/`、`v2/` | 定稿：`document.json`、`chunks.jsonl`（RAG 切塊）、`manifest.json`；v1 在 L1 之前產生，v2 含 `L1_facts.json`（L2 讀這版） |

重現方式見 `docs/quickstart.html` 第 7 節。
