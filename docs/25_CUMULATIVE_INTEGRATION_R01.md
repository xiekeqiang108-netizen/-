# UDF 第23—25次累计衔接说明（R01）

## 版本基线结论

本包以用户本轮上传的第24版源码为基线。对第23版和第24版ZIP逐项比较后：
- 第23版：2,026个文件；
- 第24版：2,076个文件；
- 第24版新增50个文件；
- 第24版删除0个第23版文件；
- 共同文件中修改3个：`app/baseline.py`、`app/main.py`、`app/static/workbench.js`。
- ZIP CRC完整性检查均通过；未发现重复成员或危险路径。

第24版新增的关键文件包括：
- `app/import_tasks.py`
- `tests/test_import_tasks.py`
- `docs/IMPORT_TASKS_R24.md`
- `docs/evidence_import_tasks/` 中14批测试证据及报告
- `docs/整改台账_整改任务24.md`

因此本轮不需要回退到第23版重做第24次；第24版在文件级比较中完整保留第23版，并带有第24次新增功能及证据。ZIP文件完整性不等于业务功能全部通过验收，仍需在Windows环境复测。

## 第25次候选模块的累计整合

第25次候选代码被纳入 `app/udf25/`，避免覆盖第24版已有模块：
- `acceptance.py`：纯验收策略判断；
- `store.py`、`history.py`：候选任务、证据及历史链存储；
- `commands.py`：幂等请求、并发链头校验；
- `storage.py`、`secured.py`：候选数据库存储保护、检查点和备份；
- `workspace.py`：独立候选源码快照与差异核验；
- `preflight.py`、`local_preflight.py`：只读源码预检。
- `router.py`：将候选工作区接入第24版已确认整改任务API。

所有候选存储数据库与UDF主业务数据库分开。候选工作区数据库默认位于 `data/udf25_workspace.db`，可通过 `UDF25_WORKSPACE_DB` 指定路径。不得将候选存储模块的迁移函数用于 `data/udf.db`。

## 新增工作区API

以下API由UDF单管理员 `OwnerBoundary` 保护，当前只允许 owner：
- `POST /api/project-inspection/projects/{pid}/remediation-tasks/{issue_id}/workspace/preview`：上传 `application/zip`，只读预览候选差异；
- `POST /api/project-inspection/projects/{pid}/remediation-tasks/{issue_id}/workspace`：携带 `X-UDF-Approval` 保存独立候选快照；
- `GET /api/project-inspection/projects/{pid}/remediation-tasks/{issue_id}/workspace`：查看当前有效任务的候选快照版本；
- `GET /api/project-inspection/projects/{pid}/remediation-tasks/{issue_id}/workspace/{revision}`：下载候选快照。

候选ZIP限制为8 MiB、最多2,000个成员、单文件最多1 MiB，只接受 `.py/.js/.ts/.html/.css/.json/.toml/.md/.txt/.yaml/.yml/.sql`，拒绝路径穿越、符号链接、重复路径及隐藏/虚拟环境路径。快照不执行、不合并、不部署。

**重要事务边界：** 第24版任务表与第25次候选工作区使用不同SQLite文件，无法形成跨库原子事务。保存前重新读取任务绑定；保存后再次核对当前绑定；如任务在期间失效，快照不可读取且仍保持不可执行。此实现不等于跨库事务一致性，正式执行授权尚未开放。

## 测试说明

第24版历史台账记录：累计309/309分批测试通过。该结果为历史证据，不是本轮全部重跑结果。

本轮在当前执行环境运行第24版全量 pytest 时，受沙箱Python启动钩子及子进程输出管道影响，`tests/test_runner_output.py` 相关测试未能正常完成；这不能直接判定为Windows产品缺陷，也不能宣称全量回归通过。其他测试需要分批复跑。

第25次候选模块的历史候选报告记录100项通过。本轮新增工作区API测试需要单独执行，实际结果写入本包 `docs/R01_TEST_REPORT.md`。

## Windows试用

1. 将本包解压到新的独立目录，不覆盖原UDF目录。
2. 按 `docs/V10.0_QUICKSTART_CN.md` 和 `docs/V10.0` 相关安装说明安装依赖。
3. 配置至少32字符的 `UDF_OWNER_TOKEN`，仅监听 `127.0.0.1`。
4. 先备份数据库；不要把现有生产数据库直接用于本轮试用。
5. 启动后在“导入项目检查”完成只读导入、问题人工确认和整改任务登记。
6. 在“整改工作区”页选择有效任务，上传候选ZIP，先预览，再批准保存快照。
7. 当前版本不会执行候选代码、自动关闭问题或自动合并。Docker测试、AI修复及正式交付仍未接通本工作区。

## 生产状态

`production_ready=false`。未完成Windows实机、浏览器交互、真实数据库升级/回退、跨进程跨库并发、完整全量回归、Docker隔离审计和生产安全验收。
