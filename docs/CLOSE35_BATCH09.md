# 第 09 批 · 跨项目隔离与审批

在独立目录测试，避免覆盖原部署。先备份数据库与项目目录。不要用旧程序打开新版本已写入的数据库。回退时同时恢复匹配的程序和数据。

- 全局知识草稿内部状态为 global_draft，API 仍返回 draft 并标记 global_scope。仅创建项目可列出和决定。批准后才共享，拒绝后保留在原项目。
- 旧版无项目归属的全局草稿保留在数据库，默认隐藏并禁止审批。建议升级前在旧环境核实来源、记录待处理内容。升级后确认归属再新建。已有修订链可能占用 previous_id，不能自动迁移，请勿直接改库。已批准的全局知识仍共享。
- 知识与变更请求通过带状态条件的更新处理竞争，决定与审计同事务提交。未覆盖其他审批接口。
- 公共工作区解析入口会检查导入基线及审查状态。即使有同名目录，也不能通过该入口提供模型源码。其他直接访问文件的路径仍需检查。
- 仅限本地单所有者，未验证多租户或 Windows 10。保留 35 项开放状态。

## Windows 验证

在解压后的工程目录、已安装依赖的测试环境中运行以下命令。

    python -m pytest -q tests/test_close35_09.py tests/test_v26.py tests/test_project_import.py

另用两个测试项目确认全局草稿审批前不可见、审批后可共享。保留原始测试输出。继续执行原有 Windows D04 检查。

## Linux 定向测试

首轮 60 通过、7 失败。修正通用序列化函数对质量证据的误判，增加旧草稿隔离及审计失败回滚测试后复测。未执行全套测试。

```text
python -m pytest -q tests/test_close35_0{8,9}.py tests/test_v{11,26,35,93}.py tests/test_project_import.py tests/test_import*.py tests/test_learning*.py tests/test_knowledge*.py
.....................................................................    [100%]
=============================== warnings summary ===============================
../../../../opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
69 passed, 1 warning in 10.07s

```
