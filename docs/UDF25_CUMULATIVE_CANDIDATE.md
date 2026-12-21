# UDF 25B-3 独立候选模块
基于25B-2实际源码，保留43项测试，新增14项；Linux Python 3.13.5 实测57项通过。不是第24版完整升级包。

解压到独立目录，双击 test_windows.cmd 或运行 `py -3.12 -m unittest -v`。无第三方依赖。Windows 尚未实测。

## 新增接口
`GuardedStore.execute(project, request_id, expected_head, action, **args)`：在同一个 BEGIN IMMEDIATE 事务中校验历史、检查项目链头、执行白名单操作、校验结果并保存重试回执。新项目链头为64个0。重复请求须使用同一个ID、原链头和完全相同参数；回执返回原操作后的链头，并非当前链头。调用者遇到过期链头需重新读取和人工核对，不能盲目重试。必须由可信认证层提供 actor；禁止将原 Store 写接口或 tx 直接暴露给前端。直接 Store 业务写方法也增加历史完整性前置检查，但不提供请求幂等保护。

`GuardedStore.backup(destination)`：SQLite 在线一致性副本，校验后以硬链接独占发布，已有目标不覆盖。目标文件系统不支持硬链接时会失败，不降级覆盖。`validate_backup(path, expected_heads=None)`：只读检查SQLite和项目证据链，可比对外部链头字典。恢复时仅打开独立副本，不能覆盖运行库。

## 边界
项目链头和回执不是签名；回执表及旧 audit 表尚不属于哈希链。完整删除历史表、重算链或整库回滚仍需要独立可信锚点与显式迁移机制防护。存储容量限制、断电/进程强杀、跨进程压力、锁超时恢复、旧库专门迁移测试尚未完成。现有迁移仅在首次创建历史表时建立基线；已有历史表缺失记录不会自动重建。备份只包含候选SQLite，不包含源码与正式UDF运行目录。身份验证、原工程集成、Windows验收和生产许可均未完成。

## 25B-3 安全补强（累计候选包）

保留原有57项测试，新增 test_process_recovery.py 中6项测试。使用 spawn 启动独立进程，每轮4个工作进程处理16个请求，验证同请求只执行一次、不同请求仅一个能基于旧链头成功。使用 os._exit(23) 模拟提交前及提交后的进程退出，核对事务、历史及重试回执。另验证 SQLite 原生锁冲突及异常退出后的备份副本恢复。修复 commands.py 中备份和只读校验连接未显式关闭的问题。

测试：`python -m unittest discover -v`，或双击 test_windows.cmd。本轮 Linux Python 3.13.5 实测63项全部通过；Windows 未执行。进程退出不等于物理断电，锁测试不等于业务层自动重试。第24版原工程未集成。可信外部链头、回执防篡改、版本迁移、容量限制及长期压力测试仍待完成。

## 数据库安全与存储保护（本轮）
新增 storage.py、test_storage.py。使用 StorageGuard 替代 GuardedStore 可限制历史证据字节数，并在证据写入前检测磁盘预留空间。默认 64 MiB / 128 MiB；不是完整数据库或文件系统配额。checkpoint(path,key) 与 verify_checkpoint(path,key,manifest) 用于离线认证检查点；必须由可信外部保管密钥（至少32随机字节）与最新检查点，不可在可被同一攻击者修改的位置保存。检查点只验证对应时刻，不是实时写入门禁。migrate_candidate(path) 只用于已备份的候选数据库副本，0→1 增加索引并记录 user_version，拒绝未知版本及不匹配的表集合。不要用于原 UDF 数据库。先停机再操作。尚未验证完整旧工程迁移、迁移中途故障注入、Windows、长时间运行、锁重试或可信检查点自动更新。本轮 Linux 环境 unittest 72 项通过。运行 python -m unittest discover -v 或 Windows 测试入口。

## 25B-3 最后一轮候选补强
`secured.SecuredCommands.execute(manifest, project, request_id, expected_head, action, **args)` 在同一 SQLite 写事务内验证外部检查点并生成后继检查点，返回 (result, successor)。调用方必须从独立可信存储读取 manifest，提交后持久化 successor；若提交后发布前崩溃，旧检查点将拒绝写入，需要人工核验恢复。不能自动签发新基线。原 Store 仍可直接调用，必须由正式集成层限制访问；本包不是身份认证边界。
`retry_locked` 仅重试 SQLite BUSY/LOCKED，调用方须保证操作可安全重放；底层每次锁等待仍可能达到10秒。`verified_backup` 核对外部检查点，不一致时抛错并保留待调查副本，不得用于恢复。迁移失败注入仅供测试。
正式集成要求：认证用户身份映射 actor、绑定项目权限、源码摘要由可信快照生成、测试证据由可信运行器提供、外部检查点独立持久化并串行发布；禁止直接对正式 UDF 库使用候选迁移。尚未验证长时间压力、真实磁盘耗尽、Windows 或第24版接口。

## 25B-4 工作区候选
新增 workspace.py 与 test_workspace.py，参阅《整改台账25B4工作区.md》。97项候选测试通过；未集成原工程。
