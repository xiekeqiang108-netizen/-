'use strict';
const assert=require('node:assert/strict');
const test=require('node:test');
const compare=require('../app/static/review_compare.js');
const issue=(path,line=1,code='large')=>({path,line,code,title:'Review',priority:'P2',retest:'test',execution_allowed:false,related_count:0,related:[]});
const report=(tasks=[],coverage={'a.py':'imports'})=>({
 schema:1,mode:'read_only',execution_allowed:false,production_ready:false,test_evidence:false,
 archive_sha256:'a'.repeat(64),tasks,task_total:tasks.length,read:Object.keys(coverage).length,
 skipped_total:0,graph_partial:false,coverage,ruleset:'batch-16'
});
const a=issue('a.py');
const tags=(x,y)=>compare(x,y).rows.map(r=>r[0]);
test('same rule and path with changed lines',()=>assert.deepEqual(tags(report([a]),report([issue('a.py',5)])),['仍有提示']));
test('new versus first observed',()=>assert.deepEqual(tags(report(),report([a,issue('b.py')])),['新增提示','首次观察']));
test('absent covered versus absent unknown',()=>assert.deepEqual(tags(report([a,issue('b.py')]),report()),['本次未再检出','本次覆盖不足']));
test('legacy conservative differences',()=>{const d=report(); delete d.coverage; delete d.ruleset;assert.deepEqual(tags(report([a]),d),['本次覆盖不足']);assert.deepEqual(tags(d,report([a])),['首次观察']);});
test('same-line exact matches first',()=>{const out=compare(report([a,issue('a.py',2)]),report([issue('a.py',2)])).rows;assert.equal(out[0][1].line,2);assert.equal(out[1][1].line,1);});
test('incomplete and truncated graph',()=>{const x={...issue('a.py',null,'cycle'),related:['b.py'],related_count:1};const c={'a.py':'imports','b.py':'imports'};assert.deepEqual(tags(report([x],c),{...report([],c),graph_partial:true}),['本次覆盖不足']);assert.deepEqual(tags(report([x],c),report()),['本次覆盖不足']);});
test('partial SQL scan',()=>assert.deepEqual(tags(report([issue('a.sql',3,'no_key')],{'a.sql':'sql'}),report([],{'a.sql':'partial'})),['本次覆盖不足']));
test('truncated task list',()=>{const d={...report(Array(500).fill(issue('b.py'))),task_total:502};assert.equal(tags(report([a]),d)[0],'本次覆盖不足');});
test('malformed fields',()=>{for(const d of [null,{}, {...report(),mode:'execute'}, {...report(),schema:99},report([{...a,title:'bad\ntext'}]),{...report(),tasks:[a]},report([{...a,execution_allowed:true}])])assert.throws(()=>compare(d,report()));});
test('same report warning',()=>assert.equal(compare(report(),report()).warnings.length,1));

const deep=(tasks,state='ok',hash='a')=>({...report(tasks),archive_sha256:hash.repeat(64),ruleset:'deep-20k',deep:{coverage:{'a.py':state}}});
const clone=issue('a.py',3,'clone_body');
test('deep coverage guards',()=>{
 assert.deepEqual(tags(deep([clone]),deep([],'limit')),['本次覆盖不足']);
 assert.deepEqual(tags(deep([clone]),deep([])),['本次未再检出']);
 assert.deepEqual(tags(deep([clone]),report()),['本次覆盖不足']);
 assert.throws(()=>compare(deep([],'bogus'),deep([])));
});
test('two reports required for repeated guidance',()=>{
 assert.equal(compare(deep([clone]),deep([clone])).repeated.length,0);
 assert.equal(compare(deep([clone]),deep([clone],'ok','b')).repeated[0].count,1);
});
