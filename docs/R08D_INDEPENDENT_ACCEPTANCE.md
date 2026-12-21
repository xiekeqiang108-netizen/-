# R08D 独立验收标准与静态证据（试用）

## 操作
1. 在“导入项目检查”确认问题并登记整改任务，进入“整改工作区”。
2. 在“独立验收标准与静态证据（R08D）”输入人工设计的用例 JSON，最好在生成候选版本之前冻结。示例（按真实业务改写）：
```json
[
  {"id":"S1","requirement":"订单模块 Python 语法正确","kind":"python_syntax","path":"main.py"},
  {"id":"B1","requirement":"由独立测试验证退款、数量和金额的业务规则","kind":"business_test"}
]
```
3. 预览并确认冻结；同一任务绑定不得覆盖。重新确认问题导致任务绑定变化时，旧标准和证据不自动沿用。
4. 生成候选版本并人工确认保存；如果有多份独立快照而没有唯一连续版本链末端，则拒绝生成证据。
5. 点击“计算当前候选静态证据”，查看原始基线和候选源码的逐用例结果。确认登记，随后可查询历史。
6. 修改候选版本或暂停恢复后，旧证据不再属于当前版本/审批代次。必须重新计算和登记；历史保留。
7. 独立业务测试未实现，不可据本报告批准交付或关闭任务。原 R08B 质量前置检查保持拒绝验收。

## 用例类型
- `file_exists` / `file_absent`: ZIP 内精确路径是否存在。
- `file_sha256`: 与人工指定的 `expected_sha256` 比较。
- `baseline_unchanged`: 与原始导入基线同路径的文件内容哈希比较；基线必须存在该文件。
- `python_syntax`: 仅对不超过 64 KiB 的 UTF-8 Python 文件编译检查，不执行字节码；超过限额返回 not_run。
- `business_test`: 需求文字说明，无文件参数；始终 not_run，等待独立测试环境。

每个计划 2–12 个用例，至少一个静态和一个业务用例；每个任务绑定至多25条证据。路径仅用于 ZIP 内检索，不访问宿主文件系统。所有写入必须预览、人工确认、检查当前任务和暂停代次，并在同一 SQLite 事务中保存记录及审计。

API：`/api/project-inspection/projects/{pid}/remediation-tasks/{issue}/independent-acceptance`；GET 状态；POST `/plan-preview`、POST `/plan`；GET `/evidence-preview`、POST `/evidence`。保存标准需 cases、fingerprint、confirmed=true；保存证据只需 fingerprint、confirmed=true。原有 owner 安全门禁继续适用。

## 限制与后续
这是独立于候选程序输出的宿主静态检查，不是隔离的业务验收运行器。没有独立测试人员身份体系、可信外部测试证据、需求全覆盖验证、成功经验入库、自动批准或交付。管理员仍可在候选已存在后定义标准；不证明标准实际先于研发。审计哈希用于一致性核对，不是数字签名或防止有数据库全权权限者同时篡改记录和审计的机制。新表由现有 SQLAlchemy create_all 建立，历史真实业务库升级需实机验证。冻结后没有原地修订、撤回或自动重新绑定入口。生产未就绪。
