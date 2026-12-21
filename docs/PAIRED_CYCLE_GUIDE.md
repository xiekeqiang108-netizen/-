# 配对修复循环整改15
保持10.0.0-rc1。承接整改14。新增 app.paired_cycle，复用配对修复、工作区及执行模块。函数接口，尚无CLI/UI；仅可信管理员在停止服务、调度器及其他写入者后使用。调用者应持有全局协作运行锁；模块另持有会话目录锁。会话目录必须全新且与初始工作区分离。先按整改14指南核实业务包、项目授权、失败报告来源及模型服务。

## 使用
在已有 SessionLocal 会话中，args 为 paired_repair.preview(db,*args) 的原参数元组。先审阅该预览，再调用 paired_cycle.start(db,args,root,initial_approval,limit=3)。limit 仅允许1至3。使用 preview(db,root) 取得当前轮审批指纹；人工确认后 await next_draft(db,root,approval)。若状态 awaiting_retest，使用 preview_retest(db,root) 审阅完整新候选；人工批准后 retest(db,root,approval) 创建新工作区并调用原固定镜像运行器。仅 ready 状态可继续下一轮。reported_pass_not_verified、budget_exhausted、stopped 或不确定 attempting/retesting 状态均停止。每轮保留草案、候选、执行报告；不能用旧审批重复执行。state.tmp 存在时必须人工检查，不自动重放。原项目不修改，不自动发布。

## 验证与限制
新增4项测试，联合旧修复测试10项通过；实际创建工作区及保存记录，模型及Docker调用使用模拟。验证预算耗尽、审批不匹配、中断消费预算、草案篡改、两轮沿用新报告及报告成功停止。累计272项13批通过，XML身份核验成功；第3及10批所在工具调用超时，独立重跑通过。Python编译与JS语法检查通过。会话预算非全局限制，管理员仍可另建会话或调用旧入口；本地状态不是认证账本，无法防可信管理员篡改。初始报告仍需人工核实；不能保证全系统最新报告、真实模型权重或其他写入者行为。没有真实Docker、模型、Windows验收。候选退出0不构成独立验收，不支持无人值守自动循环、恢复不确定请求或通用评分。不关闭34项原问题；production_ready=false。
