## SQL Server 效能健診報告

**分析對象：** `sp_UpdateInventoryAndSales`
**分析日期：** 2026-05-25
**已提供資訊：** SP 程式碼 ✓ / DDL ✗ / Deadlock Graph ✗ / 執行計畫 ✗

---

### 摘要：主要問題

| 嚴重度 | 問題 | 類別 |
|--------|------|------|
| 高 | Transaction 範圍過大，三次 UPDATE 全程持鎖，尖峰並行時死結機率直線上升 | 死結風險 |
| 高 | 鎖定順序可能與其他查詢衝突（Orders/Inventory/Sales 存取順序不統一） | 死結風險 |
| 高 | `WHERE Status = 'Pending'` 重複掃描 Orders 三次，低選擇性欄位極可能 Table Scan | 效能瓶頸 / Index |
| 中 | Inventory UPDATE 未彙總同 ProductID 的多筆 Pending 訂單，可能造成計算錯誤 | 寫法 |
| 低 | SP 命名使用 `sp_` 前綴（SQL Server 保留給系統 SP，有輕微效能懲罰） | 寫法 |

---

### 死結風險分析

#### 1. 鎖定順序與其他 Session 衝突（確認為高風險）

這支 SP 在單一 Transaction 內依序存取：`Inventory → Sales → Orders`

死結不需要兩個 Session 執行同一支 SP，只要有其他查詢以不同順序存取同一批表，就會形成循環等待：

```
Session A（sp_UpdateInventoryAndSales）：
  已鎖住 Inventory（X Lock）→ 等待 Orders 上的鎖（被 Session B 持有）

Session B（訂單查詢 / 其他 SP）：
  已鎖住 Orders（S/X Lock）→ 等待 Inventory 上的鎖（被 Session A 持有）

→ 循環等待 → SQL Server 選一個 Session 為 Deadlock Victim → 回滾
```

要確認實際死結雙方和資源，需要 **Deadlock Graph XML**（可從 Extended Events system_health session 取得）。

#### 2. Transaction 範圍過大（確認為高風險）

`BEGIN TRANSACTION` 到 `COMMIT` 包含三次 UPDATE，鎖定從第一個 UPDATE 開始直到最後 COMMIT 才全部釋放，尖峰並行時多個 Session 互相等待。

---

### 查詢效能瓶頸

#### 1. `Orders` 表被掃描三次

WHERE `Status = 'Pending'` 在三個 UPDATE 中各出現一次，I/O 成本重複三倍，且每次掃描都需要持鎖。

#### 2. `Status` 欄位為低選擇性（推測）

`Status` 只有幾個值，選擇性極低，單獨建 Index 效果差。推薦改用 **Filtered Index**。

---

### Index 建議

（因無 DDL，以下為推測性建議，確認現有 Index 後執行）

```sql
-- 建議 1：Orders.Status 的 Filtered Index（只索引 Pending 狀態）
CREATE NONCLUSTERED INDEX IX_Orders_Status_Pending
ON dbo.Orders (Status)
INCLUDE (OrderID, ProductID, OrderQty, UnitPrice)
WHERE Status = 'Pending';

-- 建議 2：Inventory.ProductID（若非 Clustered Key）
CREATE NONCLUSTERED INDEX IX_Inventory_ProductID
ON dbo.Inventory (ProductID)
INCLUDE (QuantityOnHand);

-- 建議 3：Sales.OrderID（若非 Clustered Key）
CREATE NONCLUSTERED INDEX IX_Sales_OrderID
ON dbo.Sales (OrderID)
INCLUDE (TotalAmount);
```

---

### SQL 寫法改善

**改寫重點：固定鎖定順序 + 消除重複掃描**

```sql
CREATE PROCEDURE usp_UpdateInventoryAndSales
AS
BEGIN
    DECLARE @ProcessedOrders TABLE (
        OrderID     INT,
        ProductID   INT,
        OrderQty    INT,
        UnitPrice   DECIMAL(18,2)
    );

    BEGIN TRANSACTION

    -- 步驟 1：先更新 Orders，固定鎖定順序從 Orders 開始
    UPDATE Orders
    SET Status = 'Processed', ProcessedDate = GETDATE()
    OUTPUT deleted.OrderID, deleted.ProductID, deleted.OrderQty, deleted.UnitPrice
    INTO @ProcessedOrders
    WHERE Status = 'Pending';

    -- 步驟 2：更新 Inventory（彙總同 ProductID 的多筆訂單）
    UPDATE i
    SET QuantityOnHand = QuantityOnHand - agg.TotalQty
    FROM Inventory i
    INNER JOIN (
        SELECT ProductID, SUM(OrderQty) AS TotalQty
        FROM @ProcessedOrders
        GROUP BY ProductID
    ) agg ON i.ProductID = agg.ProductID;

    -- 步驟 3：更新 Sales
    UPDATE s
    SET TotalAmount = TotalAmount + (po.OrderQty * po.UnitPrice)
    FROM Sales s
    INNER JOIN @ProcessedOrders po ON s.OrderID = po.OrderID;

    COMMIT TRANSACTION
END
```

| 問題 | 改法 | 效果 |
|------|------|------|
| 鎖定順序不一致 | 固定從 Orders 開始 | 消除與其他查詢的循環等待 |
| Orders 被掃描三次 | OUTPUT 一次拿到所有資料 | Orders 只存取一次 |
| Inventory 計算錯誤 | 加 GROUP BY + SUM | 正確扣除所有 Pending 數量 |

---

### 建議優先順序

1. **立即處理：** 擷取 Deadlock Graph XML 確認死結雙方；建立 Orders.Status Filtered Index
2. **近期規劃：** 採用改寫版本，固定 Orders → Inventory → Sales 鎖定順序
3. **有時間再做：** SP 命名從 `sp_` 改為 `usp_`；評估啟用 RCSI
