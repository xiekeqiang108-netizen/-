# UDF 依赖分层与发布目录准备

状态：第一阶段准备；`production_ready=false`。尚未生成最终安装包或绿色 EXE。

## 1. 依赖分层

| 文件 | 用途 | 主要包 |
|---|---|---|
| `requirements.txt` | 兼容旧安装入口/预检与完整开发回归（保持原有扁平清单不变） | 全部运行 + 测试 + 代码审查依赖 |
| `requirements-runtime.txt` | 发布运行环境最小依赖 | fastapi、uvicorn[standard]、sqlalchemy、pydantic、httpx、psutil、openpyxl、packaging、tree-sitter（4 个包） |
| `requirements-features.txt` | 可选源码预览/Jedi 解析功能 | jedi、parso |
| `requirements-dev.txt` | 开发/测试环境 | `-r requirements-runtime.txt`、`-r requirements-features.txt`、pytest、ruff、networkx |
| `requirements-verification20.txt` | 历史验证环境补充 | jedi、networkx、parso |

说明：`tree-sitter` 暂保留在运行依赖中，因为 `app.deep_review20`、`scripts/core20p.py` 和现有启动预检都把它视为可用能力；`networkx` 仅测试/对照脚本使用，不进入运行依赖。不要直接卸载现有 `.venv` 里的包，现有完整环境仍用于全量回归。

## 2. 生成干净的发布源码目录

脚本只复制运行白名单，不会复制 `.venv`、`.udf21`、`tests`、历史 `docs`、证据、备份或用户数据，也不会覆盖非空目录：

```powershell
.\.venv\Scripts\python.exe scripts\prepare_release.py --target "E:\trae编程\project 1\软件底座1\UDF_21ABC_release_src"
```

脚本行为：
- 复制 `app/`、`handoff/`、必要启动批处理、运行时脚本（install/start/core20p/windows_job/prepare_release）、`examples/LineUnique20O.zip` 和当前必要文档。
- 在发布目录写入 `requirements.txt`（内容等于 `requirements-runtime.txt`），使现有安装入口和 `startup_preflight` 可在最小运行环境中通过。
- 生成 `RELEASE_MANIFEST.json`，记录构建号、时间、文件列表和 SHA-256。
- 目标目录必须位于源码树之外，且为空或不存在；脚本不删除任何已有文件。

## 3. 后续 Windows 交付步骤（按顺序）

1. 用最终代码在 Windows 上做真实 UI 全流程点验与安装/启动批处理验证。
2. 在发布源码目录基础上准备 Windows 运行环境：先做“文件夹绿色版”（独立 Python 3.12 运行时 + 运行依赖），确认启动/自检/离线验收通过。
3. 经用户确认“打包”后，再评估 PyInstaller/Nuitka 单目录/单文件与 `pywebview` 桌面壳；打包后重新跑回归测试与杀毒软件误报检查。
4. 每次发布同步更新发布目录自身的 `RELEASE_MANIFEST.json`，并视需要更新项目根 `SHA256SUMS.txt`。
