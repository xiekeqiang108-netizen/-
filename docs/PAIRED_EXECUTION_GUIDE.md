# A/B 独立候选 Docker 执行（离线）

仅限管理员在可信本机使用。停止 UDF 和全部工作区写入者，先按 app.paired_workspace 预览、审批并准备工作区。不得运行未经安全审查的任意代码；Docker 不等于绝对安全沙箱。本轮未进行真实 Docker 验收。

1. 安装并启动 Docker Desktop 的 Linux 容器引擎，按既有 sandbox/Dockerfile 构建镜像，审查镜像及依赖。使用 `docker image inspect --format "{{.Id}}" udf-python-sandbox:3.12` 获取本地镜像 ID；需要完整 sha256:...，不要只用标签。确认 Docker 运行在可信本地引擎。
2. 从 UDF 根目录执行：

```
python -m app.paired_execution preview base.zip spec.json --package-sha256 PACKAGE_HASH --destination pair --approve WORKSPACE_HASH --image sha256:IMAGE_ID --confirm-offline
```

将占位符替换为实际值；检查打印的计划及执行指纹。另行人工批准后执行：

```
python -m app.paired_execution run base.zip spec.json --package-sha256 PACKAGE_HASH --destination pair --approve WORKSPACE_HASH --image sha256:IMAGE_ID --execution-approve EXECUTION_HASH --output pair-evidence-01 --confirm-offline
```

输出目录必须尚不存在，与工作区互不包含。运行不会修改候选或原始项目。A组正常退出1（报告测试失败）仍可执行B组；启动错误、超时、证据异常停止。输出 report.json 包含每组候选哈希、容器名及退出状态。`reported_pair_complete` 只表示两组都报告了退出0或1且前后文件核验通过；不代表真实测试覆盖充分或候选可信。不要用报告自动批准交付。中断的报告保持 running 或不完整，不可当成完成。人工检查 Docker 残留并仅清理报告中的对应容器，确认停止后使用新输出目录重新预览和运行，禁止覆盖旧证据。

注意：暂未提供可信外部评分、自动恢复、硬输出上限、自动修复、真实模型验证和 Windows 实机验证。必须继续保留 production_ready=false。
