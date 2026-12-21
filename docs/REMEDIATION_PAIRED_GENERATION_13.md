# 多文件生成联动整改13

基线：10.0.0-rc1，承接独立评分整改12。新增 `app/paired_generation.py`，将本地模型网关与已有配对工作区规格连接起来。只生成草案，不执行候选、不修改项目、不自动批准、不自动发布。保持 production_ready=false。

## 操作说明
先停止 UDF 服务、调度器及所有其他写入者。使用原有数据库中的项目、模型和已批准经验。管理员需明确核查发布包及待发送源码，确认它们属于当前项目并有权发送至所选本地模型服务。当前未实现发布包与数据库项目身份自动绑定；本地代理是否向外转发仍需核实。发布包应是原有 release 模块生成的业务项目发布包，不是 UDF 自身完整源码 ZIP。

准备 request.json，字段示例（ID 和文件名应替换成实际值）：

```json
{"project_id":1,"profile_id":1,"knowledge_id":1,"editable":["calc.py","helper.py"],"task":"修正订单净额及辅助计算"}
```

```powershell
python -m app.paired_generation preview base.zip request.json --package-sha256 <包SHA256> --confirm-offline
python -m app.paired_generation generate base.zip request.json --package-sha256 <包SHA256> --approve <预览指纹> --output C:\udf-evidence\generation-01 --confirm-offline
```

预览不调用模型。生成仅允许已明确选择的现有非测试 Python 文件，A/B 使用同一任务和源码，B 额外收到指定经验。两次调用均使用现有网关及授权。输入每组最多24000字符，经验最多3000字符，输出token上限2048；模型响应接收后的长度上限24000字符。生成前后核查基线、模型和经验状态；拒绝重复JSON键、未授权路径、非法语法、已知敏感内容。语法验证不是安全扫描。每组先保存 attempting 状态，异常停止，不自动重放。仅最终 report.json 状态为 draft_not_tested 时才使用 specification.json，人工复核候选及 workspace_preview 的指纹，再使用原 paired_workspace prepare；随后按原 paired_execution 的独立审批流程运行。若报告不完整或存在 report.tmp，停止并人工检查。CLI 使用协作运行锁；函数调用者须自行确保独占。指纹不是签名或一次性授权凭证。

## 验证及限制
新增6项专项测试，联合工作区测试12/12通过（3.58秒）；实际准备两文件候选工作区，模型响应为模拟。累计262项、13批退出0，XML身份核验通过，无失败或跳过。第2批首次工具调用超时后独立补测；第7、8批所在工具调用超时前均已保存核验记录。Python compileall、JS语法检查通过。没有真实模型、Docker、Windows或任意候选执行验收。不支持新增/删除/重命名文件；固定A先B后、单次配对，无因果归因；尚未将生成来源失效自动传播到离线候选审批及执行入口，必须人工重新核查；完整自动修复和通用可信评分仍未实现。现有敏感内容过滤非完整DLP；模型网关的HTTP响应仍可能在长度检查之前占用内存。原34项不关闭。
