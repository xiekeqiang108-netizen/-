# UDF 21-ABC · TRAE 开发助手

底座沿用 20-P 应用逻辑，21-A、B、C 集成在本地开发工具层。独立业务应用继续暂停。无需向外部服务发送源码，也无需新增模型或第三方分析服务。

## 第一次使用

1. 新目录解压，TRAE 打开直接包含 app、tests、handoff、START_21.bat 的 UDF_21ABC 目录。不要覆盖已有改动。需要 Windows Python 3.12 x64 与 py 启动器。先检查 .trae/rules/udf.md，确认内容可信后再启用项目规则。
2. 双击 START_21.bat，首次在可信、干净的工程输入 YES 保存对比起点。选择编号，如 6 对应 receipt。入口只建索引及计划，不执行测试，不修改业务源文件。独立打开 Web 底座仍用 TRIAL_20P.bat，安装步骤见 UDF_20P.md。
3. TRAE 新会话只需给当前问题、复现步骤、期望和第一条脱敏报错。若隐藏目录不能被引用，可让 TRAE 执行 plan 或粘贴其输出。只读场景使用 focus.py，不建立缓存。
4. 在编辑前指定预计修改文件，修改后再次执行 plan。处理同一任务时不要反复重建基线。完成测试、人工审查、Git 提交并确认没有无关差异后，才可重新执行 baseline --confirm。
5. 已在本机改过旧源码时，先用 Git 对比合入 handoff、.trae/rules/udf.md、START_21.bat、忽略规则与说明。不要直接替换本地工程或运行数据库。新版本不包含你的本地 Git 历史、运行数据及密码。

## 复制给 TRAE 的第一条指令

> 这是 UDF 通用软件开发底座。先读 .trae/rules/udf.md、handoff/NOW.md 和 handoff/MAP.md。执行 py -3.12 handoff/focus.py --check。仅定位，不改代码，不运行外部项目。基线已建立时，运行 py -3.12 handoff/udf21.py plan receipt --file app/udf25/new_project_model.py --budget 1800。核对生成端和校验端的源码字段，用 200 字说明调用关系、风险和验证方法。不要把全部报告或历史版本放进对话。

## 日常修复指令

> 本次只解决【现象】。复现【步骤】，预期【结果】，实际【首个脱敏错误】。先确定主题，执行 plan 并阅读必要函数。核实直接调用方，复现后最小修复，按授权执行建议专项，重算影响。高风险或发布前执行完整回归。更新 NOW.md，简述变更、证据、风险及下一步。不要擅自覆盖基线或登记经验。

## 21-A · 地图、索引和记忆

下面命令从工程根目录执行。未安装应用依赖也可使用 Python 标准库生成索引。

```bat
py -3.12 handoff/focus.py
py -3.12 handoff/udf21.py index
py -3.12 handoff/udf21.py find --symbol model_payload
py -3.12 handoff/udf21.py baseline --confirm
```

- 索引范围为本底座 app、scripts、tests、handoff、sandbox 及部分根目录脚本和依赖文件。每次读取范围内文件重新算哈希，只对改变内容重解析。普通 Python 用 AST，JavaScript 使用文本定位。不会索引客户项目目录或自动执行导入程序。旧项目请继续走底座的只读导入流程。
- 生成 .udf21/MAP.md 和 graph.json，符号及摘要元数据在 index.json。与 baseline.json 的差异独立于最近刷新。文件改名按删除加新增处理。每次刷新自动更新地图，没有常驻监听。
- handoff/NOW.md 由开发者或 TRAE 写短交接，.udf21/STATE.md 记录最近任务状态，memory.json 最多保留 100 条本地确认经验，按主题取最近两条，旧结论必须复核。检索、计划、测试和登记请依次执行，避免同一工作区并发写缓存。

## 21-B · 影响与测试

```bat
py -3.12 handoff/udf21.py plan receipt --file app/udf25/new_project_model.py
.venv\Scripts\python.exe handoff/udf21.py test receipt --file app/udf25/new_project_model.py --confirm
.venv\Scripts\python.exe handoff/udf21.py remember receipt --file app/udf25/new_project_model.py --note "生成与保存应使用相同的模型回执字段，检查防篡改测试" --confirm
```

- --file 使用项目相对路径和正斜杠，可重复。未提供时优先看基线差异，无差异时按主题映射。使用修改前后的反向依赖并集，impact.json 提供传播距离、上一跳、测试路径和扩大回归的原因。HTTP、动态导入、模板、数据库与配置的关联可能漏报；公共入口会扩大范围。覆盖异常为零表示没有记录到读取或解析错误，不表示掌握全部运行时调用。
- test 是显式授权执行可信项目中的测试，不是系统级沙箱。Python 使用启动本工具的解释器，前端需要 Node.js。根据主题映射与直接引用选测试，超过 24 个、路径异常或覆盖异常时需人工复核。高风险提示不自动启动完整回归。原底座审批、数据库、交付权限不由这个工具替代。
- remember 使用最近一次相同计划的专项通过记录，登记前核对源码、基线、测试和本地日志。它限制登记条件，不能证明说明文字一定正确。失败、改动后未复测、参数不同或日志变化时不登记。测试输出可能含私有信息。不要发送 .udf21 目录，忽略文件不构成访问控制。

## 21-C · 摘要和用量

```bat
py -3.12 handoff/udf21.py plan github --budget 1600
py -3.12 handoff/check21.py
```

.udf21/CONTEXT.md 是有上限的定位摘要，预算默认 2600 UTF-8 字节，可设 1024–12000。摘要不嵌入源码全文，超出预算会省略行。metrics.json 记录最近 100 次计划、测试和登记的耗时、索引复用量、影响规模与摘要字节数。工具不读取 TRAE 账户或账单，不等同真实 Token 数和节省比例。长会话先整理 NOW，再开新对话。调试时按需扩展相关源码，不为节省 Token 省略校验。

## 证据与限制

本次优先检索了 python-grimp/grimp 和 tarpas/pytest-testmon 备选，未下载或集成两者。现阶段复用原 project_graph、敏感模式、focus 主题、pytest 与 Node。无新第三方运行依赖。测试记录见 docs/evidence21。旧版历史报告仍属于旧版。

Windows 批处理、TRAE 实际规则加载和收费、真实模型、Docker、浏览器直连 GitHub 未实机验证。工具是针对 UDF 自身的开发助手，迁移到其它项目需适配目录、测试和主题表。

Linux 验证结果：原底座 Python 1,112 项、Node 28 项、独立助手 13 项通过。测试客户端有一项弃用警告。模型回执专项选择 4 个文件、37 项通过；GitHub 主题选择 3 个文件，Python 20 项和 Node 11 项通过，专项与全量存在重叠。独立副本改动一个文件后重新解析 1 个、复用 457 个，旧回执失效。故意引入失败测试后，经验登记被拒绝。两个主题的初始测试摘要分别为 1,285 和 1,051 个 UTF-8 字节。上述结果均为本次本地样本，不预测其他项目收益。
