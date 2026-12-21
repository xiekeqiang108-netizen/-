# UDF 数据库设计与迁移说明

适用版本：UDF 21-ABC（build `UDF-R13B-21ABC-TRAE`）。SQLite + SQLAlchemy 2，不依赖外部数据库服务。

## 位置与初始化

- 数据库路径：`<UDF_RUNTIME_ROOT>/data/udf.db`。`app/db.py` 在导入时读取 `UDF_RUNTIME_ROOT`，未设置时使用工程根目录；`TRIAL_20P.bat` 使用 `trial20p/` 独立运行目录。
- 启动时由 `app/schema_guard.py` 的 `initialize_schema()` 在单个 `BEGIN IMMEDIATE` 事务内完成：检查既有表结构与 `Base.metadata` 的类型亲和性、NOT NULL、主键一致性（`check_schema`）→ `metadata.create_all()` 创建缺失表 → `app/migrations.py` 的 `run_forward_migrations()` 补充旧 `tasks` 表的 `module_id`、`priority` 列 → 再次严格校验 → `PRAGMA quick_check` 与 `PRAGMA foreign_key_check`。不兼容的旧库 fail-closed，不自动修复、不删除原始数据。
- `app/startup_preflight.py` 的 `backup_before_start()` 在导入应用前用 SQLite Online Backup API 生成 `backups/prestart-*/udf.db` 与 SHA-256 manifest，并确认源库在快照期间未变化。
- 离线迁移演练：`app/db_migration.py` 只允许 1–50 条“新增可空列”操作，在隔离副本上验证成功路径、失败回滚与快照恢复，不写源库。当前实现是最小向前兼容迁移，不是 Alembic，也未切换 PostgreSQL。

## 表结构（当前初始化共 89 张表）

按职责分组（表名即实际 `Base.metadata` 中的表名）：

- 基础项目数据：`projects`、`requirements`、`tasks`、`task_dependencies`、`decisions`、`audit_logs`、`ai_profiles`、`project_modules`、`project_settings`、`change_requests`。
- 资产、工作流与审批：`project_artifacts`、`workflow_runs`、`workflow_steps`、`agent_roles`、`execution_proposals`、`test_runs`、`repair_attempts`、`quality_evidence`、`acceptance_criteria`、`handoffs_v32`、`structured_runs_v32`、`proposal_bridge_v34`、`repair_flow_v72`、`repair_reviews_v52`、`validation_runs_v43`、`pipeline_v71`、`autoflow_v41`、`draft_checkpoints_v98`、`baseline_runs_v40`、`dispatch_v63`、`coordinator_queue`、`scheduler_v31`。
- 模型、预算与统计：`model_usage_v27`、`model_attempt_20i`、`budget_reservation_v55`、`model_capability_v36`、`cloud_probe_r10b`、`repair_model_attempts_r06c`、`repair_models_v62`、`step_metrics_v95`。
- 知识、学习与策略：`knowledge_v26`、`knowledge_usage_integrity`、`lessons_v35`、`learning_analysis_integrity`、`feedback_v56`、`strategies_v64`、`active_strategy_v64`、`applied_strategy_v64`、`strategy_origins_integrity`、`experiments_v86`、`evaluation_v45`、`benchmark_v82`。
- 导入与只读检查：`imported_baselines_r19`、`import_issue_ledgers_r20`、`import_issue_reviews_r21`、`import_tasks_r24`、`architecture_issue_ledgers_r23`、`source_grants_v93`。
- 需求访谈、模块生成、整改与验收：`interviews_v33`、新建项目/批次表（`new_project_snapshot_r10e`、`new_project_model_r11`、`new_project_module_plan_r11b`、`new_project_batch_r11b`、`new_project_handoff_r11c`、`new_project_revision_r11d`、`new_project_test_r11e`、`new_project_business_oracle_r12c`、`new_project_review_experience_r12d`、`new_project_review_knowledge_r12e`）、`candidate_workspace_r25`、`candidate_test_intents_r04`、`candidate_test_claims_r05`、`candidate_runs_r07`、`candidate_stop_r10c`、`repair_iteration_chain_r06d`、`remediation_control_r08b`、`remediation_observations_r08c`、`acceptance_plan_r08d`、`acceptance_static_r08d`、`acceptance_verdicts`、`business_acceptance_r08e`、`ai_reviews_v62`。
- 组件、成员与安全边界：`components_v75`、`component_grants_v75`、`component_packages_v84`、`package_grants_v84`、`members_v85`、`memberships_v85`。

## 备份、恢复与风险

- `app/services.py`：`create_backup()` 使用 SQLite Online Backup 并校验 `quick_check`/外键；`restore_backup()` 先校验备份、生成 `pre_restore_*.db` 安全副本，恢复后禁用恢复库中的成员凭据并写入审计。
- 独立恢复/切换与配对恢复见 `app/project_recovery.py`、`app/delivery_recovery.py`、`app/recovery_switch.py`、`app/paired_recovery.py`、`app/udf25/recovery_pair.py`。
- 旧 `docs/DATABASE.md` 中“V1.0 未实现迁移”的表述已过时；当前仅完成最小向前兼容迁移与离线演练机制，真实历史业务库升级、Windows 实机恢复和长期运行仍属未验收项，`production_ready=false`。
