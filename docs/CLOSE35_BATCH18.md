# UDF 第 18 轮｜整体路线与 Windows 试用

本轮为累计测试版 close35-18，完整保留第 17 轮功能。保留旧程序、旧运行目录及离线备份。不要覆盖旧版，不要在新旧程序之间共用运行目录。首次验证不需要模型、API、Docker 或真实业务数据。

## 第一次验收

1. 关闭旧 UDF，安装 Python 3.12 x64（含 Python Launcher）和 Git。把新包解压到新的短路径，例如 D:\U18。在同时包含 app、scripts、验收18.bat 的目录打开 PowerShell。以下命令分段执行，任一步失败就停止，不要跳过。
2. 为试用创建全新目录，只对当前窗口生效。路径已存在时换一个新名字，不要删除原目录。首次安装依赖需要联网。

```powershell
$env:UDF_RUNTIME_ROOT = (New-Item -ItemType Directory -Path 'D:\U18Trial01' -ErrorAction Stop).FullName
$env:UDF_ENABLE_SCHEDULER = '0'
$env:UDF_R06C_ENABLE = '0'
$env:UDF_ENABLE_R07_LOCAL_RUNNER = '0'
powershell -NoProfile -File .\scripts\install.ps1
```

3. 安装完成后在同一窗口执行下列命令。也可以在安装后双击「验收18.bat」。脚本只执行依赖检查、指定测试和 Windows 测试进程清理探针，使用临时运行目录。探针会启动并清理专用测试进程。运行时请勿关闭窗口。

```powershell
.\验收18.bat
```

4. 看窗口的 Evidence 路径，打开 docs 下这次新建的 evidence18_ 开头目录中的 summary.json。退出码 0 且 diagnostic_passed 为 true，表示这组诊断通过。缺文件、非零退出或 false 都要保留现场。dependencies.log 查安装问题，tests.log 查测试错误，probe.log 和 probe/report.json 查残留进程。不要仅凭旧报告判断。需要反馈时优先提供 summary.json，其他日志先检查本机路径和敏感信息。
5. 通过后回到刚才设置运行目录的 PowerShell 窗口执行下列命令。若窗口已关闭，请先把 UDF_RUNTIME_ROOT 指回上面新建的试用目录，并重新关闭三个开关。

```powershell
.\启动UDF.bat
```

使用 owner 和自己设置的至少 32 位口令登录 http://127.0.0.1:8000 。在「导入项目检查」中依次用 examples 里的 Before、After 示例 ZIP 分批检查并保存 JSON，再进行「整改前后对比」。演示文件包含刻意设置的问题。记录版本号、是否能下载报告、停止服务并重启后能否登录。按 Ctrl+C 停止。失败时先停新服务，保留试用目录，旧版只使用其原来的目录和数据。

## 整体目标和验收里程碑

目标为个人使用的中文 Web 开发工作台。需求、项目、审批、日志、测试、版本与回退由底座共享。语言解析、业务规则和模型调用做成可选模块。以下轮次从第 17 轮结束时估算，第 18 轮已包含在内。轮次是预算，是否进入下一阶段由结果决定。

| 阶段 | 预计轮数 | 工作内容 | 放行条件 |
|---|---:|---|---|
| 本地试用 | 3–5 | 第18轮拆分读取模块和验收入口。第19轮核对实机证据、安装失败提示和审批依赖。随后验证迁移、恢复和办公资源占用 | 新装、重启、样例检查、备份恢复均在目标机复现，失败可以回旧版 |
| 项目理解 | 5–7 | Python 符号、接口、表、反向依赖、增量索引与测试推荐。JS/TS 先做样本验证 | 套图、广告、Listing 三个脱敏项目逐个核对。能定位已知变更，显示未扫描范围，增量与全量结果一致 |
| AI 辅助开发 | 5–8 | 需求拆解、模型切换、差异预览、预算上限、人工审批、隔离测试与回退 | 未审批不写入，旧审批不能用于新代码，异常中断可恢复，费用记录可查 |
| 项目适配 | 4–6 | 优先 Python、Web、API、图片工具，按实际需要扩展 JS/TS 和桌面程序 | 新项目与导入项目各完成一轮修改、测试和撤回，不影响其他项目 |
| 长期使用验收 | 3–5 | 三个项目回归、断网、磁盘不足、重启、升级和备份恢复演练 | 逐项保留证据，处理阻断项，记录残余风险和可恢复版本 |

当前 35 个生产问题仍列为开放。实机不足时可继续离线开发，但不得据此标记 Windows、真实模型或生产验收已通过。首选单任务，保留办公余量，先测现有 32 GB 内存和 16 GB 显存的实际峰值。付费模型、外发源码、写入原项目和新增常驻服务应分别确认范围与预算。

## 第 18 轮工程记录

拆分 repair_records、iteration_history 和 snapshot_records，原入口继续提供相同对象。未改变数据库表定义和审批语义。与第 17 轮比较，OpenAPI 的 240 个路径定义一致。仅统计 app/udf25 同包一级相对导入，含函数内导入，忽略自身引用和动态加载。三个操作模块 local_repair_model、iteration、primary_workspace 的直接引用分别从 9、9、15 降到 3、3、1。模块由 44 增至 47，依赖边从 176 增至 185，最大相互依赖组仍有 23 个模块。下一轮沿 router、remediation_control 与读写审批流程继续追踪。不能把引用减少解释成整体复杂度下降或运行提速。

## GitHub 选型记录

| 项目 | 仓库声明 | 本轮选择与后续条件 |
|---|---|---|
| [NetworkX](https://github.com/networkx/networkx) | BSD-3-Clause | 在独立测试目录使用 3.7 校对强连通分量。两版工程图和 100 组合成图一致。保留当前运行算法，无需为此增加用户依赖 |
| [py-tree-sitter](https://github.com/tree-sitter/py-tree-sitter) | MIT | JS/TS 深度解析候选。先核对语言包各自许可证、Windows 安装和对真实样例的覆盖增益 |
| [LibCST](https://github.com/Instagram/LibCST) | MIT | Python 结构化改写候选。先验证注释、换行与无关代码能否保留，审批前仅输出差异 |

本轮不捆绑上述第三方源码。图核对明细见 docs/CLOSE35_BATCH18_GRAPH.json。开发人员可在独立测试环境安装项目依赖及 networkx==3.7，在工程根目录运行 python -m scripts.compare_graph18 旧版工程根目录。以后每轮先核对已有实现，再记录候选仓库、版本、许可、兼容性、维护情况、样例效果、回退方式和最终决定。未核实的项目不自动进入运行依赖。

## 回归结果

Linux Python 3.12.16 全量 914 项通过，无跳过，耗时 146.159 秒。Starlette 测试客户端提示 1 条 httpx 弃用警告。验收相关 22 项包含在全量中。另有 Node 报告对比 10 项通过。逐项记录见 docs/CLOSE35_BATCH18_RESULTS.json。Windows 实机、Docker、真实模型、长期运行及用户数据库尚未验证。
