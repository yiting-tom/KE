## Context

- L2（`cluster.py`，`openspec/specs/l2-cluster`）輸出 `L2_assign.json`：每份文件的定稿版本，以及每頁每個區塊的 summary、事實（id、文字）、主題（primary / secondary）。主題清單在 `L2_topics.json`，只經人核准改變。
- 事實的完整資料（kind、data、refs）在各文件定稿的 `L1_facts.json`；refs 可追到 L0 元素。
- 審核原則：L0 與 L3 必審，L1 抽查，L2 的主題清單由人核准。
- 沿用 L1／L2 的作法：
  - 提示詞附格式、由程式解析（gpt-oss 搭配 json_schema 會無限輸出空白）。
  - 程式驗證後重試一次，快取鍵包含 CHECK_VERSION。
  - 背景工作排在服務的同一條佇列。
- 實測規模：sample＋paper 共 109 個區塊、約 400 條事實、10 個主題；最大的主題約 20 個區塊、80 條事實。

## Goals / Non-Goals

**Goals:**
- 每個主題產出可追溯（引用 L1 事實）、經程式驗證、經人審核的洞見。
- 跨文件的矛盾被明確標記，而不是被模型自行裁決或平均掉。
- 審核成果在輸入沒變時不會因重跑而遺失。

**Non-Goals:**
- Compose（RAG 切塊、OKF、SOP 等輸出格式）。
- 跨主題的洞見（例如主題 A 影響主題 B）。
- 自動裁決矛盾、事實可信度評分。
- 洞見的版本定稿快照（`releases/`）：本次只有「已核准」狀態，見 Open Questions。

## Decisions

**1. 以主題為單位，每個 active 主題一次 LLM 呼叫。** 輸入是該主題所有區塊的事實，主要歸類在前、次要歸類在後並標示「次要」。每條事實附上：
- 全域 id `<doc>:<fact_id>`；
- 文件名稱、定稿版本、頁碼、區塊 summary。

事實文字從定稿的 `L1_facts.json` 讀取，不從 `L2_assign.json` 讀，確保與定稿一致。替代方案：
- 一次處理全部主題：輸出太長，改一個主題就得全部重跑。
- 以區塊為單位：無法跨文件綜整。

**2. 大主題分批：** 事實文字超過 `batch_chars` 時，依文件分批各自產生洞見，再用一次合併呼叫把各批洞見合併、去重。合併時 SHALL 保留所有引用，並重新檢查不同批之間的矛盾（`conflict` 可以跨批產生）。替代方案：截斷，會無聲遺失事實，不採用。

**3. 洞見格式：** `{id, kind, statement, support: ["<doc>:<fact_id>", …], note?}`。
- 四種 kind：`summary`、`rule`、`trend`、`conflict`。
- 每個主題最多一條 `summary`。
- `conflict` 的 `note` 說明各方說法，且不下結論。
- `statement` 沿用多數引用事實的語言。

**4. 程式驗證：**
- (a) support 中的事實存在，且屬於本主題。
- (b) statement 中的數字出現在 support 事實中，沿用 `densify._tokens`（千分位、量詞）。
- (c) `rule` 至少 2 條 support；`conflict` 至少 2 條、且來自至少 2 個不同出處（不同文件，或同文件不同頁）。
- (d) 文字不得含 `#/…` 或 `doc:fact` 這類內部編號。實測模型會在 conflict 的 note 用事實 id 標出處（重試也不改）。所以程式先把本主題已知的事實 id 換成「文件名 第 N 頁」，這是確定性轉換、不遺失資訊；不認得的 id 才算問題。
- (e) 每條事實都要被某條洞見引用，或列入 `unused`（附理由）。這與 L1 的「每個元素都要有交代」相同，避免模型只挑幾條寫。

未通過時重試一次，仍不合法的洞見保留但記入 `warnings`（審核頁會顯示）。不合法的 support 會被移除。

**4a. 矛盾的定義（實跑後收緊）。** 第一輪 5 個 conflict 中有 3 個不是矛盾：不同晶圓的缺陷位置、不同文件的來源、籠統與具體的描述。提示詞改為只有「同一個對象」（產品、製程、晶圓、廠區、期間）的說法對不上才算；不同對象的數值不同不算。

**5. 洞見的 id 與審核對應：** 洞見 id = `<topic>-<內容雜湊前 8 碼>`，雜湊依據是 kind、statement 與排序後的 support。審核結果存在 `L3_review.json`，以 id 為鍵，內容為：
- `status`：approved / rejected / edited；
- `edited_statement`；
- 審核者與時間。

重跑後：
- 內容完全相同的洞見，id 不變，保留原審核結果。
- 內容改變的洞見，id 改變，變成待審。
- 不再出現的舊 id，審核結果移入 `L3_review.json` 的 `orphaned` 保留，不刪除。

替代方案：依位置（第 n 條）對應。模型順序不穩定，會套錯審核結果，所以不採用。

**6. 已核准集合 = 下游介面。** `approved_insights(root)` 回傳狀態為 approved 或 edited 的洞見（edited 用修改後的文字），附完整出處鏈：事實 → 文件定稿版本 → L0 refs。Compose 只呼叫這個函式。

**7. 觸發與快取：**
- 快取鍵 = 模型 + 完整提示詞（含事實文字）+ max_tokens + CHECK_VERSION，每個主題一個鍵。
- L2 每次完成後排入 L3，只有輸入有變的主題會打 API。
- 主題被停用時，它的洞見移到 `retired_topics` 保留（審核紀錄不丟），不再顯示於待審。

**8. 服務：**
- 工作 `("synthesize", "")`，用 `pending` 去重，進度記在 `L3_status.json`。首頁顯示 L3 的待審數與已核准數。
- 審核 API：`POST /api/insights`，內容為 `{version, id, action: approve|reject|edit, statement?}`。在 lock 內以 `L3_review.json` 的 `updated_at` 檢查衝突，與校正頁相同，衝突回 409。
- 審核頁 `l3.html` 依主題列出：
  - 每條洞見的狀態按鈕；
  - 引用的事實（可展開），連到該文件的 `l1.html`；
  - 警告、`unused` 事實；
  - 過期或待審數。

**9. 模型與設定：** `SYNTH_MODEL` 未設時用 `DENSIFY_MODEL`；`synthesize.yaml` 有 `synthesize`、`merge` 兩個提示詞，以及 `kinds` 說明、`batch_chars`、`max_tokens`。

## Risks / Trade-offs

- [非數字的過度概括（例如把一份文件的做法寫成「一律」）無法用程式偵測] → `rule` 至少兩條支持；提示詞要求寫明適用範圍；L3 必審。
- [矛盾偵測依賴模型，可能漏掉] → 提示詞明確要求逐一比對同指標的不同數值；之後可加程式輔助（同 subject＋attribute 的 metric 數值不同時提示），先記為 Open Question。
- [每條事實都要被引用或列入 unused，大主題的輸出會變長] → 分批；unused 只列 id 與簡短理由。
- [主題清單或 L1 一改，洞見 id 改變，審核要重做] → 只有內容真的改變才換 id；舊審核保留在 orphaned，審核頁可顯示「與舊版相似」作為參考（不自動套用）。
- [次要歸類的事實可能讓洞見偏題] → 提示詞標示次要事實只作補充；審核把關。

## Migration Plan

1. 部署後，L2 第一次完成時自動產生 L3；既有語料庫也可以用 CLI 執行一次。
2. 沒有設 `SYNTH_MODEL` 或 `DENSIFY_MODEL` 時不執行 L3。
3. 回復：刪除 `L3_*`、`l3.html`，再 revert 程式；L0–L2 不受影響。

## Open Questions

- **審核結果的穩定性（實測後新增，優先）**：服務端對端時只改了一個數字，被重跑主題的 3 條已審洞見就全部改寫、回到待審。可考慮把該主題已核准的洞見放進提示詞，要求「事實仍支持就逐字沿用」，讓 id 不變。這是設計變更，另開提案。

- 是否需要 L3 的定稿快照（`L3_releases/v<n>/`，類似 L0 的確認送出），還是「已核准」狀態就夠了。暫定不做，等 Compose 的需求確定。
- 矛盾偵測是否加程式輔助（同指標數值比對）。
- 洞見是否要有「適用範圍」欄位（廠區、製程、期間），以利 OKF 對齊；等 OKF 規格。
