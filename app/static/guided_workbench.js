/* R09: form-based operator interface. All authority remains in existing APIs. */
'use strict';
function selectOptions(parent,label,options,value=''){
 const node=field(parent,label,'select');for(const [v,t] of options)el('option',t,node).value=v;if(value)node.value=value;return node;
}
function go(parent,label,target){return button(parent,label,async()=>{page=target;await render()});}
async function guidedHome(root){
 if(page!=='研发首页')return false;
 el('p','新建项目从需求访谈开始；已有软件从只读导入开始。重要操作均需人工批准。',root);
 const nav=el('div','',root);nav.className='guided-grid';
 for(const [name,desc,target] of [ ['统一研发','查看当前阶段、待审批与下一步','统一研发'],['创建新软件','登记独立项目并填写需求','项目创建'],['导入已有软件','ZIP静态检查、问题复核和任务登记','导入项目检查'],['整改与AI修复','选择问题、生成候选、测试及验收','整改工作区'],['需求与审批','确认需求及研发产物','访谈'],['研发进度','预算、模型门禁和运行记录','研发总览'],['测试与交付','查看代码测试和交付限制','代码与测试'],['知识经验','审核项目经验','经验'],['环境与备份','诊断依赖及数据库备份','环境与备份'],['模型配置','连接检测及授权状态','模型配置中心'] ]){
  const tile=el('article','',nav);el('h3',name,tile);el('p',desc,tile);go(tile,'打开'+name,target);
 }
 const state=el('section','',root);el('h3','当前项目与运行条件',state);
 if(!project.value){el('p','尚未创建或导入项目。请先选择上方入口。',state);}else{
  const p=pid();el('p',`项目：${project.selectedOptions[0].textContent}（#${p}）`,state);
  const list=await api('/projects');const current=list.find(r=>r.id===p);
  if(current&&current.status==='import_review'){
   el('p','导入项目：仅审查基线，不能自动执行。',state);
   try{const x=await api(`/project-inspection/projects/${p}/remediation-tasks`);const active=x.tasks.filter(t=>t.current);el('p',`有效整改任务：${active.length}；历史任务记录：${x.tasks.length}。`,state);go(state,active.length?'进入当前整改任务':'先复核问题并登记任务',active.length?'整改工作区':'导入项目检查');}catch(e){el('p','任务状态未能读取：'+e.message,state);}
  }else{go(state,'填写或修订需求','访谈');go(state,'需求批准后优先查 GitHub','开源选型');}
 }
 try{const d=await api('/v29/diagnostics');el('p',`Python ${d.python} · 数据库 ${d.database.status} · Git ${d.git_on_path?'已检测':'未检测'} · Docker ${d.docker_on_path?'命令已检测（运行未验证）':'未检测'}`,state);}catch(e){el('p','环境诊断不可用：'+e.message,state);}
 el('p','当前正式生产交付未开放；真实模型、容器和业务验收需要另行验证。',state);return true;
}
const acceptanceKinds=[['python_syntax','Python 语法检查'],['file_exists','文件存在'],['file_absent','文件不存在'],['baseline_unchanged','原始文件不变'],['file_sha256','文件 SHA-256'],['business_test','独立业务测试']];
const resultKinds=[['not_run','未运行'],['pass','通过'],['fail','失败']];
async function guidedAcceptance(parent,path,issue){
 const ap=path.replace(/\/workspace$/,'/independent-acceptance'),bp=path.replace(/\/workspace$/,'/business-acceptance');
 const region=el('section','',parent);el('h4','独立验收与审查包（R09 表单）',region);
 el('p','先冻结标准，再计算静态证据、登记外部人工业务结果。外部结果未获系统认证，不允许正式交付。',region);
 const status=await api(ap);const business=await api(bp);const area=el('div','',region);const report=el('div','',region);
 function preview(label,body,url,save,notice){return button(area,label,async()=>{const frozen=body();const x=await api(url,'POST',frozen);report.replaceChildren();show(report,x);button(report,'人工确认'+label,async()=>{if(!confirm(notice))return;await api(save,'POST',{...frozen,fingerprint:x.fingerprint,confirmed:true});await render();});});}
 if(!status.plan){
  el('h5','1. 定义验收用例（2—12项，至少一项静态及一项业务）',area);
  const rows=el('div','',area);const entries=[];let nextCase=1;
  function add(kind){if(entries.length>=12)return;const a=el('article','',rows);a.className='case-form';const id=field(a,'用例编号');const requirement=field(a,'验收需求','textarea');const type=selectOptions(a,'检查类型',acceptanceKinds,kind);const file=field(a,'相对源码路径');const hash=field(a,'预期 SHA-256');const entry={a,id,requirement,type,file,hash};entries.push(entry);id.value='C'+nextCase++;if(kind!=='business_test'&&issue.path)file.value=issue.path;function visible(){file.parentElement.hidden=type.value==='business_test';hash.parentElement.hidden=type.value!=='file_sha256';}type.onchange=visible;visible();button(a,'移除此用例',()=>{entries.splice(entries.indexOf(entry),1);a.remove()});}
  add('python_syntax');add('business_test');button(area,'添加验收用例',()=>add('file_exists'));
  preview('预览冻结验收标准',()=>({cases:entries.map(r=>({id:r.id.value.trim(),requirement:r.requirement.value.trim(),kind:r.type.value,...(r.type.value==='business_test'?{}:{path:r.file.value.trim()}),...(r.type.value==='file_sha256'?{expected_sha256:r.hash.value.trim()}:{} )}))}),ap+'/plan-preview',ap+'/plan','确认冻结标准？当前任务绑定不可覆盖。');
 }else{
  el('h5','1. 验收标准已冻结',area);for(const c of status.plan.cases)el('p',`${c.id} · ${acceptanceKinds.find(x=>x[0]===c.kind)?.[1]||c.kind} · ${c.requirement}${c.path?' · '+c.path:''}`,area);
  button(area,'计算当前候选静态证据',async()=>{const x=await api(ap+'/evidence-preview');report.replaceChildren();show(report,x);if(!x.saved)button(report,'确认登记静态证据',async()=>{if(confirm('确认登记静态证据？业务验收仍未验证。')){await api(ap+'/evidence','POST',{fingerprint:x.fingerprint,confirmed:true});await render();}})});
  const cases=status.plan.cases.filter(c=>c.kind==='business_test');
  if(!business.spec){el('h5','2. 定义外部业务测试步骤',area);const steps=cases.map(c=>{const a=el('article',c.id+' · '+c.requirement,area);return {id:c.id,procedure:field(a,'测试操作步骤','textarea'),expected:field(a,'预期结果','textarea')};});preview('预览冻结外部测试步骤',()=>({cases:steps.map(r=>({id:r.id,procedure:r.procedure.value.trim(),expected:r.expected.value.trim()}))}),bp+'/spec-preview',bp+'/spec','确认冻结外部步骤？');}
  else{
   el('h5','2. 外部业务测试步骤已冻结',area);for(const c of business.spec.cases){el('p',`${c.id} · 操作：${c.procedure} · 预期：${c.expected}`,area);}
   el('h5','3. 登记真实外部测试结果（人工声明）',area);const env=field(area,'独立测试环境');
   const outcomes=cases.map(c=>{const a=el('article',c.id+' · '+c.requirement,area);return {id:c.id,baseline:selectOptions(a,'修复前结果',resultKinds),candidate:selectOptions(a,'修复后结果',resultKinds),hash:field(a,'外部报告 SHA-256（64位小写十六进制）')};});
   preview('预览人工业务结果',()=>({environment:env.value.trim(),outcomes:outcomes.map(r=>({id:r.id,baseline:r.baseline.value,candidate:r.candidate.value,evidence_sha256:r.hash.value.trim()}))}),bp+'/attest-preview',bp+'/attest','确认如实登记？系统未验证外部报告。');
  }
 }
 el('h5','4. 审查包（非正式交付）',area);el('p',business.review_package_preconditions_met?'已满足审查包前置条件（不是生产验收）。':'尚未满足审查包前置条件。',area);
 if(business.review_package_preconditions_met)button(area,'预览仅供复核的候选审查包',async()=>{const x=await api(bp+'/export-preview');report.replaceChildren();show(report,x);button(report,'确认下载审查包（非正式交付）',async()=>{if(!confirm('仅供复核，不允许生产部署。确认下载？'))return;const r=await fetch('/api'+bp+'/export',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({fingerprint:x.fingerprint,confirmed:true})});if(!r.ok)throw Error(JSON.stringify((await r.json()).detail));const u=URL.createObjectURL(await r.blob());const a=document.createElement('a');a.href=u;a.download='udf-review-only.zip';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);});});
 button(area,'查看验收历史与技术详情',async()=>{report.replaceChildren();show(report,await api(ap));show(report,await api(bp));});
}

// R09B: advisory progress and metadata-only file picker. Existing APIs retain authority.
const stepLabels={paused:'整改已暂停；人工检查后恢复',unresolved:'存在未确认执行或记录异常；先人工排查',ambiguous_candidate:'存在多个候选且未确定版本链；先人工复核选择',freeze_plan:'先冻结独立验收标准',create_candidate:'选择源码，生成并人工审批候选版本',record_static:'计算并登记当前版本静态证据',static_failed:'静态验收未通过；检查报告并继续修复',freeze_business_spec:'冻结独立业务测试步骤',record_external_results:'独立测试机运行真实业务测试并登记结果',external_failed_or_unverified:'外部业务结果失败、未运行或存在冲突；人工复核',review_only:'可申请审查包；仍禁止正式生产交付'};
async function guidedProgress(parent,path){
 const a=el('section','',parent);el('h4','当前整改进度与下一步（R09B）',a);
 try{const x=await api(path.replace(/\/workspace$/,'/guided-progress'));
 el('p',stepLabels[x.next_step]||'状态未知，请人工复核',a);
 el('p',`候选快照：${x.candidate_count} · 连续迭代：${x.iteration_count} · 当前版本：${x.head?x.head.slice(0,12):'未确定'}`,a);
 el('p',`验收标准：${x.plan_frozen?'已冻结':'未冻结'} · 静态证据：${x.static_pass?'通过':'未通过或未登记'} · 外部结果：${x.external_declared_pass?'人工声明通过（未认证）':'未通过或未登记'}`,a);
 el('p','只读建议，不授予审批、执行或生产交付权限。',a);
 }catch(e){el('p','进度无法核验，请勿据此继续：'+e.message,a);}
}
function sourcePicker(parent,path,target,parentSelect=null){
 const a=el('div','',parent);a.className='source-picker';el('p','可视化源码选择（最多5个 Python 文件；实际上下文仍由后端核验）',a);
 const result=el('div','',a);let loadedParent=null;
 if(parentSelect)parentSelect.addEventListener('change',()=>{result.replaceChildren();target.value='';});
 button(a,'加载可选源码文件',async()=>{
   const rev=parentSelect?parentSelect.value:null;if(parentSelect&&!rev)throw Error('请先选择父版本');
   const url=path.replace(/\/workspace$/,'/guided-progress/files')+(rev?'?parent_revision='+encodeURIComponent(rev):'');
   const x=await api(url);if(parentSelect&&parentSelect.value!==rev)return;loadedParent=rev;result.replaceChildren();
   const selected=new Set(target.value.split(/\r?\n/).map(s=>s.trim()).filter(s=>x.files.some(f=>f.path===s&&f.selectable)).slice(0,5));
   const filter=field(result,'按文件名筛选');const count=el('p','',result),list=el('div','',result);list.style.maxHeight='260px';list.style.overflow='auto';
   const draw=()=>{list.replaceChildren();count.textContent=`已选择 ${selected.size} / 5；${x.files.length} 个 Python 文件`;for(const f of x.files.filter(v=>v.path.toLowerCase().includes(filter.value.toLowerCase()))){const l=el('label','',list);const c=el('input','',l);c.type='checkbox';c.style.width='auto';c.checked=selected.has(f.path);c.disabled=!f.selectable||(!c.checked&&selected.size>=5);el('span',` ${f.path} (${f.size_bytes} 字节)${f.selectable?'':' · 不可选'}`,l);c.onchange=()=>{if(c.checked&&selected.size<5)selected.add(f.path);else selected.delete(f.path);draw();};}};
   filter.oninput=draw;draw();button(result,'应用所选源码路径',()=>{if(parentSelect&&parentSelect.value!==loadedParent)throw Error('父版本已变化，请重新加载');target.value=[...selected].sort().join('\n');});
 });
}
function showRepairPreview(parent,x){
 el('p','以下为代码差异预览，诊断为待验证假设，不等于测试通过。',parent);
 for(const [name,diff] of Object.entries(x.changes||{})){const a=el('article',name,parent);const pre=el('pre','',a);for(const line of diff.split('\n')){const span=el('span',line+'\n',pre);if(line.startsWith('+')&&!line.startsWith('+++'))span.style.color='#176b36';else if(line.startsWith('-')&&!line.startsWith('---'))span.style.color='#a32626';}}
 const detail=el('details','',parent);el('summary','查看完整技术报告',detail);show(detail,x);
}
