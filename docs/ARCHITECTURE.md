# UDF 架构说明

适用版本：UDF 21-ABC（build `UDF-R13B-21ABC-TRAE`，`production_ready=false`）。

## 入口与运行方式

- Web 底座：`app/serve.py` 是受支持的单进程入口。先检查 `UDF_OWNER_TOKEN`（至少 32 字符）→ 获取运行锁 `app/runtime_lock.py` → 检查 127.0.0.1:8000 → 检查待恢复项目/交付 → `backup_before_start()` 生成启动前数据库快照 → 导入 `app/main.py` 的 FastAPI 应用。
- 前端：`app/static/workbench.html`、`workbench.js`、`guided_workbench.js`、`reuse20.js`、`review_compare.js`、`project_impact.js`，浏览器原生 JS，无需前端构建；`/api/*` 由 FastAPI 路由提供。
- 21-ABC 开发助手层：`START_21.bat` → `handoff/start21.py` → `handoff/udf21.py`（index/find/baseline/plan/test/remember）→ `handoff/index21.py`、`handoff/focus.py`、`handoff/check21.py`。缓存位于 `.udf21/`（本地索引、基线、摘要、指标、测试日志），不扫描或执行外部导入项目，仅用 Python 标准库与底座已有 `app/project_graph.py`、`app/outbound_policy.py`，无新增第三方运行依赖。
- 试用入口：`TRIAL_20P.bat` 使用 `UDF_RUNTIME_ROOT=<工程>/trial20p`；`scripts/install.ps1` 创建项目 `.venv` 并执行依赖检查；`scripts/start.ps1` 交互输入 owner 口令并启动。

## 后端模块（模块化单体，保留历史版本模块）

- 项目/需求/任务：`app/project_routes.py`、`app/project_writes.py`、`app/interview.py`、`app/selection20.py`、`app/task_plan20.py`、`app/starter20.py`、`app/business_templates.py`。
- 模型网关与模型中心：`app/model_gateway.py`、`app/outbound_policy.py`、`app/local_switch20.py`、`app/udf25/model_center.py`、`app/udf25/local_repair_model.py`、`app/udf25/new_project_model.py`。
- 旧项目导入与只读审查：`app/project_import.py`、`app/project_inspection.py`、`app/batch_review.py`、`app/deep_review20.py`、`app/review_worker20.py`、`app/import_issues.py`、`app/import_issue_review.py`、`app/import_tasks.py`、`app/import_architecture.py`。
- 符号索引、影响分析、上下文：`app/symbol_index.py`、`app/symbol_store.py`、`app/symbol_incremental.py`、`app/symbol_impact.py`、`app/symbol_context.py`、`app/symbol_workflow.py`、`app/symbol_web.py`、`app/impact.py`、`app/project_impact.py`、`app/code_context.py`。
- 知识、学习、策略与反馈：`app/knowledge.py`、`app/knowledge_records.py`、`app/knowledge_usage.py`、`app/learning.py`、`app/learning_extract.py`、`app/learning_analysis.py`、`app/feedback.py`、`app/strategy*.py`。
- 整改、累计测试、修复与验收：`app/udf25/development_flow.py`、`cumulative_test.py`、`cumulative_repair.py`、`independent_acceptance.py`、`business_acceptance.py`、`isolated_runner.py`、`docker_runner.py`、`paired_*.py`、`remediation_*.py`。
- 数据与安全：`app/db.py`、`app/models.py` 及各 `*_models.py`（共 89 张表）；`app/schema_guard.py`、`app/migrations.py`、`app/db_migration.py`；`app/security.py` 的 `OwnerBoundary` 只允许本机 127.0.0.1:8000 的 Basic owner 认证；`app/outbound_policy.py` 拦截凭据/邮箱外发；`app/path_guard.py`、`app/audited_write.py`、`app/runtime_lock.py`、`app/startup_preflight.py`、`app/project_recovery.py`、`app/delivery_recovery.py`、`app/recovery_switch.py`。
- 版本管理：`app/git_workspace.py`、`app/version_checkpoint.py`、`app/rollback.py`、`app/release.py`、`app/services.py:git_checkpoint`（项目目录内独立 Git 检查点，不自动推送）。

## 从需求到交付的门禁

创建项目 → 访谈并审批需求（`interview.py`）→ GitHub 公开检索与选型登记（浏览器侧 `reuse20.js`，后端 `selection20.py` 校验需求版本/仓库/SHA/许可证并生成任务草案）→ 任务草案预览、审批、导入（`task_plan20.py`）→ 固定模板/模块化草案生成（`starter20.py`、`udf25/new_project_*.py`）→ 独立测试与累计修复（`udf25/cumulative_*.py`）→ 静态/独立/业务验收材料 → 人工审批 → 版本检查点/交付；旧项目走只读导入、分批检查、问题台账、人工复核和研发禁用门禁。各动作分离，不自动执行导入代码、不自动安装或外发。

## 验证方式

```powershell
.\.venv\Scripts\python.exe -m pytest -q --tb=short
node --test tests\project_impact19.cjs tests\reuse20m.cjs tests\review_compare17.cjs tests\symbol_panel.cjs
.\.venv\Scripts\python.exe handoff\check21.py
py -3.12 handoff\focus.py --check
.\.venv\Scripts\python.exe -I scripts\core20p.py
.\.venv\Scripts\python.exe -m scripts.verify_combined
```

边界：单机本地开发底座，当前没有多用户认证、TLS/CSRF 防护、远程访问安全层或企业级审批身份验证；保持监听 127.0.0.1。真实模型、Docker、浏览器登录、历史库升级、长期运行和完整生产恢复尚未实机验收。
