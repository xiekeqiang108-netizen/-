# R13B Windows 10 / D04 实机验收准备

## 目的与边界

本轮专项04增加 Windows Job Object 测试监督实现，不改变35项原始关闭条件，不发布新功能版本。Windows 路径仅供可信 UDF 测试，目标机仍未验收。创建挂起进程，绑定 Job 后再恢复；绑定失败则终止挂起进程而不降级执行。

诊断仅启动由当前 Python 解释器创建的可信休眠进程（子进程使用独立 Windows 进程组），观察监督器是否连同子进程一起清理。若监督器未清理，探针会在记录状态后只清理自己创建的确切 PID/创建时间组合，并记录清理结果；这属于探针善后，不代表监督器通过。它不运行导入项目源码、候选代码、Docker、模型或网络请求。

**不要在日常业务运行目录、生产数据库目录或正在运行的 UDF 实例中执行。** 使用独立解压目录，停止 UDF 和其他项目写入者。保留失败日志及所有未确认清理的目录。

## Windows 10 操作步骤

1. 将本 ZIP 解压到一个全新的目录，例如 `D:\UDF_R13B_D04_04`。不要覆盖旧版，不要复制生产数据库或密钥。
2. 在该目录打开 PowerShell。若没有 `.venv\Scripts\python.exe`，先安装 Python 3.12 x64 和 Python Launcher，再执行 `powershell -ExecutionPolicy Bypass -File scripts\install.ps1` 安装项目虚拟环境及依赖。**不要运行 `安装并启动UDF.bat`，因为它还会启动 Web 服务；本诊断不需要启动 UDF。**
3. 执行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\run_windows_d04_acceptance.ps1
```

4. 脚本会保存一份独立证据目录，包含 Python 版本、`pip check`、监督器与 Job Object 模拟专项（两个测试文件）的 JUnit XML/日志、Windows 进程树探针报告和汇总。
5. 将整个 `docs\evidence_windows_d04_时间戳` 目录压缩上传。不要只截取控制台截图，也不要删除探针报告。

## 结果解释

- `windows_process_tree_cleanup_gap_reproduced`：监督器超时后仍有探针子进程存活。探针会在记录后尝试清理；D04 保持开放。
- `no_orphan_observed_but_process_tree_scope_unverified`：本次未观察到遗留子进程，但运行器仍未声明经过验证的 Windows 进程树清理范围；不能据此关闭 D04。
- `windows_process_tree_cleanup_verified_for_probe`：仅表示本次受控探针满足已实现的 Windows 清理范围和证据门槛；仍需多轮、异常中断、脱离子进程及目标环境回归，不能单凭一次探针关闭 D04。
- `inconclusive_process_record_missing`：探针未能记录 PID，结果无效，先检查 Python 环境和日志。

探针退出码 `2` 表示未取得足够的 Windows 进程树清理证据，不表示 UDF 业务数据损坏。不要手动杀掉其他 Python 进程；只处理探针报告中记录的本次测试进程。

## 当前验收状态

- R13B Linux 证据：`docs/evidence_close35_03/report.json` 记录726/726单进程回归通过、Linux原进程组清理确认、专用临时目录清理确认。
- Windows：2026-12-21 在本机执行 `scripts\run_windows_d04_acceptance.ps1`，两个监督器专项 **12 passed**，进程树探针结论 `windows_process_tree_cleanup_verified_for_probe`，脚本退出码 0；证据保留在 `docs/evidence_windows_d04_20261221_111638/`。该结果仅覆盖受控探针，不能替代多轮/异常中断/目标环境验收。
- 本文件和探针：验收工具，不是 Windows 全面通过证据。专项04的 Linux 结果见 docs/evidence_close35_04/。
- D04：保持开放；原35项完整关闭数仍为0；`production_ready=false`。
