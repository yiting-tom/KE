## ADDED Requirements

### Requirement: DoclingDocument 為核心
L0 的核心產物 SHALL 是 DoclingDocument。Docling 的版本 SHALL 記錄在 L0 與定稿中。核心以外的資訊（補強結果、段落單位、文件型態、格式特有的資訊）SHALL 存成以元素 ref 為鍵的附加層，SHALL NOT 改寫核心。

#### Scenario: 格式特有的資訊
- **WHEN** xlsx 的儲存格有公式
- **THEN** 公式存在附加層，以儲存格所屬元素的 ref 為鍵；核心 DoclingDocument 保持標準格式

### Requirement: 擷取器插件
每種輸入格式 SHALL 有一個擷取器，負責產出 DoclingDocument、段落單位與文件型態。擷取器無法在目前環境執行時（例如 PDF 版面模型只能在 81.x 跑），SHALL 明確回報錯誤，並說明替代方式，SHALL NOT 產出不完整的 L0。

#### Scenario: 在筆電上上傳 PDF
- **WHEN** 執行環境沒有 PDF 版面模型
- **THEN** 該文件版本的狀態為 error，訊息說明要在哪裡執行，或如何匯入已在 81.x 產生的 L0

### Requirement: 補強器插件與合約
補強器（例如 VLM 圖片描述、OCR、表格結構）SHALL 宣告以下三件事：
- 處理哪些元素；
- 每筆結果「涵蓋」哪些 ref，例如一張圖片和它底下的文字層；
- 結果的格式。

補強結果 SHALL 存在以 ref 為鍵的附加層，並記錄補強器的名稱、版本與輸入雜湊。

#### Scenario: 圖片描述
- **WHEN** VLM 補強器處理 `#/pictures/26`
- **THEN** 附加層記錄它的類型、組成部分與描述，涵蓋的 ref 是這張圖片和底下 25 段文字

### Requirement: 補強一律附加
傳給下游的內容 SHALL 同時包含元素的原始內容與補強結果。補強結果 SHALL NOT 取代原始內容：
- 圖片傳給 L1 的內容 SHALL 是「補強描述＋圖內文字」，圖內文字依文件順序串接，完全相同的文字段只保留第一次出現的那一個，其餘文字 SHALL NOT 被刪改。
- 補強器略過的元素（例如 logo）SHALL 照樣傳出原始內容。

#### Scenario: 第 20 頁兩張圖
- **WHEN** VLM 描述只寫了右邊的功耗圖
- **THEN** L1 仍會收到左圖的軸標題與刻度（`Long-Term Failure Rate Goals`、`700 … 0`、`1972 … 2000`），資訊不會遺失

#### Scenario: 第 19 頁圖上的註解
- **WHEN** paper 第 19 頁的圖片上有 CD 尺寸的文字註解，VLM 描述沒有提到它
- **THEN** 註解文字仍在傳給 L1 的內容中；這個案例同時建立一條回歸斷言：「第 19 頁圖片傳給 L1 的內容包含該註解文字」

### Requirement: 補強內容檢查
補強器的輸出 SHALL 經過涵蓋率檢查：它涵蓋的文字層中的數字與關鍵詞，要出現在補強結果裡。未通過時 SHALL 附上缺漏清單重試一次；仍然缺漏的，SHALL 記錄成 warning，並在 L0 的審核介面顯示。沒有文字層的元素，SHALL 以 OCR 產生的合成文字層作為比對依據；如果兩者都沒有，SHALL 跳過這項檢查並記錄原因。

#### Scenario: 漏描述一張子圖
- **WHEN** 第 20 頁的描述裡找不到 `Long-Term Failure Rate Goals` 和 `PPM`
- **THEN** 系統附上缺漏清單重試；重試後仍缺的話，這張圖片帶著 warning，排在 L0 待審佇列的前面

### Requirement: 圖片組成部分清單
圖片分類 SHALL 輸出組成部分的清單，每個部分包含類型、位置與標題，而不是整張圖片只給一個類型。描述 SHALL 依各部分的類型，組合各類型的指示，逐一處理。只有一個部分的圖片，行為與單一類型相同。

#### Scenario: 一張圖片裡有兩張圖表
- **WHEN** 分類器回傳 `[{type: chart, 位置: 左}, {type: chart, 位置: 右}]`
- **THEN** 描述包含兩段，每一段各有自己的標題、數據表與趨勢

#### Scenario: 圖表加照片
- **WHEN** 第 23 頁是折線圖加上兩張晶片照片
- **THEN** 組成部分清單有一個 chart 與兩個 photo，描述依各自的類型處理

### Requirement: 共通描述規則
所有圖片類型共用的規則 SHALL 集中寫在一處，例如「圖上所有可見的文字都要寫出，包括註解、標註、來源」。各類型的指示 SHALL 只描述該類型特有的結構，例如圖表要讀出數據表。

#### Scenario: 新增圖片類型
- **WHEN** 開發者新增一個圖片類型
- **THEN** 只需要寫該類型特有的指示，共通規則自動套用

### Requirement: 文件型態
擷取器 SHALL 判斷文件型態，例如投影片型或報告型，並記錄在 L0。判斷依據可以包括頁面長寬比與每頁字數。人 SHALL 可以手動覆寫判斷結果，覆寫後段落單位依新的型態重新切分。

#### Scenario: 投影片轉成的 PDF
- **WHEN** 上傳的 PDF 是橫向頁面、每頁字數少
- **THEN** 判斷為投影片型，一頁一個段落單位

### Requirement: 格式分批支援
系統 SHALL 分兩批支援格式：
- **第一批（有文字層）**：pptx、數位 PDF、docx、xlsx。
- **第二批（沒有文字層）**：掃描 PDF、圖片檔。第二批使用 OCR 補強器，它會產生帶有信心值的合成文字層。信心值低於門檻的元素，SHALL 強制進入審核佇列。

#### Scenario: 掃描檔
- **WHEN** 上傳一份掃描 PDF
- **THEN** OCR 補強器產生合成文字層，後續的涵蓋率檢查與 L1 都以合成文字層為依據；信心值低的元素強制進入審核
