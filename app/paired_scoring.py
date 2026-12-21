"""Offline independent scoring of a single restricted business-rule function.
Never imports or executes candidate modules; not whole-program acceptance.
"""
import ast
import hashlib
import json
from pathlib import Path
from . import paired_workspace as pair, code_experiment as rules
from .quality import digest

# Operator-owned suite, outside candidate workspace.
FIXTURE = {'names':['x','y'], 'tests':[[{'x':x,'y':y},x-y] for x,y in [(0,0),(3,1),(1,3),(1000,150),(0,1),(-1,2),(9999,9999)]]}


def score_source(data):
    rejected={'candidate_status':'rejected','test_passed':0,'test_total':len(FIXTURE['tests'])}
    if len(data)>4096: return rejected
    try:
        tree=ast.parse(data.decode('utf-8'))
        if len(tree.body)!=1 or type(tree.body[0]) is not ast.FunctionDef: return rejected
        fn=tree.body[0]; a=fn.args
        if (fn.name!='net' or fn.decorator_list or fn.returns or getattr(fn,'type_params',[]) or a.posonlyargs or a.kwonlyargs or a.vararg or a.kwarg or a.defaults or a.kw_defaults or [p.arg for p in a.args]!=['x','y'] or any(p.annotation for p in a.args) or len(fn.body)!=1 or type(fn.body[0]) is not ast.Return or fn.body[0].value is None): return rejected
        # Validate original AST before canonicalization; no executable code evaluation.
        expr=ast.unparse(fn.body[0].value)
        return rules.assess(json.dumps(expr),FIXTURE)
    except (ValueError,SyntaxError,UnicodeError,RecursionError,TypeError): return rejected


def score_pair(package, sha, spec, workspace, approval):
    pair.verify(package,sha,spec,workspace,approval)
    plan,payloads=pair.plan(package,sha,spec)
    if digest(plan)!=approval or any('calc.py' not in p for p in payloads.values()):
        raise ValueError('Approved calc.py required')
    result={'protocol':'restricted-net-score-v1','workspace_approval':approval,'fixture_sha256':digest(FIXTURE), 'scorer_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'interpreter_sha256':hashlib.sha256(Path(rules.__file__).read_bytes()).hexdigest(),'arms':{},'whole_program_verified':False,'production_ready':False}
    for arm in ('A','B'):
        # Score the exact approved bytes, not a mutable candidate runtime or its output.
        data=payloads[arm]['calc.py']
        result['arms'][arm]={**score_source(data),'source_sha256':hashlib.sha256(data).hexdigest(),'candidate_fingerprint':digest(plan['candidates'][arm])}
    pair.verify(package,sha,spec,workspace,approval)
    return result
