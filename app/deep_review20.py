"""Bounded subprocess adapter. Never imports modules from the supplied ZIP."""
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

RULES={
    'web_parse':('P1','JS/TS 语法树不完整','核对定位行与项目实际使用的语言版本、JSX 和编译配置。','用项目已锁定的编译器检查，并重新扫描。'),
    'py_tree_parse':('P1','Python 语法树不完整','检查缩进及目标解释器支持的语法。','使用目标 Python 版本复核并重新扫描。'),
    'clone_body':('P2','存在相同函数体','比较参数、闭包和副作用，确认业务一致后再提取公共逻辑。','分别测试原有调用点，比较返回值和异常。'),
    'long_function':('P2','函数体超过 80 行','按职责拆分，保留输入输出契约。','覆盖主要分支及异常路径，比较拆分前后结果。'),
    'dynamic_ref':('P2','动态导入目标无法静态确认','列出可能目标并检查打包规则。','在隔离环境验证各加载分支和缺失模块处理。'),
    'unresolved_ref':('P1','相对引用未在扫描范围内定位','核对路径大小写、生成文件、项目根目录及排除项。','核对构建配置并以完整源码重扫。'),
    'ambiguous_ref':('P2','相对引用存在多个候选文件','核对模块解析顺序，必要时明确引用路径。','确认实际编译目标并测试入口。'),
}
LIMIT=1000000


def invoke(files):
    payload=json.dumps(files,ensure_ascii=False).encode()
    command=[sys.executable,'-I',str(Path(__file__).with_name('review_worker20.py'))]
    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP','TMPDIR','SYSTEMDRIVE')}
    with tempfile.TemporaryDirectory(prefix='udf-static-') as temp:
        if os.name=='nt':
            from scripts.windows_job import run_windows
            with tempfile.TemporaryFile() as src,tempfile.TemporaryFile() as dst:
                src.write(payload)
                src.seek(0)
                status,_,clean,residual=run_windows(command,temp,env,dst,30,stdin=src,
                    memory_limit=768<<20,cpu_percent=50,output_limit=LIMIT)
                if status!='passed' or not clean or residual:
                    raise ValueError()
                dst.seek(0)
                raw=dst.read(LIMIT+1)
        else:
            raw=subprocess.run(command,cwd=temp,env=env,input=payload,stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,timeout=30,check=True).stdout
    if len(raw)>LIMIT:
        raise ValueError()
    return json.loads(raw)


def validate(result,n):
    def valid(i):
        return type(i) is int and 0<=i<n
    if not isinstance(result,dict) or set(result)!={'states','issues','edges','functions'}:
        raise ValueError()
    states=result['states']
    if not isinstance(states,list) or len(states)!=n or any(s not in ('ok','syntax','limit','partial') for s in states):
        raise ValueError()
    if type(result['functions']) is not int or not 0<=result['functions']<=1800000:
        raise ValueError()
    if len(result['edges'])>12000 or len(result['issues'])>3000:
        raise ValueError()
    for i,j in result['edges']:
        if not valid(i) or not valid(j) or i==j:
            raise ValueError()
    for code,i,line,peer,other in result['issues']:
        if code not in RULES or not valid(i) or type(line) is not int or not 1<=line<=512001:
            raise ValueError()
        if code=='clone_body':
            if not valid(peer) or type(other) is not int or not 1<=other<=512001:
                raise ValueError()
        elif peer is not None or other is not None:
            raise ValueError()


def enrich(files,graph,add,web):
    paths=[p for p,_ in files]
    states={p:'limit' for p in graph}
    functions=0
    try:
        if files:
            data=invoke(files)
            validate(data,len(files))
            states.update(zip(paths,data['states']))
            functions=data['functions']
            for p in paths:
                if Path(p).suffix.lower() in web and states[p] in ('ok','partial','syntax'):
                    graph[p].clear()
            for i,j in data['edges']:
                graph[paths[i]].add(paths[j])
            for code,i,line,peer,other in data['issues']:
                add(code,paths[i],line,[] if peer is None else [paths[peer]],other)
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,TypeError,RecursionError):
        states.update({p:'unavailable' for p in paths})
    return dict(engine='Tree-sitter',coverage=states,counts=dict(Counter(states.values())),
                functions=functions,partial=any(v!='ok' for v in states.values()))
