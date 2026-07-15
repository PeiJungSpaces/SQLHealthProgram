# SQL Server 預存程序效能分析報告

**分析對象：** `sp_GetSalesReport`
**資料規模：** 約 50 萬筆訂單

---

## 一、問題摘要

存在 **4 個主要效能瓶頸**，其中最關鍵的是 `CONVERT(VARCHAR, ...)` 函數導致所有加在 `OrderDate` 上的 Index **完全失效**。

---

## 二、效能瓶頸詳細分析

### 問題 1：WHERE 條件對索引欄位套用函數 — Index 失效的根本原因

```sql
WHERE CONVERT(VARCHAR, o.OrderDate, 111) >= @StartDate
```

SQL Server 的 B-Tree Index 是按照欄位原始值排序儲存的。當對欄位套函式，SQL Server 無法利用 Index 的排序結構做範圍搜尋，必須把 50 萬筆資料全部撈出來逐筆轉換後再比較。**這正是你加了 Index 卻沒有改善的根本原因。**

---

### 問題 2：SELECT 中的 Correlated Subquery 逐筆執行

```sql
(SELECT COUNT(*) FROM OrderReturns r
 WHERE CONVERT(VARCHAR, r.ReturnDate, 111) >= @StartDate AND r.CustomerID = c.CustomerID)
```

雙重問題：對每個客戶執行一次 + CONVERT 讓 ReturnDate Index 也失效 = 效能災難。

---

### 問題 3：日期參數用 VARCHAR 宣告

`@StartDate VARCHAR(20)` — Query Optimizer 無法推斷日期範圍查詢，且呼叫端無型別驗證。

---

### 問題 4：結束日期邊界處理不安全

`<= @EndDate` 若 OrderDate 是 DATETIME 型別，會漏掉當天 23:59:59 的訂單。

---

## 三、Index 建議

```sql
CREATE INDEX IX_Orders_OrderDate_CustomerID
ON Orders (OrderDate, CustomerID) INCLUDE (OrderID);

CREATE INDEX IX_OrderDetails_OrderID
ON OrderDetails (OrderID) INCLUDE (Quantity, UnitPrice);

CREATE INDEX IX_OrderReturns_CustomerID_ReturnDate
ON OrderReturns (CustomerID, ReturnDate);
```

---

## 四、改寫後的預存程序

```sql
CREATE PROCEDURE sp_GetSalesReport
    @StartDate DATE,   -- 改為 DATE 型別
    @EndDate   DATE
AS
BEGIN
    SET NOCOUNT ON;

    WITH ReturnSummary AS (
        SELECT r.CustomerID, COUNT(*) AS ReturnCount
        FROM OrderReturns r
        WHERE r.ReturnDate >= @StartDate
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
        AND o.OrderDate >= @StartDate
        AND o.OrderDate <  DATEADD(DAY, 1, @EndDate)
    INNER JOIN OrderDetails od ON o.OrderID = od.OrderID
    LEFT JOIN ReturnSummary rs ON c.CustomerID = rs.CustomerID
    GROUP BY c.CustomerID, c.CustomerName, rs.ReturnCount
    ORDER BY TotalSales DESC;
END
```

---

## 五、各項改動對照表

| 改動項目 | 原寫法 | 新寫法 |
|---|---|---|
| 參數型別 | `VARCHAR(20)` | `DATE` |
| 日期比較 | `CONVERT(VARCHAR, OrderDate, 111) >= @StartDate` | `OrderDate >= @StartDate` |
| 結束日期邊界 | `<= @EndDate` | `< DATEADD(DAY, 1, @EndDate)` |
| 退貨統計 | Correlated Subquery | CTE + LEFT JOIN |

**核心結論：** Index 加了沒用，根本原因是 CONVERT 函數包裝讓 SQL Server 必須全表掃描。移除函數包裝是最關鍵的兩個修正之一。
