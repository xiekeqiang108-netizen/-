"""TRAE companion for the trusted UDF checkout. No remote services."""
import argparse
from datetime import datetime, timezone
import json, os, re, subprocess, sys, time, xml.etree.ElementTree as ET
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(HERE))
from focus import TOPICS, focus
from index21 import graph, impact, refresh, fingerprint, scan, sha, dump, write, VERSION
from app.outbound_policy import PATTERNS
CACHE=ROOT/'.udf21'
RISK=re.compile(r'(^|/)(db|auth|security|policy|migration|schema|secret|docker|model_gateway|main|conftest|approval|outbound|audit|delivery|startup|runtime|requirements|path_guard|permission|backup|restore|credential|upgrade)|authorization|_policy|_guard|\.sql$|\.ps1$|\.bat$',re.I)

def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def read(name,default):
    p=CACHE/name
    return json.loads(p.read_text(encoding='utf8')) if p.exists() else default

def sources(topic):
    return [s.split(':')[0] for s in TOPICS[topic][1]]

def choose(files,previous,g,targets,topic,issues):
    diff={p for p in files.keys()|previous.keys() if files.get(p,{}).get('hash')!=previous.get(p,{}).get('hash')}
    seeds=set(targets)|diff
    if not seeds:seeds.update(sources(topic))
    unknown=seeds-(files.keys()|previous.keys())
    if unknown:raise ValueError('路径未索引 '+str(sorted(unknown)[:3]))
    dist,via=impact(graph(previous),g,seeds)
    related=[k for k in TOPICS if k==topic or set(sources(k))&seeds]
    chosen={'tests/'+n for k in related for n in TOPICS[k][2]}
    direct={p for p,d in dist.items() if d<=1 and p.startswith('tests/') and
            (Path(p).name.startswith('test_') or p.endswith('.cjs')) and p in files}
    chosen|=direct
    flags=[]
    if issues:flags.append('未解析文件')
    if any(RISK.search(p) for p in seeds):flags.append('关键路径')
    if seeds-previous.keys() or seeds-files.keys():flags.append('增删或改名')
    if len(dist)>40:flags.append('跨模块传播')
    if any(files.get(p,{}).get('coverage')!='imports' for p in seeds):flags.append('静态覆盖不完整')
    if any(not any(p in sources(k) for k in related) and not p.startswith('tests/') for p in seeds):flags.append('存在未映射改动')
    if not chosen or chosen-files.keys():flags.append('测试映射缺失')
    if len(chosen)>24:flags.append('专项过多')
    return dict(topic=topic,changed=sorted(diff),seeds=sorted(seeds),distance=dist,via=via,
                tests=sorted(chosen),full_reasons=flags,issues=issues,revision=fingerprint(files),
                baseline=fingerprint(previous),execution_approved=False)

def filtered(text):
    return any(p.search(text) for p in PATTERNS) or any(x in text.lower() for x in ('bearer ','-----begin','github_pat_'))

def packet(plan,budget,notes):
    key=plan['topic']
    lines=[]
    def add(line):
        if filtered(line):return
        if len(('\n'.join(lines+[line])+'\n').encode())<=budget:lines.append(line)
    add('UDF 21 · '+key+' · '+plan['revision'][:12])
    add('专项仅供初筛。'+('需完整回归：'+'、'.join(plan['full_reasons']) if plan['full_reasons'] else '发布前完整回归。'))
    add('实际变更 %d · 影响范围含起点 %d · 建议测试 %d · 详见 .udf21/impact.json'%(len(plan['changed']),len(plan['distance']),len(plan['tests'])))
    for line in focus(key).splitlines():
        if not line.startswith(('.venv','node --test')):add(line)
    for n in [n for n in reversed(notes) if n['topic']==key][:2]:
        add('历史专项记录（需重验） '+n['revision'][:10]+' '+n['note'])
    for t in plan['tests'][:8]:add('专项 '+t)
    for p in plan['changed'][:8]:add('改动 '+p)
    for p in sorted(plan['via'],key=lambda p:(plan['distance'][p],p))[:12]:
        add('引用 '+plan['via'][p]+' ← '+p)
    return '\n'.join(lines)+'\n'

def run_checks(plan,cache):
    tests=plan['tests']
    if not tests or len(tests)>24 or plan['issues']:raise ValueError('范围异常，请先查看影响报告并人工复核')
    commands=[]
    for suffix,cmd in [('.py',[sys.executable,'-m','pytest','-q','--tb=short']),('.cjs',['node','--test'])]:
        selected=[p for p in tests if p.endswith(suffix)]
        for p in selected:
            if not re.fullmatch(r'tests/[A-Za-z0-9_.-]+',p) or not (ROOT/p).is_file() or (ROOT/p).resolve()!=ROOT/p:
                raise ValueError('测试路径异常')
        if selected:commands.append(cmd+selected)
    if not commands or any(not t.endswith(('.py','.cjs')) for t in tests):raise ValueError('未知测试类型')
    ok=True
    xml=cache/'pytest.xml'
    xml.unlink(missing_ok=True)
    with (cache/'latest.log').open('wb') as log:
        for cmd in commands:
            try:
                env=os.environ.copy()
                env.pop('PYTEST_ADDOPTS',None)
                env.pop('NODE_OPTIONS',None)
                if cmd[0]==sys.executable:
                    cmd+=['--junitxml='+str(xml)]
                else:
                    cmd.insert(2,'--test-reporter=tap')
                log.flush()
                offset=log.tell()
                r=subprocess.run(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,timeout=300,env=env)
                log.flush()
                ok &= r.returncode==0
                if cmd[0]==sys.executable and r.returncode==0:
                    cases=ET.parse(xml).findall('.//testcase')
                    ok &= bool(cases) and all(all(c.find(k) is None for k in ('failure','error','skipped')) for c in cases)
                if cmd[0]=='node':
                    with (cache/'latest.log').open('rb') as f:
                        f.seek(offset)
                        output=f.read()
                    ok &= bool(re.search(rb'(?m)^# pass [1-9]',output)) and b'# skipped 0' in output and b'# todo 0' in output
            except (OSError,subprocess.TimeoutExpired) as exc:
                log.write(type(exc).__name__.encode())
                ok=False
    return ok

def main(a):
    if CACHE.is_symlink() or getattr(CACHE,'is_junction',lambda:False)():raise ValueError('缓存目录不可链接')
    CACHE.mkdir(exist_ok=True)
    if any(p.is_symlink() or not p.is_file() or p.stat().st_nlink!=1 for p in CACHE.iterdir()):raise ValueError('缓存目录内仅允许普通文件')
    start=time.monotonic()
    files,g,count,issues=refresh(ROOT,CACHE)
    rev=fingerprint(files)
    print(f"文件 {len(files)} · 重解析 {count} · 复用 {len(files)-count} · 异常 {len(issues)} · {rev[:12]}")
    if a.action=='find':
        if not a.symbol or not a.symbol.isidentifier():raise ValueError('请用 --symbol 指定函数名')
        matches=[(p,s,e) for p,v in files.items() for n,s,e in v['symbols'] if n==a.symbol]
        for p,s,e in matches[:20]:print(p,s,e)
        print('匹配总数',len(matches))
        return int(not matches)
    if a.action=='index':
        print('地图 .udf21/MAP.md，异常',issues[:5])
        return int(bool(issues))
    if a.action=='baseline':
        if not a.confirm or issues:raise ValueError('核对当前源码后加 --confirm；覆盖异常时不能建立基线')
        dump(CACHE/'baseline.json',dict(version=VERSION,files=files))
        print('已记录对比基线，不代表测试通过')
        return 0
    if not a.topic:raise ValueError('需要主题')
    baseline=read('baseline.json',{})
    if baseline.get('version')!=VERSION:raise ValueError('请先在未修改的可信工程执行 baseline --confirm')
    plan=choose(files,baseline['files'],g,a.file,a.topic,issues)
    if a.action in ('remember','test') and not set(sources(a.topic)) & set(plan['seeds']):
        if plan['changed'] and not a.file and all(p.startswith('tests/') for p in plan['changed']):
            plan=choose(files,baseline['files'],g,sources(a.topic),a.topic,issues)
        else:raise ValueError('主题与改动不匹配，用 --file 指明主题内目标文件')
    notes=read('memory.json',[])
    binding=sha(json.dumps(plan,sort_keys=True).encode())
    if a.action=='remember':
        r=read('receipt.json',{})
        log=CACHE/'latest.log'
        if not r.get('passed') or r.get('binding')!=binding or not log.exists() or sha(log.read_bytes())!=r['log_hash']:
            raise ValueError('需要当前版本、相同主题和相同 --file 的通过回执')
        if not a.confirm or not a.note or not 6<=len(a.note.strip())<=160 or filtered(a.note) or not a.note.isprintable():
            raise ValueError('请确认并提供 6–160 字脱敏单行说明')
        notes.append(dict(time=now(),topic=a.topic,revision=rev,note=a.note,tests=plan['tests'],binding=binding))
        dump(CACHE/'memory.json',notes[-100:])
    dump(CACHE/'impact.json',plan)
    text=packet(plan,a.budget,notes)
    write(CACHE/'CONTEXT.md',text)
    print(text,end='')
    stat=dict(time=now(),topic=a.topic,revision=rev,parsed=count,reused=len(files)-count,
              source_bytes=sum(r['size'] for r in files.values()),context_bytes=len(text.encode()),
              budget_bytes=a.budget,affected=len(plan['distance']),tests=len(plan['tests']),action=a.action)
    if a.action=='test':
        if not a.confirm:raise ValueError('仅在可信开发目录人工确认后加 --confirm 执行专项')
        dump(CACHE/'receipt.json',dict(passed=False))
        passed=run_checks(plan,CACHE)
        after,_,gaps=scan(ROOT,files)
        passed=passed and not gaps and fingerprint(after)==rev
        dump(CACHE/'receipt.json',dict(binding=binding,passed=passed,revision=rev,tests=plan['tests'],
                                          log_hash=sha((CACHE/'latest.log').read_bytes()),time=now()))
        stat['passed']=passed
        print('专项通过' if passed else '专项失败或源码变化','· 日志 .udf21/latest.log')
    stat['seconds']=round(time.monotonic()-start,3)
    dump(CACHE/'metrics.json',(read('metrics.json',[])+[stat])[-100:])
    status='尚未运行专项'
    last=read('receipt.json',{})
    if last.get('binding')==binding:
        status='本次专项通过' if last.get('passed') else '本次专项未通过'
    write(CACHE/'STATE.md','\n'.join(['# 最近任务 · '+a.topic,stat['time'],'源码 '+rev[:12],
        '相对基线变更 '+str(len(plan['changed']))+' 个文件',status,
        '仍需完整回归 '+('、'.join(plan['full_reasons']) or '发布前'),
        '下一步请结合 handoff/NOW.md 和当前源文件核实。'])+'\n')
    print('上下文 UTF-8 字节',stat['context_bytes'],'/',a.budget)
    return int(stat.get('passed') is False or bool(issues))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['index','find','baseline','plan','test','remember'])
    parser.add_argument('topic',nargs='?',choices=list(TOPICS))
    parser.add_argument('--file',action='append',default=[])
    parser.add_argument('--budget',type=int,default=2600)
    parser.add_argument('--symbol')
    parser.add_argument('--note')
    parser.add_argument('--confirm',action='store_true')
    args=parser.parse_args()
    if not 1024<=args.budget<=12000:parser.error('预算应为 1024–12000 UTF-8 字节')
    try:sys.exit(main(args))
    except (ValueError,KeyError,OSError) as e:sys.exit('未完成：'+str(e)[:200])
