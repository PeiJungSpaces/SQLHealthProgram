# sp_UpdateProductCost 預存程式健診報告

**分析日期：** 2026-05-25
**目標程式：** `sp_UpdateProductCost`
**問題：** 5 萬筆資料需超過 10 分鐘，且常被線上查詢鎖死

---

## 一、問題總覽

| # | 問題 | 嚴重程度 |
|---|------|----------|
| 1 | 逐行 CURSOR 迴圈處理 5 萬筆 | 極高 |
| 2 | 每筆資料開一次 TRANSACTION | 極高 |
| 3 | CURSOR 內 SELECT + UPDATE 產生鎖競爭 | 高 |
| 4 | PurchaseOrderDetail 查詢缺乏 covering index | 高 |
| 5 | 無錯誤處理（TRY/CATCH） | 高 |

---

## 二、根本原因分析

### 2.1 CURSOR 逐列處理

5 萬筆 = 5 萬次 SELECT + 5 萬次 UPDATE + 5 萬次 INSERT。每筆平均約 12ms，幾乎全是 context switch 與鎖定開銷。

### 2.2 Micro-Transaction 反模式

每次 COMMIT 都要等待 transaction log 寫入磁碟（log flush）。5 萬次 log flush 是 I/O 瓶頸主因，`WRITELOG` wait type 會飆高。

### 2.3 Deadlock 成因

```
T1 (sp_UpdateProductCost):  S Lock(Products.P001) → 升級 X Lock → 等待 CostHistory
T2 (線上查詢):               S Lock(CostHistory)   → 等待 Products.P001 的 S Lock
→ 循環等待 → DEADLOCK
```

---

## 三、Index 建議

```sql
CREATE INDEX IX_PurchaseOrderDetail_Status_ReceiveDate
ON PurchaseOrderDetail (Status, ReceiveDate)
INCLUDE (ProductID, AvgPurchaseCost);
```

---

## 四、改寫版本（集合式）

```sql
CREATE PROCEDURE sp_UpdateProductCost_v2
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @ExecutionTime DATETIME2(3) = SYSDATETIME();

    BEGIN TRY
        BEGIN TRANSACTION;

        WITH LatestCost AS (
            SELECT ProductID, AvgPurchaseCost,
                   ROW_NUMBER() OVER (PARTITION BY ProductID ORDER BY ReceiveDate DESC) AS rn
            FROM PurchaseOrderDetail
            WHERE ReceiveDate >= DATEADD(MONTH, -3, GETDATE()) AND Status = 'Received'
        ),
        NewCosts AS (SELECT ProductID, AvgPurchaseCost AS NewCost FROM LatestCost WHERE rn = 1)

        INSERT INTO CostHistory (ProductID, OldCost, NewCost, UpdateDate, UpdatedBy)
        SELECT p.ProductID, p.StandardCost, nc.NewCost, @ExecutionTime, SYSTEM_USER
        FROM Products p INNER JOIN NewCosts nc ON nc.ProductID = p.ProductID
        WHERE p.StandardCost <> nc.NewCost;

        UPDATE p SET p.StandardCost = nc.NewCost, p.LastUpdated = @ExecutionTime
        FROM Products p INNER JOIN NewCosts nc ON nc.ProductID = p.ProductID
        WHERE p.StandardCost <> nc.NewCost;

        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
        THROW;
    END CATCH;
END;
```

---

## 五、效能預估

| 指標 | 改前 | 改後 | 改善幅度 |
|------|------|------|----------|
| 執行時間 | > 10 分鐘 | 10–30 秒 | ~95% |
| Transaction 次數 | 50,000 | 1 | ~99.99% |
| Deadlock 機率 | 高 | 極低 | 大幅改善 |
