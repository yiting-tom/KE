# L1 事實 · sample

出處後面的 * 表示由程式依數字比對自動補上（模型沒有列出）。

## 第 1 頁 · N3 製程良率檢討

### p1-k1 · 本季 N3 製程良率 92.5%，較上季提升 1.8%，缺陷密度下降 15%

- [metric] N3 製程本季良率 92.5%  `#/texts/0 #/groups/1`
- [metric] N3 製程較上季良率提升 1.8%  `#/texts/0 #/groups/1`
- [metric] N3 製程本季缺陷密度下降 15%  `#/texts/0 #/groups/1`

### p1-k2 · 主要改善為 CMP 均勻度，並設定下季良率目標 94%

- [statement] 主要改善為 CMP 均勻度  `#/groups/1`
- [metric] N3 製程下季良率目標 94%  `#/texts/0 #/groups/1`

### p1-k3 · 良率數據來源於 FAB18 內部報表

- [relation] 良率數據來源於 FAB18 內部報表  `#/texts/5`

## 第 2 頁 · 晶圓缺陷分布圖

### p2-k1 · 圖中顯示 5 個缺陷紅點，主要集中於中心偏右區域，且僅有黑色圓圈與紅點，無文字標示。

- [metric] 晶圓缺陷數量為 5 個。  `#/pictures/0`
- [statement] 紅點為缺陷位置，集中於晶圓中心偏右區域。  `#/texts/7`
- [statement] 圖上沒有任何文字標示、座標軸或數值，僅以黑色圓圈代表晶圓輪廓，紅點代表缺陷位置。  `#/pictures/0`
- [statement] 本頁標題為「晶圓缺陷分佈圖」。  `#/texts/6`

### p2-k2 · 缺陷分別位於圓心附近、右上、左上、正下、右側，各 1 個。

- [metric] 圓心附近缺陷數量為 1 個。  `#/pictures/0`
- [metric] 右上方缺陷數量為 1 個。  `#/pictures/0`
- [metric] 左上方缺陷數量為 1 個。  `#/pictures/0`
- [metric] 正下方缺陷數量為 1 個。  `#/pictures/0`
- [metric] 右側缺陷數量為 1 個。  `#/pictures/0`

### p2-k3 · 從圖面觀察，紅點分散，未明顯集中於單一象限。

- [statement] 從圖面觀察，紅點的分佈較為分散，未明顯集中於某一特定象限。  `#/texts/7`

> ⚠ 矛盾／不明（p2-f2、p2-f10）：事實 f2 表示缺陷集中於中心偏右區域，事實 f9 表示缺陷分散未明顯集中，兩者相互矛盾。

## 第 3 頁 · 各廠區良率比較

### p3-k1 · FAB12、FAB15、FAB18 在 Q1、Q2、Q3 的良率分別為 FAB12 90.1%/91.0%/92.3%、FAB15 89.5%/90.2%/91.8%、FAB18 91.2%/92.0%/93.1%。

- [metric] FAB12 良率：Q1 90.1%、Q2 91.0%、Q3 92.3%。  `#/texts/8 #/tables/0`
- [metric] FAB15 良率：Q1 89.5%、Q2 90.2%、Q3 91.8%。  `#/texts/8 #/tables/0`
- [metric] FAB18 良率：Q1 91.2%、Q2 92.0%、Q3 93.1%。  `#/texts/8 #/tables/0`

## 第 4 頁 · 季度缺陷密度趨勢

### p4-k1 · 季度缺陷密度趨勢顯示 FAB12 由 Q1 0.12 降至 Q4 0.08，FAB18 由 Q1 0.11 降至 Q4 0.06（defects/cm²）

- [metric] FAB12 缺陷密度：Q1 0.12 defects/cm²、Q2 0.1 defects/cm²、Q3 0.09 defects/cm²、Q4 0.08 defects/cm²  `#/texts/9 #/pictures/1`
- [metric] FAB18 缺陷密度：Q1 0.11 defects/cm²、Q2 0.09 defects/cm²、Q3 0.07 defects/cm²、Q4 0.06 defects/cm²  `#/texts/9 #/pictures/1`

## 第 5 頁 · 微影製程流程

### p5-k1 · 微影製程流程包括光阻塗佈、曝光、顯影與蝕刻四個階段，依序執行。

- [procedure] 微影製程的步驟依序為光阻塗佈、曝光、顯影、蝕刻。  `#/texts/11 #/texts/12 #/texts/13 #/texts/14 #/texts/15`

## 第 6 頁 · N3 季度總覽

### p6-k1 · N3 季度總覽顯示良率 92.5%（較上季 +1.8%），缺陷密度降至 0.06。

- [metric] N3 季度總覽的良率為 92.5%（+1.8%）。  `#/groups/8 #/texts/16`
- [metric] N3 季度總覽的缺陷密度降至 0.06。  `#/groups/8 #/texts/16`

### p6-k2 · 各廠區在 Q1~Q3 的良率分別為：FAB12 90.1%/91.0%/92.3%，FAB15 89.5%/90.2%/91.8%，FAB18 91.2%/92.0%/93.1%。

- [metric] FAB12 N3 的良率為 Q1 90.1%、Q2 91.0%、Q3 92.3%。  `#/tables/1`
- [metric] FAB15 N3 的良率為 Q1 89.5%、Q2 90.2%、Q3 91.8%。  `#/tables/1`
- [metric] FAB18 N3 的良率為 Q1 91.2%、Q2 92.0%、Q3 93.1%。  `#/tables/1`

### p6-k3 · FAB18 晶圓缺陷分佈圖顯示 4 個紅點散佈於中央區域，分別位於圓心、左上、右上及下方。

- [statement] FAB18 晶圓缺陷分佈圖（左圖）顯示 4 個紅點散佈於中央區域，未集中於中心或邊緣，分別位於圓心、左上、右上及下方。  `#/pictures/2 #/texts/20`

### p6-k4 · 缺陷密度條形圖顯示 FAB12 從 Q1 0.12 降至 Q4 0.08，FAB18 從 Q1 0.11 降至 Q4 0.06（單位 defects/cm²）。

- [metric] FAB12 的缺陷密度分別為 Q1 0.12、Q2 0.10、Q3 0.09、Q4 0.08（defects/cm²）。  `#/pictures/3`
- [metric] FAB18 的缺陷密度分別為 Q1 0.11、Q2 0.09、Q3 0.07、Q4 0.06（defects/cm²）。  `#/pictures/3`

### p6-k5 · N3 製程流程依序為光阻塗佈、曝光、顯影、蝕刻。

- [procedure] N3 製程的步驟依序為光阻塗佈 → 曝光 → 顯影 → 蝕刻。  `#/texts/22 #/texts/23 #/texts/24 #/texts/25 #/texts/16*`

捨棄：`#/texts/17` 僅為小標題「本季重點」，未提供具體事實。；`#/texts/26` 僅為頁面備註，未提供新事實。

## 第 7 頁 · 設備與方案比較

### p7-k1 · 本頁主題為設備與方案比較。

- [statement] 本頁的主題為設備與方案比較。  `#/texts/27`

### p7-k2 · 蝕刻機 E1 與曝光機 L2 的外觀說明分別為藍色方形與純綠色圓形。

- [statement] 蝕刻機 E1 的外觀說明為藍色方形。  `#/tables/2`
- [statement] 曝光機 L2 的外觀說明為純綠色的圓形圖片，呈現均勻的綠色實心圓，邊緣清晰，無其他圖案或文字。  `#/tables/2`

### p7-k3 · 方案 A、B、C 分別為升級現有機臺、新購機臺與委外代工。

- [statement] 方案 A 為升級現有機臺。  `#/texts/28`
- [statement] 方案 B 為新購機臺。  `#/texts/29`
- [statement] 方案 C 為委外代工。  `#/texts/30`

### p7-k4 · 方案的優點包括成本低、產能提升 30% 以及可立即使用。

- [statement] 成本低 為方案的優點。  `#/texts/31`
- [metric] 產能提升 30% 為方案的優點。  `#/texts/32`
- [statement] 立即可用 為方案的優點。  `#/texts/33`

### p7-k5 · 方案的缺點包括產能僅提升 5%、交期 9 個月與良率風險高。

- [metric] 產能僅提升 5% 為方案的缺點。  `#/texts/34`
- [metric] 交期 9 個月 為方案的缺點。  `#/texts/35`
- [statement] 良率風險高 為方案的缺點。  `#/texts/36`

## 第 8 頁 · 圖片類型測試

### p8-k1 · 各季產出呈現穩定上升趨勢，從 Q1 的 120 千片逐季增加至 Q4 的 210 千片。

- [metric] Quarterly output Q1 120 千片。  `#/pictures/6`
- [metric] Quarterly output Q2 150 千片。  `#/pictures/6`
- [metric] Quarterly output Q3 180 千片。  `#/pictures/6`
- [metric] Quarterly output Q4 210 千片。  `#/pictures/6`

### p8-k2 · 異常通報 #2026-118 於 EUV-03 機臺發生 overlay 偏移 3.2 nm，已透過重新校正 reticle stage 結案。

- [metric] EUV-03 overlay offset 3.2 nm。  `#/pictures/7`
- [statement] Abnormal report #2026-118 was generated for machine EUV-03.  `#/pictures/7`
- [statement] The issue was handled by re‑calibrating the reticle stage.  `#/pictures/7`
- [statement] The status of the report is closed.  `#/pictures/7`

### p8-k3 · 流程圖示清洗、沉積與 CMP 的順序。

- [procedure] 流程步驟：清洗 → 沉積 → CMP。  `#/pictures/8`

### p8-k4 · 本頁標題為「圖片類型測試」。

- [statement] This page is titled "圖片類型測試".  `#/texts/37`

## 第 9 頁 · 圖片類型測試（二）

### p9-k1 · FAB12、FAB14、FAB15、FAB18 的製程良率與缺陷密度列於表格，最高良率 97.8%（FAB15），最低缺陷密度 0.03（FAB15）。

- [metric] FAB12 N3 良率 92.1%。  `#/pictures/10 #/pictures/12`
- [metric] FAB12 N3 缺陷密度 0.08。  `#/pictures/10 #/pictures/12`
- [metric] FAB14 N5 良率 95.4%。  `#/pictures/10 #/pictures/12`
- [metric] FAB14 N5 缺陷密度 0.05。  `#/pictures/10 #/pictures/12`
- [metric] FAB15 N7 良率 97.8%。  `#/pictures/10 #/pictures/12`
- [metric] FAB15 N7 缺陷密度 0.03。  `#/pictures/10 #/pictures/12`
- [metric] FAB18 N3 良率 93.6%。  `#/pictures/10 #/pictures/12`
- [metric] FAB18 N3 缺陷密度 0.07。  `#/pictures/10 #/pictures/12`

### p9-k2 · N3 與 N5 的月度良率趨勢顯示 N3 從 86.4% 提升至 91.9%，N5 維持在 93.9%~95.2% 之間。

- [metric] N3 1 月良率 86.4%。  `#/pictures/11`
- [metric] N5 1 月良率 93.9%。  `#/pictures/11`
- [metric] N3 2 月良率 87.9%。  `#/pictures/11`
- [metric] N5 2 月良率 94.2%。  `#/pictures/11`
- [metric] N3 3 月良率 89.1%。  `#/pictures/11`
- [metric] N5 3 月良率 94.6%。  `#/pictures/11`
- [metric] N3 4 月良率 90.7%。  `#/pictures/11`
- [metric] N5 4 月良率 94.8%。  `#/pictures/11`
- [metric] N3 5 月良率 91.3%。  `#/pictures/11`
- [metric] N5 5 月良率 95.0%。  `#/pictures/11`
- [metric] N3 6 月良率 91.9%。  `#/pictures/11`
- [metric] N5 6 月良率 95.2%。  `#/pictures/11`

### p9-k3 · Q3 製程週報指出 N3 良率 92.1%（較上季 +1.4%），EUV-03 overlay 異常已結案，下季缺陷密度目標 <0.06。

- [metric] N3 Q3 良率 92.1%。  `#/pictures/12`
- [statement] EUV-03 overlay 異常已結案。  `#/pictures/12`
- [statement] 下季缺陷密度目標 < 0.06。  `#/pictures/12`

### p9-k4 · 各季產出持續上升，從 Q1 120 千片至 Q4 210 千片。

- [metric] Q1 產出 120 千片。  `#/pictures/12`
- [metric] Q2 產出 150 千片。  `#/pictures/12`
- [metric] Q3 產出 180 千片。  `#/pictures/12`
- [metric] Q4 產出 210 千片。  `#/pictures/12`

### p9-k5 · 此頁資訊來源為 TSMC 內部。

- [statement] 此頁資訊來源為 TSMC 內部。  `#/pictures/12`

捨棄：`#/texts/38` 僅為頁面標題，未提供可作為事實的具體資訊。
