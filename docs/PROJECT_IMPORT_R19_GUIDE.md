# 整改19：已有软件正式登记与只读源码基线

保持 VERSION 10.0.0-rc1，承接整改18。新增 app/project_import.py 和 imported_baselines_r19 表；原有 ZIP 预检不变。

## 操作
1. 在原工作台选择“导入项目检查”，选择已移除客户资料、数据库、密钥、缓存和虚拟环境的 ZIP。
2. 输入项目名称和唯一英文标识，点击“预览正式登记（仅审查基线）”。确认 selected_sha256、excluded_paths、report.findings、snapshot_sha256。预览不写数据库。
3. 审阅并明确批准后，服务重新读取同一个 ZIP、重新检查并比较审批指纹。变更文件、名称、标识或扫描结果需要重新审批。
4. 服务在同一 SQLite 事务登记 Project（import_review）、筛选源码 ZIP、计划及审计记录。数据库事务失败不留下半登记项目。不会在 projects 下解压或建立可执行目录，不安装依赖或执行源码。项目名称或标识冲突时拒绝。
5. 通过页面下载筛选基线，或刷新项目选择器后选择项目并点击“查询已登记项目基线”。读取时验证项目名/标识、计划及 ZIP 哈希、大小；不匹配拒绝。原 ZIP 由用户独立保管，数据库不保存原 ZIP 全部字节。

## API（已有 owner 身份验证，application/zip）
- POST /api/project-inspection/import-preview?name=...&slug=...
- POST /api/project-inspection/register?name=...&slug=...&approval=预览的approval_fingerprint
- GET /api/project-inspection/projects/{project_id}/baseline
- GET /api/project-inspection/projects/{project_id}/snapshot

## 范围与限制
静态扫描清单中排除所有跳过路径及检测到 POSSIBLE_SENSITIVE_CONTENT 的文件。只保存筛选后的源码/文本；未扫描内容及原始完整 ZIP 不保存；报告仍包含跳过路径和原始包哈希。原预检报告的“不持久化”限制指预检本身。扫描可能漏掉密钥、隐私和其他语言风险，不能代替人工审核。筛选快照使用 ZIP_STORED，可能大于25 MB上传上限；累计声明解压上限40 MB，不保证可重新上传。没有全局存储配额，多个项目会增加数据库及备份体积。源码及报告明文保存在本地数据库，备份也包含源码，须保护数据库与备份，不是物理多租户隔离或加密存储。项目状态 import_review 是标签，不是全平台执行权限门禁；尚未与旧接口、项目级模型授权、工作区、自动诊断或任务审批联动，不应通过旧入口对它直接安排研发。哈希不是数字签名，不能阻止管理员同时篡改所有本地数据。尚未生成正式整改任务、工作区和回退执行机制。

## 本轮验证
新增5项测试，导入/预检/欠账联合19/19通过，包括真实 HTTP API、ZIP 读取、SQLite 持久化、过滤、审批绑定、重复登记拒绝、未授权、篡改拒绝、注入写入失败后的事务回滚；导入代码未执行。累计295/295，14批退出0，XML身份及无失败/错误/跳过核验通过；成功批次耗时104.105秒。Python编译及JS语法检查通过。证据 docs/evidence_project_import/。未进行真实浏览器、Windows、真实模型、Docker、历史数据库迁移、断电恢复或完整源码执行验收。I01部分整改，不关闭35项问题，production_ready=false。
