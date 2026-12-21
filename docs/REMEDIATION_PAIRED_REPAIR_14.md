# 配对失败修复整改14
基线10.0.0-rc1，承接多文件生成整改13。新增 app.paired_repair，连接完整配对执行报告、现有模型网关和候选规格。一轮最多一次模型调用；不自动执行、覆盖原项目或发布。

## 操作
停止UDF、调度器及其他写入者，管理员核实业务发布包属于授权项目、模型为可信本地服务、完整报告真实来自刚完成的执行。仅支持 reported_pair_complete 且目标组 reported_fail/1。原执行报告的镜像、计划、工作区及两组候选指纹必须匹配当前内容。预览需原报告文件SHA256（PowerShell Get-FileHash -Algorithm SHA256），并核对它确实是期望的执行报告；指纹不是签名。使用 request.json：

```json
{"arm":"A","project_id":1,"profile_id":1,"knowledge_id":null,"task":"修正订单净额计算"}
```

替换实际ID、路径和指纹。A组禁止引用经验；B组可指定当前已授权知识。管理员须核对原实验条件，模块未自动继承生成阶段的知识来源。

```powershell
python -m app.paired_repair preview base.zip specification.json request.json --package-sha256 <包SHA256> --workspace <旧工作区> --workspace-approve <旧工作区指纹> --image <固定镜像ID> --report <执行report.json> --report-sha256 <报告SHA256> --confirm-offline
python -m app.paired_repair repair base.zip specification.json request.json --package-sha256 <包SHA256> --workspace <旧工作区> --workspace-approve <旧工作区指纹> --image <固定镜像ID> --report <执行report.json> --report-sha256 <报告SHA256> --approve <修复预览指纹> --output <全新修复目录> --confirm-offline
```

仅当新报告状态为 repair_draft_not_tested 且不存在 report.tmp 时，人工审查新 specification.json 及 workspace_preview，使用原 paired_workspace prepare 创建全新工作区，然后使用 paired_execution preview/run 获取独立执行审批并重新测试。旧报告及旧工作区保留。无实际代码变化、越权文件、证据/模型/知识变化时停止。只发送固定错误信号和允许修改的源码、任务及可选知识，不发送原始诊断输出；信号可能被候选伪造，只是待验证提示。语法校验不构成安全扫描。

## 验证及剩余限制
六项新增测试通过，包含实际创建修复工作区和受限订单函数七组独立评分（不导入候选模块）；模型、Docker调用为模拟。未自动触发重新测试，未实现多轮调度/全局重试预算、最新报告索引、来源自动继承或真实根因定位。单轮调用限制不防止管理员多次审批；不能证明报告来源或最新性，也不能防止所有并发篡改。必须由管理员核实来源、授权和独占访问。无真实模型、Docker、Windows或完整软件验收。34项问题保持原状态，production_ready=false。

累计268项、13批退出0，XML用例身份匹配，无失败或跳过；成功批次耗时112.722秒。第3批首次工具调用超时，独立补测通过。Python编译及JS语法检查通过。证据 docs/evidence_paired_repair/report.json。
