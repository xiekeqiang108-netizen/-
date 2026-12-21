# R07 本机隔离测试试验：操作与安全边界

## 当前状态
R07 将 R05 一次性领取、R06E 候选版本历史和 Docker 命令行执行器联动。默认禁止执行，无网页启动接口。当前开发环境没有 Docker CLI/daemon；所有 R07 容器测试使用控制面替身，尚无真实容器或 Windows 验收。本功能只供有专门测试机的本地管理员试验，不能当作不可信代码的生产沙箱。Docker 本身不是完整的安全边界；不要在有真实 ERP、客户数据、密钥或日常办公业务的机器上进行恶意代码试验。建议独立虚拟机、可信本地 Linux 容器镜像和独立测试数据库。

## 先准备再审批
1. 在新的独立目录安装累计 R07（沿用 scripts/install.ps1；目标 Python 3.12）。启动 Web 一次让新表创建。不能启用恢复副本中的历史授权，不覆盖旧工程或数据库。
2. 先确认测试机使用可信的本地 Docker CLI、Linux 容器引擎和本地镜像，镜像包含 Python、pytest 及测试所需的依赖，无 VOLUME、无敏感资料。离线准备镜像，不允许 R07 拉取或安装依赖。只接受 `sha256:` 后 64 位小写十六进制的本地镜像 ID（不是 tag 或仓库摘要）。可用 `docker image ls --no-trunc` 核对。Linux 使用固定 `/var/run/docker.sock`；Windows 使用固定 `docker_engine` 本机命名管道，其他 daemon/context 当前不支持。若实际环境不匹配必须停止，不绕过检查。
3. 在中文工作台选择已确认的整改任务与最新候选版本，登记、确认测试授权，填入镜像 ID 并预览领取策略。确认后从领取记录复制 `fingerprint`（领取回执指纹，不是原审批指纹），同时记录项目数字 ID、问题 ID 与授权 ID。
4. 在授权有效期内退出 Web，停止所有调度器及数据库写入者；备份真实主库，确认当前运行目录与 Web 使用同一原始运行目录。不得使用恢复副本。若需新授权，先完成上次的人工排查与撤销。一次授权最多启动一次。
5. 在 Windows PowerShell 中进入 R07 工程根目录，确认处于独立测试机。替换下面变量中的示例值，运行本地命令。不要输入真实业务源码作为首轮测试。

```powershell
$env:UDF_ENABLE_R07_LOCAL_RUNNER = '1'
$projectId = 1 # 替换为实际项目编号
$issueId = '填写问题ID'
$intentId = '填写授权ID'
$claimFingerprint = '填写领取回执指纹'
& .\.venv\Scripts\python.exe -m app.udf25.run_candidate_cli --project $projectId --issue $issueId --intent $intentId --claim-fingerprint $claimFingerprint --confirm-local-offline
Remove-Item Env:UDF_ENABLE_R07_LOCAL_RUNNER
```

CLI 只有在上述显式开关和确认参数存在时才尝试执行；镜像预检失败不会消费领取。运行记录开始时在主库事务写入，终止时重新检查任务、候选版本及授权状态；中间不存在锁住所有外部进程的保证，必须停止 Web 和其他写入者。再次启动 Web，可通过原工作区的“查询R07执行记录（只读）”查看。旧审批列表仍显示历史领取状态，以 R07 记录为准。网页不接受任意命令、挂载路径或网络配置。

## 固定策略
- 本地镜像 ID，禁止自动 pull；固定 argv: `python -B -m pytest -q -p no:cacheprovider`，不经过 shell。
- 只在私有临时目录从经过校验的 ZIP 按成员写入候选源码，拒绝可疑路径；唯一候选 bind mount 为只读 `/workspace`。
- `--network=none`、只读 rootfs、UID/GID 65534、全部能力移除、no-new-privileges、IPC none、1 CPU、512 MiB RAM/等量 memory-swap、64 PIDs、64 MiB `/tmp`（noexec,nosuid,nodev）、禁止 healthcheck、日志驱动 none。容器启动前核对 daemon 返回的镜像、用户、命令、挂载、资源和配置。镜像元数据或配置不匹配、读取失败均拒绝启动。Windows 路径经 Docker Desktop 翻译，当前未核验 daemon 报告的宿主源路径等价性。
- Docker 控制命令最长 10 秒，测试进程最长 60 秒（并非整个 CLI 的总耗时）。组合输出超过 1 MiB 时停止，保留最多 12000 原始字节诊断尾部的解码结果，仅保存该尾部 UTF-8 摘要及字节数，不保存原始日志，防止无意留存秘密。候选可伪造 stdout 或测试退出码，不能把 exit 0 作为验收证据。
- 分离 create / inspect / start / inspect / cleanup；只移除带本次唯一标签的容器，不能 prune。若 create 超时结果未知、清理不确定、进程崩溃或终止记录缺失，阻止后续运行，不自动重放。暂无经审批的恢复解锁接口。管理员需在独立测试环境排查唯一 run_token 标签对应的容器和数据库；不要删除执行记录绕过门禁。

## 状态解释
`exit_zero_unverified` = 观察到退出码 0，不是业务测试验收通过；`test_exit_nonzero` = 非零退出码，不自动归因为业务错误；`timeout`/`output_limit` = 受控停止并观察到清理；`infrastructure_error` = 环境或控制面未满足；`stale` = 授权或任务版本在检查时失效；`cleanup_unconfirmed` / `started` = 未确认运行结束，禁止继续。所有结果 `acceptance_allowed=false`、`closed=false`。撤销不能保证即时停止已运行的容器；目前在结束时拒绝过期结果。

## 实机验收（尚未执行）
在独立测试机，用人工可信的小型 Python 示例及预先准备的测试镜像，依次验证成功/失败/无测试、网络访问被拒、只读文件修改失败、非 root、内存/进程/CPU 限制、超时清理、退出码与日志、Docker 不可用、授权撤销、人工强制中断及残留容器；保留实际 docker inspect、退出和清理证据。R07 未完成真正的外部独立可信测试、运行中取消、恢复解锁、自动重试或 R08 诊断联动，不能作为生产就绪版本。
