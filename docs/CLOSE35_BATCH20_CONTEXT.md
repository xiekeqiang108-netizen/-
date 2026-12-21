# 20-B 上下文候选选择
`app.symbol_context.select_context(report,path,name,line,limit=40)` 复用符号影响报告，按距离优先返回最多 40 个调用位置（可配置 1–200），同时返回测试候选及截断信息。只返回元数据，不读取源码、不调用模型、不授权执行。名称候选可能误判或漏判，必须完整回归。尚未联动 Jedi、Web 或 Windows 验收。
专项测试：19 项通过；新增 5 项。无新增依赖。
