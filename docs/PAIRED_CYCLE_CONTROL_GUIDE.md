# 修复控制整改16：统一离线命令入口及状态一致性

基线保持 10.0.0-rc1，承接整改15。完善原 app.paired_cycle 而非建立新调度器。适用范围是已完成配对执行且某组报告失败的受控修复会话，不是完整 UDF 六岗位统一调度。

## 使用前提
可信管理员；先停止 UDF 服务、调度器和其他写入者；核实业务包、数据库项目授权、原报告来源、固定镜像和本地模型服务。工作区及报告来自整改09/13/14已批准的配对执行。以下是命令示例，不会自动执行。不要将真实密钥或客户资料写入请求。路径以运行命令的当前目录解析，推荐使用绝对路径；Windows JSON 路径可使用正斜杠。

准备 `cycle-request.json`（以下均为示例，替换所有路径、ID、指纹和任务）：

```json
{
  "package": "D:/UDF-work/base.zip",
  "package_sha256": "<原业务包SHA256>",
  "specification": "D:/UDF-work/specification.json",
  "workspace": "D:/UDF-work/initial-pair",
  "workspace_approve": "<原工作区审批指纹>",
  "image": "sha256:<64位镜像摘要>",
  "report": "D:/UDF-work/execution/report.json",
  "report_sha256": "<执行报告文件SHA256>",
  "arm": "A",
  "project_id": 1,
  "profile_id": 1,
  "knowledge_id": null,
  "task": "修正订单净额计算"
}
```

A组不允许经验引用，B组可选授权知识。会话目录必须全新，不能位于原工作区内部或其上级。所有命令均在解压安装后的 UDF 目录执行，使用已安装依赖的 Python 环境。PowerShell 示例：

```powershell
python -m app.paired_cycle preview-start D:/UDF-work/cycle01 --request cycle-request.json --limit 2 --confirm-offline
python -m app.paired_cycle start D:/UDF-work/cycle01 --request cycle-request.json --limit 2 --approve <本次启动预览fingerprint> --confirm-offline
python -m app.paired_cycle status D:/UDF-work/cycle01 --confirm-offline
python -m app.paired_cycle preview D:/UDF-work/cycle01 --confirm-offline
python -m app.paired_cycle draft D:/UDF-work/cycle01 --approve <本轮草案预览fingerprint> --confirm-offline
python -m app.paired_cycle preview-retest D:/UDF-work/cycle01 --confirm-offline
python -m app.paired_cycle retest D:/UDF-work/cycle01 --approve <本轮重测预览fingerprint> --confirm-offline
```

注意：尖括号为占位符，必须替换后执行。每次审批必须独立审阅本次预览。重测前检查 `round-XX/draft/specification.json` 实际代码，不能只看哈希。CLI 启动指纹包含会话路径、预算、请求和控制器源码；旧 Python 函数接口保持兼容，仍按整改15说明使用。命令入口持有全局协作锁；后续操作仍持有会话锁。查询不输出原始任务及源码，但 state.json 仍保存这些数据，需本地访问保护。

## 状态解释

| 状态 | 操作 |
|---|---|
| ready | 可预览下一轮 |
| awaiting_retest | 审核草案、预览重测 |
| attempting / retesting | 上次操作可能中断，人工检查，不可直接重放 |
| stopped / budget_exhausted | 停止，人工审查 |
| reported_pass_not_verified | 仅运行器报告通过，等待独立质量验收，不可直接交付 |

状态读取校验协议、次数范围、历史记录数量/轮次、轮次目录、未完成写入及部分状态约束。不一致时拒绝继续。保留原始记录，不删除目录或强制修改 state.json。状态查询不核验所有历史证据，也不自动恢复 Docker；真实容器残留按整改11操作。该校验不是防篡改认证，无法阻止拥有本机写权限的管理员同时修改全部记录、另建会话或调用旧接口。协作锁不约束外部非协作写入者。CLI 退出码0只代表对应命令成功，不代表软件通过验收。

## 验证范围
新增4项测试（含命令处理函数完整流程、启动预算变更拒绝、状态读取、回退次数与轮次目录不一致拒绝），原修复模块10项联合通过。测试中的模型和Docker均为模拟；真实文件与会话记录实际创建。没有真实 Windows、Docker、本地模型、GUI、全局任务去重、正式发布、通用评分或强制终止恢复验收。原34项问题不关闭，production_ready=false。

累计回归276/276，13批全部退出0，XML身份逐批复核通过，无失败/错误/跳过，成功批次总耗时103.111秒；监督器退出0，无超时重跑。Python 3.13.5 / pytest 9.0.2，Linux。Python编译、JavaScript语法检查通过。证据 docs/evidence_cycle_control/full/report.json 及同目录日志/XML；专项证据 docs/evidence_cycle_control/special.xml。
