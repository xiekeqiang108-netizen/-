# R13B 专项整改06：D02 代码与数据库成对恢复切换演练

基线：第05批完整工程。保持35项全部开放，production_ready=false，原关闭条件不变。不替换正式代码、库、服务配置或启动器，不自动启动任何候选代码。

## 改动
- `app/upgrade_recovery.py`：恢复校验由 quick_check 加强为 integrity_check，继续校验外键及残留 sidecar，拒绝硬链接库。
- `app/recovery_switch.py`：只接受已绑定的 upgrade/recovery 记录和恢复审批指纹，要求新目录及不重叠路径。生成两套独立副本 old/new，校验代码逐文件 SHA256、数据库 SHA256、SQLite user_version、schema 指纹及完整性。复制文件执行 fsync，POSIX 下同步目录；两套完整后才发布初始指针。
- `preview/switch`：一次审批绑定清单、源/目标及序号；协作锁内写入独占意向记录、再校验副本、同目录 os.replace 一次替换指针。切换前中断保留原指针并阻断重试，切换后读取实际指针和历史记录；不修改两套代码/库。`status` 返回实际选中的一对路径，不是生产启动指令。状态不完整时保留证据并人工检查，使用全新演练目录重新准备，勿删除或篡改意向记录。
- 12个新增测试：可信代码和真实 SQLite 往返、错误审批/重放、坏库、版本标记变更、指针替换前后注入异常、复制失败、缺少历史、WAL、硬链接、候选代码变化。

## 本地操作（只用独立、可信测试副本）
先停止 UDF 和所有相关写入者；完成第05批安装与旧库演练。用 `app.upgrade` 和 `app.upgrade_recovery` 的原有 plan/approve 命令准备已校验的升级目录和恢复目录；见 `docs/CLOSE35_BATCH02.md`，务必保存恢复时获得的完整审批指纹。以下变量为示例，请换成你自己的测试目录和真实输出值；不要使用生产目录，不要手动删除 SQLite WAL/SHM/journal。

```powershell
$py = '.\.venv\Scripts\python.exe'
$u = 'D:\UDF_TEST\upgrade'
$r = 'D:\UDF_TEST\recovery'
$w = 'D:\UDF_TEST\pair-rehearsal-01'
$ra = '替换为原恢复审批指纹'
& $py -m app.recovery_switch plan $w --upgrade $u --recovery $r --recovery-approval $ra --confirm-offline
# 阅读 plan，复制 approval 后再准备，不使用占位值。
$ma = '替换为上一步输出的 approval'
& $py -m app.recovery_switch prepare $w --upgrade $u --recovery $r --recovery-approval $ra --approve $ma --confirm-offline
& $py -m app.recovery_switch status $w --manifest $ma --confirm-offline
& $py -m app.recovery_switch preview $w --manifest $ma --target new --confirm-offline
$sa = '替换为本次 preview 输出的 approval'
& $py -m app.recovery_switch switch $w --manifest $ma --target new --approve $sa --confirm-offline
& $py -m app.recovery_switch status $w --manifest $ma --confirm-offline
& $py -m app.recovery_switch preview $w --manifest $ma --target old --confirm-offline
$sa = '替换为本次回退 preview 输出的 approval'
& $py -m app.recovery_switch switch $w --manifest $ma --target old --approve $sa --confirm-offline
```

正常序号0 old、1 new、2 old；检查 `pending_intent=false`、`production_modified=false`。若命令异常，先检查 status；如 pending_intent 或校验失败，停止操作，保留所有证据。新版本数据库来自升级准备快照，未自动迁移。若业务代码需要升级后的 schema，应先按 D01 在其他独立目录完成迁移和业务测试，不可将此指针演练作为兼容性证明。工具故意返回 `compatibility_verified=false`。不要执行未知候选，不要使用指针作为正式服务启动参数。

## 验证及限制
Linux/Python 3.13.5；首次10项测试9通过1失败（故障注入测试未接收关键字参数）；修订后17项通过；最终扩展至19项专项通过（12新增+7历史）。相邻组合中断，无完整XML，不计入；其后独立13项通过；共32项不重复通过，752项收集成功，未全量回归。测试使用合成可信业务脚本及实际 SQLite，非真实业务库。注入异常不是断电或真实进程强杀；Windows 10/Python 3.12、NTFS 持久性、实际业务兼容、正式运行服务切换和24小时稳定性未验。协作锁与哈希不阻止外部恶意篡改或不合作写入，指纹不是签名或用户身份验证；需本地可信操作者、目录权限和真正停止所有写者。独立副本含业务数据，不分享原库、备份、密钥或未脱敏记录。没有自动清理或继续不确定的切换。D02 保持开放。
