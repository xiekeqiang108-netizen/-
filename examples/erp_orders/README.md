# V9.7 独立 ERP 样例验收

仅使用合成订单，不连接亚马逊。停止 UDF 后，在项目根目录执行：

```powershell
.venv\Scripts\python.exe -I examples\erp_orders\orders.py examples\erp_orders\sample.json demo-orders.db
.venv\Scripts\python.exe -m pytest -q tests/test_v97.py
```

使用未存在的 demo-orders.db；重复运行应拒绝覆盖。预期 US-A 净额750美分、JP-B 净额1800日元；相同订单号可在不同店铺存在。gross/refund/fee 均为非负整数最小货币单位；net=gross-refund-fee，不代表完整结算利润。

当前仅共享SQLite中的逻辑店铺隔离，调用者提供店铺ID，不是认证授权边界，不保证平台账号不关联。没有订单明细、客户信息、物流、汇率、退款更新、SP-API、税费或完整ERP功能。单批最多100个店铺、每店10000条订单，未满载测试。快照需受控本地目录；没有自动正式恢复。Windows、真实模型、Docker、长期运行仍待验收，production_ready=false。
