# UDF 第 15 批 · 安装与交付回滚

本包基于第 14 批累计版。支持用标准离线交付命令修改的普通 UDF 项目。每次正式交付前自动保存 Git 和 UDF 数据库的配对恢复点。可预览并撤回最后一次交付，保留后来写入其他项目的数据。

## 初次安装

1. 保留原程序和完整运行目录。请在新目录试用，例如 D:\UDF15。准备 Python 3.12 x64、Python Launcher 和 Git。解压后进入含 app、scripts、tests 的工程根目录。
2. 在 PowerShell 查看 $env:UDF_RUNTIME_ROOT。若指向旧库，先改用独立的、已经存在的试用目录。请从设置该变量的同一窗口运行安装、服务和助手。双击启动的新窗口可能不会继承临时变量。不要用多个版本共享运行目录。
3. 运行“环境自检.bat”和“安装并启动UDF.bat”。首次安装前依赖可能未就绪。按提示设置至少 32 个字符的本地口令。在 http://127.0.0.1:8000 用 owner 登录，确认构建号以 close35-15 结尾。
4. 先用模拟项目。保留默认的云端关闭状态。若第 14 批建档检查触发，请先按 docs/CLOSE35_BATCH14.md 操作。

## 建议先做一次独立演练

关闭 UDF，在工程根目录打开 PowerShell，依次运行以下两条命令。演练使用临时目录、合成数据库、包内固定的可信样例及模拟模型。不会向真实模型或店铺发出请求。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_close35_15.py
.\.venv\Scripts\python.exe scripts\rehearse_delivery15.py
```

第一条应显示 18 项通过。第二条创建模拟 Listing 项目，走完授权、质量检查、交付、另建项目、查看历史、取消预览、错误审批和正确回滚。最后应打印 PASS。演练只在可信的内置样例上使用本机 pytest，不要把脚本中的样例改成未审查代码。

**如何理解演练结果**　旧函数仅判断标题是否为空，交付后的版本还会拒绝纯空格和超过 68 字符的标题。这里的 68 是样例验收条件。交付后业务测试通过，回滚后有一项标题测试按预期失败，说明旧缺陷也被恢复。演练同时核对 Git 内容、数据库提案状态、审计记录、后建项目、完整性和外键。演练通过不代表旧版本符合业务要求。

## 交付和回滚的范围

- 新恢复点只在通过原有审批及质量检查的 app.delivery 命令实际执行时创建。预览不创建恢复点。手工改文件、外部 Git 提交、旧版交付、只读导入项目及未通过该命令的其他写入不受保护。
- 保存 Git bundle、SQLite 快照及其校验清单。先在临时目录检出并验证两者，再修改工作区。回滚前也保存当前版本。只支持干净且独立的 Git 仓库。需要恢复的文件必须已纳入版本管理。忽略文件、换行符设置和 Git 过滤器可能导致检出内容与工作区不同，此时会停止。
- 回滚生成一条反向 Git 提交，恢复被修改的文件并从当前版本移除该次新增文件，历史提交仍保留。仅允许当前 HEAD 正好是该次交付的版本。存在新提交、未提交改动、快照不一致或审批过期时，请先人工核查。不能依据历史列表直接跳回任意旧版。
- 数据库只把本次执行提案从 delivered 更新为 rolled_back，并在同一事务写审计。不会恢复成可重复交付的已批准状态。此前的测试、知识、其他项目和后续数据保留。应用自己的订单库、外部数据库迁移、模型请求和真实店铺变更均不在回滚范围内。不要把历史全库快照直接覆盖到当前目录。
- 恢复点在运行目录 .udf-delivery 下，每次包含整个共享 UDF 数据库和 Git 历史，另保留原有交付备份。它们可能含敏感资料，不能单独交给某个项目成员。请留足磁盘空间并另做离线备份。没有自动清理旧恢复点的功能。

## 在 Windows 使用交付恢复助手

1. 停止 UDF、调度器、编辑器自动保存和其他写入。备份整个运行目录，包括隐藏文件、SQLite 附属文件和 Git 仓库。只对自己信任的项目和本地恢复点操作。
2. 打开“交付恢复助手.bat”。核对运行目录，先选 1 输入项目数字 ID。查看交付记录、提案 ID、恢复点和提交号。项目还没有第 15 批交付时，记录数为零。
3. 重新打开助手，选 2 输入项目和已交付提案的数字 ID。检查恢复清单、会从当前版本移除的文件，以及项目和提案。若只想预览，请直接回车。粘贴本次完整审批值才会执行。不要从其他项目或以前的截图复制审批值。
4. 显示 verified 后核对当前提交、项目文件和提案状态。自动检查包含 Git 树、文件摘要、Python 语法、SQLite 完整性、外键和审计。助手不运行任意项目的业务测试。请在隔离环境复测后再决定是否继续使用该版本。
5. 出现 Startup blocked 且提示 delivery_recovery 时，保持停服，先选 3 预览未完成的交付或回滚。确认项目、提案、原操作和下一步以后再选择是否输入审批值。

| 检查结果 | 确认后的处理 |
|---|---|
| cancel_unapplied | 原提交和提案状态均未变化，结束未执行的操作。 |
| commit_metadata | 代码已经提交，补记提案状态和审计，不重复提交代码。 |
| verified | 已完成两端核对，仅归档未完成标记。 |
| Stopped 或异常 | 保留现场。若文件只写了一部分、原目录被替换或状态不一致，不会自动覆盖。请勿删除 pending.json、执行强制 Git 重置或手动删除数据库日志。 |

## 可选的隔离测试

已配置 Docker 时，可在命令行同时指定可信本地测试镜像的完整 SHA-256 ID。下面的命令仅预览，项目 ID 和提案 ID 需来自历史记录。先检查文件清单和镜像。确认后再运行最后一条命令。未配置 Docker 时使用普通预览即可。

```powershell
$projectId = Read-Host "Project ID"
$proposalId = Read-Host "Proposal ID"
$imageId = docker image inspect --format '{{.Id}}' udf-python-sandbox:3.12
if ($LASTEXITCODE -ne 0 -or $imageId -notmatch '^sha256:[a-f0-9]{64}$') { throw 'Local image required' }
.\.venv\Scripts\python.exe -m app.delivery_recovery --rollback $projectId $proposalId --test-image $imageId
```

```powershell
$approval = Read-Host "Approval"
.\.venv\Scripts\python.exe -m app.delivery_recovery --rollback $projectId $proposalId --test-image $imageId --approve $approval
```

镜像 ID 与预览绑定。回滚核对完成后才用临时项目副本运行固定 pytest 命令。容器禁网、只读、不拉取镜像，限制 1 个 CPU、512 MB 内存与 120 秒运行时间。exit_zero 仅表示命令返回 0。nonzero 或 unknown 会使工具返回 3，此时回滚已发生，请勿重复执行。未选择测试时显示 not_requested。测试摘要写入 .udf-delivery 下以 .result.json 结尾的文件。中断恢复并不会自动补跑测试。

## 验证边界

Linux 上完成模拟演练与单元测试。Docker 测试分支采用模拟执行器验证成功、非零退出及超时。真实 Docker、Windows、断电持久性和用户实际旧库仍待实测。运行锁只约束遵循同一锁的程序，Git 与 SQLite 无法跨系统同时提交，需靠中断记录和人工核对完成恢复。哈希值供本地一致性核对，不替代身份验证。当前仍属单机测试版本，原 35 项保持开放。

Linux Python 3.12.16、pytest 8.4.2 单进程全量回归 869 项全部通过，无跳过，耗时 233.727 秒。测试客户端有 1 条 httpx 依赖弃用警告。逐项结果见 CLOSE35_BATCH15_RESULTS.json，超过 511 字符的用例名保留开头和完整名称的 SHA-256。
