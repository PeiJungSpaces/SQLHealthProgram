# SQL Server 效能健診報告

**分析對象：** `sp_GetSalesReport`
**分析日期：** 2026-05-25
**已提供資訊：** SP 程式碼 ✓ / DDL ✗ / Deadlock Graph ✗ / 執行計畫 ✗

---

## 摘要：主要問題

| 嚴重度 | 問題 | 類別 |
|--------|------|------|
| 高 | `CONVERT(VARCHAR, o.OrderDate, 111)` 包住 WHERE 欄位，OrderDate 上的 Index 完全失效 | 效能瓶頸 |
| 高 | 相關子查詢對 OrderReturns 每個 Customer 各執行一次，且 ReturnDate 也被 CONVERT 包住 | 效能瓶頸 |
| 中 | 參數型別 `VARCHAR(20)` 接收日期，存在隱性型別轉換風險 | 寫法 |
| 中 | 子查詢的 `ReturnDate` 只篩 `>= @StartDate`，缺少上限，統計區間邏輯錯誤 | 邏輯錯誤 |

---

## 查詢效能瓶頸

### 問題 1：CONVERT 包住 OrderDate — Index 完全失效（高）

```sql
-- ❌ 問題寫法
WHERE CONVERT(VARCHAR, o.OrderDate, 111) >= @StartDate
```

對欄位套函式，SQL Server 必須對每一行都計算一次 CONVERT 後才比對，Index 全部失效，50 萬筆全表掃描。**這就是加了 Index 也沒用的根本原因**。

### 問題 2：相關子查詢 × CONVERT 雙重問題（高）

```sql
(SELECT COUNT(*) FROM OrderReturns r
 WHERE CONVERT(VARCHAR, r.ReturnDate, 111) >= @StartDate AND r.CustomerID = c.CustomerID)
```

1. 對每個 Customer 各執行一次 → N 個客戶 = N 次掃描
2. CONVERT 讓 ReturnDate Index 也失效 → 每次都是全表掃描

---

## Index 建議

**重要提醒：Index 建了不夠，還要同時移除 CONVERT 才有效果。**

```sql
-- Orders 表
CREATE NONCLUSTERED INDEX IX_Orders_OrderDate
ON dbo.Orders (OrderDate) INCLUDE (CustomerID, OrderID);

-- OrderReturns 表（CustomerID 等值在前，ReturnDate 範圍在後）
CREATE NONCLUSTERED INDEX IX_OrderReturns_Customer_ReturnDate
ON dbo.OrderReturns (CustomerID, ReturnDate);

-- OrderDetails 表
CREATE NONCLUSTERED INDEX IX_OrderDetails_OrderID
ON dbo.OrderDetails (OrderID) INCLUDE (Quantity, UnitPrice);
```

---

## SQL 寫法改善

```sql
CREATE PROCEDURE sp_GetSalesReport
    @StartDate DATE,    -- 改成 DATE 型別
    @EndDate   DATE
AS
BEGIN
    SET NOCOUNT ON;

    -- CTE 預先彙總退貨數，OrderReturns 只掃描一次
    ;WITH ReturnSummary AS (
        SELECT r.CustomerID, COUNT(*) AS ReturnCount
        FROM OrderReturns r
        WHERE r.ReturnDate >= @StartDate
          AND r.ReturnDate <  DATEADD(DAY, 1, @EndDate)  -- 補上上限
        GROUP BY r.CustomerID
    )
    SELECT
        c.CustomerName,
        SUM(od.Quantity * od.UnitPrice)  AS TotalSales,
        COUNT(DISTINCT o.OrderID)        AS OrderCount,
        ISNULL(rs.ReturnCount, 0)        AS ReturnCount
    FROM Customers c
    INNER JOIN Orders o
        ON  c.CustomerID = o.CustomerID
        AND o.OrderDate >= @StartDate                       -- 直接比對，Index 可用
        AND o.OrderDate <  DATEADD(DAY, 1, @EndDate)
    INNER JOIN OrderDetails od ON o.OrderID = od.OrderID
    LEFT JOIN ReturnSummary rs ON c.CustomerID = rs.CustomerID
    GROUP BY c.CustomerID, c.CustomerName, rs.ReturnCount
    ORDER BY TotalSales DESC;
END
```

| 改動 | 效果 |
|------|------|
| 移除 CONVERT | Index Seek 生效，50 萬筆 → 只讀日期範圍 |
| CTE + LEFT JOIN 取代相關子查詢 | N 次掃描 → 1 次 |
| DATE 型別參數 | 消除隱性轉換 |
| 補上 ReturnDate 上限 | 修正邏輯錯誤 |

---

## 建議優先順序

1. **立即處理：** 移除 CONVERT；相關子查詢改 CTE + LEFT JOIN；建立三個 Index
2. **近期規劃：** 參數型別從 VARCHAR 改 DATE；修正 ReturnCount 區間邏輯
3. **有時間再做：** 評估 RCSI；高頻查詢考慮 Indexed View 預先彙總
