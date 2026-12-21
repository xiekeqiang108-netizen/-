# 第19轮：数据库恢复演练
停止 UDF 及所有数据库写入程序，在项目根目录使用已安装的 Python 环境执行：

`python -m app.db_restore19 "D:\\备份\\database.db" --confirm-offline`

工具使用 SQLite 标准库备份 API，创建临时备份及恢复副本，检查完整性、外键、逻辑内容及源文件哈希。不会覆盖正式数据库，不保留临时副本。拒绝缺失文件、链接路径、硬链接及 WAL/SHM/journal 旁文件。运行锁只约束协作程序，必须人工停止其他写入者。逻辑摘要使用现有 iterdump 实现，不是所有 SQLite 扩展或超大数据库的通用证明。输出不含表记录，但摘要仍应按内部信息保管。

Linux Python 3.13.5 / pytest 9.0.2：43 项专项测试通过（新增7项）。非指定 Python 3.12 / pytest 8 环境；未完成全量及 Windows 实机验收。原35项保持开放。
