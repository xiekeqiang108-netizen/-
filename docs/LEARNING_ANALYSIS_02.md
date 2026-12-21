# 学习分析整改02（L01、L02）

基于学习证据整改01；VERSION保持10.0.0-rc1。新增app/learning_analysis.py，自动创建learning_analysis_integrity表。管理员专用API，现通过/docs操作。

## 操作
1. 先备份数据库；在独立环境启动。准备同项目已记录失败的测试。GET /api/learning-analysis/projects/{pid}/failures/{tid}/preview 获得fingerprint及固定信号。
2. POST 同路径的/analyze，JSON {"profile_id": 本地模型ID, "approved": true, "fingerprint": 预览指纹}。只能使用已授权的回环地址模型。每次显式发起一次请求。
3. GET /api/learning-analysis/projects/{pid}/reports 查看报告，current=false为旧证据或模型配置已变化，不能据此继续生成经验草案。
4. POST /api/learning-analysis/projects/{pid}/reports/{rid}/lesson-draft，JSON {"approved":true}，生成普通待审核经验草案，复用原有人工审核。草案只引用报告并要求复现，不自动写入模型推测。
5. 选择两条可见知识，GET /api/learning-analysis/projects/{pid}/compare/{a}/{b}/preview，POST /api/learning-analysis/projects/{pid}/compare/{a}/{b}，请求同第2步。返回语义复核建议，人工确认适用条件。

## 验收和限制
- 检查未授权请求、跨项目记录、远程模型、敏感文本和失效证据均拒绝；分析过程中证据变更后不持久化结论。
- 失败分析仅发送预定义标签，不提供完整堆栈及文件定位；未知根因必须保持未证实。语义比较发送所选知识全文给显式授权的本地模型，基础规则不能识别所有敏感数据；回环服务可能转发数据。不要使用未核验的模型服务。
- 模型输出有结构与证据标签检查，但无法保证自由文本事实正确。现有知识审批不会自动强制使用对比结果。历史报告保留，来源变化标记失效。没有全库扫描、自动修复、自动知识批准或实际模型验证。
- 测试使用模拟模型响应；开发环境Linux/Python3.13.5，非Windows实机。211项分批回归通过，详见evidence_learning_analysis/report.json。生产就绪仍false。
