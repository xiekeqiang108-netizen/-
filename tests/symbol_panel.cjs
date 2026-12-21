const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const source=require('node:fs').readFileSync('app/static/workbench.js','utf8');
test('panel binds selection to snapshot and clears stale results',async()=>{
 const buttons=[], fields=[], nodes=[];
 function el(tag,text,parent){
  const n={value:'',tag,text,parent,replaceChildren(){this.cleared=true},setAttribute(){}};
  nodes.push(n);return n;
 }
 const target={path:'main.py',name:'todo',line:1};
 const ctx={root:{},el,pid:()=>7,field:(p,t,k)=>fields[fields.push(el(k,t,p))-1],
 button:(p,t,f)=>buttons.push(f),api:async(path,m,b)=>{
  assert.equal(path,'/project-inspection/projects/7/symbol-analysis');
  assert.equal(m,'POST');
  if(!b.target)return {snapshot:'snapshot7',definitions:[target],files:1,unsupported:0,skipped:0};
  assert.equal(b.snapshot,'snapshot7');assert.equal(b.target,target);
  return {context:{target,candidate_count:1,test_candidate_count:1,candidate_sites:[
   {path:'test_main.py',scope:'test_run',line:3,distance:1}],test_candidates:['test_main.py']}};
 }};
 vm.runInNewContext(source.slice(source.indexOf('function symbolPanel('))+'\nsymbolPanel(root)',ctx);
 await buttons[0]();
 fields[1].value='0';await buttons[1]();
 const result=nodes.find(n=>n.text==='建议检查 test_main.py').parent;
 result.cleared=false;fields[0].value='no match';fields[0].oninput();
 assert.ok(result.cleared);
});
