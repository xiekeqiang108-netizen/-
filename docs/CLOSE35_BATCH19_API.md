# 第19轮 API兼容性核查
新增 scripts/check_api19.py，严格递归比较 OpenAPI 文档，仅允许一致的一对一组件引用重命名；检测悬空引用、结构变化、额外组件。用第18轮原包和本轮工程分别生成实际 OpenAPI，240条路径结构一致，原始 JSON 不完全一致。不能保证依赖模型名称的客户端兼容。运行 python scripts/check_api19.py before.json after.json。
专项13项通过（含新增6项），Node 14项通过，累计收集970项。此前 DBRestore 基线全量957项及6子测试通过，不是本包全量结果。Linux Python 3.13.5，Windows/Python3.12及35项生产验收仍开放。未增加依赖。
