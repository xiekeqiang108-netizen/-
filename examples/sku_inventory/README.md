# 离线 SKU 库存筛选样例（R10D）

本样例是既有 UDF 示例程序的独立运行副本，不是本次模型生成的新软件。仅处理人工提供或模拟的 JSON 库存观察，不抓取网页、不连接店铺、不自动创建商品。规则为一个颜色所有尺寸均明确有货才入选；缺货、缺失和冲突观察均不入选。

## Windows PowerShell（待实机验证）
在解压目录中打开 PowerShell，已安装 Python 3.12 后运行：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe inventory.py sample.json result.xlsx
```

输出为 `result.xlsx`，包含颜色筛选与库存明细两个工作表。原始样例 White 入选，Coffee、Gray 不入选。重复运行不会覆盖已有文件；请选择新的输出路径。无需启动 UDF。依赖安装需要可用的包源；程序自身不联网。当前只完成 Linux 环境中的独立运行验证。

此软件仅是研发验证样例，不是正式业务交付。不支持库存实时采集、数据库持久化或 Web 页面。
