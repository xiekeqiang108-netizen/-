"""Tiny executable business-rule candidates. No eval/exec, imports, I/O or arbitrary Python.
The operator-controlled fixtures remain outside model prompts. Not a sandbox for general code.
"""
import ast
import json
from itertools import product
from .quality import digest

SUITE = 'bounded-python-rules-v1'
CASES = (
    ('code_title_rule', 'Repair the Python expression `nonblank and 0 < length < 68`. Return ONLY a JSON string containing a Python expression using the integer length and boolean nonblank. Valid iff nonblank and length is 1 through 68 inclusive. No function calls.',
     {'names':['length','nonblank'], 'baseline':'nonblank and 0 < length < 68',
      'tests':[[{'length':n,'nonblank':b},b and 1<=n<=68] for n,b in product([-1,0,1,2,35,67,68,69,100,10000],[False,True])]}),
    ('code_order_net', 'Repair the Python expression `gross - fee + refund`. Return ONLY a JSON string containing a Python integer expression using gross, fee and refund (integer minor currency units). Net amount is gross minus fees minus refunds. Negative net is allowed. No function calls.',
     {'names':['gross','fee','refund'], 'baseline':'gross - fee + refund',
      'tests':[[{'gross':g,'fee':f,'refund':r},g-f-r] for g,f,r in [(0,0,0),(1000,150,100),(2000,200,0),(1,0,1),(0,1,0),(100,150,100),(9999,0,9999),(10000,10000,10000),(10,0,3),(3,10,0)]]}),
)


def parse_candidate(raw, names):
    if not isinstance(raw,str) or len(raw)>2048: raise ValueError('Candidate response too large')
    expr=json.loads(raw)
    if not isinstance(expr,str) or not expr.isascii() or not 1<=len(expr)<=256 or '\n' in expr or '\r' in expr:
        raise ValueError('Expected bounded single expression')
    tree=ast.parse(expr.strip(),mode='eval')
    nodes=list(ast.walk(tree))
    if len(nodes)>64: raise ValueError('Expression too complex')
    allowed=(ast.Expression,ast.Name,ast.Load,ast.Constant,ast.BoolOp,ast.And,ast.Or,ast.UnaryOp,ast.Not,ast.UAdd,ast.USub,ast.BinOp,ast.Add,ast.Sub,ast.Compare,ast.Eq,ast.NotEq,ast.Lt,ast.LtE,ast.Gt,ast.GtE,ast.IfExp)
    for n in nodes:
        if type(n) not in allowed: raise ValueError('Unsupported expression syntax')
        if isinstance(n,ast.Name) and n.id not in names: raise ValueError('Unknown variable')
        if isinstance(n,ast.Constant) and (type(n.value) not in (int,bool) or abs(n.value)>10000): raise ValueError('Unsupported constant')
    return tree.body


def evaluate(node, values):
    """Evaluate only the explicitly accepted primitive operations, no Python dynamic execution."""
    if type(node) is ast.Constant: return node.value
    if type(node) is ast.Name: return values[node.id]
    if type(node) is ast.BoolOp:
        result=evaluate(node.values[0],values)
        for child in node.values[1:]:
            if (type(node.op) is ast.And and not result) or (type(node.op) is ast.Or and result): break
            result=evaluate(child,values)
        return result
    if type(node) is ast.UnaryOp:
        value=evaluate(node.operand,values)
        if type(node.op) is ast.Not: return not value
        if type(node.op) is ast.UAdd: return +value
        if type(node.op) is ast.USub: return -value
    if type(node) is ast.BinOp:
        a,b=evaluate(node.left,values),evaluate(node.right,values)
        if type(node.op) is ast.Add: return a+b
        if type(node.op) is ast.Sub: return a-b
    if type(node) is ast.Compare:
        a=evaluate(node.left,values)
        for op,child in zip(node.ops,node.comparators):
            b=evaluate(child,values)
            if type(op) is ast.Eq: ok=a==b
            elif type(op) is ast.NotEq: ok=a!=b
            elif type(op) is ast.Lt: ok=a<b
            elif type(op) is ast.LtE: ok=a<=b
            elif type(op) is ast.Gt: ok=a>b
            elif type(op) is ast.GtE: ok=a>=b
            else: raise ValueError('Unsupported operator')
            if not ok: return False
            a=b
        return True
    if type(node) is ast.IfExp:
        return evaluate(node.body if evaluate(node.test,values) else node.orelse,values)
    raise ValueError('Unsupported expression')


def assess(raw, fixture):
    result={'fixture_sha256':digest(fixture),'test_total':len(fixture['tests']), 'test_passed':0,'candidate_status':'rejected'}
    try: node=parse_candidate(raw,fixture['names'])
    except (ValueError,SyntaxError,RecursionError,TypeError): return result
    # Canonical AST has only whitelisted operations, names and integer/boolean literals.
    # Never persist comments or other original model text.
    expression=ast.unparse(node)
    checks=[]
    for values,expected in fixture['tests']:
        actual=evaluate(node,values)
        checks.append(type(actual) is type(expected) and actual==expected)
    result.update(candidate_status='scored',candidate=expression,candidate_sha256=digest(expression),
                  test_passed=sum(checks),case_checks=checks)
    return result
