# 第20轮解析入口预览
`app.parser_gateway.analyze_archive(raw)` 转发至现有 AST 索引；`locate_trusted(root, relative, line, column, trusted=True)` 使用独立 Python 进程调用可选 Jedi，默认10秒超时，最多30秒。仅供可信本地项目开发验证，不接入 Web 或不可信项目。独立进程不是沙箱，未限制内存、网络、子孙进程或环境变量访问；输出长度检查发生在收集之后。授权参数不是身份认证。禁止将结果视为运行时调用证明或执行授权。Windows及全量回归待验证。
专项测试14项通过（含新增5项），无新增默认依赖。
