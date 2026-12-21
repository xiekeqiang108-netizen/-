# 20-A 解析任务准入预览
新入口 app.parser_admission.locate_scheduled 与原有 locate_trusted 兼容分离。仅可信项目；复用 resources.admission 的 CPU、可用内存及磁盘检查，失败拒绝新任务。UDF_RESOURCE_MODE=office 默认单进程并发1、超时最多10秒；development 并发2、原入口超时最多30秒。Windows 单任务 CPU 10%、内存512MB 不变。拒绝后手动重试，不中断运行中的任务。并发仅在同一 Python 进程内有效；旧入口及 Web 尚未强制接入；不是安全沙箱。Windows 实机及全量回归待验收。
