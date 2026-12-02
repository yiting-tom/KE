# 示範：paper.pdf（28 頁講義，2005 VLSI Tech. 第 1 章）

完整跑過一次的結果，沒有經過人工校正。

| 檔案 | 內容 |
|---|---|
| `source.pdf` | 原檔 |
| `view.html` | 校正頁：瀏覽器直接開，左邊原始頁面、右邊萃取結果，滑過互相對照（從檔案開啟沒有儲存按鈕） |
| `view.md` | 閱讀版 Markdown，每段標註來源 L0 與頁面圖 |
| `L0.json` | docling 解析結果（版面與表格模型在 81.18 執行） |
| `L2.json` | 每頁標題與索引（PDF 沒有 L1） |
| `VLM.json` | 42 張圖的分類與描述（aird-35b） |
| `slides/`、`images/` | 每頁圖片、切出的原圖 |
| `releases/v1/` | 定稿：`document.json`、`chunks.jsonl`（RAG 切塊）、`manifest.json` |

重現方式見 `docs/quickstart.html` 第 7 節。
