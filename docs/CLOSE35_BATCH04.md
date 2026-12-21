# R13B 专项整改04：Windows 测试进程树管理

基线：上一轮 UDF_R13B_D04_Windows验收准备包.zip，SHA256 037de06d8722fbc494808c3525deed1782fea068b64b074008cca40de9ce4195。仅整改 D04；未修改 app 业务代码、生产隔离运行器、用户数据库、权限或原35项关闭条件。

## 实际改动
- `scripts/windows_job.py`：通过 CPython `_winapi.CreateProcess` 以 CREATE_SUSPENDED 创建真实命令，使用 Windows Job Object 绑定后才恢复线程。Job 句柄不可继承，设置 KILL_ON_JOB_CLOSE，不允许 breakaway。绑定失败不降级执行。用 ActiveProcesses 查询和有界清理确认 Job 内活跃进程数，关闭句柄作为额外保障。
- `scripts/test_supervisor.py`：Windows 使用新路径；保持 Linux 原进程组处理；正常退出仍有活跃 Job 成员、或清理无法确认时，不计为成功。修正收集路径分隔符兼容性。
- `scripts/windows_d04_probe.py`：不将 AccessDenied 当作已退出；仅认可 Job 范围、超时状态和临时目录确认；子进程使用独立 Windows 进程组。
- `scripts/run_windows_d04_acceptance.ps1`：加入模拟合同测试，禁用外部 pytest 插件自动加载；保存原生错误输出。
- 两项既有真实进程清理测试现在支持 Windows；新增7项跨平台 API 模拟测试。

## 本轮证据
Linux、Python 3.13.5、pytest 9.0.2。初次专项 7通过/5失败（新增测试类变量命名错误，日志保留），修正后12/12通过（7项 API 模拟和5项既有 Linux 监督器测试）。733项收集成功；305个 Python 文件语法编译成功。本轮没有重跑733项全量，历史726项证据不转为当前版本通过。Windows 10、Python 3.12、pytest 8、Docker、Ollama均未实测。

## 限制与剩余验收
Job 机制针对可信测试命令，不是任意代码安全沙箱；未证明通过外部服务、计划任务等启动的进程被包含。强制终止监督器发生在创建挂起进程至绑定 Job 的极短窗口时，仍可能遗留挂起进程；绑定后异常终止的清理尚需实机验证。Linux 主动 setsid 脱离原组仍未解决。Windows 嵌套 Job、句柄继承、超时、正常退出遗留、Ctrl+C、强制中断、多轮及完整回归均需目标机验收。Windows 私有 CPython API/ctypes ABI 需实机确认。访问被拒、绑定失败或证据不足必须拒绝成功；保留残留证据，不自动删除用户文件。

Microsoft 文档依据：
- https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects
- https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-assignprocesstojobobject
- https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-queryinformationjobobject

D04 继续开放，35项完整关闭数0，production_ready=false。执行 docs/R13B_WINDOWS_D04_ACCEPTANCE.md 的 Windows 验收步骤，不启动业务服务。
