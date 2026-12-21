# 第19轮续：静态修改影响分析（阶段包）

基线：19_Partial，原清单全部校验通过。新增 app/project_impact.py 与只读命令行入口，不改变 API、数据库或审批机制。对依赖索引反向广度优先搜索，输出直接及间接影响路径、最短距离、测试候选和未知文件。循环依赖不会无限遍历。未知路径或不完整索引不表示安全；始终要求完整回归。未接入网页或自动执行。

在项目根目录打开 PowerShell，使用已安装的虚拟环境：

```powershell
.\.venv\Scripts\python.exe -m scripts.project_impact19 "D:\report.json" app/example.py
```

report.json 为导入项目检查导出的 JSON；路径必须与报告中的 nodes 一致。输出 JSON 到终端。不会修改原项目。可传入多个路径。测试候选仅按文件命名及静态引用判断，不是测试覆盖证据。

Linux Python 3.13.5 专项16项通过，其中新增7项，NetworkX 3.6.1 对100组合成图独立核对通过。未新增运行依赖。Windows、Tree-sitter、LibCST、GPU动态调度、数据库真实恢复及35项正式验收仍待完成。不要覆盖已有数据库。
