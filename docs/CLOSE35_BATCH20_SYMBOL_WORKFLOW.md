# 20-D08 / 20-F01 本地分析联动
统一调用 app.symbol_workflow.analyze_project(raw, target={'path':'a.py','name':'f','line':1}, cache_db=..., project='p')。不提供缓存参数则直接解析。调用方必须验证项目访问权限和缓存路径。仅返回元数据，不执行源码，不发送模型请求。缓存淘汰移至每次扫描末尾，事务内临时记录可能超过上限。尚未接入 HTTP/Web；未完成 Windows 和全量回归。专项测试 17 passed。
