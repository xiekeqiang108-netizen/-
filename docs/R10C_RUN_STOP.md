# R10C 隔离执行停止与恢复排查（本机管理员试验）

R10B 的全部源码保留。新增停止请求、目标容器信号、镜像元数据只读预检，以及执行 CLI 与 Web/安装共用运行锁。真实 Docker 尚未验证。本功能仅适用于独立测试机上的可信测试源码；不应在保存客户数据、凭据或办公业务的主机上运行来源不明的代码。

## 一、预检与启动

先按 R10A 指南安装并启动一次 Web，让新表创建；不要覆盖旧数据库。准备经过独立审查的本地 Linux 测试镜像（参见 `sandbox/Dockerfile`，它只是示例而非已审计的固定镜像）。镜像需要 Python 与 pytest，不得含敏感数据或 VOLUME。没有 Docker 时预检失败，不消耗授权。以下命令在工程根目录的 PowerShell 执行，使用真实镜像 ID，不是标签：

```powershell
$imageId = 'sha256:填写本地镜像64位小写十六进制ID'
& .\.venv\Scripts\python.exe -m app.udf25.runner_preflight --image-id $imageId
```

预检只读取 Linux 引擎和镜像元数据，不拉取镜像、不构建、不运行候选，不能证明实际隔离。按 R07 指南在 Web 完成新的一次性测试领取；保存项目、问题、授权、领取指纹。停止 Web 及其他写入者，备份原始主库，然后按 R07 指南调用 `run_candidate_cli`。R10C CLI 会占用 `app.runtime_lock.exclusive()` 直至退出；同一运行目录的受管理 Web 启动及安装不能同时运行。该锁是协作锁，不能约束手工启动的其他写入者；直接调用内部 Python 函数不获得这层 CLI 锁。

## 二、运行期间申请停止（另开 PowerShell）

使用同一原始运行目录、同一数据库环境、同一独立测试机。停止通道默认关闭，无 Web 写入入口。它故意不占用 CLI 的运行锁，以便在执行期间请求停止；事务和指纹约束其只写停止标记和对应审计。

```powershell
$env:UDF_ENABLE_R10C_LOCAL_STOP = '1'
$projectId = 1 # 替换为实际项目编号
$issueId = '填写实际问题ID'
$intentId = '填写本次授权ID'
& .\.venv\Scripts\python.exe -m app.udf25.run_stop --project $projectId --issue $issueId --intent $intentId --confirm-local-admin
# 阅读预览；确认仅针对当前启动记录后，复制预览 approval
$approval = '填写预览返回的approval'
& .\.venv\Scripts\python.exe -m app.udf25.run_stop --project $projectId --issue $issueId --intent $intentId --approval $approval --confirm-local-admin
Remove-Item Env:UDF_ENABLE_R10C_LOCAL_STOP
```

一次性停止申请绑定原始执行指纹，在 SQLite 事务中登记，重复申请拒绝。随后仅当容器完整 ID、名称、镜像、运行标签及两次查询的状态均匹配时，对该正在运行的容器发送固定 KILL 信号。无任意命令或全局 prune 入口。`kill_acknowledged` 只表示控制命令返回成功，不证明终止或清理。`not_observed`、`not_running_observed`、`identity_unverified`、`engine_unverified`、`signal_unconfirmed` 均不能证明已经安全停止。信号尝试结果仅输出到终端；持久化的是停止请求及审计，不是信号送达证明。停止请求与容器启动之间仍有竞态；若未观察到运行容器，不会再次发送信号。执行器在启动前及结果提交时检查标记，停止后的结果无论退出码如何均不能作为有效修复/验收证据；正常清理仍依赖原执行进程。不是实时紧急停止保证。

## 三、恢复及重新授权

执行 CLI 退出后才重新启动 Web 查询 R07 记录。若状态为 stale 且原执行器确认清理，等待旧授权过期或按原门禁撤销后，可生成新的授权及领取，绝不能重放旧领取。此流程不会自动启动。若 `started` 或 `cleanup_unconfirmed`，使用 R07B `run_recovery_check` 只读查询；即使没有找到容器仍禁止继续，不能删除或改写数据库记录。当前没有自动恢复解锁，也没有可信的历史 daemon 身份或延迟 create 已结束证明，异常情况下需管理员隔离排查。原始任务暂停恢复也依然受未确认执行门禁约束。

## 四、实机验收清单（未执行）

- 镜像元数据预检成功、失败及无镜像，不消耗授权。
- 真实可信测试候选的正常退出、非零退出、超时及输出上限。
- 在运行中请求停止，核对容器 ID、信号返回、实际退出、清理和数据库审计；检查启动竞态。
- 重启 Docker、断电、CLI 崩溃、延迟 create 等异常只能保持阻塞，不能当作已清理。
- 已确认清理后用新授权再次测试；旧授权重放失败。
- Windows Docker Desktop 的实际挂载路径、网络、非 root、资源约束和安全配置。当前未核验 Windows 源路径等价性。
- 使用真实独立业务验收工具验证需求，不得将候选程序退出码作为生产交付证据。

本版本不运行真实 Docker，不解锁未知执行，不批准正式交付。原35项问题仍保留，production_ready=false。
