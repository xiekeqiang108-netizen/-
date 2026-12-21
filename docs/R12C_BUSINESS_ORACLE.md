# R12C 独立业务用例（试用）

## 与候选 pytest 的区别

本功能由所有者自行定义小型 Python CLI 的输入和已知正确输出，绑定当前批准需求并冻结。建议在生成源码前独立制定，不能用模型生成的测试结果倒推正确答案。仅适用于具有 `main.py` 的 R10E/R11C 新建、移交项目；已有 R11E 完整测试和整改门禁保持不变。不是独立测试岗位、通用业务验收或正式交付。

1. 在「访谈」中创建并批准普通项目需求。在「独立业务用例（R12C）」输入 JSON 数组（1—8 个用例），预览、核对、人工确认冻结。每个用例的编号和输入参数组合必须唯一。例如：

```json
[{"id":"case1","requirement":"输入 2 时，输出 3","args":["2"],"expected_output":"3\n"}]
```

`requirement` 是人工描述，不代表自动验证需求覆盖。`args` 最多 8 个可打印 ASCII 参数，每项最多128字符；不提供 shell、任意程序或标准输入。输出最多4096 UTF-8字节，换行、空格均精确比较。禁止真实订单、客户、密钥等敏感资料。方案正文保存在本地数据库，候选目录及模型请求不包含独立预期答案；本地管理员可查看方案，不能将此视为防管理员篡改机制。

2. 继续完成新建候选、移交、问题登记及累计版本核查。使用原 R11E 测试入口的本机可信镜像 ID，在独立用例区查询冻结方案，逐个预览和批准当前版本的测试。每次授权仍需人工确认并绑定完整版本、需求、来源、镜像、参数和冻结方案。与原 R11E 共享每需求40条授权上限、一次性授权、运行锁、停止和未确认清理阻塞；多条未执行授权须谨慎管理。
3. 在**独立测试机**关闭 Web 服务，按完整累计测试记录中的 PowerShell 命令运行。默认禁止，需明确设置 `UDF_ENABLE_R11E_LOCAL_RUNNER=1`。仅固定 `python -B -E -s /workspace/main.py` 加冻结参数，使用既有无网络、只读源码、非 root、限额容器策略；不自动拉镜像、不安装依赖。复用 `app.udf25.run_cumulative_cli`，命令格式见 R11E 指南。真实 Docker 本轮未验收，不要在含生产数据的办公电脑直接执行来源不明的程序。
4. 框架采集完整 Docker attach 合并流（stdout 与 stderr），计算原始字节 SHA-256 和长度；原始输出不落库。候选自己编写的 pytest 不作为此用例的评判者。只有确认退出码0、清理确认且完整流摘要匹配冻结预期时，该**单个用例**才为 pass；非零退出或完整输出不匹配为 fail；超时、输出超限、停止、清理不明、证据不全或状态失效为 inconclusive。注意 stdout/stderr 未分开，Docker attach 的附加输出也会影响匹配；应在实际 Docker 环境复核该行为。
5. 重新打开 Web，查询测试记录及独立用例比较。`oracle_result.outcome` 才是此用例结果，原 `state=exit_zero_unverified` 仅为执行状态。CLI 对独立用例只有 pass 返回0。比较以同一冻结方案、同一用例、同一镜像的历史不同版本为基础，当前版本状态发生变化时不能继续使用旧证据。每镜像列出 pass/fail/inconclusive/not_run，不能将多个镜像的局部结果相加认定通过。修复前应先运行当时有效版本，历史版本不允许绕过原授权门禁重跑。未测试不视为成功；改善/退化仅指该用例。现有 R12B 自动修复证据通道不接收此类结果，需人工定位和选择整改。

## API

`/api/v91/projects/{pid}/new-project-draft/{iid}/business-oracle`：GET 状态，POST `/preview` 和 `/freeze`；冻结确认提交相同 `cases`、`fingerprint`、`confirmed:true`。既有 `/cumulative-tests/preview` 可附 `oracle_case`，其余批准、撤销、CLI及停止流程不变。没有 HTTP 执行接口。

## 验收边界

本轮包含真实 API/SQLite、输出摘要与固定可信样例的本地子进程测试；容器为测试替身。真实 Docker、Ollama、Windows、浏览器实操、数据升级及长期运行待验收。独立用例仅对有限 CLI 输入/完整合并输出判定；不能检查 Web、Excel 文件、数据库副作用、性能、安全或所有业务场景，程序也可能硬编码正确答案。尚无自动生成独立业务测试、失败自动登记、成功经验入库或生产交付门禁放行。所有 `production_ready`、`acceptance_allowed`、`delivery_allowed` 和 `independent_business_verified` 仍为 false。
