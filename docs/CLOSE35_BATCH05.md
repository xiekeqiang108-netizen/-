# R13B 专项整改05：D01 历史数据库迁移安全

基线：UDF_R13B_CLOSE35_04_WindowsJob.zip，SHA256 `5bac17ef6b09ef1720f5683ba0e67eeba145a5656a70938de936cf290ad1500b`。本轮保留原35项关闭条件、既有工程、历史测试证据，不修改用户业务库，不允许正式切换；全部35项保持开放，production_ready=false。

## 实际改动
- `app/schema_guard.py`：迁移前后检查 SQLite 列类型 affinity、预期必填列 NOT NULL（兼容 INTEGER PRIMARY KEY 的隐式语义），保留原主键、列名及视图检查。DDL、迁移后 quick_check、foreign_key_check 在同一显式事务中，异常触发回滚。若历史库已有孤儿引用，将阻止启动；请离线检查，不自动删除或修复业务行。
- `app/historical_rehearsal.py`：显式离线确认、只读原库、拒绝残留 WAL/SHM/journal 或链接路径、拒绝已有输出目录，记录源 SHA256；使用 SQLite backup API 生成 before.db，再把独立 trial 库交给当前 UDF 实际启动模式的 schema 初始化（仅 import，不启动 Web 服务、调度器、模型或容器）。旧列投影采用类型区分的行集合 SHA256（含重复行），检查旧表、列、对象保留，并重复迁移检查幂等性；对照新空库核查声明外键及索引缺口；另建 restored.db 验证从备份恢复，不覆盖 trial 或原库。约束缺口返回 manual_review_required / CLI 2，不视为通过。保存报告及失败状态，不输出业务行原文。
- `tests/test_close35_d01_rehearsal.py`：7项新增实际 SQLite 用例，覆盖合成旧库、恢复和幂等、缺失约束、错误结构保留源库、sidecar 阻断、类型/NOT NULL 阻断及迁移事务外键检查失败回滚。

## Windows 操作（使用已安装依赖的独立解压目录）

停止 UDF 和所有写入旧库的外部程序。先用 SQLite 支持的备份方法准备**独立旧库副本**，并核对不存在 `-wal`、`-shm`、`-journal`；不要手工删除这些文件。不要将本工程解压覆盖现用 UDF，不要启动 Web 服务。

PowerShell 中进入新工程根目录（含 `app`）：

```powershell
.\.venv\Scripts\python.exe -m app.historical_rehearsal "D:\UDF_BACKUP\old-copy.db" "D:\UDF_D01_Rehearsal_01" --confirm-offline
```

输出目录必须尚不存在且上级目录已存在。必须是可信 UDF SQLite 文件；默认上限128 MiB，每表最多100万行。大库需专门资源评估，不绕过限制。若虚拟环境尚未创建，先按 README 及 scripts/install.ps1 安装 Python 3.12 和工程依赖。

查看 `report.json`：`state=rehearsed`、`source_unchanged`、`original_data_preserved`、`original_objects_preserved`、`repeat_unchanged`、`restore_verified` 均应为 true（state 为字符串），`constraint_gaps` 为空数组，`production_applied=false`。任何失败/未确认/缺失证据都不要切换或重试覆盖同目录。检查 `before.db`、`trial/data/udf.db`、`restored.db`，并根据业务对账清单独立检查项目、任务、审批及审计记录。只分享脱敏报告及必要的合成复现；勿上传真实库、备份、密钥或敏感业务行。报告中的行指纹亦可能敏感，分享前审查。

## 验证与限制
本轮 Linux Python 3.13.5 / SQLite 3.46.1 / pytest 9.0.2；目标机 Windows 10 / Python 3.12 / pytest 8 未实测。首次既有关联27项通过；联合执行被环境中断，仅保存点状输出，不计入完整通过。之后三次独立分组：新增7项、既有关联27项、相邻数据库20项，共54项通过（不将首次重复27项计入）。740项测试收集成功，未进行当前版本完整740项单进程回归。实际历史业务库仍未提供，合成结构不代表原始历史版本。尚未执行真实历史升级和业务对账、生产切换、Windows文件权限/断电验证；未覆盖所有 CHECK、默认值、触发器语义及表达式/部分索引谓词等约束等价性，不能把对照检查当成完整结构证明。行集合检查不证明业务语义。离线确认是协作前提，源哈希和 sidecar 检查不能替代停止外部写入；未提供恶意文件沙箱。子进程 90 秒限制及报告未完成状态不代表成功。副本含原数据，应放在受访问控制的本地目录，证据需人工核验。D01 继续开放。

下一步：第06批 D02 备份、恢复与切换安全；D04 Windows 真实进程管理和其他开放问题仍按原条件验收。
