# 第 17 批累计测试包

先看 [安装与整改对比](docs/CLOSE35_BATCH17.md)。请解压到新目录，保留旧程序和旧库。examples 内两份 Compare17 JSON 可直接用于练习。下方为历史记录。

# 第 16 批累计测试包

请先看 [安装与已有项目检查](docs/CLOSE35_BATCH16.md)。解压到新目录。可直接用 examples/UDF_BatchReview16.zip 试扫，不需要登记、配置模型或导入数据库。以下为历史版本说明。

# 第 15 批累计测试包

请先看 [安装与交付回滚](docs/CLOSE35_BATCH15.md)。首次运行请解压到新目录，保留旧库及整个运行目录。以下为历史版本记录。

# 第 14 批累计测试包

先看 [第 14 批安装与建档恢复指南](docs/CLOSE35_BATCH14.md)。请解压到新目录，不要覆盖旧库。出现 Startup blocked 时先停服核对，切勿删除未完成记录或 SQLite 日志。下方为历史版本说明。

# 第 13 批累计测试包

先看 [第 13 批安装与云端额度验证](docs/CLOSE35_BATCH13.md)。请解压到新目录，不覆盖旧库。以下是历史版本记录。

# 第 12 批累计测试包

请先读 [第 12 批安装与验证说明](docs/CLOSE35_BATCH12.md)。不要覆盖原项目或共用生产运行目录。以下为历史版本记录。

# 第 11 批累计测试包 · 请先看这里

先阅读 [安装、旧库风险和验证边界](docs/CLOSE35_BATCH11.md)。请解压到独立目录，不覆盖原程序或旧库。源码静态审查样例为 examples/UDF_SourceReview.zip。下方为历史记录。

# 第 10 批累计测试包

请先阅读 [第 10 批兼容说明与验证记录](docs/CLOSE35_BATCH10.md)。下方为历史记录。

# 第 09 批累计测试包

请先阅读 [第 09 批兼容说明与验证记录](docs/CLOSE35_BATCH09.md)。下方为历史记录。

# R13B CLOSE35 第 08 批 · S03 部分整改

请先阅读 [验证记录](docs/CLOSE35_BATCH08.md)。仅供隔离测试，Windows 尚未验收。

# R13B Windows D04 实机验收准备（非功能发行）

新增 `scripts/windows_d04_probe.py` 与 `scripts/run_windows_d04_acceptance.ps1`，仅用于 Windows 10 进程树清理诊断；不修改运行器、不改变 VERSION、不关闭 D04、不开放生产。操作说明见 `docs/R13B_WINDOWS_D04_ACCEPTANCE.md`。

# R13B 工程回归收敛（非生产版）

本轮修复测试监督器的证据计数与发行标识，默认缩小测试批次。实际同版本分组回归 717/717 项，另 6 项子测试；未证明单进程全量稳定或 Windows 实机验收。见 `docs/R13B_REGRESSION.md` 和 `docs/evidence_r13b/report.json`。业务源码未修改，production_ready=false。

# R13A 工程收敛（非生产版）

启动前数据库结构保护及只读中断诊断。使用说明见 `docs/R13A_ENGINEERING_REVIEW.md`，历史35项验收见 `docs/R13A_OPEN_ISSUES.md`。本版147/716项同版本回归通过，另6项子测试；未完成全量测试。

# UDF V10 RC1 累计整合25 R12E

当前累计试用版：R12E 受控跨项目固定通用研发建议，人工授权及来源失效保护。见 [操作指南](docs/R12E_REVIEW_KNOWLEDGE.md)。非正式交付，production_ready=false。保留以下历史说明。

# UDF V10 RC1 累计整合25 R12D

当前累计试用版：R12D 项目内相邻版本改善/退化观察、人工审核、撤回及证据重新核验。参见 [操作指南](docs/R12D_REVIEW_EXPERIENCE.md)。非正式生产交付，production_ready=false。以下保留历史说明。

# UDF V10 RC1 累计整合25 R12C

当前累计试用版：R12C 独立冻结 CLI 用例、完整输出摘要核验、修复前后比较与未测试统计。参见 [操作指南](docs/R12C_BUSINESS_ORACLE.md)。真实 Docker 尚未验收，非正式生产交付，production_ready=false。以下保留历史说明。

# UDF V10 RC1 累计整合25 R12B

当前累计试用版：R12B 整包失败证据绑定、人工选择现有整改任务、受控模型修复及重新合并测试。参见 [操作指南](docs/R12B_CUMULATIVE_REPAIR.md)；[安装指南](docs/R10A_WINDOWS_INSTALL.md)。非正式生产交付，production_ready=false。以下保留历史说明。

# UDF V10 RC1 累计整合25 R10D

当前累计试用版：R10D 离线 SKU 需求模板及可信固定样例研发实操。参见 [实操指南](docs/R10D_SKU_PRACTICE.md) 和 [独立样例说明](examples/sku_inventory/README.md)。非自主代码生成，非正式交付，production_ready=false。

# UDF V10 RC1 累计整合25 R10B

当前累计试用版：R10B 模型配置中心、只读检测、普通项目固定文本云端连接审批。参见 [模型配置与验收指南](docs/R10B_MODEL_CENTER.md) 和 [Windows 安装指南](docs/R10A_WINDOWS_INSTALL.md)。生产交付禁止，production_ready=false。

# UDF V10 RC1 累计整合25 R10A

当前累计试用版：R10A 安装预检、受保护启动及启动前数据库备份。先阅读 [Windows 安装与实机验收指南](docs/R10A_WINDOWS_INSTALL.md)。生产交付仍禁止，production_ready=false。

# UDF V10 RC1 累计整合25 R09B

当前累计试用版：R09B 整改进度、可视化源码选择及代码差异。参见 [R09B 操作指南](docs/R09B_GUIDED_PROGRESS.md) 与 [35项历史缺口](docs/R09B_OPEN_ISSUES.md)。生产交付仍禁止，production_ready=false。历史说明如下。

# UDF V10 RC1 累计整合25 R09

当前累计试用版：R09 中文引导首页、任务选择、验收表单和失败诊断界面修复。参见 [R09 操作指南](docs/R09_GUIDED_WORKBENCH.md)。生产交付仍禁止，production_ready=false。

# UDF V10 RC1 累计整合25 R08E

当前累计试用版：R08E 新增外部业务测试步骤冻结、人工声明及仅供复核的候选审查包，参见 [R08E 操作指南](docs/R08E_BUSINESS_ACCEPTANCE.md)。外部业务结果未验证，不批准正式交付，production_ready=false。历史说明如下。

# UDF V10 RC1 累计整合25 R08D

当前累计试用版：R08D 新增人工冻结独立验收标准、宿主静态证据与候选版本对比，参见 [R08D 操作指南](docs/R08D_INDEPENDENT_ACCEPTANCE.md)。独立业务测试未接通，不批准交付，production_ready=false。历史说明如下。

# UDF V10 RC1 累计整合25 R06D

当前累计试用版：R06D 新增候选版本连续修复与原子追加历史链，参见 [R06D 操作指南](docs/R06D_ITERATION.md)。原工程历史功能说明保留在下方。R06C 新增本地模型受控修复草案通道，默认关闭；参见 [R06C 操作指南](docs/R06C_LOCAL_REPAIR_MODEL.md)。不自动执行候选源码，不是生产就绪版本。

# UDF V2.2 - Universal Development Framework

通用 AI 软件开发底座，Windows 本地部署，Python + FastAPI + SQLite。

## V2.2 新增能力
- 代码补丁应用到独立暂存副本，正式项目目录保持不变
- unified diff 路径穿越与文件类型白名单检查
- Python 语法静态检查
- 可选 Docker 隔离 pytest：固定命令、禁用网络、只读代码挂载、非 root 用户和资源限制
- 不在 UDF 主进程中执行项目代码，不允许自定义 shell 命令

## V2.0 保留能力
- 六个内置 AI 虚拟开发角色及顺序工作流
- AI 角色模型可独立切换/绑定 Profile
- 角色输入输出、模型和执行状态留痕
- 代码修改提案（仅保存补丁文本，不直接写文件）
- 测试结果记录与审批门（通过测试且退出码为 0 才可批准）
- 人工批准后仅进入“待人工合并”，不自动合并或部署

## V1.5 保留能力
- AI 需求澄清问题草案
- AI 需求规格说明书草案
- AI 系统架构设计草案
- AI 开发任务拆解草案
- AI 生成物统一归档
- 人工批准/拒绝及审计日志
- Web 控制台可选择项目和模型配置并查看草案

**安全边界：** AI 输出均为草案。批准草案只代表确认文档内容，不会自动执行代码、修改项目文件、创建正式任务或部署程序。AI 不得访问本地文件系统；API 密钥只从环境变量读取。

## Windows 10 安装
1. 安装 Python 3.12，并勾选 Add Python to PATH。
2. 解压本压缩包到例如 `D:\UDF\udf_v2_2`。
3. 双击 `启动UDF.bat`。
4. 浏览器打开 `http://127.0.0.1:8000`。
5. 首次运行会创建虚拟环境、安装依赖并初始化 SQLite 数据库。

## 手动启动
```powershell
cd D:\UDF\udf_v2_2
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

## 自动测试
双击 `运行测试.bat`，或执行：
```powershell
.\.venv\Scripts\Activate.ps1
pytest -q
```

## 配置 AI
在 Web 后台的 AI 模型配置中填写 OpenAI 兼容 API 地址、模型名称和环境变量名称。密钥不写入数据库。

例如在 PowerShell 设置云端 API 密钥：
```powershell
setx OPENAI_API_KEY "替换为你的密钥"
```
重新打开终端并重新启动 UDF 后生效。Ollama 可配置为 `http://127.0.0.1:11434/v1`，API Key 环境变量可以使用一个未设置的变量名（本地服务不要求密钥时）。

## 数据位置
- SQLite：`data/udf.db`
- 数据库备份：`backups/`
- 项目目录：`projects/`

## 升级注意
不要覆盖旧版目录。将新版本解压到新目录。不要让两个 UDF 进程同时写入同一个 SQLite 数据库。升级前先备份数据库和项目目录。

## 本机验收状态
当前开发容器测试通过不等于 Windows 实机验收通过。请按照 `docs/V2.2_ACCEPTANCE.md` 在自己的电脑上验证。

## V2.2 工作流使用
1. 创建项目并配置 AI Profile。
2. 在“AI 虚拟开发团队”中创建工作流。
3. 依次手动运行六个角色步骤；前一步未完成时，后一步不可运行。
4. 将代码建议保存为提案；UDF 不会把补丁写入项目文件。
5. 在 Windows 项目环境中人工执行测试，并将真实结果记录到 UDF。
6. 测试通过且退出码为 0 后，可批准提案供人工合并；仍需人工检查并合并。

V2.2 当前刻意不提供任意命令执行、自动写正式项目文件、自动合并或自动部署。


## V2.2 补丁暂存使用
1. 创建代码提案并粘贴 unified diff。
2. 点击“应用到独立暂存副本”；需要 Git for Windows。
3. 暂存成功后运行 Python 语法静态检查。
4. 如需完整功能测试，仍需在你自己的受控开发环境手动运行并记录真实结果。
5. 通过审查后可批准供人工合并；合并前先创建 Git 检查点和数据库备份。

V2.2 使用 Docker 容器运行固定 pytest 命令；它不提供经独立审计的 OS 级强沙箱，不接受任意代码执行命令，不自动合并或部署。


## V2.2 Docker 隔离测试（可选）

V2.2 增加 Docker 容器测试入口。只有在 Windows 安装并启动 Docker Desktop、且 `docker` 命令可用时才能运行。UDF 不会自动安装 Docker。

1. 打开 Docker Desktop，等待 Engine 显示运行。
2. 在项目根目录打开 PowerShell。
3. 构建最小测试镜像：

```powershell
docker build -f sandbox/Dockerfile -t udf-python-sandbox:3.12 .
```

4. 重启 UDF，在后台看到 Docker 已连接后，先创建代码提案并应用到独立暂存副本。
5. 点击“Docker 隔离运行 pytest”。

运行器只接受 UDF 固定命令，不接受用户自定义 shell 命令。容器禁用网络、只读挂载暂存代码、使用非 root 用户、只读根文件系统、丢弃 Linux capabilities，并限制 512 MB 内存、1 CPU、128 个进程和 180 秒。正式项目目录不会挂载进容器。

**安全边界说明：** Docker 隔离显著降低测试代码对主机的访问面，但不等同于经过独立安全审计的强隔离。Docker Engine 本身具有较高主机权限；不要将 UDF API 暴露到公网，不要把不可信用户的项目交给该服务运行。当前测试容器只预装 pytest，不会自动安装项目 requirements.txt，也不会联网下载依赖。需要第三方依赖时，应由管理员审查后制作自定义测试镜像。

## V2.3 实验性修复闭环
参见 docs/V2.3_ACCEPTANCE.md。必须先有失败的 Docker pytest 记录；显式授权向所选模型发送补丁和日志。默认最多三次，禁止自动合并。模型可能生成无效补丁；人工审查测试是否被弱化。真实环境验收待完成。

## V2.4 质量门禁（实验）
批准前必须有 Docker 运行器生成的匹配证据；旧版人工测试记录不再有效。保护常见测试文件和配置，新增测试也需要人工在正式基线中单独维护。通过 Web 质量门禁查询原因。仍须人工审查及手动合并。不是完整安全扫描或防恶意测试机制。

## V2.5 实验性离线交付
先在 Web 完成提案审批和质量检查。关闭 UDF 服务及所有项目写入程序。项目必须已有独立 Git 仓库、干净工作区及初始提交。检查暂存差异后，在 UDF 根目录的 Python 环境执行 `python -m app.delivery PROJECT_ID PROPOSAL_ID` 获取指纹，再执行同一命令加 `--approve 指纹`。仅支持已有受跟踪文件的内容修改，不支持新增、删除、重命名、数据库迁移。交付前备份 UDF SQLite，保存原文件和 Git 提交号于 deliveries。普通异常尝试恢复；断电、数据库提交失败、并发写入尚无事务保证。不得用于生产。历史回退需人工核对 Git 提交和 journal；不要自动恢复整个共享数据库。

## V2.6 本地研发知识库
使用首页知识库面板，先选择 AI 项目，再填写类别、标题、内容和来源。默认项目私有；全局共享需明确勾选。保存后为草案，批准后才进入上下文预览。修订时填写旧知识 ID，批准新版本后旧版本退出检索上下文。检索为关键词匹配，默认上下文预算 6000 字符。预览不会自动发送给 AI，可人工复制到原有 AI 上下文输入框。禁止录入密钥。当前为单用户本地服务，项目隔离是逻辑隔离，不是多租户权限控制。拒绝的修订暂不能重新提交同一父版本。升级前备份数据库，不覆盖旧目录。

## V2.7 模型网关
默认仅允许 127.0.0.1 或 ::1 模型地址；Ollama 请使用 http://127.0.0.1:11434/v1。云端必须 HTTPS。仅在确认资料允许外发后，在启动服务的 PowerShell 中设置 `$env:UDF_ALLOW_CLOUD='1'`，可设置 `$env:UDF_DAILY_CLOUD_CALLS='20'`。关闭云端请移除该变量并重启。每日按 UTC 计算，失败调用也计数。只支持单服务进程；禁止多 worker。调用记录不保存提示词和密钥。调用次数不是金额硬上限；供应商可能不遵守输出限制。推荐列表不自动切换模型。没有自动故障转移或 GPU 资源控制。仅供本机可信操作者使用；回环代理仍可能转发数据。

## V2.8
Web 底部需求验收面板，项目 ID 可通过 /api/projects 查询；需求 ID 可通过 /api/projects/{id}/requirements 查询。高级关联使用 /docs 中 acceptance 接口。详见 docs/V2.8_ACCEPTANCE.md。

## V2.9 安装与维护（优先于旧版说明）
在 PowerShell 进入解压目录，执行 `powershell -ExecutionPolicy Bypass -File scripts/install.ps1` 安装依赖；之后双击启动UDF.bat 或运行 scripts/start.ps1。启动不再自动更新依赖。
环境诊断：` .venv\Scripts\python.exe -m app.maintenance diagnose`。Docker 在 PATH 中不代表容器已验证。
恢复数据库：先停止 UDF 和所有数据库写入程序，再运行 `.venv\Scripts\python.exe -m app.maintenance restore udf_实际文件名.db --confirm-offline`。该参数是人工确认，不是进程锁。在线恢复已禁用。恢复前保留整个项目目录的独立备份。

## V3.0 集成候选版
在已有工作流页面创建工作流，记录其 ID；在页面底部研发队列输入 ID、优先级及模型 ID，加入队列后逐步推进。可选本地知识注入。队列优先级仅用于排序，不自动调度。角色输出仍是草案，测试和交付仍需使用原有模块。进程异常退出可能留下 running 状态，暂不自动恢复；不要并行使用旧工作流执行入口和新队列。仅供本机实验，不开放公网。

## V3.1
See docs/V3.1_ACCEPTANCE.md for opt-in scheduler and offline recovery. Default disabled.

## V3.1.1
详见 docs/V3.1.1_CHANGELOG.md、V3.1.1_ACCEPTANCE.md 和 V3.1.1_TEST_REPORT.md。仅单服务进程运行。

## V3.2
结构化协作可通过 /docs 启用，详见 docs/V3.2_ACCEPTANCE.md。

## V3.3
需求访谈入口：/docs 下的 /api/v33/projects/{pid}/interviews。详见 docs/V3.3_ACCEPTANCE.md。

## V3.4 integration preview
Use `/docs` to inspect `/api/v34/projects/{pid}/index` (Python symbols/imports only). Complete and approve all six structured handoffs, then GET `/api/v34/projects/{pid}/workflows/{wid}/proposal-preview`. POST the returned fingerprint to the corresponding `/proposal` endpoint to create a pending proposal. Use existing staging, Docker test and quality gate endpoints; offline delivery remains manual and existing-file-only. No automatic execution or cloud upload is added.

## V3.5
Evidence-linked learning drafts: see docs/V3.5_ACCEPTANCE.md.

## V3.6
新增模型能力登记、建议式路由、费用估算筛选及每日用量汇总。详见 docs/V3.6_ACCEPTANCE.md。

## V3.7 单管理员访问边界
启动脚本要求至少32字符的随机口令，浏览器 Basic 登录用户名 owner。可用 Python `python -c "import secrets; print(secrets.token_urlsafe(32))"` 生成口令并自行安全保存。不要使用测试口令。默认仅监听本机，不要暴露到局域网或公网；HTTP Basic 不加密。必须使用受保护入口 app.serve（启动脚本自动调用），不要直接启动 uvicorn 或使用代理。所有 HTTP 路由均需认证，缺少口令返回503，跨源写入拒绝。不是多租户权限系统，不保护直接文件或数据库访问，不替代操作系统权限。后台任务不经过 HTTP 中间件。尚无限速、用户审计、密钥脱敏及角色授权。

## V3.8 中文研发工作台
运行 `安装并启动UDF.bat`（需要 Python 3.12），登录本机控制中心后点击新版研发工作台。原界面及 API 保留。详见 docs/V3.8_ACCEPTANCE.md。停止使用 Ctrl+C；恢复必须离线执行。Windows 尚未实机验证。

## V3.9
业务集成验证范围见 docs/V3.9_TEST_REPORT.md。

## V4.0 RC1
批准需求可直接创建结构化工作流。参见 docs/V4.0_ACCEPTANCE.md 和测试报告。仅候选版，禁止直接覆盖旧数据。

## V4.1
本地结构化草案自动续跑，详见 docs/V4.1_ACCEPTANCE.md。默认调度关闭。

## V4.2
离线初始化可信 Python 项目：`python -m app.bootstrap ID --confirm-offline`。新增代码文件可通过原质量门禁及离线交付流程交付。参见 docs/V4.2_ACCEPTANCE.md。

### V4.3
参见 docs/V4.3_ACCEPTANCE.md；新增一次性验证入口，仍需人工修复授权及离线交付。

## V4.4
SQLite 迁移演练：参见 docs/V4.4_ACCEPTANCE.md。仅离线副本验证。

## V4.5
本地固定 JSON 评测及历史：/api/v45；月度云端调用次数限制 UDF_MONTHLY_CLOUD_CALLS（默认600）。详见 docs/V4.5_ACCEPTANCE.md。

## V4.6
规则化测试经验提炼：见 docs/V4.6_CHANGELOG.md。

## V4.7 安全配置
参见 docs/V4.7_ACCEPTANCE.md。带密钥的旧模型配置需新增凭据绑定，云端需额外配置地址白名单。

## V4.8 中文工作台
访问 `/static/workbench.html`，新增项目创建、自动研发、代码验证、模型评测及经验提炼入口。参见 docs/V4.8_ACCEPTANCE.md。

## V4.9
Synthetic multi-project validation: see docs/V4.9_ACCEPTANCE.md and tests/test_v49.py. Not production business applications.

## V5.0 RC1（以本节及验收文档为准）
本版为本地开发候选版，不是生产稳定版。交付命令必须增加 `--confirm-offline`，该参数仅为人工确认，不是锁。支持受限新增普通源码文件，不支持删除、重命名或正式数据库迁移。旧版本说明保留作为历史记录。参见 docs/V5.0_ACCEPTANCE.md。

## V5.1
使用启动脚本或 `python -m app.serve`。离线中断检查 `python -m app.interruption`。详见 docs/V5.1_ACCEPTANCE.md。旧直接 uvicorn 入口不受运行锁保护。

## V5.2
修复证据与重新审查门禁，见 docs/V5.2_ACCEPTANCE.md。

## V5.3
联合版本检查点与独立恢复演练：见 docs/V5.3_ACCEPTANCE.md。

## V5.4
项目模型授权：见 docs/V5.4_ACCEPTANCE.md。

V5.5: see docs/V5.5_ACCEPTANCE.md for mandatory cloud budget configuration.

## V5.6
经验反馈 API 与人工复核建议，参见 docs/V5.6_ACCEPTANCE.md。

## V5.7
中文工作台新增研发总览、自动修复、经验反馈、恢复与交付指引。参见 docs/V5.7_ACCEPTANCE.md。

## V5.8
独立源码导出参见 docs/V5.8_ACCEPTANCE.md。

## V5.9
新增短时多项目并发测试，修复知识上下文字符预算。详见 docs/V5.9_ACCEPTANCE.md 与 V5.9_TEST_REPORT.md。长期稳定性尚未验收。

## V6.0 RC1（优先于历史启动说明）
使用 `安装并启动UDF.bat` 或 `scripts/start.ps1`，受管入口为 `python -m app.serve`。仅本机使用。中文工作台 `/static/workbench.html`，发布状态 `/api/v60/readiness`。详见 `docs/V6.0_ACCEPTANCE.md`。本版禁止作为生产就绪版本使用；发布状态是诊断信息而非强制全局门禁。

## V6.1
新增可信固定案例研发交付集成测试。详见 docs/V6.1_ACCEPTANCE.md 和 V6.1_TEST_REPORT.md。生产就绪仍为 false。

## V6.2
参见 docs/V6.2_ACCEPTANCE.md。新增修复后独立本地模型审查门禁，仍需人工审批。

## V6.3
新增本地岗位调度计划，见 docs/V6.3_ACCEPTANCE.md。仍为非生产就绪候选版。

## V6.4
项目岗位策略版本管理，详见 docs/V6.4_ACCEPTANCE.md。生产就绪仍为 false。

## V6.5
Managed workspace and backup path hardening. Existing directories are not adopted by new projects. Single-owner only; see docs/V6.5_ACCEPTANCE.md.

## V6.6
联合回退候选准备：参见 docs/V6.6_ACCEPTANCE.md。不会自动覆盖生产代码或数据库。

## V6.7 独立部署准备
参见 docs/V6.7_ACCEPTANCE.md。仅支持人工审核的标准库 Python 软件，Windows 实机待验收。

## V6.8
中文工作台新增研发策略、六岗位调度计划和独立本地 AI 审查入口。详见 docs/V6.8_ACCEPTANCE.md。

## V6.9
新增独立业务部署重复启动测试，见 docs/V6.9_ACCEPTANCE.md。

## V7.0 RC1
优先阅读 [中文安装与验收手册](docs/V7.0_ACCEPTANCE.md)。本版不是生产版。

## V7.1
参见 docs/V7.1_ACCEPTANCE.md，自动验证需显式授权，正式交付仍人工批准。

## V7.2
新增自动修复编排，参见 docs/V7.2_ACCEPTANCE.md。生产就绪仍为 false。

## V7.3
新增项目级混合模型推荐（仅预览），改进只读预算检查和测试监督程序。参见 docs/V7.3_ACCEPTANCE.md、docs/V7.3_CHANGELOG.md、docs/V7.3_TEST_REPORT.md。双击 `运行测试.bat` 使用独立批次测试，证据路径在终端显示。生产就绪仍为 false。

## V7.4
研发经验策略建议 API，详见 docs/V7.4_ACCEPTANCE.md。135 项分批测试通过，单进程全量测试超时仍待排查。

## V7.5 组件仓库基础版
本地管理 Python 单文件组件的固定版本、依赖和项目授权，支持审批后复用预览；不会自动执行或安装。入口为 `/docs` 下 `/api/v75/projects/{pid}/components`。参见 `docs/V7.5_ACCEPTANCE.md` 和 `docs/V7.5_CHANGELOG.md`。历史安装步骤继续适用；保留旧版本，先在独立目录验收，不直接覆盖运行中的实例。

## V7.6
新增云端文本外发安全检查，分批142项测试通过。详见 docs/V7.6_ACCEPTANCE.md 与测试报告。仍非生产正式版。

## V7.7
离线升级候选准备：参见 docs/V7.7_ACCEPTANCE.md。仅准备独立候选，不自动激活。

## V7.8
参见 docs/V7.8_ACCEPTANCE.md。重新安装依赖，默认办公优先，资源门禁仅影响后台调度。

## V7.9 综合联动验收
参见 docs/V7.9_ACCEPTANCE.md 和 V7.9_TEST_REPORT.md。147项分批通过，单次全量超时。仍非生产版本。

## V8.0 RC1 最新说明
版本 8.0.0-rc1。请优先阅读 docs/V8.0_ACCEPTANCE.md、V8.0_CHANGELOG.md、V8.0_TEST_REPORT.md（旧文档为历史记录）。保持 production_ready=false。

## V8.1 环境验收入口
安装并首次启动初始化后停止服务，双击 `运行环境验收.bat`，或使用 `scripts/acceptance_probe.py` 导出报告。详细命令、限制见 `docs/V8.1_ACCEPTANCE.md`。新版说明优先于历史文档。生产就绪保持 false。

## V8.2
本地模型六维基础评测见 docs/V8.2_ACCEPTANCE.md。仅显式授权运行，结果仅供参考。

## V8.3
新增代码影响分析预览，详见 docs/V8.3_ACCEPTANCE.md。仅供研发参考，不替代测试及审批。155项分批回归通过，仍非生产正式版。

## V8.4
多文件组件 API 与验收：docs/V8.4_ACCEPTANCE.md；保留旧组件 API。生产就绪仍为 false。

## V8.5 成员权限基础版
参见 docs/V8.5_ACCEPTANCE.md 和 V8.5_TEST_REPORT.md。旧接口仍仅管理员可用，新增成员仅可读明确授权的摘要。不得开放到网络或用于生产多租户。

## V8.6
策略配对实验见 docs/V8.6_ACCEPTANCE.md；只读建议，不自动启用策略。

## V8.7
离线升级恢复副本：见 docs/V8.7_ACCEPTANCE.md。仍非生产就绪。

## V8.8
中文工作台新增组件仓库、成员管理、策略实验和六维评测入口。详见 docs/V8.8_ACCEPTANCE.md。167 项分批测试通过；浏览器实际操作待验收。

## V8.9
新增独立合成 SQLite 稳定性探测，见 docs/V8.9_ACCEPTANCE.md。生产就绪仍为 false。

## V9.0 RC1 最新交付说明
以 `VERSION` 为版本来源。请在全新目录解压，参考 `docs/V9.0_ACCEPTANCE.md` 完成 Windows 安装及验收；历史版本文档仅供追溯。测试证据见 `docs/evidence_v90`。本版仅为发布候选，不应投入生产。

## V9.1
美国站家居 Listing AI 需求模板已接入访谈草案流程。详见 `docs/V9.1_ACCEPTANCE.md`。模板不是已完成的业务软件，也不代表官方规则已核实。生产就绪仍为 false。

## V9.2
独立 Listing 草案验证示例及使用限制见 docs/V9.2_ACCEPTANCE.md。

## V9.3
源码上下文授权及本地模型限制，详见 docs/V9.3_ACCEPTANCE.md。生产就绪仍为false。

## V9.4
最新隔离测试证据与修复审查绑定；旧审查需重新确认。详见 docs/V9.4_ACCEPTANCE.md、V9.4_CHANGELOG.md、V9.4_TEST_REPORT.md。

## V9.5
岗位效率诊断与验收：docs/V9.5_ACCEPTANCE.md。生产就绪仍为 false。

## V9.6
独立 SKU 库存分析示例见 `examples/sku_inventory`，使用说明见 `docs/V9.6_ACCEPTANCE.md`。新增 openpyxl 依赖；仍非生产就绪。


## V9.7
新增独立合成ERP订单验证样例，见 `docs/V9.7_ACCEPTANCE.md`。共享SQLite逻辑隔离不等于认证或店铺账号隔离。


## V9.8 中断草案恢复

参见 docs/V9.8_ACCEPTANCE.md；停止全部服务后使用 `python -m app.recover_draft` 预览并凭指纹批准恢复。仅恢复已提交草案，不重放不确定调用。

## V9.9
发布与部署共用受限 ZIP 验证器，193项分批回归通过。见 docs/V9.9_ACCEPTANCE.md。尚未生产就绪。

## V10.0 RC1
最新安装、示例运行与验收说明见 docs/V10.0_QUICKSTART_CN.md。候选版，不覆盖旧版数据，不用于生产。


## 实际问题整改：学习证据 L03/L04
此累计包基于 V10.0 RC1，版本号保持不变。详见 docs/ISSUE_LEDGER.md 和 docs/REMEDIATION_L03_L04_CN.md。204 项分批测试通过；真实环境待验收，生产就绪仍为 false。


### 学习分析整改02（保持 V10.0 RC1 基线）
新增本地模型失败假设及双知识语义比较接口。见 docs/LEARNING_ANALYSIS_02.md 与 docs/整改台账_学习分析02.md。未完成真实模型质量验收，不自动启用或关闭问题。


### 学习使用追踪整改03
版本号保持10.0.0-rc1。详见 `docs/学习使用整改03_验收.md` 与 `docs/整改台账_学习使用03.md`。累计214项分批测试通过；不代表生产就绪。

### 学习使用整改04
任务词汇相关性筛选与注入预算控制，详见 docs/学习使用整改04_验收.md；仍非语义检索或因果效果评估。


学习效果整改05：见 `docs/学习效果整改05_验收.md`。新增已批准知识的本地受控配对实验，固定客观题库；不代表真实模型或生产验收。


## 学习代码整改06
保持 V10.0 RC1 基线。新增受限代码规则配对评分与 Docker 入口修复，详见 `docs/学习代码整改06_验收.md`。真实模型/Docker/Windows 待验收，非生产就绪。


整改07：离线A/B候选工作区（不执行候选），见 `docs/整改07_独立对照工作区.md`。

### 运行器输出预算整改10
参见 docs/REMEDIATION_RUNNER_OUTPUT_10.md；配对执行审批需要重新预览。


配对中断恢复：见 docs/REMEDIATION_PAIRED_RECOVERY_11.md（仅新报告，模拟验证，完整回归未完成）。


多文件生成联动整改13：参见 `docs/REMEDIATION_PAIRED_GENERATION_13.md`。仍为10.0.0-rc1，非生产就绪。


整改15：见 docs/PAIRED_CYCLE_GUIDE.md。


## 整改16：统一修复命令入口
请见 [PAIRED_CYCLE_CONTROL_GUIDE.md](docs/PAIRED_CYCLE_CONTROL_GUIDE.md)。原 V10.0 RC1 版本号保持不变；真实模型、Docker、Windows 和完整软件交付仍待验收。


## 整改17：已有软件导入预检
见 docs/整改17_已有项目导入预检.md；中文工作台“导入项目检查”。只读预检，尚非正式项目导入。

### 整改19：已有软件正式登记
工作台“导入项目检查”新增获批登记与筛选源码基线查询/下载。源码保存在本地 SQLite（包括备份），不自动解压或执行。操作、边界与测试证据见 `docs/PROJECT_IMPORT_R19_GUIDE.md`。


## 整改20
导入项目待复核台账与部分研发入口门禁，参见 docs/整改20_项目整改台账.md。


## 整改21：导入项目问题复核
详见 `docs/整改21_项目问题复核.md`。301项回归验证通过；生产就绪仍为false。


整改22：导入项目静态架构诊断。操作及限制见 `docs/整改22_静态架构诊断.md`，生产就绪仍为 false。


整改23：架构诊断补充台账与现有问题复核联动，参见 docs/整改23_架构台账联动.md。


## 第23—25次累计衔接 R01
本目录以第24次源码为基线，纳入第25次候选安全与独立整改工作区模块。详细差异、API、限制及Windows试用步骤见 `docs/25_CUMULATIVE_INTEGRATION_R01.md`。本版本仍为试用候选，`production_ready=false`，不执行导入源码、不自动合并或部署。

## 累计整合25 R02
最新工作区事务、测试结果和旧数据库升级限制见 [R02说明](docs/R02_WORKSPACE_ATOMICITY.md)。仅新目录试用，不覆盖R01，不迁移生产数据。

## 累计整合25 R03
旧工作区显式离线迁移与回归复测，见 [R03 操作说明](docs/R03_LEGACY_WORKSPACE_MIGRATION.md)。仅在隔离副本试用，不能视作生产升级已验收。旧工作区原文件不会自动删除或归档，迁移后须核查再人工保留归档。

## R04 累计更新
见 [隔离测试授权意向](docs/R04_TEST_INTENT.md) 和 [整改台账](docs/R04_REMEDIATION_LEDGER.md)。当前仍不可执行导入代码。


## 累计整合 R05
一次性隔离测试授权领取（不执行）与主库/候选源码离线恢复副本，参见 [R05 操作说明](docs/R05_AUTHORIZATION_RECOVERY.md) 和 [R05 整改台账](docs/R05_REMEDIATION_LEDGER.md)。

## 累计整合 R06
受控 AI 修复草案离线交换（不自动调用模型），参见 [操作指南](docs/R06_REPAIR_DRAFT.md) 和 [整改台账](docs/R06_REMEDIATION_LEDGER.md)。

## 累计整合 R06E
本地模型与候选父版本、模型回执及迭代审批联动，见 [操作指南](docs/R06E_MODEL_ITERATION.md) 和 [整改台账](docs/R06E_REMEDIATION_LEDGER.md)。不运行候选代码，仍需人工审批。正式生产就绪为 false。

## 累计整合 R07
R05 领取与 R06E 候选版本联动的本机 Docker 试验执行器，默认关闭，网页不启动代码。见 [R07 操作与安全边界](docs/R07_ISOLATED_RUNNER.md) 和 [本轮整改台账](docs/R07_REMEDIATION_LEDGER.md)。真实 Docker/Windows 待验收，退出 0 不等同于正式验收。`production_ready=false`。

## 累计整合 R07B
执行结果固定诊断标签、授权及当前版本绑定的只读诊断报告、本机未确认容器只读排查。默认关闭排查 CLI，不自动清理、解锁、重试、调用模型或验收。见 [R07B 操作说明](docs/R07B_RUN_DIAGNOSTICS.md) 与 [整改台账](docs/R07B_REMEDIATION_LEDGER.md)。真实 Docker / Windows 待验收。

## 累计整合 R08
失败诊断与本地模型草案、版本链和审批联动，新增失败驱动专属预算及停止条件；人工批准每次调用与保存，不自动测试重试。见 [R08操作指南](docs/R08_FAILURE_REPAIR.md) 与 [整改台账](docs/R08_REMEDIATION_LEDGER.md)。

## 累计整合 R08B
按整改问题持久化暂停/恢复、旧授权失效与质量前置报告；不强制停止已启动的外部操作，不自动关闭或交付。见 [R08B 操作指南](docs/R08B_REMEDIATION_CONTROL.md) 和 [整改台账](docs/R08B_REMEDIATION_LEDGER.md)。本轮同版本517项分批测试通过，真实环境仍待验收。


## 累计整合 R08C
项目专属失败观察、人工审核、知识库来源复核、撤回及显式本地模型参考。详见 [操作指南](docs/R08C_REMEDIATION_LEARNING.md) 和 [整改台账](docs/R08C_REMEDIATION_LEDGER.md)。531项同版本分组测试通过；尚非真实模型或Docker验收。

## 累计整合 R09B
导入整改任务只读进度、源码文件可视化选择及逐行差异，见 [操作指南](docs/R09B_GUIDED_PROGRESS.md)、[35项历史缺口对照](docs/R09B_OPEN_ISSUES.md) 和 [整改台账](docs/R09B_REMEDIATION_LEDGER.md)。本轮553项同版本分组回归和9个离线Chromium DOM场景通过；真实HTTP、Windows、模型、容器和业务验收仍待。`production_ready=false`。

## 累计整合 R10C
新增独立本机停止请求、针对已验证运行容器的固定停止信号、镜像元数据预检及执行CLI运行锁；未知清理仍阻塞，未开放自动解锁或生产交付。见 [R10C操作指南](docs/R10C_RUN_STOP.md) 与 [整改台账](docs/R10C_REMEDIATION_LEDGER.md)。317项同版本分组测试通过，真实Docker/Windows待验收。

## 累计整合 R10E
普通新项目最新批准需求绑定的源码草案预览、人工确认、不可覆盖的候选ZIP及审计；不调用模型、不执行、不批准交付。见 [操作指南与验收缺口](docs/R10E_NEW_PROJECT_DRAFT.md) 和 [整改台账](docs/R10E_REMEDIATION_LEDGER.md)。生产就绪状态仍为 false。

## 累计整合 R11
普通新项目批准需求接入独立一次性本地模型调用、完整源码草案及回执绑定，复用 R10E 候选保存和 R06C 传输与额度。见 [操作指南](docs/R11_NEW_PROJECT_MODEL.md) 与 [整改台账](docs/R11_REMEDIATION_LEDGER.md)。真实模型和生产交付尚未验收，默认关闭。

## 累计整合 R11B
本地模型架构提案、人工冻结模块依赖与独占路径、分批生成持久化及合并回执绑定。复用 R11/R06C 模型授权及 R10E 候选保存。见 [操作指南](docs/R11B_MODULAR_GENERATION.md) 与 [整改台账](docs/R11B_REMEDIATION_LEDGER.md)。231/629 项同版本回归通过；真实模型及生产交付仍未验收。小型项目限制仍为24文件、64,000字节。


## R11C 跨模块检查及整改移交
静态集成线索与已保存候选绑定；人工批准后移交独立只读整改项目，复用现有台账、修复和验收门禁。详见 `docs/R11C_INTEGRATION_REVIEW.md`。不会自动执行或生产交付。

## R11D 累计候选版本链
人工审批将独立整改项目当前候选按文件合并回原项目的独立审查版本链，保留原始候选及历史版本。需当前静态证据，冲突拒绝；不自动执行、验收、回滚或生产交付。详见 `docs/R11D_REVISION_MERGE.md`。

## R11E 完整累计候选测试

当前累计审查版本可人工批准一次性本机隔离 pytest，复用 R07 容器安全策略及 R10C 身份核验停止机制。候选输出不可信，退出零不是独立验收。旧来源失效、未知执行及清理未确认时保持阻塞；没有自动解锁、自动整改或生产交付。详见 `docs/R11E_CUMULATIVE_TEST.md`。

## R12 统一研发操作引导

新增「统一研发」中文页面，读取当前需求、架构、模块、整改、累计版本及测试状态，提供岗位提示和下一步导航；常用操作通过原有接口准备预览并单独人工确认。不会后台调度、自动执行代码或批准交付。674项同版本分组回归通过，4个Chromium离线场景通过。详见 `docs/R12_DEVELOPMENT_FLOW.md`。


## R13B 冻结基线：35项专项整改02

仅整改 D01/D02/D04；不发布 R13C。见 docs/CLOSE35_BATCH02.md、docs/CLOSE35_LEDGER_02.md、docs/evidence_close35_02/report.json。全部35项仍开放，禁止生产交付。


## R13B 冻结基线专项整改03
仅D04测试监督及清理整改。详见 docs/CLOSE35_BATCH03.md 和 docs/CLOSE35_LEDGER_03.md；未开放生产。

### R13B 第05批 D01（历史数据库离线演练）

在全新测试目录使用 `python -m app.historical_rehearsal --help`，详细安全要求见 `docs/CLOSE35_BATCH05.md`。只对已停止写入的可信历史 UDF 数据库副本演练，不启动服务、不执行生产切换。历史库约束异常或报告未确认时保持阻断。35项整改仍开放。

### R13B 第06批 D02（离线代码/数据库成对切换演练）
`python -m app.recovery_switch --help`。详细操作及限制见 `docs/CLOSE35_BATCH06.md`。仅独立演练目录的指针选择，保留原版与原库，不自动执行候选、不切换正式服务、不证明业务兼容性。全部35项仍开放。


### R13B 第07批 S02（本机认证、撤权与恢复）
仅支持 IPv4 本机 `http://127.0.0.1:8000`（Host 也接受 `localhost:8000`），拒绝代理转发、非本机来源、其他 Host 和跨源请求。普通成员只有两个明确 GET 接口；管理员可轮换成员令牌。通过受支持的离线恢复命令恢复旧库时，候选副本中的全部历史成员被停用并记录审计；原始备份不修改。详见 `docs/CLOSE35_BATCH07.md`。不支持多人或公网部署；所有35项保持开放。
