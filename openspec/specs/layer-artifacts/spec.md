# layer-artifacts Specification

## Purpose
TBD - created by archiving change add-l1-densify. Update Purpose after archive.
## Requirements
### Requirement: 處理階段前綴命名
每份文件的輸出資料夾中，各處理階段的產物檔名 SHALL 以階段前綴開頭：Extract 產物用 `L0_`，Densify 產物用 `L1_`。Extract 產物 SHALL 使用下列檔名：`L0_document.json`（docling 文件樹）、`L0_blocks.json`（箭頭與儲存格圖片區塊）、`L0_pages.json`（每頁索引）、`L0_images.json`（圖片分類與描述）、`L0_review.json`（人工校正）。

#### Scenario: 處理 pptx 後的輸出
- **WHEN** 處理一份 pptx 完成
- **THEN** 輸出資料夾含 `L0_document.json`、`L0_blocks.json`、`L0_pages.json`，設定 VLM 時另含 `L0_images.json`，且不存在 `L0.json`、`L1.json`、`L2.json`、`VLM.json`

#### Scenario: 儲存人工校正
- **WHEN** 使用者在校正頁按下儲存
- **THEN** 校正內容寫入 `L0_review.json`

### Requirement: PDF 沿用現成的文件樹
處理 PDF 時，若輸出資料夾已有 `L0_document.json`，系統 SHALL 直接沿用，不重新執行版面模型。

#### Scenario: 筆電上處理已在 81.18 解析過的 PDF
- **WHEN** 輸出資料夾已有 81.18 產生的 `L0_document.json`，且本機未設定 `DOCLING_ARTIFACTS`
- **THEN** 處理成功完成，不出現「版面與表格模型要在 81.x 跑」的錯誤

### Requirement: 下一層只讀上一層
L1 SHALL 只讀取 L0 產物（套用 `L0_review.json` 的人工校正後），不讀取原始檔案或投影片圖片。

#### Scenario: 人工校正影響 L1
- **WHEN** 使用者校正了第 6 頁某段文字後重新執行 densify
- **THEN** 第 6 頁的 L1 依校正後的文字產生，其他頁沿用快取

### Requirement: 定稿包含各層快照
「確認送出」產生的 `releases/v<n>/` SHALL 包含 `document.json`、`chunks.jsonl`、`L0_blocks.json`、`L0_pages.json`、`L0_images.json`、`L0_review.json`、`manifest.json`；若輸出資料夾有 `L1_facts.json`，SHALL 一併包含，且 manifest SHALL 記錄 L1 的頁數、事實數、警告數與輸入已過期的頁碼。

#### Scenario: 有 L1 時定稿
- **WHEN** L1 已產生後按下「確認送出」
- **THEN** `releases/v<n>/` 含 `L1_facts.json`，manifest 的 `files` 列出它，且有 `l1` 統計欄位

#### Scenario: 校正後 L1 尚未重跑就定稿
- **WHEN** 儲存校正後、densify 尚未完成就按下「確認送出」
- **THEN** manifest 的 `l1.stale_pages` 列出內容已變動但 L1 尚未更新的頁碼

