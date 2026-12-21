# UDF 20-P 项目地图
Windows 目标环境为 Python 3.12 x64。FastAPI + SQLAlchemy + SQLite，浏览器原生 JS，无需前端构建。应用入口 app/serve.py，路由汇总 app/main.py。名称中的版本号是逐期增加的模块，不能直接删旧模块。

## 从需求到源码
1. TRIAL_20P.bat 在 trial20p 中试用；scripts/start.ps1 做预检和身份配置。app/db.py 按 UDF_RUNTIME_ROOT 选择库。默认入口可能指向另一库。不要在旧库试修复。
2. app/static/workbench.html 加载 guided_workbench.js、workbench.js、reuse20.js 等。workbench.js 内 api() 会补 /api 前缀。先搜按钮文案或接口片段，再读命中段落。
3. 访谈 app/interview.py 保存带指纹的需求版本。开源选型从浏览器访问 GitHub，经过公开关键词确认。app/selection20.py 写选型、审计和五项任务草案。任务拆解 app/task_plan20.py 预览依赖、校验审批再导入。需求换版不会撤销已导入待办。
4. app/starter20.py 通过已批准任务生成固定模板。app/udf25/new_project_draft.py 预览、批准保存和下载。模型草案、手工草案及冻结模块计划有独立路径。不要把模板演练视为通用代码生成。
5. app/udf25/development_flow.py 推导流程状态；cumulative_test.py 与 cumulative_repair.py 处理测试和累计修复。审阅、授权、执行、交付是不同动作。
6. 旧项目走 app/project_import.py 和 project_inspection.py。batch_review.py 处理分批扫描，deep_review20.py 用独立进程做静态分析。导入数据与网页内容均不可信。覆盖不足不能判定为已修复。
7. app/security.py、import_issues.py、audited_write.py、outbound_policy.py 分别涉及安全、只读限制、数据库审计和外发限制。修改跨模块协议要同时看生成端和校验端。数据库变更前查迁移及恢复机制。

## 如何验证
- 先运行 py -3.12 handoff/focus.py 查看主题，再用主题名取得定位清单。清单来自人工路由，函数位置从源码计算。若路径或符号失效，修正 handoff/topics.txt。JS 使用文本定位，不能代替调用分析。
- 在项目根目录使用 .venv 中的 Python。tests/conftest.py 提供临时运行目录。测试前确认依赖及解释器。只运行受信任测试。改动模板或模型时成对验证两条路径。
- 跨模块、数据库、授权或发版执行 .venv\Scripts\python.exe -m scripts.verify_combined，前端用 node --test tests/*.cjs，Windows 不展开通配符时列出具体文件。恢复另见 恢复专项验证.bat。长日志只提取失败用例及首个关键堆栈。
- 旧验收报告按需读取 docs/evidence20P/summary.json。打包前重新生成文件清单和测试证据，旧 SHA256SUMS.txt 仅用于未修改的交接包。

## 21-ABC 开发助手
本页为 20-P 所沿用的底座结构。21-ABC 另有独立开发工具层，无需启动 Web。START_21.bat → handoff/start21.py → udf21.py → index21.py 和 focus.py。复用 app/project_graph.py 的静态图汇总与 app/outbound_policy.py 的敏感词模式。工具不扫描或执行外部导入项目，正式业务审批及审计仍走原应用。缓存放在 .udf21，包含本地测试输出，不应分享或纳入 Git。
