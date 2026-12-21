# R11E 完整累计候选测试（本机试验）

## 目的和边界

R11E 将 R11D 的当前累计审查 ZIP 接入 R07 的同一固定隔离执行机制（LocalDocker、源码暂存、镜像及容器身份复核、超时及定向清理）。它不是生产交付，也不是独立业务测试：运行的是候选自身提供的 pytest，候选代码、测试和输出均不可信。退出 0 只记录 `exit_zero_unverified`，没有测试（例如 pytest 退出 5）也不视为通过。网页不能执行代码。没有新增模型外发、自动安装、自动修复、自动解锁或生产交付权限。

## 操作前提

1. 在独立测试机（最好独立 VM）准备已人工审查的本地 Linux 容器镜像，内含 Python、pytest 和所需测试依赖。获取本机完整 `sha256:` 镜像 ID（不是镜像标签）。此功能不会拉取或构建镜像，不允许联网安装依赖。
2. 按 R10A 安装并初始化 UDF；先验证 Docker 和主机安全。R11E 不替代 Docker/VM 安全边界。不要使用存有真实 ERP、店铺或客户数据的机器测试未经审查的代码。
3. 在普通新建项目中批准需求、保存候选，按 R11C 移交独立整改项目并登记原整改台账。需要时按 R11D 合并已有静态证据的整改候选。仅测试当前累计版本（允许已移交的原始 V0）。有暂停、歧义候选、旧合并来源或未结束的相关模型调用时，先处理对应问题。
4. 进入原项目的“访谈→已批准需求→完整累计版本测试（R11E）”。填写本机镜像 ID，预览当前累计版本测试，人工确认。批准只允许一次本机执行，15 分钟有效期从预览开始，单需求最多 40 条记录（包括过期预览）。未运行的批准可撤销。
5. 复制工作台给出的命令。关闭 UDF Web 服务及其他受管理写入进程；不要在恢复副本数据库上操作。保持与原 Web 相同的工程目录及 `UDF_RUNTIME_ROOT`。使用本地管理员权限的终端（Docker 权限本身具有高风险），在 PowerShell 中运行：

```powershell
$env:UDF_ENABLE_R11E_LOCAL_RUNNER='1'
.\.venv\Scripts\python.exe -m app.udf25.run_cumulative_cli --project PROJECT_ID --interview INTERVIEW_ID --grant GRANT_ID --fingerprint APPROVED_FINGERPRINT --confirm-local-offline
```

将大写占位符替换为界面实际值。指纹为批准后的指纹，而非预览指纹。CLI 使用原启动协作锁；只有本机镜像预检通过才消费授权。禁止指定任意命令、镜像标签、额外挂载或网络策略。

固定资源策略继承 R07：1 CPU、512 MiB 内存及相同 swap 上限、64 进程、60 秒测试超时、64 MiB `/tmp`、网络禁用、根文件系统及候选目录只读、非 root、能力删除、no-new-privileges。真实执行效果须在目标 Docker 上验收。镜像本身必须可信，隔离不代表防御所有漏洞。

## 查询结果及继续整改

CLI 结束后重新启动 Web，在原项目查询累计测试记录。事件链保存预览、批准、执行开始、停止请求（如有）及结束，绑定需求、移交基线、当前完整 ZIP、累计历史、任务绑定及控制代次、文件指纹、镜像及固定策略。只保存退出码、输出摘要、长度和固定信号，不保存原始日志。结果显示 `current_version_verified` 表示当前来源仍匹配，不表示业务正确。需求、源任务或当前累计版本发生变化后，旧结果只能作为历史记录查看。

- `exit_zero_unverified`：候选返回零；仍需独立业务验收。
- `test_exit_nonzero`：可能存在测试/环境问题；诊断信号只是线索，不能确定根因或失败文件。当前、清理已确认的非零结果可进入关联整改项目人工排查。原有 R06–R08 单任务修复流程仍需自己的授权及证据；本结果不能直接替代 R08 失败证据。
- `timeout`、`output_limit`、`infrastructure_error`：先检查环境或资源；不自动重试。
- `stale`：停止请求或来源失效；不可用于当前诊断。
- `started`、`stop_requested`、`cleanup_unconfirmed`：全局阻塞受管理 R07 与 R11E 后续运行，亦阻止相关恢复和 R11D 合并操作。不要删除数据库记录、清理审计或盲目重启以解除阻塞。需要在独立机上人工排查；本版没有自动解锁或恢复证明。

重新修复、登记单任务静态证据、合并并生成新的累计版本后，可以重新申请整包测试。仍不自动回写失败到特定模块，旧任务基线也不会自动重建；复杂同文件冲突需人工处理。

## 本机停止（单独终端，非网页）

运行中如需停止，使用另一个终端（同一工程目录和运行数据库）：

```powershell
$env:UDF_ENABLE_R11E_LOCAL_STOP='1'
.\.venv\Scripts\python.exe -m app.udf25.stop_cumulative_cli --project PROJECT_ID --interview INTERVIEW_ID --grant GRANT_ID --confirm-local-admin
```

核对返回的停止审批 `approval`，确认后以相同命令追加 `--approval STOP_APPROVAL`。停止标记先写入，再复用 R10C 对完整容器 ID、镜像、名称和标签的核验以及固定停止信号。没有观察到容器不代表清理成功，停止信号送达也不代表清理成功；此流程不释放未知状态。停止与启动可能竞态，不能保证瞬时停止。原执行器完成后才记录清理及最终状态；停止标记使结果失效。信号状态仅在 CLI 返回，不另存为清理证明。

## 接口

前缀 `/api/v91/projects/{pid}/new-project-draft/{iid}/cumulative-tests`：GET 查询历史；POST `/preview`（revision、image_id）；POST `/{id}/approve` 或 `/{id}/revoke`（fingerprint、confirmed=true）。无 HTTP 运行或停止接口。

## 本轮证据与仍需验收

新增 12 个 pytest 用例使用实际 FastAPI、SQLite、累计 ZIP 暂存及 Docker 替身；未运行不可信候选代码。真实 Docker、Ollama、Windows、HTTP 浏览器操作、历史数据库升级和长期稳定性尚未验收。未实现独立可信业务测试驱动、累计版本原生自动修复、语义退化检测、生产回退及正式交付。所有验收/交付/生产就绪标志保持 false。历史 35 项关闭数不变。另见 `docs/evidence_r11e/report.json`。
