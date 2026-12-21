"""Bounded syntax scan. Data enters on stdin, only numeric references leave."""
import hashlib
import json
import os
import posixpath
import sys

if __name__ == '__main__' and sys.platform.startswith('linux'):
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (768 << 20, 768 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (18, 19))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

from tree_sitter import Language, Parser
import tree_sitter_python as py
import tree_sitter_javascript as js
import tree_sitter_typescript as ts

WEB = ('.js','.jsx','.mjs','.cjs','.ts','.tsx','.mts','.cts')
FUN = {'function_definition','function_declaration','method_definition','arrow_function',
       'function_expression','generator_function_declaration'}


def resolve(path, ref, lookup):
    stem=posixpath.normpath(posixpath.join(posixpath.dirname(path),ref))
    if stem in lookup:
        return [lookup[stem]]
    bases=[stem+ext for ext in WEB]+[stem+'/index'+ext for ext in WEB]
    root,ext=posixpath.splitext(stem)
    for mapped in {'.js':('.ts','.tsx'),'.jsx':('.tsx',),'.mjs':('.mts',),'.cjs':('.cts',)}.get(ext,()):
        bases.append(root+mapped)
    return sorted({lookup[x] for x in bases if x in lookup})


def module(node):
    if node.type in ('import_statement','export_statement'):
        return node.child_by_field_name('source')
    if node.type=='call_expression':
        fn=node.child_by_field_name('function')
        args=node.child_by_field_name('arguments')
        if fn and fn.type in ('identifier','import') and fn.text in (b'require',b'import') and args:
            return args.named_child(0) if args.named_child_count else None
    return None


def scan(files):
    parsers={k:Parser(Language(f())) for k,f in (
        ('py',py.language),('js',js.language),('ts',ts.language_typescript),('tsx',ts.language_tsx))}
    lookup={p:i for i,(p,_) in enumerate(files)}
    first={}
    issues=[]
    edges=set()
    states=['limit']*len(files)
    functions=0
    nodes=0
    hashed=0
    for i,(path,source) in enumerate(files):
        ext=posixpath.splitext(path)[1].lower()
        kind='py' if ext=='.py' else 'tsx' if ext=='.tsx' else 'ts' if ext in ('.ts','.mts','.cts') else 'js'
        root=parsers[kind].parse(source.encode()).root_node
        if root.descendant_count>150000:
            continue
        nodes+=root.descendant_count
        if nodes>1800000 or len(issues)>=3000:
            break
        error=root.has_error
        error_line=None
        stack=[root]
        states[i]='syntax' if error else 'ok'
        while stack:
            if len(issues)>=3000 or len(edges)>=12000 or hashed>32000000:
                states[i]='limit'
                break
            n=stack.pop()
            stack.extend(reversed(n.children))
            line=n.start_point.row+1
            if error:
                if n.is_error or n.is_missing:
                    error_line=line
                    break
                continue
            if kind!='py':
                src=module(n)
                if src is not None:
                    if src.type!='string':
                        issues.append(['dynamic_ref',i,line,None,None])
                        states[i]='partial'
                    elif src.end_byte-src.start_byte<=514:
                        ref=src.text[1:-1].decode()
                        if ref.startswith(('./','../')) and not ('?' in ref or '#' in ref):
                            targets=resolve(path,ref,lookup)
                            if len(targets)==1:
                                if targets[0]!=i:
                                    edges.add((i,targets[0]))
                            elif posixpath.splitext(ref)[1] in ('',*WEB):
                                issues.append(['ambiguous_ref' if targets else 'unresolved_ref',i,line,None,None])
                                states[i]='partial'
                    else:
                        states[i]='partial'
            if n.type not in FUN:
                continue
            functions+=1
            body=n.child_by_field_name('body')
            if not body:
                continue
            if body.end_point.row-body.start_point.row+1>80:
                issues.append(['long_function',i,line,None,None])
            if body.end_byte-body.start_byte<96 or body.named_child_count<3:
                continue
            hashed+=body.end_byte-body.start_byte
            key=(kind,hashlib.sha256(body.text.replace(b'\r\n',b'\n')).digest())
            other=first.setdefault(key,(i,line))
            if other!=(i,line):
                issues.append(['clone_body',i,line,*other])
        if error and len(issues)<3000:
            issues.append(['web_parse' if kind!='py' else 'py_tree_parse',i,error_line or 1,None,None])
    return dict(states=states,issues=issues,edges=sorted(edges),functions=functions)


if __name__=='__main__':
    print(json.dumps(scan(json.loads(sys.stdin.buffer.read())),separators=(',',':')))
