import json
import subprocess
import pytest
from app import batch_review as batch,deep_review20 as deep
from test_project_inspection import archive
from test_v20 import client


def run(items):
    return batch.inspect(archive(items),enhanced=True)


def test_mixed_web_dependencies():
    items=[('a.ts','import {\n sum\n} from "./b.js";\nexport const ui=import("./view");'),
           ('b.ts','export {ui} from "./a";'),
           ('view.tsx','export const View=()=> <p>ok</p>;'),
           ('lib.cjs','const {ui}=require("./a");'),
           ('stub.js','// import "./a"\nconst text=\'require("./a")\';')]
    d=run(items)
    assert d['deep']['counts']=={'ok':5}
    assert d['dependency_index']['edges']==[['a.ts','b.ts'],['a.ts','view.tsx'],['b.ts','a.ts'],['lib.cjs','a.ts']]
    cycle=next(x for x in d['tasks'] if x['code']=='cycle')
    assert cycle['dependents']==2 and cycle['related']==['b.ts']


@pytest.mark.parametrize('name,code',[('bad.ts','function broken(: {}'),('bad.jsx','const x=<span>'),('bad.mts','const n: = ;')])
def test_syntax(name,code):
    d=run([(name,code)])
    assert d['graph_partial'] and d['deep']['counts']=={'syntax':1}
    assert any(x['code']=='web_parse' and x['line']==1 for x in d['tasks'])


def test_clone_no_source_returned():
    body='\n    subtotal = price * quantity\n    withheld = subtotal * rate\n    adjustment = subtotal - withheld\n    return adjustment\n'
    d=run([('a.py','def one(price,quantity,rate):'+body),('b.py','\ndef two(price,quantity,rate):'+body)])
    t=next(x for x in d['tasks'] if x['code']=='clone_body')
    assert (t['path'],t['line'],t['related'],t['peer_line'])==('b.py',2,['a.py'],1)
    assert d['deep']['functions']==2 and 'withheld' not in json.dumps(d)


def test_multiline_js_clone():
    body='{\n const first=calculateTotal(input);\n const second=convertCurrency(first);\n const last=second-discount;\n return last;\n}'
    d=run([('x.js','function a(input)'+body+'\nfunction b(input)'+body)])
    assert sum(t['code']=='clone_body' for t in d['tasks'])==1


def test_ambiguous_and_missing():
    d=run([('x.ts','import "./y";import "./missing";import(somePath)'),
           ('y.js','export default 1;'),('y.ts','export default 2;')])
    assert d['graph_partial'] and d['local_edges']==0
    assert {'dynamic_ref','ambiguous_ref','unresolved_ref'}<={x['code'] for x in d['tasks']}


def test_exclusion_and_timeout(monkeypatch):
    def fail(files):
        assert files==[('good.js','let x;')]
        raise subprocess.TimeoutExpired('worker',1)
    monkeypatch.setattr(deep,'invoke',fail)
    d=run([('good.js','let x;'),('secret.py','pass'),('bad.ts','password="abcdefghijkl"'),('node_modules/x.js','oops')])
    assert d['deep']['counts']=={'unavailable':1} and d['graph_partial']
    assert d['priorities']['P0']==1


def test_malformed_worker_output(monkeypatch):
    monkeypatch.setattr(deep,'invoke',lambda files:dict(states=['ok'],functions=1,issues=[],edges=[[-1,0]]))
    assert run([('a.ts','let x;')])['deep']['counts']=={'unavailable':1}


def test_budget(monkeypatch):
    monkeypatch.setattr(deep,'invoke',lambda files:dict(states=['ok']*len(files),functions=0,issues=[],edges=[]))
    d=run([(f'f{i}.ts','let x;') for i in range(1002)])
    assert d['deep']['counts']=={'ok':1000,'limit':2} and d['graph_partial']


def test_endpoint_readonly(tmp_path):
    target=tmp_path/'output'
    raw=archive([('test.py',f'open({str(target)!r},"w").close()'),('fn.js','function demo(){return 1;}')])
    r=client.post('/api/project-inspection/batch-review?enhanced=true',content=raw,headers={'Content-Type':'application/zip'})
    assert r.status_code==200 and r.headers['cache-control']=='no-store'
    d=r.json()
    assert d['deep']['functions']==1 and not target.exists()
    assert d['ruleset']=='deep-20k' and not d['execution_allowed'] and not d['test_evidence']


def test_lazy_import_is_not_a_top_level_cycle():
    lazy=run([('a.py','def start():\n    import b'),('b.py','import a')])
    eager=run([('a.py','import b'),('b.py','import a')])
    assert [t['code'] for t in lazy['tasks'] if 'cycle' in t['code']]==['indirect_cycle']
    assert [t['code'] for t in eager['tasks'] if 'cycle' in t['code']]==['cycle']
