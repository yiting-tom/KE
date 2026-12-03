## ADDED Requirements

### Requirement: Composer 插件介面
每個 composer SHALL 宣告名稱、版本、輸出範圍（涵蓋哪些單位類型）與可用選項，並以下列方式實作：

```
compose(snapshot_api, options) -> (artifacts, mapping, checks, metrics)
```

- `snapshot_api`：唯讀，只提供一個快照的內容。composer SHALL NOT 讀取草稿或快照以外的資料。
- `mapping`：記錄每個輸出單位來自哪些快照單位 id。

#### Scenario: 開發者新增一種輸出
- **WHEN** 開發者實作一個新的 composer，並宣告輸出範圍是「已核准的洞見」
- **THEN** 框架自動對它執行出處與交代檢查、記錄指標；它的變更也走候選版流程

### Requirement: Compose 的交代不變量
在 composer 宣告的輸出範圍內，快照中的每個單位 SHALL 被至少一個輸出單位使用，或在 checks 中列為排除並附理由。主題為「未歸類」的區塊與事實，也在輸出範圍內，SHALL 一併交代。

#### Scenario: Markdown 漏掉一條洞見
- **WHEN** Markdown composer 的輸出範圍包括所有已核准的洞見，但沒有輸出其中一條，也沒有說明理由
- **THEN** 檢查記錄一個 error

### Requirement: 依標籤過濾
composer SHALL 接受「讀者類別」作為選項（見 lineage-access），並依 lineage-access 的規則過濾內容：
- 綜整內容依它本身的標籤；L3 洞見採用讀者可讀的所有已核准洞見，summary 採用該讀者類別的那一條（見 lineage-access 的分區綜整）。
- 聚合結構依每筆貢獻的標籤；名稱比讀者權限嚴格時，使用公開別名或代號。

每個輸出單位 SHALL 附上它的標籤。

#### Scenario: 公開版與內部版
- **WHEN** 用同一個快照分別為「公開」與「機密＋N3」兩種讀者類別輸出 Markdown
- **THEN** 公開版不含機密洞見；內部版含有

### Requirement: 裁決的呈現
composer SHALL 使用裁決後的值。可以選擇附註原文與理由，例如「原文寫 92.5%，經裁決為 92.1%（依據第 9 頁週報）」。

#### Scenario: RAG 切塊含裁決
- **WHEN** 某條事實有裁決
- **THEN** 切塊的內容使用 92.1%，metadata 附上原文與裁決的出處

### Requirement: 內建 RAG composer
RAG composer SHALL 輸出切塊，每一塊包含：
- 文字
- 出處鏈
- 標籤
- 主題與實體 id
- 文件版本與適用期間

已核准的 L3 洞見 SHALL 作為高層次的切塊輸出，每條洞見只輸出一次，並帶有它自己的標籤；summary 依讀者類別各輸出一塊。RAG composer SHALL 支援依快照差異做增量輸出，並依 lineage-access 的撤銷通道，在時限內把撤銷同步到向量庫。

#### Scenario: 依實體過濾查詢
- **WHEN** 下游查詢「只看 N3 的資料」
- **THEN** 可以用切塊 metadata 中的實體 id 過濾

### Requirement: 內建 Markdown composer
Markdown composer SHALL 依主題輸出文件，內容包括：
- 已核准的洞見；
- 支持這些洞見的事實；
- 每句話都附上引用（文件名、版本、頁碼）。

#### Scenario: 主題文件
- **WHEN** 輸出主題「良率、缺陷與品質管理」
- **THEN** 文件先列出綜述、規則、趨勢、矛盾及其裁決，每條都附上引用

### Requirement: 內建 Graph composer
Graph composer SHALL 輸出以下內容：
- 節點：實體、主題、文件版本。
- 邊：來自 L1 的關係事實（主詞 → 對象）、實體與主題的歸屬、L3 洞見與實體的關聯。

每一條邊 SHALL 帶有出處與標籤。

#### Scenario: 關係事實變成邊
- **WHEN** L1 有一條事實「Production Tools 是 Chip Manufacturer 的輸入」，主詞與對象都已連到實體
- **THEN** Graph 有一條從 Production Tools 指向 Chip Manufacturer 的邊，附上這條事實的出處

### Requirement: 內建 OKF composer
系統 SHALL 提供 OKF composer。它的輸出對應方式，SHALL 在取得 OKF 規格後，由獨立的變更定義；在那之前，這個 composer 只登記名稱，SHALL NOT 產生輸出。

#### Scenario: 尚未取得規格
- **WHEN** 在取得 OKF 規格之前發布知識
- **THEN** OKF composer 回報「規格未定義」，其他 composer 照常輸出
