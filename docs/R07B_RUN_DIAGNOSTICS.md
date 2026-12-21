# R07B 执行诊断与本机恢复排查

基于 R07；所有原始导入项目继续只读。本阶段不自动重试、不解除未知执行阻塞、不直接调用模型或关闭问题。

## 失败诊断
在“整改工作区”选择任务，打开已有隔离测试授权，点击“查看R07B失败诊断与恢复提示（只读）”。也可以使用现有 owner 认证访问：
`GET /api/project-inspection/projects/{pid}/remediation-tasks/{issue}/workspace-authorization/{grant_id}/run-diagnosis`。
报告复核 R07 开始/结束审计、R04 授权、R05 领取与实际候选指纹；再核对现行整改任务和候选版本链。未登记版本链且存在多个独立候选时，视为无法确认当前版本。历史报告仍可查阅，但不保证仍适用于当前任务。报告指纹随当前状态改变，不是数字签名或可消费授权。

已完成的 R07B 执行仅增加8种固定类别信号（断言、导入、语法、权限、资源、收集、类型、值），原始候选 stdout 不写入数据库或报告，不保存匹配的错误文本、变量值、路径或堆栈。只在原执行器有限的诊断尾部（最多12000字符）做模式匹配。超时、控制面错误等没有完整退出记录时不新增候选日志信号；旧 R07 结果仍以 hash-only 读取。固定类别可能误报、漏报或被候选程序伪造。退出码分类只是基于常见 pytest 约定的提示，不验证真实根因或业务验收。

`manual_diagnosis_candidate=true` 仅意味着非零退出码1、已确认清理、当前候选版本、未撤销等条件满足，可由人工复核并选用 R06E 继续分析；不等于真实业务缺陷，也不授予模型调用或执行权。所有报告 `root_cause_verified=false`, `retry_allowed=false`, `acceptance_allowed=false`, `execution_allowed=false`, `closed=false`。没有自动把报告注入模型或绑定后续草案，此联动属于 R08。

## 未确认容器只读排查（本机CLI，默认关闭）
在专用测试机停止 Web、调度器及其他写入者，确认执行器进程已停止，使用原始运行目录和原主库；不要使用恢复副本。依据 R07 指南确认本地 Linux Docker 引擎。Windows PowerShell（替换示例 ID）：

```powershell
$env:UDF_ENABLE_R07B_RECOVERY_CHECK = '1'
& .\.venv\Scripts\python.exe -m app.udf25.run_recovery_check --project 1 --issue '实际问题ID' --intent '实际授权ID' --confirm-local-offline
Remove-Item Env:UDF_ENABLE_R07B_RECOVERY_CHECK
```

只对 `started` 或 `cleanup_unconfirmed` 记录提供查询。固定本机 Docker `info`、按唯一执行标签 `container ls`、指定ID `container inspect`，复核容器身份、名称、标签、镜像及状态。不调用 start、stop、rm 或 prune，不返回完整容器配置，不写执行状态。若查询期间记录变化则拒绝。`not_observed_on_this_daemon` 仅表示当前查询未发现匹配容器；不能证明延迟 create 不会完成、其他 daemon 无容器或执行已结束。任何观察结果 `cleanup_proven=false`, `unlocked=false`, `retry_allowed=false`。即使未发现容器也不自动解除阻塞。尚无安全解锁/生产恢复流程，不得删除审计或运行记录绕过门禁。

## 验收限制
本轮使用 Docker 控制面替身，未运行真实 Docker 或真实模型，未完成 Windows、浏览器、可信独立业务测试及长期运行验证。固定标签不能替代完整日志和根因分析；无运行中紧急取消、自动修复、自动解锁、生产环境切换。`production_ready=false`。
