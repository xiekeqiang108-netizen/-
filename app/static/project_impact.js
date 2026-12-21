'use strict';
// Browser-only advisory analysis. Never grants execution permission.
function projectImpact(report, changed) {
  const fail=()=>{throw Error('报告或修改路径无效，请使用第19轮分批检查 JSON。')};
  const path=p=>typeof p==='string' && p.length>0 && p.length<=1024 && !/[\x00-\x1f\x7f]/.test(p);
  const idx=report?.dependency_index;
  if(!idx || idx.schema!==1 || !Array.isArray(idx.nodes) || idx.nodes.length>6000 || !idx.nodes.every(path) || !Array.isArray(idx.edges) || idx.edges.length>40000 || !Array.isArray(changed) || !changed.length || changed.length>6000 || !changed.every(path))fail();
  const known=new Set(idx.nodes), reverse=new Map();
  for(const e of idx.edges){if(!Array.isArray(e)||e.length!==2||!e.every(p=>known.has(p)))fail();if(!reverse.has(e[1]))reverse.set(e[1],new Set());reverse.get(e[1]).add(e[0]);}
  const paths=[...new Set(changed)].sort(), roots=new Set(paths.filter(p=>known.has(p))), distance=new Map([...roots].map(p=>[p,0])), queue=[...roots];
  for(let i=0;i<queue.length;i++){const p=queue[i];for(const n of reverse.get(p)||[]){if(!distance.has(n)){distance.set(n,distance.get(p)+1);queue.push(n)}}}
  const cmp=(a,b)=>a<b?-1:a>b?1:0;
  const affected=[...distance].filter(([p])=>!roots.has(p)).map(([path,distance])=>({path,distance})).sort((a,b)=>a.distance-b.distance||cmp(a.path,b.path));
  const isTest=p=>{const name=p.split('/').pop();return name.startsWith('test_')||/(_test\.py|\.(test|spec)\.(js|ts))$/.test(name)||p.split('/').includes('tests')};
  return {schema:1,changed:paths,unknown:paths.filter(p=>!known.has(p)),affected,test_candidates:[...distance.keys()].filter(isTest).sort(),index_partial:idx.partial!==false,report_graph_partial:report.graph_partial!==false||report.skipped_total!==0,requires_full_regression:true,execution_allowed:false,limitations:['仅静态导入关系，动态调用及未索引文件可能遗漏。','推荐测试不代表覆盖证据，仍需完整回归。']};
}
function projectImpactPanel(root,el,field,button){
  const box=el('details','',root);el('summary','代码修改影响分析（只读）',box);
  el('p','选择第19轮分批检查报告，输入计划修改的文件相对路径，每行一个。仅在浏览器分析，不上传、不修改、不执行。',box);
  const file=field(box,'分批检查 JSON');file.type='file';file.accept='.json,application/json';
  const paths=field(box,'计划修改的路径','textarea'),out=el('div','',box);
  let revision=0;const clear=()=>{revision++;out.replaceChildren()};file.addEventListener('change',clear);paths.addEventListener('input',clear);
  button(box,'分析影响范围',async()=>{clear();const token=revision;const f=file.files[0];try{if(!f||f.size>24*1024*1024)throw Error('请选择不超过24 MiB的 JSON 报告。');const changed=paths.value.split(/\r?\n/).map(p=>p.trim()).filter(Boolean);const report=JSON.parse(await f.text());if(token!==revision)return;const result=projectImpact(report,changed);el('p',`影响文件 ${result.affected.length}，推荐测试 ${result.test_candidates.length}，未知路径 ${result.unknown.length}。必须完整回归。`,out);if(result.index_partial||result.report_graph_partial)el('p','扫描覆盖不完整，影响范围可能遗漏。',out);el('pre',JSON.stringify(result,null,2),out);button(out,'下载影响分析 JSON',()=>{const href=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=href;a.download='UDF-impact19.json';a.click();setTimeout(()=>URL.revokeObjectURL(href),1000)});}catch(e){if(token===revision)el('p',e.message,out)}});
}
if(typeof module!=='undefined')module.exports=projectImpact;
