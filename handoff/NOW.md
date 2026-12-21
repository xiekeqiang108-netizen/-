# 当前交接 · UDF 21-ABC
目标：通用开发底座试用与 TRAE 联动，独立业务保持暂停。
长期规则 .trae/rules/udf.md。架构见 MAP.md。21 系列工具用法见根目录 UDF_21ABC.md。
本轮（2026-12-21 Windows 接管）：修复 NTFS ctime 误判、Git autocrlf 恢复校验、Jedi 子进程环境/JSON 通道、Windows ZIP 名称校验、staging 链接检查顺序；更新 DATABASE/ARCHITECTURE 并新增 docs/WINDOWS_TEST_REPORT_21ABC.md；新增依赖分层（requirements-runtime/features/dev）与 scripts/prepare_release.py 发布源码隔离脚本（试运行 230 文件/1.35MB，排除 .venv/tests/历史 docs/用户数据）。
验证（最终代码）：pytest 单进程全量 1111 passed / 2 skipped；node --test 28 passed；check21 13/13；focus OK 12；core20p offline_verified；D04 专项 12 passed + 探针 verified_for_probe（docs/evidence_windows_d04_20261221_111638）；真实 app.serve 冒烟 health 200、projects 200/未授权 401；startup_preflight --strict 通过（仅缺 docker 警告）；发布阶段 prepare_release 与 preflight/core20p 专项 17 passed，stage preflight/core20p 通过。
依赖：E 盘 `.venv` 复用 17 版旧 venv 并仅补装缺失 7 个包（tree-sitter*、jedi、parso、networkx）；requirements.txt 保持兼容完整清单，运行最小清单见 requirements-runtime.txt。
未验：真实模型/付费 API、Docker 容器、浏览器 UI 人工点检、历史业务库升级/恢复、长期运行、Windows 安装包/EXE；production_ready=false，D04 保持开放。
下一步：用 prepare_release.py 生成发布源码目录 → 按 R10A 做 Windows 真实 UI 全流程点验 → 经用户明确确认“打包”后再制作运行时绿色版/EXE。Git 基线 8288844 已推送 origin/main（https://github.com/xiekeqiang108-netizen/-.git），后续修改仍先测试并经确认后提交。
测试开关：TRIAL_20P.bat 设置 UDF_ALLOW_WEAK_OWNER_PASSWORD=1，可在本机测试输入短密码 123；默认 启动UDF.bat/start.ps1/app.security 仍强制 32 位。相关专项 37 passed；测试后应恢复为强密码或去掉该开关。
界面重设计：采用 shadcn/ui(MIT) 风格令牌的本地静态 CSS（app/static/udf-ui.css），重构 index.html 与 workbench.html；保留全部原 DOM ID/接口脚本，无 CDN/新依赖。静态相关测试 8 passed，Node 28 passed，内置浏览器已完成首页/工作台渲染与交互冒烟。
