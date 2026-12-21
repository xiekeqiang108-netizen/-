

# 整改24：已确认问题的整改任务规格及结构化工作流门禁（I01）

保持 VERSION 10.0.0-rc1。基于整改23新增 app/import_tasks.py、import_tasks_r24 表及 tests/test_import_tasks.py；修改 app/baseline.py、app/main.py、app/static/workbench.js。

## 操作
导入项目、登记台账并人工确认问题（指定优先级、理由和验收条件）后，选择“登记已确认问题的整改任务”，预览并批准登记，再点击“查询整改任务及有效状态”。API：GET /api/project-inspection/projects/{pid}/remediation-tasks/{issue_id}/preview；POST 同一路径去掉 /preview，提交 {"fingerprint":"审批指纹"}；GET /api/project-inspection/projects/{pid}/remediation-tasks 查询。任务绑定项目、基线、问题及最新复核指纹，SQLite BEGIN IMMEDIATE 下重新校验；每个复核版本最多一份任务。改判或再次复核后旧任务 current=false，历史保留。所有任务仅为已批准规格，execution_allowed=false、closed=false，不进入旧调度器。旧结构化工作流创建及共用 verify 函数新增导入项目门禁。

## 实际验证
新增3项测试，任务、复核、架构联合9/9通过。覆盖未确认拒绝、审批重放、跨项目、改判后旧任务失效、记录篡改、匿名访问及结构化工作流门禁。累计309/309，14批退出0，XML身份核验通过，无失败、错误或跳过；批次耗时合计128.184秒（最多3批并行）。Python编译和JS语法检查通过。证据 docs/evidence_import_tasks/。首次流式工具启动不支持；首次专项命令文件名错误未运行，随后修正并成功执行。

## 限制及下一步
任务仅登记规格，不分配员工、执行代码、关闭问题或创建独立工作区。未完成全平台权限审计、全局预算、完整并发验证；旧离线入口仍需审计。指纹不是数字签名，管理员同时篡改全部记录或删除历史仍有风险。未验证真实模型、Docker、Windows、浏览器及数据库升级。I01部分整改，原35项关闭0项，production_ready=false。下一步优先实现独立整改工作区及任务与执行授权的安全联动，保持原始导入项目禁止直接执行。
