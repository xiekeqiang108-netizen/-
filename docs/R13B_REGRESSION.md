# R13B 工程回归收敛（非生产发行版）

基线：R13A。冻结业务功能，保留历史接口、源文件路径及35项原始关闭条件。

## 修复范围

- `scripts/test_supervisor.py` 记录 `VERSION` 中的发行标识（不等于累计构建号）；默认每批最多4个测试文件，仍可显式指定批次大小。
- 总通过数只计算退出码为零、XML可读取、所有用例通过、且用例身份与该批收集清单完全一致的批次。身份错配或不完整XML只作诊断，不计入有效通过数。每批 `passed` 是原始XML观察值，`verified_passed` 是有效值；以总 `passed` 和最终 `status` 为准。失败不会被自动重试覆盖。
- `tests/test_test_supervisor.py` 新增同数量、不同测试名称的伪造XML回归，要求该批有效通过数为零，并验证发行标识。
- 不修改业务代码、模型预算、生产门禁、历史数据或测试断言标准。未开放任何自动执行权限。

## 本轮证据及边界

`docs/evidence_r13b/` 保存本轮收集清单、分组计划、实际执行命令脚本、日志、XML和汇总报告。执行使用本地Linux/Python3.13.5/pytest9.0.2，关闭第三方pytest插件自动加载，按历史已验证分组进一步拆小，并为后续版本单独分组；每次pytest调用由 `tests/conftest.py` 创建新的临时运行目录，禁止调度器，使用专用测试口令。最多3个测试进程并行，每批150秒上限。仅对可信的本框架测试执行，不运行外部候选源码。

已复跑R13A超时相关研发移交、累计合并与整包测试组合，正常退出。由于原超时日志只含进度点，没有线程栈/完整XML，不能确认根因；分批成功不等于解决单进程全量退出稳定性问题。共享状态与模型额度仍可能导致不同组合出现不同结果。详见最终 `report.json`。

当前环境不是目标Python3.12/pytest8，缺少Ruff；不宣称目标依赖、Windows、真实Docker、真实Ollama、云端调用、真实业务或长期稳定性已验收。全局pip check存在与UDF无关的moviepy/Pillow版本冲突；本轮未改变全局依赖。

## Windows 实机复测（未在当前环境执行）

1. 先停旧服务，不覆盖旧工程；解压至新的独立目录。保留旧运行目录及原备份，先使用模拟数据。执行 `环境自检.bat`，首次安装使用 `安装并启动UDF.bat`。关闭服务后再测试。
2. PowerShell进入新目录，确认使用项目自己的虚拟环境：

```powershell
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest --version
.\.venv\Scripts\python.exe -m app.startup_preflight --strict
```

3. 执行 `运行测试.bat` 或下列更保守的逐文件回归。输出目录必须不存在；改成自己的新目录，注意磁盘空间。建议不在办公高峰执行。

```powershell
.\.venv\Scripts\python.exe scripts/test_supervisor.py --batch-size 1 --timeout 180 --output D:\UDF_test_reports\R13B_run1
```

4. 查看 `report.json` 的 `status`、总 `passed/collected`、每批 `verified_passed`、`exit_code` 及日志。超时、失败、缺XML、身份错配或跳过都不是通过。保存原报告，另选新输出目录复测；不删除测试、不放宽断言、不手工清除真实数据库以提高通过率。
5. 按 `docs/R13A_ENGINEERING_REVIEW.md` 完成启动、复制库升级、只读中断诊断及恢复演练。原35项验收条件见 `docs/R13A_OPEN_ISSUES.md`，仍保持开放。正式交付状态始终为 false。
