# UDF 21-ABC Windows 实机验证与修复报告

日期：2026-12-21　平台：Windows　Python：3.12.8 x64　Node：v24.11.1　Git 全局配置：`core.autocrlf=true`　版本：`UDF-R13B-21ABC-TRAE`（`production_ready=false`）

## 一、环境准备（未安装到 C 盘、未重复下载已有依赖）

- 项目根目录：`E:\trae编程\project 1\软件底座1\UDF_21ABC`。
- 新建项目虚拟环境 `.venv`（位于 E 盘）；复用 `E:\开发框架17版\UDF_V10_RC1_累计整合25\.venv` 已有依赖，仅联网补装缺失的 7 个包：`tree-sitter==0.27.0`、`tree-sitter-javascript==0.25.0`、`tree-sitter-python==0.25.0`、`tree-sitter-typescript==0.23.2`、`jedi==0.20.2`、`parso==0.8.8`、`networkx==3.7`。
- `pip check`：`No broken requirements found.`；`scripts/core20p.py`：`offline_verified=true`、`production_ready=false`。
- `app.startup_preflight --strict`：通过，仅提示 `docker=false`（本机未安装 Docker，不是失败）。

## 二、本轮修复的实际缺陷

1. **Windows 新建项目 409（路径守卫）**
   - 现象：`POST /api/projects` 返回 409「目录冲突」，`new_project()` 相关测试连锁失败。
   - 根因：Windows NTFS 上新写入文件的 `lstat` 与 `fstat` 的 `st_ctime_ns` 存在精度/元数据差异，`app/path_guard.py:read_single_file()` 据此误判「Workspace file replaced」。
   - 修复：Windows 下比较 `st_dev/st_ino/st_size/st_mtime_ns`，POSIX 保留 `st_ctime_ns`；新增 `test_windows_fresh_file_ctime_precision` 回归测试。
2. **Git 全局 `core.autocrlf=true` 导致版本恢复/交付校验失败**
   - 现象：`delivery_recovery.verify_point()` 抛出 `Code mismatch`，交付/恢复链测试与候选工作区相关测试失败。
   - 修复：`app/git_workspace.py:git()`、`app/services.py:git_checkpoint()`、`app/main.py` 的 `git apply` 统一追加 `-c core.autocrlf=false -c core.eol=lf`，不修改用户全局 Git 配置。
3. **Jedi 子进程在 Windows 失败**
   - 根因：`app/parser_gateway.py:worker_environment()` 白名单缺少 Windows 用户目录变量，`parso` 导入时 `expanduser` 报 `Could not determine home directory`；另外警告输出会混入纯 JSON 协议流。
   - 修复：白名单加入 `USERPROFILE/HOMEDRIVE/HOMEPATH/LOCALAPPDATA`（仍排除密钥与 `PYTHONPATH`）；`app/parser_worker.py` 过滤警告保证输出为纯 JSON。
4. **Windows ZIP 反斜杠路径校验不一致**
   - 根因：Windows 的 `zipfile` 会把条目名称中的 `\` 规范化为 `/`，测试与校验需要基于 `ZipInfo.orig_filename`。
   - 修复：`app/udf25/workspace.py:inventory()` 同时拒绝 `orig_filename != filename` 或原始名称含反斜杠；测试改用保留原始名称的 ZipInfo 构造。
5. **Staging 链接检查顺序**
   - 根因：`app/workspace_access.py:_latest_staged_workspace()` 在检查符号链接/联接前先 `stat()` 排序，损坏/受限链接会抛 `FileNotFoundError`（500）。
   - 修复：先拒绝任何链接条目（409），再排序与校验目标目录。
6. **测试可移植性修正（未降低产品安全断言）**
   - 超长参数化用例 ID（>32KB）触发 Windows 环境变量长度限制：为 `test_close35_11.py`、`test_parser_job20.py` 增加短 `ids`。
   - `test_udf25_workspace.py:test_tamper` 显式关闭临时 SQLite 连接，避免 Windows 临时目录占用。
   - `test_udf25_r12c.py` 用二进制 stdout 与 `reconfigure(newline='\n')` 模拟容器 LF 输出。
   - `test_v42.py` 仅在 Windows 跳过无法物理构造的 `CON.py`/`APP.py` 暂存文件用例（Win32 设备命名空间/大小写不敏感文件系统限制，2 skipped）。

## 三、自动化测试结果（最终代码，单进程完整回归）

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| Python 全量 | `.\.venv\Scripts\python.exe -m pytest -q --tb=short -p no:cacheprovider` | **1111 passed, 2 skipped, 3 warnings in 882.44s**（共 1113 用例） |
| 前端 Node | `node --test tests/project_impact19.cjs tests/reuse20m.cjs tests/review_compare17.cjs tests/symbol_panel.cjs` | **28 passed, 0 failed** |
| 21 底座伴随测试 | `.\.venv\Scripts\python.exe handoff/check21.py` | **Ran 13 tests, OK** |
| 开发助手校验 | `py -3.12 handoff/focus.py --check` | **OK 12** |
| 离线验收 | `.\.venv\Scripts\python.exe scripts/core20p.py` | **offline_verified=true**（system=Windows, python=3.12.8） |
| Windows D04 专项 | `scripts\run_windows_d04_acceptance.ps1` | **12 passed**；探针 `windows_process_tree_cleanup_verified_for_probe`，退出码 0；`d04_closed=false`（按设计保持开放） |
| 真实服务冒烟 | `python -m app.serve`（临时 `UDF_RUNTIME_ROOT`） | `/api/health` 200；`/api/projects` 授权 200、未授权 401 |
| 架构静态检查 | AST 扫描 `app/` | 重复函数体组 0；顶层 import 环 0 |

D04 证据目录：`docs/evidence_windows_d04_20261221_111638/`。
全量测试的 2 个 skip 为上述 Windows 物理限制；3 个 warning 来自 Starlette 弃用提示、Parso 临时目录缓存提示及一处线程解码告警，均不影响测试结论。

## 四、交付物索引

- 完整源码：`app/`、`handoff/`、`scripts/`、`tests/`、`UDF_21ABC.md`、`README.md`。
- 数据库结构与迁移：`docs/DATABASE.md`（已按实际 89 张表更新）、`app/schema_guard.py`、`app/migrations.py`、`app/db_migration.py`。
- 环境安装/Windows 启动：`docs/R10A_WINDOWS_INSTALL.md`、`docs/V10.0_QUICKSTART_CN.md`、`scripts/install.ps1`、`scripts/start.ps1`、`START_21.bat`、`TRIAL_20P.bat`。
- 依赖清单：`requirements.txt`、`requirements-win64-py312.constraints`、`requirements-win64-py312.hashes`、`requirements-linux-py312.lock`。
- 测试与报告：`tests/`、`scripts/verify_combined.py`、`scripts/core20p.py`、`docs/evidence21/`、本报告、`docs/evidence_windows_d04_20261221_111638/`。
- 架构地图：`docs/ARCHITECTURE.md`（已更新）、`handoff/MAP.md`、`handoff/topics.txt`。
- 开发记忆：`handoff/NOW.md`、`.udf21/`（索引/基线/摘要/测试记录）。
- 故障排查/版本恢复：`docs/ISSUE_REGISTER_REPAIR_14.md`、`docs/ISSUE_LEDGER.md`、`docs/R13A_OPEN_ISSUES.md`、`docs/R05_AUTHORIZATION_RECOVERY.md`、`docs/CLOSE35_20_CACHE_RECOVERY.md`、`docs/R13B_WINDOWS_D04_ACCEPTANCE.md`。
- TRAE 使用：`UDF_21ABC.md`、`TRAE_START.md`、`.trae/rules/udf.md`。

## 五、未完成/仍需环境验证

- 真实模型/付费 API 调用：未执行（无授权、无计费密钥）。
- 真实 Docker 容器隔离测试：本机无 Docker CLI，未执行真实容器验收。
- 浏览器 UI 人工点检、Windows 安装/启动批处理交互流程、打包 EXE/发布包：未在本轮真实点检。
- 真实历史业务库升级/恢复演练、长期运行稳定性：未执行；`production_ready=false`、D04 仍保持开放。
- GitHub 浏览器直连检索的真实网络/频率限制体验：未实机操作（代码与单测已覆盖，外发需人工确认）。

## 六、最终结论

当前环境下可安全完成的源码修复、文档一致性更新、依赖准备与自动化回归均已完成；最终代码通过 Python 全量单进程回归（1111 passed / 2 skipped）、前端 28 项、21 助手 13 项、D04 专项与真实服务冒烟。未验证项已明确列出，不改变 `production_ready=false` 的总体结论。
