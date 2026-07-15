# SQL Server 效能健診報告

**分析對象：** `sp_UpdateProductCost`
**分析日期：** 2026-05-25
**已提供資訊：** SP 程式碼 ✓ / DDL ✗ / Deadlock Graph ✗ / 執行計畫 ✗

---

## 摘要：主要問題

| 嚴重度 | 問題 | 類別 |
|--------|------|------|
| 高 | CURSOR 逐行處理 5 萬筆，每行一次 SELECT + UPDATE + INSERT，總計 15 萬次單筆操作 | 效能瓶頸 |
| 高 | 每一行一個 BEGIN TRANSACTION / COMMIT，製造 5 萬次交易提交，擴大死結視窗 | 死結風險 |
| 高 | CURSOR 內的 SELECT @OldCost 未加 UPDLOCK，先讀後寫的鎖升級是死結直接成因 | 死結風險 |
| 中 | `PurchaseOrderDetail` 缺少覆蓋 `ReceiveDate + Status` 的 Index（推測） | Index |
| 低 | CURSOR 未指定 `LOCAL FAST_FORWARD`，預設 DYNAMIC 模式耗費額外資源 | 寫法 |

---

## 死結風險分析

### 問題 1：先讀後寫鎖升級（確認）

```sql
BEGIN TRANSACTION
    -- S Lock：讀取舊成本
    SELECT @OldCost = StandardCost FROM Products WHERE ProductID = @ProductID
    -- 嘗試升級為 X Lock
    UPDATE Products SET StandardCost = @NewCost WHERE ProductID = @ProductID
COMMIT
```

Session A 拿 S Lock 讀完，準備升為 X Lock；Session B（線上查詢）同時拿同一行的 S Lock → 互等死結。CURSOR 讓這個衝突在 5 萬行中反覆發生。

### 問題 2：每行一個 Transaction（確認）

5 萬次 log flush。中途死結失敗時，已 COMMIT 的幾千筆無法回滾，資料一致性受損。

---

## 查詢效能瓶頸

- CURSOR 逐行：5 萬筆 × 5 個操作 = 25 萬次個別操作，10 分鐘以上完全符合預期
- CURSOR 未使用 `LOCAL FAST_FORWARD`，預設 DYNAMIC 模式耗費額外 tempdb 資源
- 來源查詢可能缺少 Covering Index（推測，需 DDL 確認）

---

## Index 建議

```sql
-- PurchaseOrderDetail：覆蓋來源查詢
CREATE NONCLUSTERED INDEX IX_PurchaseOrderDetail_ReceiveDate_Status
ON dbo.PurchaseOrderDetail (ReceiveDate, Status)
INCLUDE (ProductID, AvgPurchaseCost);
```

---

## SQL 寫法改善

### CURSOR → SET-BASED（核心改善）

```sql
CREATE PROCEDURE sp_UpdateProductCost
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @UpdateTime DATETIME2 = GETDATE();

    UPDATE p
    SET
        p.StandardCost = pod.AvgPurchaseCost,
        p.LastUpdated  = @UpdateTime
    OUTPUT
        inserted.ProductID,
        deleted.StandardCost   AS OldCost,
        inserted.StandardCost  AS NewCost,
        @UpdateTime            AS UpdateDate,
        SYSTEM_USER            AS UpdatedBy
    INTO dbo.CostHistory (ProductID, OldCost, NewCost, UpdateDate, UpdatedBy)
    FROM dbo.Products p
    INNER JOIN dbo.PurchaseOrderDetail pod WITH (UPDLOCK, ROWLOCK)
        ON pod.ProductID = p.ProductID
    WHERE pod.ReceiveDate >= DATEADD(MONTH, -3, @UpdateTime)
      AND pod.Status = 'Received';
END
```

| 面向 | CURSOR 版本 | SET-BASED 版本 |
|------|------------|---------------|
| 操作次數 | 25 萬次 | 1 次 UPDATE + OUTPUT |
| Transaction 數 | 5 萬個 | 1 個（整批原子性） |
| 死結風險 | 每行升級鎖衝突 | UPDLOCK 消除升級衝突 |
| 執行時間 | 10+ 分鐘 | 10–60 秒（依 Index） |

---

## 建議優先順序

1. **立即處理：** 改成 SET-BASED 版本（同時解決效能、死結、資料一致性）
2. **近期規劃：** 建立 PurchaseOrderDetail Composite Index；加 TRY...CATCH
3. **有時間再做：** 評估 RCSI；考慮分批版本（若資料量持續成長）
