# R05 一次性领取与离线恢复副本

## 一次性领取（不执行）
沿用管理员 owner 认证。在“整改工作区”中对已批准的候选版本，输入本地隔离镜像 ID（`sha256:` 加64位小写十六进制字符）。点击预览，人工核对策略再确认。镜像 ID 只校验格式，不证明本地存在或可信；R05 没有 Docker 调用。领取消耗原授权，不可重复领取；撤销或过期仍可查询历史。并发领取使用同一主库 `BEGIN IMMEDIATE`，唯一主键、审计和领取记录同事务。原 R04 授权表保留，启动时 `Base.metadata.create_all` 新增 `candidate_test_claims_r05`，不自动迁移外部历史数据库。

API（owner）：`POST /api/project-inspection/projects/{pid}/remediation-tasks/{issue}/workspace-authorization/{grant_id}/claim-preview`，JSON `{"image_id":"sha256:..."}`；`POST` 同一路径末尾改为 `claim`，JSON 另加 `fingerprint` 与 `confirmed:true`。预览不写入；确认绑定策略、任务、基线、源码和原审批指纹。旧列表增加 `claim` 字段及 `claimed_not_started` 状态。策略记录固定 pytest 参数、无网络、只读候选和根文件系统、非 root、CPU/内存/PID/临时空间及超时限制；这只是待未来执行器落实的约定。任何响应仍为 `execution_allowed=false`，没有凭据可用于启动代码。下一次必须重新确认和批准，不能重复领取旧授权。

## 离线成对备份与恢复演练（不是生产切换）
关闭 UDF 和其他写入进程；用当前工程的 Python 虚拟环境，在工程目录执行。必须先备份正式工程及数据。旧 R01 工作区库如存在，先走 R03 迁移流程。替换示例占位符，使用真实项目数字ID、问题指纹、候选版本指纹和新目录路径。

```powershell
python -m app.udf25.recovery_pair preview --project 1 --issue ISSUE_SHA256 --revision REVISION_SHA256 --confirm-offline
python -m app.udf25.recovery_pair create --project 1 --issue ISSUE_SHA256 --revision REVISION_SHA256 --destination D:\UDF-backup\pair01 --fingerprint PREVIEW_SHA256 --confirm-offline
python -m app.udf25.recovery_pair verify --source D:\UDF-backup\pair01 --fingerprint MANIFEST_SHA256 --confirm-offline
python -m app.udf25.recovery_pair restore --source D:\UDF-backup\pair01 --destination D:\UDF-backup\restore01 --fingerprint MANIFEST_SHA256 --confirm-offline
```
`create` 输出新的 manifest 指纹，需独立可信保存；与 preview 指纹不同。目录必须尚不存在且父目录已经存在。新目录包含 `review-copy.sqlite`、`candidate.zip`、`manifest.json`。通过主库写锁、SQLite backup API、quick_check、候选字节与数据库行对照及外部指纹核验，保存同一时点的候选/数据库。恢复不写原路径，不自动启动服务，不替换 `data/udf.db`。失败的部分目录不得使用，须人工检查并使用新目录重试。数据库副本含其他项目和可能的敏感数据，禁止外发，必须通过本地文件权限和受控存储保护；文件模式不能替代 Windows ACL。数据库大小上限128 MiB、候选 ZIP 上限8 MiB；不是完整UDF系统/项目目录/外部文件备份。不要将恢复副本当作运行数据库，否则可能恢复已失效授权，尚无全局防重放/正式联合切换机制。

## 尚未验证
真实人类独立认证、镜像来源、Docker限制的实际生效、运行中取消、执行器消费与结果证据、时钟回拨后的授权恢复、Windows ACL及浏览器、历史真实业务库/代码联合恢复和全量回归。原始导入项目仍禁止直接执行。恢复工具要求离线、受信任本地操作者及目录；哈希不是签名或防管理员同时篡改的机制。
