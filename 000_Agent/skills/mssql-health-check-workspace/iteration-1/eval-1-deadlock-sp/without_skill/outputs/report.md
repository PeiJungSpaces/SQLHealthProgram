# sp_UpdateInventoryAndSales Deadlock 分析報告

**分析日期：** 2026-05-25
**目標 SP：** `sp_UpdateInventoryAndSales`
**問題描述：** 每日白天尖峰時段發生 2-3 次 Deadlock

---

## 一、問題摘要

1. **資料表更新順序不一致** — 不同執行緒可能以不同順序鎖定資源
2. **Transaction 範圍過大** — 鎖持有時間過長
3. **WHERE 條件邏輯錯誤** — 第三個 UPDATE 存在 Bug（`Status = 'Processed'` 應為 `'Pending'`）
4. **缺乏適當索引** — 全表掃描加劇鎖競爭
5. **未指定隔離層級** — 使用預設 READ COMMITTED，易產生鎖阻塞

---

## 二、Deadlock 根本原因分析

### 資源鎖定順序問題（主要成因）

```
連線 A: 鎖定 Inventory → 準備鎖定 Sales
連線 B: 鎖定 Sales     → 準備鎖定 Inventory
→ DEADLOCK 發生！
```

### Orders 是鎖定中心點

三個 UPDATE 都 JOIN 了 `Orders` 並篩選 `Status = 'Pending'`，多個連線同時讀寫相同的 Pending 訂單，鎖競爭極為激烈。

---

## 三、程式碼 Bug

第三個 UPDATE 的 WHERE 條件錯誤：
```sql
-- 原始（有 Bug）
WHERE Status = 'Processed'   -- ← 永遠不會更新任何資料

-- 應改為
WHERE Status = 'Pending'
```

---

## 四、效能瓶頸

- 若 `Orders.Status` 無索引 → Orders 全表掃描
- Transaction 持有鎖時間過長，多連線競爭激烈
- 缺少錯誤處理（無 TRY/CATCH）

---

## 五、索引建議

```sql
CREATE INDEX IX_Orders_Status
ON Orders (Status)
INCLUDE (ProductID, OrderID, OrderQty, UnitPrice);

CREATE INDEX IX_Inventory_ProductID ON Inventory (ProductID);
CREATE INDEX IX_Sales_OrderID ON Sales (OrderID);
```

---

## 六、修正版 SP

```sql
CREATE PROCEDURE sp_UpdateInventoryAndSales
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @PendingOrders TABLE (
        OrderID   INT,
        ProductID INT,
        OrderQty  INT,
        UnitPrice DECIMAL(18,2)
    );

    INSERT INTO @PendingOrders (OrderID, ProductID, OrderQty, UnitPrice)
    SELECT OrderID, ProductID, OrderQty, UnitPrice
    FROM Orders WITH (UPDLOCK, ROWLOCK)
    WHERE Status = 'Pending';

    IF NOT EXISTS (SELECT 1 FROM @PendingOrders) RETURN;

    BEGIN TRANSACTION;
    BEGIN TRY
        UPDATE i
        SET i.QuantityOnHand = i.QuantityOnHand - po.OrderQty
        FROM Inventory i WITH (ROWLOCK)
        INNER JOIN @PendingOrders po ON i.ProductID = po.ProductID;

        UPDATE s
        SET s.TotalAmount = s.TotalAmount + (po.OrderQty * po.UnitPrice)
        FROM Sales s WITH (ROWLOCK)
        INNER JOIN @PendingOrders po ON s.OrderID = po.OrderID;

        UPDATE Orders
        SET Status = 'Processed', ProcessedDate = GETDATE()
        WHERE Status = 'Pending'
          AND OrderID IN (SELECT OrderID FROM @PendingOrders);

        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
        THROW;
    END CATCH;
END
```

---

## 七、問題優先順序

| 優先級 | 問題 | 建議行動 |
|--------|------|---------|
| **P0（立即）** | `WHERE Status = 'Processed'` Bug | 立即修正為 `'Pending'` |
| **P0（立即）** | Deadlock（鎖定順序） | 使用 Table Variable 拆分讀寫 |
| **P1（本週）** | 缺少 `Orders.Status` 索引 | 建立 covering index |
| **P1（本週）** | 缺少錯誤處理 | 加上 TRY/CATCH + ROLLBACK |
| **P2（本月）** | 應用層 Retry 邏輯 | Retry with exponential backoff |
