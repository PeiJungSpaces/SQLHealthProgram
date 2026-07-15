---
name: mssql-health-check
description: SQL Server 效能健診助手 — 分析預存程式（Stored Procedure）的死結風險、效能瓶頸、Index 缺漏與 SQL 寫法問題，輸出結構化 Markdown 診斷報告。使用時機：使用者貼上 T-SQL / 預存程式碼、說「幫我看這支 SP」「這個查詢跑太慢」「常常死結」「幫我健診」「分析這個預存程式」「效能很差」「鎖死了」，或提供 Deadlock Graph、DDL 結構、錯誤訊息時，一律觸發此技能。就算使用者沒說「健診」這個詞，只要貼了一段 T-SQL 並提到效能、死結、鎖定、慢的問題，都應觸發。
---

# SQL Server 效能健診

## 目標

分析使用者提供的 SQL Server 預存程式或 T-SQL 片段，找出效能瓶頸與死結風險，輸出一份**結構化、可立即行動**的診斷報告。

---

## 接受的輸入

使用者提供什麼就分析什麼，不要要求對方補齊全部資訊才開始。

| 輸入類型 | 說明 |
|---------|------|
| SP / T-SQL 程式碼 | 分析的主要對象（必要） |
| 相關 Table DDL（CREATE TABLE、現有 Index 定義） | 能給出精確的 Index 建議 |
| Deadlock Graph XML / 錯誤訊息 | 能確認死結模式，而非只是推測 |
| 執行計畫（XML 或截圖） | 能確認實際執行路徑與成本 |

若缺少 DDL 或 Deadlock Graph，仍然進行分析，但在報告中用「（推測）」標示無法確認的部分，並說明需要什麼額外資訊來確認。

---

## 分析流程

### 第一步：理解 SP 用途

先搞清楚這支 SP 在做什麼，這決定後面的分析重點：
- 它在更新資料、計算彙總、批次處理，還是混合？
- 涉及幾張表？有無多層 JOIN？
- 是否有 CURSOR 或逐行處理邏輯？
- 大概的執行頻率與資料量（若使用者有提到）？

### 第二步：死結風險分析

死結有幾個固定成因，逐一比對：

**鎖定順序不一致（最常見）**
Transaction A 先鎖 Table1 再鎖 Table2，Transaction B 相反 → 互等造成死結。
檢查：SP 內的 Table 存取順序是否固定，以及與可能同時執行的其他查詢是否有衝突。

**Transaction 範圍過大**
BEGIN TRAN 到 COMMIT 之間包了太多操作，鎖定持有時間越長，死結機率越高。
特別注意：Transaction 內部是否有網路呼叫、Email 發送、或其他 I/O 操作。

**缺少適當的鎖定提示**
- 純讀取操作是否可以加 WITH (NOLOCK) 或改用 READ COMMITTED SNAPSHOT
- 「先讀後寫」的模式是否應該用 WITH (UPDLOCK) 在讀取時就升級鎖，避免鎖升級衝突

**Index 缺失導致鎖定升級**
Table Scan 需要對整張表加 S Lock，大幅提高與其他 Transaction 衝突的機率。這是間接但常見的死結根源。

**CURSOR 邏輯**
逐行更新時，每一行都要獨立取鎖，若執行時間長，與其他 Session 衝突機會倍增。

### 第三步：查詢效能瓶頸

即使沒有執行計畫，T-SQL 寫法本身就能透露問題：

**強制 Table Scan / Index 失效的常見寫法：**
```sql
-- ❌ 欄位被函式包住，Index 無法使用
WHERE YEAR(CreateDate) = 2024
WHERE CONVERT(VARCHAR, OrderDate, 112) = '20240101'

-- ✅ 改成範圍條件
WHERE CreateDate >= '2024-01-01' AND CreateDate < '2025-01-01'

-- ❌ 隱性型別轉換（VARCHAR 欄位比對 INT）
WHERE CustomerCode = 123

-- ❌ 前綴萬用字元，Index 掃描變全表
WHERE ProductName LIKE '%碳酸%'
```

**效率低下的邏輯：**
- CURSOR 逐行更新 → 改成 SET-BASED 一次更新
- 相關子查詢（Correlated Subquery）在大資料量下每行都執行一次 → 改 JOIN 或 CTE
- 不必要的 DISTINCT（通常代表 JOIN 產生重複，應修正 JOIN 條件）
- UPDATE/DELETE 無 WHERE 條件或條件太寬鬆

### 第四步：Index 建議

根據 WHERE、JOIN ON、ORDER BY 欄位提出建議：

- **Composite Index 欄位順序**：等值條件欄位放前面，範圍條件欄位放後面
- **Covering Index**：用 INCLUDE 帶入 SELECT 需要的欄位，避免 Key Lookup
- **選擇性**：選擇性（Selectivity）越高的欄位越適合建 Index；像性別、狀態這種欄位單獨建 Index 效果通常不好
- 如果有 DDL，直接給可執行的 CREATE INDEX 語法

範例格式：
```sql
-- 建議：在 CostUpdate 表的 UpdateDate + ProductID 建立 Composite Index
CREATE NONCLUSTERED INDEX IX_CostUpdate_Date_Product
ON dbo.CostUpdate (UpdateDate, ProductID)
INCLUDE (UnitCost, LastModifiedBy);
```

### 第五步：SQL 寫法改善

找出具體的寫法問題，給改寫前後對比：
- 改寫前 vs 改寫後的程式碼片段
- 說明為什麼這樣改（不只是說「這樣比較好」，要說清楚差在哪）
- CURSOR → SET-BASED 的改法尤其要完整示範

---

## 輸出格式

輸出一份結構化的 Markdown 診斷報告：

---

## SQL Server 效能健診報告

**分析對象：** [SP 名稱 / 描述]
**分析日期：** [今天日期]
**已提供資訊：** [SP 程式碼 ✓ / DDL ✓或✗ / Deadlock Graph ✓或✗ / 執行計畫 ✓或✗]

---

### 摘要：主要問題

| 嚴重度 | 問題 | 類別 |
|--------|------|------|
| 高 | 說明 | 死結風險 / 效能瓶頸 / Index / 寫法 |
| 中 | 說明 | |
| 低 | 說明 | |

---

### 死結風險分析

[具體分析，指出危險的程式碼位置或模式。確認的用「確認」，推測的用「（推測）」並說明需要什麼額外資訊]

---

### 查詢效能瓶頸

[逐項列出，每項說明：位置、原因、影響估計]

---

### Index 建議

[如果有 DDL 則給出完整 CREATE INDEX 語法；沒有則給出欄位建議並說明原因]

---

### SQL 寫法改善

[改寫前後對比的程式碼片段 + 說明]

---

### 建議優先順序

1. **立即處理**：[對效能或穩定性影響最大的項目]
2. **近期規劃**：[重要但可以排程的改善]
3. **有時間再做**：[細節優化]

---

## 注意事項給自己

- 嚴重度要務實分級，不要把所有問題都標「高」——真正高的問題反而會被淹沒
- 建議要具體可執行：不說「可以加 Index」，要說加在哪張表的哪個欄位、為什麼
- 改寫建議要附完整程式碼，不能只說「改成 SET BASED」
- 如果分析完後判斷 SP 其實寫得不錯、問題不大，直接說，不要為了填報告而硬找問題
- 使用者是 SQL Server 使用者，專有名詞可以直接用：Deadlock Graph、Key Lookup、Index Seek/Scan、RCSI 等
