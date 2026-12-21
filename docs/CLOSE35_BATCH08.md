# 第 08 批验证记录

基于第 07 批累计包，保留 VERSION。质量清单与源码上下文拒绝多硬链接、特殊文件及检测到的文件或目录替换。清单跳过忽略目录，不深入检查其内容。合法硬链接也会被拒绝，请在测试副本中使用独立文件。

Linux Python 3.12.16 定向验证，含 6 个新增用例。尚未运行全套测试。目录前后身份核对不能排除瞬间切换再恢复。知识授权、导入工程、审批并发复用仍需专项验证。35 项保持开放。

Windows 10 请解压到独立短路径，保留原工程和数据库。使用已安装项目依赖的虚拟环境，在项目根目录运行以下命令。

    python -m pytest -q tests/test_close35_08.py tests/test_v93.py

记录通过、失败和跳过数量。若目录链接测试跳过，需另行验证 Windows 目录联接。继续按 docs/R13B_WINDOWS_D04_ACCEPTANCE.md 完成进程树验收。

## Linux 执行记录

```text
python -m pytest -q tests/test_close35_08.py tests/test_v93.py tests/*workspace*.py tests/test_v{20,30,40,50}.py
..........................................                               [100%]
=============================== warnings summary ===============================
../../../../opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
42 passed, 1 warning in 4.31s

```
