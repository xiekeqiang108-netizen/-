# 配对运行中断恢复整改11
基线 10.0.0-rc1，承接整改10。不自动恢复任务，不自动判定通过。

## 操作
停止 UDF 及所有工作区、报告和 Docker 写入者，确保连接原来同一个 Docker 守护进程。仅适用本整改之后启动的配对任务。管理员在项目根目录执行：

```powershell
python -m app.paired_recovery preview C:\udf-evidence\report.json A --confirm-offline
python -m app.paired_recovery recover C:\udf-evidence\report.json A --confirm-offline --approve <预览fingerprint> --journal C:\udf-evidence\recovery-A.jsonl
```

检查预览中的报告、组别、镜像、完整容器ID及随机标签后才审批。恢复前保存新日志，重新查询身份，按完整ID删除；不修改原报告，不恢复测试或交付资格。删除返回0仅记录 removal_reported_success，不保证守护进程没有迟到创建其他容器。查询失败不等于容器不存在。旧无标签报告、完整配对、身份不匹配拒绝恢复。未确认、日志只有请求行或重复恢复时必须人工检查，不盲目重试。审批是本地指纹而非签名；要求可信本地管理员、独占访问及同一守护进程。仅覆盖离线配对运行，不覆盖原API任务，不是全局自动清理服务。

## 实测
新增4项测试，联合专项13项通过（7.81秒）。通过模拟 KeyboardInterrupt 保留实际报告，Docker 查询及删除使用测试替代。累计收集250项；回归前两批67项通过、退出0及XML身份核验；第三批所在工具调用超时，无完整证据，不计入通过。其余未完成，见 docs/evidence_paired_recovery/full。Python compileall及JS语法检查通过。没有Docker、真实模型或Windows实机验收。独立可信评分仍未实现；34项问题不关闭，production_ready=false。
