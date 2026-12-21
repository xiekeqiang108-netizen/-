const test=require('node:test'),assert=require('node:assert/strict'),r=require('../app/static/reuse20.js');
const row={project_id:1,state:'approved',fingerprint:'v1',id:2,missing:[],data:{answers:{}}};
test('current approved requirement',()=>assert.ok(r.approved(row,1,row)));
for(const [k,v] of Object.entries({project_id:2,id:3,fingerprint:'v2',state:'draft',missing:[1]}))
 test('blocks changed '+k,()=>assert.equal(r.approved({...row,[k]:v},1,row),false));
test('limited public search',()=>assert.equal(r.query('pdf parser','Python'),'pdf parser language:Python archived:false fork:false is:public'));
test('reject credentials and qualifiers',()=>{for(const s of ['token abc','ghp_abc','sk-123','user:foo','a@b.com','https://test'])assert.throws(()=>r.query(s,''))});
const repo={full_name:'x/parser',private:false,description:'pdf parser',license:{spdx_id:'MIT'},pushed_at:'2025-01-01'};
test('relevance beats stars',()=>assert.equal(r.rank([{...repo,full_name:'big/base',description:'other',stargazers_count:100000},repo],'pdf parser')[0].name,'x/parser'));
test('hide invalid and archived',()=>assert.deepEqual(r.rank([{...repo,archived:true},{...repo,private:true},{...repo,fork:true},{...repo,full_name:'../z'}],'parser'),[]));
test('unknown license',()=>assert.equal(r.rank([{...repo,license:{spdx_id:'NOASSERTION'}}],'parser')[0].license,null));
