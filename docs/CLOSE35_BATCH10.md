# 第 10 批 · 模型配置、离线命令和 AI 成果审批

请在单独目录测试，保留原工程和数据库备份。延续第 09 批的旧草稿隔离规则。原 35 项继续开放。仅限本地单所有者测试。

## 变化及边界

- 模型配置页面的 API Key 环境变量字段只填变量名，如 OPENAI_API_KEY。本地免密模型可留空。不在名称、模型名、服务地址等字段中粘贴凭据。拒绝带用户信息、查询参数、片段或非法端口的地址。远程服务须用 HTTPS。
- 模型配置保存、列表、推荐与调用会检查常见密钥格式和已登记凭据。旧的不合规配置将从列表和推荐中隐藏，仍保留在数据库。绑定配置 JSON 无效也可能导致配置不可见。请在原环境核对配置，若曾误存真实密钥，先在服务商处撤销并更换。没有自动清理历史记录。
- 模型网关拒绝不存在的项目编号，检查本地请求文本和本地、远程模型回复。规则可能误判代码示例，也无法识别任意未知、拆分、编码或过短的密钥。仅验证模拟调用，未连接真实模型。
- 按项目 ID 运行的离线初始化和发布使用同一工作区检查。初始化写文件前检查现有文件。未涵盖全部独立脚本或直接路径调用。
- AI 成果决定与审计同事务提交，竞争时仅一次生效。取消模拟模型请求后释放锁并记录失败，未模拟进程强杀、断电或多机并发。

## Windows 10 验证

在独立测试目录解压，进入含 app 和 tests 的目录，使用已安装依赖的虚拟环境运行下列命令。

    python -m pytest -q tests/test_close35_10.py tests/test_close35_09.py tests/test_v15.py tests/test_v76.py

检查失败与跳过数量。仅用虚构凭据、样例项目测试。另按 docs/R13B_WINDOWS_D04_ACCEPTANCE.md 完成 Windows 进程树验收。不要在真实生产库直接验证。

## Linux 定向回归记录

以下为 Bash 命令及结果，未运行全套测试。警告来自测试客户端的依赖兼容提示。

```text
python -m pytest -q tests/test_close35_*.py tests/test_v{15,20,27,42,45,47,54,76,93}.py tests/test_project_{inspection,import}.py tests/test_import_issues.py tests/test_udf25_r{06c,10b}.py
........................................................................ [ 47%]
........................................................................ [ 95%]
.......                                                                  [100%]
=============================== warnings summary ===============================
../../../../../opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
151 passed, 1 warning in 25.13s

```
