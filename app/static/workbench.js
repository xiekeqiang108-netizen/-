'use strict';
api('/health').then(x => {
  const header = document.querySelector('header h1');
  if (header) header.textContent = 'UDF 研发工作台 · ' + x.build;
}).catch(() => {});
const $=id=>document.getElementById(id), panel=$('panel'), project=$('project');
let page='研发首页', generation=0, busy=false, selectedIssue='', selectedProject='';
function el(tag,text,parent=panel){const n=document.createElement(tag);n.textContent=text;parent.append(n);return n;}
async function api(path,method='GET',body){const r=await fetch('/api'+path,{method,credentials:'same-origin',headers:{'Content-Type':'application/json'},...(body===undefined?{}:{body:JSON.stringify(body)})});const x=await r.json();if(!r.ok)throw Error(JSON.stringify(x.detail||x));return x;}
function button(parent,text,fn){const b=el('button',text,parent);b.type='button';b.onclick=async()=>{if(busy)return;busy=true;project.disabled=true;$('reload').disabled=true;b.disabled=true;$('status').textContent='';try{await fn()}catch(e){$('status').textContent=e.message}finally{busy=false;project.disabled=false;$('reload').disabled=false;b.disabled=false}};return b;}
function field(parent,label,tag='input',value=''){const l=el('label',label,parent),n=el(tag,'',l);n.value=value;return n;}
function show(parent,x){el('pre',JSON.stringify(x,null,2),parent)}
function positive(value){const n=Number(value);if(!Number.isSafeInteger(n)||n<1)throw Error("请输入正整数 ID");return n;}
function pid(){const p=Number(project.value);if(!Number.isSafeInteger(p)||p<1)throw Error('请先创建或导入项目');return p;}
const questions={goal:'项目目标',users:'使用者与权限',scope:'功能范围',data:'数据管理',security:'安全管理',failure:'异常恢复',deployment:'部署环境',acceptance:'验收标准',web_access:'Web 访问策略',model_policy:'模型与预算策略',execution_policy:'自动执行策略'};
async function render(){const g=++generation;panel.replaceChildren();const root=el('div','');el('h2',page,root);$('status').textContent='';try{if(page==='开源选型'){await reusePanel(root);return}if(await guidedHome(root))return;if(await extendedPage(root))return;if(page==='模型用量'){await usagePanel20(root);return}if(page==='环境与备份'){await resourcePanel(root);show(root,await api('/v29/diagnostics'));button(root,'创建数据库备份',async()=>{if(confirm('确认创建备份？'))show(root,await api('/backups','POST'))});show(root,await api('/backups'));return}const p=pid();if(page==='访谈'){const path=`/v33/projects/${p}/interviews`,rows=await api(path);if(g!==generation)return;const form=el('article','',root),type=field(form,'项目类型','select');for(const [v,t] of Object.entries({general:'通用',web:'Web',ai:'AI',automation:'自动化'})){const o=el('option',t,type);o.value=v}const brief=field(form,'需求简介','textarea'),parent=field(form,'修订来源（可选）','select');el('option','新需求',parent).value='';for(const r of rows)el('option',`#${r.id} ${r.state}`,parent).value=r.id;const inputs={};for(const [k,t] of Object.entries(questions))inputs[k]=field(form,t,'textarea');function update(){for(const k of Object.keys(inputs))inputs[k].parentElement.hidden=!Object.keys(questions).slice(0,8).includes(k)&&({web:'web_access',ai:'model_policy',automation:'execution_policy'}[type.value]!==k)}type.onchange=update;parent.onchange=()=>{const r=rows.find(x=>x.id===Number(parent.value));if(r){type.value=r.data.project_type;brief.value=r.data.brief;for(const k in inputs)inputs[k].value=r.data.answers[k]||'';update()}};update();button(form,'使用离线 SKU 库存需求模板',async()=>{const url=`/v91/projects/${p}/business-templates/sku-offline-inventory-v1`;const x=await api(url);if(!confirm('确认创建离线 SKU 需求草案？不会批准、运行或发送数据。'))return;await api(url,'POST',{fingerprint:x.fingerprint});await render()});button(form,'保存需求草案',async()=>{const answers={};for(const k in inputs)if(!inputs[k].parentElement.hidden)answers[k]=inputs[k].value;await api(path,'POST',{project_type:type.value,brief:brief.value,answers,parent_id:parent.value?Number(parent.value):null});await render()});for(const r of rows){const a=el('article',`需求 #${r.id} · ${r.state}`,root);show(a,r);if(r.state==='approved')button(a,'从批准需求创建结构化工作流',async()=>{if(confirm('确认以此需求版本创建工作流？'))show(a,await api(`/v40/projects/${p}/workflows`,'POST',{interview_id:r.id,fingerprint:r.fingerprint,title:'需求研发 #'+r.id}))});if(r.state==='approved'&&r.id===rows[0].id)newProjectDraftPanel(a,p,r.id);if(r.state==='draft')for(const approved of [true,false])button(a,approved?'批准需求':'拒绝需求',async()=>{if(confirm('确认此决定？')){await api(`${path}/${r.id}/decision`,'POST',{fingerprint:r.fingerprint,approved});await render()}})}}else if(page==='审批'){const runs=await api(`/projects/${p}/v2/workflows`);for(const r of runs){const a=el('article',r.workflow.title,root);const wid=r.workflow.id;const hs=await api(`/v32/workflows/${wid}/handoffs`);for(const h of hs){show(a,h);if(h.state==='pending')for(const approved of [true,false])button(a,approved?'批准产物':'拒绝产物',async()=>{if(confirm('确认此产物决定？')){await api(`/v32/workflows/${wid}/handoffs/${h.step_id}/decision`,'POST',{fingerprint:h.fingerprint,approved});await render()}})}}}else if(page==='调度'){const rows=await api('/v30/queue'), schedules=await api('/v31/schedule');for(const r of rows.filter(x=>x.project_id===p)){const a=el('article',r.title,root);show(a,{...r,schedule:schedules.find(s=>s.workflow_id===r.workflow_id)});for(const action of r.state==='queued'?['pause','cancel']:r.state==='paused'?['resume']:[])button(a,{pause:'暂停',cancel:'取消',resume:'继续'}[action],async()=>{if(confirm('确认调度操作？')){await api(`/v30/queue/${r.workflow_id}/${action}`,'POST');await render()}})}}else if(page==='经验'){const path=`/v35/projects/${p}/lessons`;for(const r of await api(path)){const a=el('article',r.title,root);show(a,r);if(r.status==='draft')button(a,'批准为项目经验',async()=>{if(confirm('确认经验内容？')){await api(`${path}/${r.id}/approve`,'POST',{fingerprint:r.fingerprint,global_scope:false});await render()}});if(['draft','approved'].includes(r.status))button(a,'撤回',async()=>{if(confirm('确认撤回？')){await api(`${path}/${r.id}/withdraw`,'POST');await render()}})}}else if(page==='代码与测试'){show(root,await api(`/v34/projects/${p}/index`));for(const t of await api(`/projects/${p}/v2/test-runs`)){const a=el('article',`测试 #${t.id}`,root);show(a,t);button(a,'提炼待审核经验',async()=>{if(confirm('确认提炼此测试的经验草案？'))show(a,await api(`/v46/projects/${p}/learning/tests/${t.id}/extract`,'POST'))})}}}catch(e){if(g===generation)$('status').textContent=e.message}}
async function testIntentPanel(parent,path,revisions){
 const region=el('section','',parent), authPath=path.replace(/\/workspace$/,'/workspace-authorization');
 el('h4','隔离测试授权（R07本机命令行试验）',region);
 el('p','审批仅绑定指定候选版本。有效期从预览开始；网页不会启动代码。R07本机命令行执行默认禁用，必须按操作指南在独立测试机上操作。',region);
 const result=el('div','',region);
 async function refresh(){
  result.replaceChildren();const data=await api(authPath);
  for(const item of data.intents){
   const a=el('article','授权 '+item.id.slice(0,12),result);
   show(a,{...item,state_label:({pending_confirmation:'待人工确认',approved_pending_runner:'已批准，等待领取',claimed_not_started:'已领取（实际状态请查R07记录）',expired:'过期',stale:'任务或快照失效',revoked:'已撤销'})[item.state],expires_local:new Date(item.plan.expires_at*1000).toLocaleString()});
   if(item.state==='pending_confirmation')button(a,'确认隔离测试授权',async()=>{if(!confirm('批准此指定快照的未来隔离测试意向？当前不会执行。'))return;await api(authPath+'/'+item.id+'/approve','POST',{fingerprint:item.fingerprint,confirmed:true});await refresh()});
   if(item.state==='approved_pending_runner'){
    const image=field(a,'本地隔离镜像 ID（sha256: 后64位十六进制）');
    button(a,'预览一次性领取（不执行）',async()=>{const plan=await api(authPath+'/'+item.id+'/claim-preview','POST',{image_id:image.value});show(a,plan);if(confirm('确认绑定所示镜像及固定策略？领取将消耗授权，网页不会运行代码。')){await api(authPath+'/'+item.id+'/claim','POST',{image_id:plan.plan.policy.image_id,fingerprint:plan.fingerprint,confirmed:true});await refresh()}});
   }
   if(item.claim)button(a,'查询R07执行记录（只读）',async()=>{const x=await api(authPath+'/'+item.id+'/run-result');show(a,x);if(x.stop_request)el('p','已登记R10C停止请求；停止信号不等于已清理。请核对最终执行状态，未确认时不得重试。',a);if(x.state==='started')el('p','如需停止，请在独立测试机使用 R10C 本机停止命令（见 docs/R10C_RUN_STOP.md）。网页不发送停止信号。',a);if(x.state==='cleanup_unconfirmed')el('p','清理未确认：仅允许只读排查，禁止自动解锁。',a);});
   if(item.claim)button(a,'查看R07B失败诊断与恢复提示（只读）',async()=>{
    const d=await api(authPath+'/'+item.id+'/run-diagnosis');show(a,d);
    if(d.manual_diagnosis_candidate && d.retention==='candidate_controlled_tail_labels_only'){
   const learnPath=path.replace(/\/workspace$/,'/learning');
     const body={grant:item.id,revision:d.revision,diagnosis:d.fingerprint};
     button(a,'预览待审核失败观察（R08C）',async()=>{
      const x=await api(learnPath+'/preview','POST',body);show(a,x);
      button(a,'确认登记项目专属经验',async()=>{
       if(confirm('确认这只是候选控制的失败信号，并非已验证根因或成功修复？仅在当前项目知识库登记。'))show(a,await api(learnPath,'POST',{...body,fingerprint:x.fingerprint,confirmed:true}));
      });
     });
    }
   });
   if(item.state!=='revoked')button(a,'撤销授权',async()=>{if(!confirm('确认撤销此授权？'))return;await api(authPath+'/'+item.id+'/revoke','POST',{fingerprint:item.fingerprint,confirmed:true});await refresh()});
  }
 }
 if(revisions.length){
  const rev=field(region,'候选版本','select');for(const item of revisions)el('option',item.revision,rev).value=item.revision;
  const ttl=field(region,'授权有效期','select');for(const t of [300,900,1800,3600])el('option',`${t/60} 分钟`,ttl).value=t;ttl.value='900';
  button(region,'登记待确认授权计划',async()=>{await api(authPath+'/preview','POST',{revision:rev.value,ttl_seconds:Number(ttl.value)});await refresh()});
 }
 button(region,'刷新授权状态',refresh);await refresh();
}
async function extendedPage(root){
 if(page==='统一研发'){
  if(!project.value){el('p','请先创建或导入项目。',root);button(root,'创建项目',async()=>{page='项目创建';await render()});return true;}
  const p=pid(),x=await api(`/v91/projects/${p}/development-flow`);
  button(root,'先确认需求并查找 GitHub 组件',async()=>{page='开源选型';await render()});
  el('h3','建议下一步：'+x.instruction,root);
  el('p','当前岗位提示：'+({requirements:'需求分析',architect:'架构设计',developer:'研发',reviewer:'问题审查',tester:'测试验收',owner:'人工审批'}[x.role]||x.role),root);
  el('p','只读流程状态；不会调用模型、批准、合并、执行或交付。每次进入原操作页面仍需重新核验。',root);
  const items=[['需求版本',x.interview_id],['模块源码批次',x.module_count===undefined?null:`${x.modules_complete}/${x.module_count}`],['候选版本',x.candidate_revision?.slice(0,12)],['累计版本',x.head?.slice(0,12)],['累计次数',x.revision_count],['待复核问题',x.pending_review_count],['待登记任务',x.pending_task_count],['当前测试记录数',x.current_tests?.length],['过期测试记录数',x.stale_test_count]];
  for(const [k,v] of items)if(v!==undefined&&v!==null)el('p',k+'：'+v,root);
  const states={paused:'暂停',ambiguous_candidate:'版本歧义',freeze_acceptance:'冻结标准',repair_candidate:'生成修复候选',static_failed:'静态未通过',record_static:'登记静态证据',stale_sources:'来源过期待复核',merge_repair:'等待累计合并',merged:'已合并（未业务验收）'};
  for(const t of x.tasks||[])el('p',t.code+' · '+t.issue.slice(0,12)+' · '+(states[t.step]||t.step),root);
  const repairPage=['导入项目检查','整改工作区'].includes(x.page);
  button(root,'打开对应操作页面：'+x.page,async()=>{if(repairPage&&x.imported_project_id){await loadProjects(x.imported_project_id);selectedProject=String(x.imported_project_id);selectedIssue=x.focus_issue||'';}page=x.page;await render()});
  if(x.page!=='访谈'&&x.interview_id)button(root,'查看原项目需求和累计版本',async()=>{await loadProjects(p);page='访谈';await render()});
  if(x.source_project_id)button(root,'返回原始软件研发流程',async()=>{await loadProjects(x.source_project_id);page='统一研发';await render()});

  if(x.next_step==='diagnose_failure'&&x.focus_test&&x.interview_id){
   const section=el('article','整包失败驱动整改（R12B）',root),out=el('div','',section);
   el('p','失败信号仅为候选软件产生的线索，不是根因。请人工选择已有整改任务和与当前累计版本一致的业务文件。不会自动执行或交付。',section);
   button(section,'读取当前失败证据及可选修复范围',async()=>{
    const info=await api(`/v91/projects/${p}/new-project-draft/${x.interview_id}/cumulative-tests/${x.focus_test}/repair-options`);
    out.replaceChildren();show(out,info.evidence);show(out,info.budget);
    if(info.blocker||!info.choices.length){el('p',info.blocker||'没有符合条件的现有整改候选，请人工核查任务与源码范围。',out);return;}
    const choice=field(out,'人工选定整改任务','select'),pathsArea=el('div','',out),result=el('div','',out);let checks=[];
    for(const c of info.choices)el('option',c.issue_code+' · '+c.issue_path+' · '+c.issue.slice(0,12),choice).value=c.issue;
    const update=()=>{pathsArea.replaceChildren();result.replaceChildren();checks=[];const c=info.choices.find(t=>t.issue===choice.value);if(!c)return;for(const path of c.paths){const node=el('label','',pathsArea),check=el('input','',node);check.type='checkbox';check.value=path;node.append(document.createTextNode(path));checks.push(check);}};
    choice.onchange=update;update();
    button(out,'预览整包失败驱动模型请求',async()=>{
     const c=info.choices.find(t=>t.issue===choice.value),paths=checks.filter(z=>z.checked).map(z=>z.value);
     if(!c||paths.length<1||paths.length>5)throw Error('请选择1至5个业务源码文件');
     const route=`/project-inspection/projects/${info.target_project_id}/remediation-tasks/${c.issue}`;
     const v=await api(route+'/repair-model/preview','POST',{parent_revision:c.parent_revision,paths,cumulative_test_id:info.evidence.test_id,cumulative_test_fingerprint:info.evidence.test_fingerprint});
     result.replaceChildren();show(result,v);
     button(result,'人工批准一次本地模型调用',async()=>{
      if(!confirm('已核对发送内容并确认本机模型不转发？仅生成草案，不执行或保存代码。'))return;
      const data=await api(route+'/repair-model/'+v.id+'/run','POST',{fingerprint:v.fingerprint,confirmed:true});result.replaceChildren();show(result,data.receipt);
      if(!data.draft)return;const draft=data.draft;show(result,draft);
      button(result,'预览连续修复候选',async()=>{
       const review=await api(route+'/repair-iteration/preview','POST',draft);showRepairPreview(result,review);
       button(result,'人工批准保存修复候选',async()=>{if(!confirm('仅追加独立修复候选；之后仍需静态证据、合并和整包重测。'))return;await api(route+'/repair-iteration/save','POST',{...draft,approval:review.approval,confirmed:true});await render();});
      });
     });
    });
   });
  }

  const supported=['plan_architecture','generate_module','review_architecture','assemble_candidate','merge_repair','preview_test','approve_test'];
  if(supported.includes(x.next_step)){
   const a=el('article','准备下一步（仍需人工确认）',root),out=el('div','',a),base=`/v91/projects/${p}`;
   let moduleChoice=null,archChoice=null,imageChoice=null;
   if(x.next_step==='generate_module'){moduleChoice=field(a,'就绪模块','select');for(const id of x.ready_modules)el('option',id,moduleChoice).value=id;}
   if(x.next_step==='review_architecture'){archChoice=field(a,'待复核架构','select');for(const id of x.architecture_proposals)el('option',id.slice(0,12),archChoice).value=id;}
   if(x.next_step==='preview_test')imageChoice=field(a,'本机可信镜像 ID（sha256: 后64位十六进制）');
   button(a,'预览建议操作',async()=>{
    const body={state_fingerprint:x.state_fingerprint};if(moduleChoice)body.module_id=moduleChoice.value;if(archChoice)body.architecture_id=archChoice.value;if(imageChoice)body.image_id=imageChoice.value.trim();
    const r=await api(base+'/development-flow/prepare','POST',body),v=r.preview,original=base+'/new-project-draft/'+r.interview_id;
    if(r.project_id!==p||r.interview_id!==x.interview_id)throw Error('项目状态已经改变，请刷新');
    out.replaceChildren();el('p',r.reused?'恢复已有预览，未新增调用。':'已准备预览，尚未批准。',out);show(out,v);if(r.input)show(out,r.input);
    const routes={run_architecture:[`/modules/architecture/${v.id}/run`,{fingerprint:v.fingerprint,confirmed:true},'发送已预览需求至本地模型，生成架构草案'],run_module:[`/modules/batch/${v.id}/run`,{fingerprint:v.fingerprint,confirmed:true},'发送已预览模块请求至本地模型'],freeze_architecture:['/modules/plan/freeze',{...r.input,fingerprint:v.fingerprint,confirmed:true},'冻结已核对架构'],save_candidate:['/save',{...r.input,approval:v.approval,confirmed:true},'保存完整候选源码'],confirm_merge:['/revisions/confirm',{...r.input,fingerprint:v.fingerprint,confirmed:true},'保存累计审查版本'],approve_test:[`/cumulative-tests/${v.id}/approve`,{fingerprint:v.fingerprint,confirmed:true},'批准一次性本机测试（不执行）']};
    const operation=routes[r.action];if(!operation)throw Error('未知预览类型，请进入原工作区');
    button(out,'人工确认：'+operation[2],async()=>{if(!confirm(operation[2]+'？不会批准正式交付。'))return;const done=await api(original+operation[0],'POST',operation[1]);out.replaceChildren();show(out,done);button(out,'刷新并查看下一步',render);});
   });
  }
  button(root,'刷新研发状态',render);
  const detail=el('details','',root);el('summary','查看完整只读状态及指纹',detail);show(detail,x);return true;
 }

 if(page==='模型配置中心'){
  const p=project.value?pid():null, url='/r10b/models';
  const data=await api(url+(p?'?project_id='+p:''));
  el('p','状态检查不发送项目资料。云端仅允许已有授权的普通项目，导入项目仍为本地整改。预算为估算，不是账单。',root);
  el('p',`本地整改通道：${data.repair.enabled?'已配置 '+data.repair.model:'未开启'}；近24小时整改调用 ${data.repair_attempts_last_24h} 次；云端总开关 ${data.cloud_enabled?'开启':'关闭'}；模型 ${data.model_busy?'忙':'空闲'}。`,root);
  if(p)localDraft20(root,p);
  const quota=data.quota;
  if(quota){
    const box=el('article','云端额度 · '+quota.day+' UTC',root);
    const periods={daily:'今日',monthly:'本月',project:'本项目本月'};
    const usd=value=>'$'+(value/1000000).toFixed(6);
    if(quota.calls)for(const [k,v] of Object.entries(quota.calls)){
      el('p',periods[k]+'剩余 '+v.remaining+' / '+v.limit+' 次',box);
    }else el('p','调用次数配置无效，请检查环境变量。',box);
    if(quota.micros)for(const [k,v] of Object.entries(quota.micros)){
      el('p',periods[k]+'已预留 '+usd(v.reserved)+'，剩余 '+usd(v.remaining)+'，上限 '+usd(v.limit),box);
    }else el('p',p?'预算未配置或无效，云端请求会被拦截。':'选择项目后查看费用预算。',box);
    el('p','费用为估算。发送后即使超时也保留预留额。刷新可查看最新数字。',box);
  }
  button(root,'检测本机 Ollama 模型列表（不推理）',async()=>{if(confirm('确认仅访问本机 Ollama 模型列表？不下载、不加载模型、不发送源码。'))show(root,await api(url+'/local-check','POST',{confirmed:true}))});
  const profiles=await api('/ai-profiles');
  const form=el('article','新增或修改模型配置',root);el('p','凭据只填环境变量名，不填实际密钥。保存配置不授予云端访问权限。同名配置会被更新。',form);
  const name=field(form,'配置名称'),model=field(form,'模型标识'),endpoint=field(form,'兼容接口基础地址','input','http://127.0.0.1:11434/v1'),key=field(form,'凭据环境变量名（本地无密钥可留空）');
  button(form,'保存配置',async()=>{if(!name.value.trim()||!model.value.trim())throw Error('请填写配置名与模型');if(key.value&&!/^[A-Za-z_][A-Za-z0-9_]*$/.test(key.value))throw Error('只允许环境变量名');const u=new URL(endpoint.value);if(u.username||u.password||u.search||u.hash||!['http:','https:'].includes(u.protocol)|| (u.protocol==='http:'&&!['127.0.0.1','[::1]'].includes(u.hostname)))throw Error('仅允许回环HTTP或HTTPS，不允许URL凭据');if(confirm('确认保存或更新模型配置？不会立即调用。')){await api('/ai-profiles','POST',{name:name.value.trim(),model:model.value.trim(),base_url:endpoint.value.trim(),api_key_env:key.value.trim(),provider:'openai-compatible'});await render()}});
  for(const m of data.profiles){const profile=profiles.find(x=>x.id===m.profile_id),a=el('article',`模型 #${m.profile_id} · ${profile?.name||''}`,root);el('p',profile?.model||'',a);el('p',m.local===true?'回环本地接口':m.local===false?'云端接口':'接口配置无效',a);const labels={select_project:'请选择项目',invalid_endpoint_or_policy:'接口或全局策略配置无效',import_inspection_only:'导入项目只读门禁',source_project_local_only:'已启用源码上下文，仅允许本地模型',cloud_disabled:'云端总开关关闭',endpoint_not_authorized:'接口未获授权',credential_missing:'未配置凭据',credential_binding_invalid:'凭据绑定无效',project_grant_missing:'缺少项目模型授权',daily_call_limit:'每日调用额度已用完',monthly_call_limit:'每月调用额度已用完',budget_or_price_not_ready:'费用预算或价格未配置/超限'};for(const code of m.blockers)el('p','待处理：'+(labels[code]||code),a);if(m.estimate_usd!==null)el('p','固定文本测试预计预留：$'+m.estimate_usd.toFixed(6),a);if(m.synthetic_probe_eligible&&p){button(a,'预览一次云端连接测试',async()=>{const base=url+`/projects/${p}/profiles/${m.profile_id}/probe`,x=await api(base+'-preview','POST');show(a,x);button(a,'确认发送固定测试文本（可能收费）',async()=>{if(confirm('仅发送显示的固定文本，可能产生费用；授权只使用一次。'))show(a,await api(base+'/'+x.id,'POST',{confirmed:true,fingerprint:x.fingerprint}))})})}}
  el('p','模型连接成功不等于推理质量通过，导入项目自动修复模型标签须通过本机环境变量配置。',root);return true;
 }

 if(page==='整改工作区'){
  const p=pid(), base=`/project-inspection/projects/${p}`;
  el('p','此工作区绑定第24次已确认的整改任务和原始导入基线。上传候选 ZIP 后仅进行路径、文件类型、大小和 SHA-256 差异核验；保存的是独立快照，不执行代码、不修改原始项目，也不开放自动合并。',root);
  const data=await api(base+'/remediation-tasks');
  let tasks=data.tasks.filter(x=>x.current===true);
  const oldIssues=[...new Set(data.tasks.filter(x=>!tasks.some(t=>t.plan.issue.issue_id===x.plan.issue.issue_id)).map(x=>x.plan.issue.issue_id))];
  for(const id of oldIssues){const card=el('article','已失效任务授权历史 '+id.slice(0,12),root);try{await testIntentPanel(card,base+'/remediation-tasks/'+id+'/workspace',[])}catch(e){el('p',e.message,card)}}
  if(!tasks.length){el('p','当前项目没有有效的已确认整改任务。请先在“导入项目检查”完成问题复核并登记任务规格。',root);return true}
  const choice=field(root,'选择当前整改问题','select');
  for(const r of tasks){const i=r.plan.issue;el('option',`${i.code} · ${i.path||'项目级'} · ${i.issue_id.slice(0,12)}`,choice).value=i.issue_id;}
  if(selectedProject===String(p)&&tasks.some(t=>t.plan.issue.issue_id===selectedIssue))choice.value=selectedIssue;
  selectedProject=String(p);selectedIssue=choice.value;
  choice.onchange=()=>{if(busy){choice.value=selectedIssue;return;}selectedIssue=choice.value;render();};
  tasks=tasks.filter(t=>t.plan.issue.issue_id===choice.value);
  for(const row of tasks){
   const issue=row.plan.issue, id=issue.issue_id, path=base+'/remediation-tasks/'+id+'/workspace';
   const card=el('article',`${issue.code||'问题'} · ${issue.path||'项目级'} · ${row.plan.review.priority||''}`,root);
   show(card,{issue,review:row.plan.review,baseline:row.plan.baseline_fingerprint,task_fingerprint:row.approval_fingerprint,execution_allowed:false});
   await guidedProgress(card,path);
   const controlPath=path.replace(/\/workspace$/,'/control');
   const controlPanel=el('section','',card);el('h4','整改控制（R08B）',controlPanel);
   const control=await api(controlPath);show(controlPanel,control);
   el('p','暂停阻止新操作并使旧审批失效；不会立即停止已经启动的容器或模型。恢复需要重新申请审批。',controlPanel);
   button(controlPanel,control.paused?'人工确认恢复':'暂停整改',async()=>{if(confirm('确认切换整改状态？不会自动启动代码。')){await api(controlPath,'POST',{action:control.paused?'resume':'pause',fingerprint:control.approval,confirmed:true});await render()}});
   button(controlPanel,'质量前置检查（不代表验收）',async()=>show(controlPanel,await api(controlPath+'/quality')));
   try{await guidedAcceptance(card,path,issue);}catch(e){el('p','独立验收界面暂不可用：'+e.message,card);}
   const learnPath=path.replace(/\/workspace$/,'/learning');
   button(controlPanel,'查询研发失败观察及有效状态（R08C）',async()=>{
    const x=await api(learnPath);show(controlPanel,x);
    for(const k of x.observations.filter(r=>r.status==='approved')){
     button(controlPanel,'撤回经验 #'+k.knowledge_id,async()=>{
      if(confirm('确认撤回？历史保留，后续知识库检索排除。')){show(controlPanel,await api(learnPath+'/'+k.intent_id+'/withdraw','POST',{fingerprint:k.fingerprint,confirmed:true}));await render()}
     });
    }
   });
   const draftPath=path.replace(/\/workspace$/,'/repair-draft');
   const draftPanel=el('section','',card);el('h4','AI 修复草案（手动交换，不自动调用模型）',draftPanel);
   const paths=field(draftPanel,'基线 Python 文件白名单（每行一个路径）','textarea',issue.path&&issue.path.endsWith('.py')?issue.path:'');
   sourcePicker(draftPanel,path,paths);
   const contextBox=field(draftPanel,'待人工复核的 AI 输入（含源码）','textarea');contextBox.readOnly=true;
   button(draftPanel,'生成本地源码上下文',async()=>{const x=await api(draftPath+'/context','POST',{paths:paths.value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean)});contextBox.value=JSON.stringify(x,null,2)});
   const draftInput=field(draftPanel,'粘贴 AI 返回的 JSON 草案','textarea');
   const modelPath=path.replace(/\/workspace$/,'/repair-model');
   el('p','可选：本地 Ollama 自动生成草案，默认关闭。请先在本机配置 R06C，确认模型服务禁止外发。调用不会保存或执行候选代码。',draftPanel);
   const modelPreview=el('div','',draftPanel);
   button(draftPanel,'预览一次本地模型调用（不发送）',async()=>{const x=await api(modelPath+'/preview','POST',{paths:paths.value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean)});modelPreview.replaceChildren();show(modelPreview,x);button(modelPreview,'确认发送所示源码至本机模型',async()=>{if(!confirm('确认发送所选源码给本机 Ollama？须确认服务不向外转发；本次授权仅一次，不会保存或执行源码。'))return;const r=await api(modelPath+'/'+x.id+'/run','POST',{fingerprint:x.fingerprint,confirmed:true});show(modelPreview,r.receipt);if(r.draft)draftInput.value=JSON.stringify(r.draft,null,2)})});
   button(draftPanel,'查看本地模型调用历史',async()=>show(draftPanel,await api(modelPath)));
   const draftResult=el('div','',draftPanel);
   button(draftPanel,'校验草案、预览差异及依赖影响',async()=>{const body=JSON.parse(draftInput.value);const x=await api(draftPath+'/preview','POST',body);draftResult.replaceChildren();showRepairPreview(draftResult,x);button(draftResult,'批准保存独立候选版本',async()=>{if(confirm('确认保存该草案？依赖影响仅为静态分析线索，仍需完整回归测试。')){show(draftResult,await api(draftPath+'/save','POST',{...body,approval:x.approval,confirmed:true}));}})});
   const f=field(card,'选择候选源码 ZIP');f.type='file';f.accept='.zip,application/zip';
   const result=el('div','',card);
   let preview=null;
   async function upload(url,method,approval){
    const file=f.files&&f.files[0];if(!file)throw Error('请先选择候选源码 ZIP');
    if(file.size>8*1024*1024)throw Error('候选 ZIP 最大 8 MiB');
    const headers={'Content-Type':'application/zip'};if(approval)headers['X-UDF-Approval']=approval;
    const r=await fetch('/api'+url,{method,credentials:'same-origin',headers,body:file});
    const x=await r.json();if(!r.ok)throw Error(JSON.stringify(x.detail||x));return x;
   }
   button(card,'预览源码差异（只读）',async()=>{
    preview=await upload(path+'/preview','POST');
    result.replaceChildren();show(result,preview);
    el('p','差异仅说明文件新增、删除或修改；尚未执行测试或代码。',result);
    button(result,'保存为独立候选快照',async()=>{
     if(!confirm('确认保存此候选源码快照？不会执行或合并到原工程。'))return;
     const saved=await upload(path,'POST',preview.approval);
     show(result,saved);el('p','候选快照已保存，仍不可执行。',result);
     const revisions=await api(path);show(result,revisions);
     await render();
    });
   });
   try{
    const revisions=await api(path);
    for(const rev of revisions.revisions){const a=el('a','已有候选快照 '+rev.revision.slice(0,12),card);a.href='/api'+path+'/'+rev.revision;a.download='udf-workspace-'+rev.revision.slice(0,12)+'.zip'}
    if(revisions.revisions.length){
     const iterPath=path.replace(/\/workspace$/,'/repair-iteration');
     const ip=el('section','',card);el('h4','连续候选版本修复（R06D）',ip);
     const chain=await api(iterPath);show(ip,chain);
     const parent=field(ip,'父版本（已登记链仅允许当前末端）','select');
     for(const r of revisions.revisions.filter(r=>!chain.head||r.revision===chain.head))el('option',r.revision,parent).value=r.revision;
     const files=field(ip,'允许修改的现有 Python 文件（每行一个）','textarea',issue.path||'');
     sourcePicker(ip,path,files,parent);
     const input=field(ip,'待人工复核的 AI 上下文','textarea');input.readOnly=true;
     const output=field(ip,'粘贴 AI JSON 草案（含 parent_revision）','textarea');const result=el('div','',ip);
     button(ip,'生成父版本上下文（不发送）',async()=>{input.value=JSON.stringify(await api(iterPath+'/context','POST',{parent_revision:parent.value,paths:files.value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean)}),null,2)});
     const obs=field(ip,'可选：R08C 经验知识 ID（最多3个，以空格分隔；先查询经验）');
     const obsIds=()=>obs.value.trim()?obs.value.trim().split(/\s+/).map(positive):[];
     const know=field(ip,'可选：R12E 已批准通用建议 ID（最多3条，空格分隔）');
     const knowIds=()=>know.value.trim()?know.value.trim().split(/\s+/):[];
     button(ip,'查询本项目获授权的通用建议',async()=>{result.replaceChildren();show(result,await api('/v91/projects/'+project.value+'/review-knowledge'))});
     button(ip,'预览父版本本地模型调用（不发送）',async()=>{const x=await api(modelPath+'/preview','POST',{parent_revision:parent.value,paths:files.value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean),observation_ids:obsIds(),review_knowledge_ids:knowIds()});result.replaceChildren();show(result,x);button(result,'确认发送所示源码至本地模型',async()=>{if(!confirm('已检查发送内容及本地离线配置？调用不会保存或执行代码。'))return;const r=await api(modelPath+'/'+x.id+'/run','POST',{fingerprint:x.fingerprint,confirmed:true});show(result,r);if(r.draft)output.value=JSON.stringify(r.draft,null,2)})});
     const failedGrant=field(ip,'R08 失败诊断报告 intent_id（从下方失败诊断复制）');
     const failedFingerprint=field(ip,'R08 失败诊断报告 fingerprint');
     button(ip,'预览依据失败证据的模型修复（不发送）',async()=>{
      const x=await api(modelPath+'/preview','POST',{parent_revision:parent.value,paths:files.value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean),failure_grant:failedGrant.value.trim(),failure_fingerprint:failedFingerprint.value.trim(),observation_ids:obsIds(),review_knowledge_ids:knowIds()});
      result.replaceChildren();show(result,x);
      button(result,'确认一次失败驱动模型调用',async()=>{if(!confirm('已核查实际发送源码和失败信号，并确认本机离线？此调用不执行、不保存代码。'))return;const r=await api(modelPath+'/'+x.id+'/run','POST',{fingerprint:x.fingerprint,confirmed:true});show(result,r);if(r.draft)output.value=JSON.stringify(r.draft,null,2)});
     });
     button(ip,'预览连续修复与累计影响',async()=>{const body=JSON.parse(output.value);const x=await api(iterPath+'/preview','POST',body);result.replaceChildren();showRepairPreview(result,x);button(result,'批准保存下一候选版本',async()=>{if(confirm('确认追加独立候选版本？不会执行代码。')){show(result,await api(iterPath+'/save','POST',{...body,approval:x.approval,confirmed:true}));await render()}})});
    }
    await testIntentPanel(card,path,revisions.revisions);
   }catch(e){el('p','尚无候选快照，或当前任务已失效。',card)}
  }
  return true;
 }
 if(page==='导入项目检查'){
  symbolPanel(root);
  el('p','本地静态检查支持源码 ZIP。原有预览与登记上限 25 MB，分批检查上限 40 MB。请先排除数据库、密钥、客户资料及虚拟环境。本操作不解压、不执行、不安装、不上传给AI，也不注册研发项目。',root);
  const file=field(root,'选择源码 ZIP');file.type='file';file.accept='.zip,application/zip';
  reviewComparePanel(root,el,field,button);
  projectImpactPanel(root,el,field,button);
  const batch=el('article','',root);
  el('h3','分批检查 · 仅本机预览',batch);
  el('p','最多 6000 个条目、展开后共 80 MB。每批 100 个候选文件，单文件超出 512 KB 跳过。仅静态检查，结果不会写入正式整改台账。',batch);
  const mode=field(batch,'检查范围','select');
  el('option','深度检查 · Python、JS、TS 语法及函数体',mode).value='deep';
  el('option','原有分批检查 · 与旧报告比较',mode).value='basic';
  const output=el('div','',batch);
  mode.onchange=()=>output.replaceChildren();
  file.addEventListener('change',()=>output.replaceChildren());
  button(batch,'分批检查并生成整改清单',async()=>{
    const f=file.files[0];
    output.replaceChildren();
    if(!f||f.size>40000000)throw Error('请选择不超过 40 MB 的源码 ZIP');
    file.disabled=mode.disabled=true;
    el('p','正在扫描本地文件并核对跨批次引用…',output);
    try{
      const response=await fetch('/api/project-inspection/batch-review?enhanced='+(mode.value==='deep'),{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/zip'},body:f});
      const d=await response.json();
      output.replaceChildren();
      if(!response.ok)throw Error(d.detail||'扫描失败');
      el('h3',f.name+' · '+d.batches.length+' 批 · '+d.task_total+' 条待复核',output);
      el('p','静态规则分析 '+d.analyzed+' 个文件，基础统计 '+d.inventory_only+' 个，跳过 '+d.skipped_total+' 个。',output);
      el('p',Object.entries(d.languages).map(([k,v])=>k+' '+v).join('  ·  ')||'没有完成读取的文件。',output);
      el('p','本地依赖 '+d.local_edges+' 条 · SQL 表 '+d.sql_tables+' 张 · 引用 '+d.sql_references+' 条 · 测试命名 '+d.tests_named+' 个',output);
      for(const msg of d.limits)el('p',msg,output);
      if(d.deep){
        const c=d.deep.counts;
        el('p','深度解析 · 完整 '+(c.ok||0)+'，部分 '+(c.partial||0)+'，语法异常 '+(c.syntax||0)+'，超限 '+(c.limit||0)+'，不可用 '+(c.unavailable||0)+' · 识别函数 '+d.deep.functions,output);
        if(c.unavailable)el('p','深度解析进程未完成，请检查安装依赖或缩小范围。当前保留基础检查结果。',output);
        if(d.deep.partial){
          const gap=el('details','',output);el('summary','查看深度检查缺口',gap);
          const labels={syntax:'语法异常',partial:'引用未确认',limit:'达到上限',unavailable:'解析未完成'};
          for(const [path,state] of Object.entries(d.deep.coverage))if(state!=='ok')el('p',path+' · '+labels[state],gap);
        }
        const refs=d.dependency_index.most_referenced.filter(x=>x.direct_dependents>0).slice(0,5);
        if(refs.length)el('p','优先回归 · '+refs.map(x=>x.path+'（'+x.direct_dependents+' 个文件直接引用）').join('、'),output);
      }
      if(d.graph_partial)el('p','依赖分析不完整，请按模块复查。',output);
      if(d.task_total>d.tasks.length)el('p','清单显示前 '+d.tasks.length+' 条，请缩小范围重扫。',output);
      const download=(text,suffix,type)=>{
        const href=URL.createObjectURL(new Blob([text],{type}));
        const a=document.createElement('a');a.href=href;a.download='UDF-review-'+d.archive_sha256.slice(0,12)+suffix;a.click();
        setTimeout(()=>URL.revokeObjectURL(href),1000);
      };
      button(output,'下载中文整改清单（TXT）',()=>{
        const rows=['UDF · 项目静态检查与复测清单','源包 SHA-256  '+d.archive_sha256,
          '扫描批次 '+d.batches.length+'　静态规则分析 '+d.analyzed+'　基础统计 '+d.inventory_only+'　跳过 '+d.skipped_total,
          '语言分布　'+Object.entries(d.languages).map(([k,v])=>k+' '+v).join('、'),
          '本地依赖 '+d.local_edges+'　SQL 表 '+d.sql_tables+'　引用 '+d.sql_references+'　测试命名 '+d.tests_named,
          ...d.limits,'','共 '+d.task_total+' 条待复核，本文件列出 '+d.tasks.length+' 条。',
          'P0 优先排查敏感内容，P1 核实结构与功能影响，P2 检查维护和扫描范围。'];
        d.tasks.forEach((x,i)=>{
          rows.push('',(i+1)+'. '+x.priority+'　'+x.title,'位置　'+(x.path||'项目范围')+(x.line?' · 第 '+x.line+' 行':''));
          if(x.related_count)rows.push('关联文件　'+x.related.join('、')+(x.peer_line?' 第 '+x.peer_line+' 行':''));
          if(x.dependents)rows.push('直接引用文件数 '+x.dependents);
          rows.push('建议　'+x.suggestion,'复测　'+x.retest,'[ ] 已核实　[ ] 已修复　[ ] 已复测　[ ] 无需修改','记录　');
        });
        rows.push('','跳过文件　'+d.skipped_total+' 个，列出 '+d.skipped.length+' 个');
        for(const x of d.skipped)rows.push(x.reason+'　'+x.path);
        download('\uFEFF'+rows.join('\r\n'),'.txt','text/plain;charset=utf-8');
      });
      button(output,'下载检查报告与复测清单（JSON）',()=>download(JSON.stringify(d,null,2),'.json','application/json'));
      const skips=el('details','',output);
      el('summary','跳过文件与原因（'+d.skipped_total+'）',skips);
      for(const x of d.skipped)el('p',x.reason+' · '+x.path,skips);
      for(const level of ['P0','P1','P2']){
        const items=d.tasks.filter(x=>x.priority===level);
        if(!d.priorities[level])continue;
        const group=el('details','',output);
        group.open=level==='P0'||d.task_total<12;
        el('summary',level+' · '+d.priorities[level]+' 条待复核',group);
        for(const task of items){
          const card=el('article','',group);
          el('strong',task.title,card);
          el('p',(task.path||'项目范围')+(task.line?' · 第 '+task.line+' 行':''),card);
          if(task.related_count)el('p','关联文件 '+task.related.join('、')+(task.peer_line?' 第 '+task.peer_line+' 行':''),card);
          if(task.dependents)el('p','有 '+task.dependents+' 个文件直接引用，建议联合回归。',card);
          el('p','建议　'+task.suggestion,card);el('p','复测　'+task.retest,card);
        }
      }
    }catch(e){output.replaceChildren();el('p','未完成检查。'+e.message,output);throw e}
    finally{file.disabled=mode.disabled=false}
  });
  const result=el('article','',root);
  const name=field(root,'登记项目名称'),slug=field(root,'项目英文标识（小写字母、数字、下划线或短横线）');
  const imported=el('article','',root);
  button(root,'预览正式登记（仅审查基线）',async()=>{const f=file.files[0];if(!f||f.size>25000000)throw Error('请选择不超过25 MB的ZIP');const params=new URLSearchParams({name:name.value,slug:slug.value});const upload=async(path)=>{const r=await fetch('/api/project-inspection/'+path,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/zip'},body:f});const x=await r.json();if(!r.ok)throw Error(JSON.stringify(x.detail||x));return x};const x=await upload('import-preview?'+params);imported.replaceChildren();el('p',x.coverage.notice,imported);el('p',x.workspace_check.message+' 已排除 '+x.plan.excluded_paths.length+' 项，请查看清单。',imported);el('p','以下筛选源码将保存在本地数据库及其备份中，不建立可执行目录。请审查文件清单并确认已排除隐私资料。',imported);show(imported,x);button(imported,'批准登记并保存基线',async()=>{if(!confirm('确认保存筛选后的源码和诊断报告？不会执行代码。'))return;params.set('approval',x.approval_fingerprint);const y=await upload('register?'+params);show(imported,y);const a=el('a','下载已保存的筛选源码基线',imported);a.href='/api/project-inspection/projects/'+y.project_id+'/snapshot';a.download='udf-import-'+y.project_id+'.zip';button(imported,'打开刚导入的项目',async()=>{await loadProjects(y.project_id);page='导入项目检查';await render()});});});
  button(root,'查询已登记项目基线（顶部选择项目）',async()=>{const p=pid();show(imported,await api('/project-inspection/projects/'+p+'/baseline'));const a=el('a','下载筛选源码基线',imported);a.href='/api/project-inspection/projects/'+p+'/snapshot';a.download='udf-import-'+p+'.zip'});
  button(root,'预览项目整改台账（顶部选择项目）',async()=>{const p=pid(),path='/project-inspection/projects/'+p+'/issues';const x=await api(path+'-preview');imported.replaceChildren();el('p','以下是需人工复核的候选问题，不是已确认缺陷或可执行研发任务。',imported);show(imported,x);button(imported,'批准保存整改台账',async()=>{if(confirm('确认登记待复核问题？不会执行代码。'))show(imported,await api(path,'POST',{fingerprint:x.approval_fingerprint}))})});
  button(root,'分析已导入项目架构',async()=>{imported.replaceChildren();el('p','仅静态依赖线索，不代表运行时调用或已确认缺陷。',imported);show(imported,await api('/project-inspection/projects/'+pid()+'/architecture'))});
  button(root,'预览架构补充台账',async()=>{const path='/project-inspection/projects/'+pid()+'/architecture-issues';const x=await api(path+'-preview');imported.replaceChildren();el('p','只登记循环依赖和歧义导入线索；不会覆盖原台账或执行代码。',imported);show(imported,x);button(imported,'批准登记架构线索',async()=>{if(confirm('确认登记待复核架构线索？'))show(imported,await api(path,'POST',{fingerprint:x.approval_fingerprint}))})});
  button(root,'查询架构补充台账',async()=>{imported.replaceChildren();show(imported,await api('/project-inspection/projects/'+pid()+'/architecture-issues'))});
  button(root,'查询已保存整改台账',async()=>{imported.replaceChildren();show(imported,await api('/project-inspection/projects/'+pid()+'/issues'))});
  button(root,'逐条复核整改问题',async()=>{const p=pid(),path='/project-inspection/projects/'+p+'/issue-reviews';const x=await api(path);imported.replaceChildren();el('p','复核仅记录人工判断及验收条件，不会关闭问题或执行研发。',imported);for(const row of x.issues){const a=el('article',`${row.issue.code} · ${row.issue.path||'项目级'} · ${row.issue.line||'-'} · ${row.status}`,imported);show(a,row);const decision=field(a,'复核决定','select');for(const [v,t] of Object.entries({confirmed:'确认问题',dismissed:'标记误报或不适用',needs_review:'重新待复核'}))el('option',t,decision).value=v;const priority=field(a,'优先级','select');for(const v of ['P0','P1','P2','P3'])el('option',v,priority).value=v;const rationale=field(a,'复核理由','textarea'),acceptance=field(a,'验收条件（确认问题必填）','textarea');const preview=el('div','',a);button(a,'预览复核决定',async()=>{const body={decision:decision.value,priority:decision.value==='confirmed'?priority.value:null,rationale:rationale.value,acceptance:decision.value==='confirmed'?acceptance.value:''};const target=path+'/'+row.issue.issue_id;const plan=await api(target+'/preview','POST',body);preview.replaceChildren();show(preview,plan);button(preview,'批准保存复核',async()=>{if(!confirm('确认保存人工复核？不执行代码。'))return;const saved=await api(target,'POST',{...body,fingerprint:plan.approval_fingerprint});preview.replaceChildren();show(preview,saved);el('p','已保存，请重新查询最新复核记录。',preview)})})}});
  button(root,'登记已确认问题的整改任务',async()=>{const p=pid(),base='/project-inspection/projects/'+p;const x=await api(base+'/issue-reviews');imported.replaceChildren();el('p','任务仅为已批准的整改规格，不开放执行。',imported);for(const row of x.issues.filter(r=>r.status==='confirmed')){const a=el('article',row.issue.code+' · '+(row.issue.path||'项目级'),imported);const path=base+'/remediation-tasks/'+row.issue.issue_id;button(a,'预览整改任务',async()=>{const plan=await api(path+'/preview');show(a,plan);button(a,'批准登记任务',async()=>{if(confirm('确认登记任务规格？不会执行代码。'))show(a,await api(path,'POST',{fingerprint:plan.approval_fingerprint}))})})}});
  button(root,'查询整改任务及有效状态',async()=>{imported.replaceChildren();show(imported,await api('/project-inspection/projects/'+pid()+'/remediation-tasks'))});
  const labels={TODO_COMMENT_REVIEW:'待办注释需复核',EMPTY_FUNCTION_REVIEW:'疑似空实现',EMPTY_TEST_REVIEW:'疑似空测试',NOT_IMPLEMENTED_REVIEW:'未实现异常需复核',COMMENT_SCAN_INCOMPLETE:'注释扫描不完整',SENSITIVE_PATH:'疑似敏感文件（已跳过）',POSSIBLE_SENSITIVE_CONTENT:'疑似敏感文本',PYTHON_PARSE_ERROR:'Python 语法解析失败',DYNAMIC_EXECUTION_REVIEW:'动态执行需审核',RISKY_CALL_REVIEW:'潜在高风险调用需人工复核',BARE_EXCEPT_REVIEW:'裸 except 需复核',NO_PYTHON_TEST_FILE_DETECTED:'未检测到常规 Python 测试文件'};
  button(root,'开始只读检查',async()=>{const f=file.files[0];if(!f||f.size>25000000)throw Error('请选择不超过25 MB的ZIP');if(!confirm('确认仅检查此本地源码包？'))return;result.replaceChildren();const r=await fetch('/api/project-inspection/preview',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/zip'},body:f});const x=await r.json();if(!r.ok)throw Error(JSON.stringify(x.detail||x));el('h3','静态检查结果',result);el('p',`Python 文件：${x.python_files_analyzed}；测试文件：${x.python_test_files_detected}；发现：${x.findings.length}；跳过：${x.skipped.length}`,result);for(const item of x.findings)el('p',`${labels[item.code]||item.code}：${item.path||'项目级'}${item.line?' 第'+item.line+'行':''}`,result);for(const line of x.limitations)el('p',line,result);show(result,x);button(result,'下载诊断报告 JSON',()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(x,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='udf-project-inspection.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)})});return true;
 }

 if(page==='组件仓库'){
  const p=pid(),path=`/v84/projects/${p}/packages`,rows=await api(path);
  el('p','仅登记及预览 Python 源码，不安装或执行。授权撤销不删除已复制的源码。',root);
  const name=field(root,'组件英文名称'),version=field(root,'版本','input','1.0.0'),files=field(root,'文件 JSON（路径对应源码）','textarea','{"example/__init__.py":""}'),deps=field(root,'依赖组件 ID JSON','textarea','[]');
  button(root,'登记组件草案',async()=>{const body={name:name.value,version:version.value,files:JSON.parse(files.value),dependencies:JSON.parse(deps.value)};if(confirm('确认登记组件草案？')){await api(path,'POST',body);await render()}});
  for(const r of rows){const a=el('article',`${r.name} ${r.version} · ${r.status}`,root);show(a,r);
   button(a,'查看源码',async()=>show(a,await api(`${path}/${r.id}`)));
   if(r.status==='draft')button(a,'批准组件',async()=>{const detail=await api(`${path}/${r.id}`);show(a,detail);if(confirm('确认已审查此组件及依赖？')){await api(`${path}/${r.id}/approve`,'POST',{fingerprint:r.fingerprint,approved:true});await render()}});
   if(r.status==='approved'){const target=field(a,'目标项目 ID');for(const action of ['grant','revoke'])button(a,action==='grant'?'授权共享':'撤销共享',async()=>{const id=positive(target.value);if(confirm(`确认对项目 ${id} 执行 ${action==='grant'?'授权':'撤权'}？`)){await api(`${path}/${r.id}/${action}`,'POST',{target_id:id,fingerprint:r.fingerprint,approved:true});await render()}})}
   if(r.status!=='withdrawn')button(a,'撤回组件',async()=>{if(confirm('确认撤回此版本？')){await api(`${path}/${r.id}/withdraw`,'POST',{fingerprint:r.fingerprint,approved:true});await render()}});
  }
  const cid=field(root,'待复用组件 ID'),fp=field(root,'组件指纹');button(root,'预览授权组件',async()=>show(root,await api(path+'/preview','POST',{component_id:positive(cid.value),fingerprint:fp.value})));return true;
 }
 if(page==='成员管理'){
  el('p','仅限本机管理员操作，不支持多人网络部署。成员只有只读权限；新令牌只显示一次，请安全保存，不要截图或发送。恢复旧数据库后旧成员全部停用，需创建新成员并重新授权。',root);
  const path='/v85/admin/members',name=field(root,'成员英文名称');
  button(root,'创建成员',async()=>{if(confirm('确认创建只读成员账户？')){const result=await api(path,'POST',{name:name.value});const a=el('article',`成员 #${result.id} ${result.name}`,root);const token=field(a,'一次性令牌（离开页面后不再显示）','input',result.token);token.readOnly=true;button(a,'清除令牌显示',()=>{token.value='';a.remove()})}});
  const mid=field(root,'成员 ID'),role=field(root,'项目角色','select');el('option','项目观察员',role).value='viewer';el('option','任务查看员',role).value='task_reader';
  button(root,'授权当前项目',async()=>{const m=positive(mid.value),p=pid();if(confirm(`确认成员 ${m} 获得项目 ${p} 的只读权限？`))show(root,await api(`${path}/${m}/projects/${p}`,'PUT',{role:role.value}))});
  button(root,'撤销当前项目权限',async()=>{const m=positive(mid.value),p=pid();if(confirm(`确认撤销成员 ${m} 的项目 ${p} 权限？`))show(root,await api(`${path}/${m}/projects/${p}`,'DELETE'))});
  button(root,'轮换成员令牌',async()=>{const m=positive(mid.value);if(confirm(`确认轮换成员 ${m} 的令牌？旧令牌立即失效。`)){const result=await api(`${path}/${m}/rotate-token`,'POST');const a=el('article',`成员 #${result.id} 新令牌`,root);const token=field(a,'一次性令牌','input',result.token);token.readOnly=true;button(a,'清除令牌显示',()=>{token.value='';a.remove()})}});
  button(root,'停用成员',async()=>{const m=positive(mid.value);if(confirm(`确认停用成员 ${m} 的全部访问？`))show(root,await api(`${path}/${m}/disable`,'POST'))});return true;
 }
 if(page==='策略实验'){
  const p=pid(),path=`/v86/projects/${p}/experiments`,data=await api(`/v64/projects/${p}/strategies`),profiles=await api('/ai-profiles');
  el('p','仅限本地模型。实验最多12次调用，不自动启用策略。',root);
  const model=field(root,'模型','select');for(const x of profiles)el('option',`#${x.id} ${x.model}`,model).value=x.id;
  const a=field(root,'基准策略','select'),b=field(root,'候选策略','select');for(const x of data.versions){for(const n of [a,b])el('option',`#${x.id} ${x.role} ${x.body||''}`.slice(0,100),n).value=x.id}
  button(root,'执行策略对照实验',async()=>{const base=data.versions.find(x=>x.id===positive(a.value)),candidate=data.versions.find(x=>x.id===positive(b.value));if(!base||!candidate||base.role!==candidate.role||base.id===candidate.id)throw Error('请选择同岗位的不同策略');if(confirm('确认执行最多12次本地模型调用？'))show(root,await api(path,'POST',{role:base.role,profile_id:positive(model.value),baseline_id:base.id,candidate_id:candidate.id,baseline_fingerprint:base.fingerprint,candidate_fingerprint:candidate.fingerprint,approved:true}))});
  show(root,await api(path));return true;
 }

 if(page==='研发策略'){
  const p=pid(),path=`/v64/projects/${p}/strategies`,data=await api(path);
  const roles={analyst:'需求分析师',architect:'架构师',pm:'项目经理',developer:'程序员',tester:'测试员',reviewer:'审查员'};
  const role=field(root,'岗位','select');for(const [v,t] of Object.entries(roles))el('option',t,role).value=v;
  const body=field(root,'策略参考（不得填写密钥）','textarea');body.maxLength=2000;
  button(root,'保存策略草案',async()=>{if(!body.value.trim())throw Error('请输入策略');await api(path,'POST',{role:role.value,body:body.value});await render()});
  for(const [r,label] of Object.entries(roles)){
   const a=el('article',label+' · 当前版本 '+(data.active[r]??'默认'),root);
   const activate=async id=>{if(confirm('确认变更当前岗位策略？已绑定的步骤不受影响。')){await api(`${path}/roles/${r}/activate`,'POST',{strategy_id:id,expected_active:data.active[r]??null,approved:true});await render()}};
   if(data.active[r]!=null)button(a,'停用自定义策略',()=>activate(null));
   for(const v of data.versions.filter(x=>x.role===r)){const b=el('article',`#${v.id} ${v.approved?'已批准':'待批准'}`,a);show(b,v);
    if(!v.approved)button(b,'批准策略',async()=>{if(confirm('确认已审查策略内容？')){await api(`${path}/${v.id}/approve`,'POST',{fingerprint:v.fingerprint,approved:true});await render()}});
    else if(data.active[r]!==v.id)button(b,'启用或回退至此版本',()=>activate(v.id));
   }
  }return true;
 }
 if(page==='研发总览'){
  el('p','金额为预留估算，非实际账单；运行中记录不一定是异常中断。模型项目授权通过不代表全部调用门禁通过。',root);
  const v=await api(`/v57/projects/${pid()}/overview`);el('h3','预算预留（美元，UTC）',root);for(const [k,label] of Object.entries({daily:'今日',monthly:'本月全局',project_monthly:'本月当前项目'}))el('p',`${label}：$${v.reserved_usd[k].toFixed(6)} / ${v.limits_usd?'$'+v.limits_usd[k]:'未完整配置'}`,root);el('h3','模型项目授权检查',root);for(const m of v.model_project_gates)el('p',`模型 #${m.profile_id}：${m.project_gate_allowed?'项目门禁通过':'未通过'}`,root);el('h3','全局运行中记录（非中断判定）',root);for(const [k,label] of Object.entries({schedules:'调度',autoflows:'自动研发',queues:'队列',validations:'验证',steps:'员工步骤',repairs:'修复'}))el('p',`${label}：${v.running_counts[k]}`,root);return true;
 }
 if(page==='恢复与交付'){
  el('p','先停止 UDF 及外部写入程序。以下为离线命令帮助，不会在网页执行。',root);
  for(const cmd of ['python -m app.interruption','python -m app.version_checkpoint --help','python -m app.bootstrap --help','python -m app.rollback --help','python -m app.release --help','python -m app.deploy --help','python -m app.upgrade --help','python -m app.upgrade_recovery --help','python -m app.maintenance --help'])el('pre',cmd,root);
  el('p','先备份，再恢复至独立目录；不要覆盖正式业务数据。正式交付须核查质量证据并人工批准。',root);return true;
 }
 if(page==='经验反馈'){
  const p=pid(), lessons=await api(`/v35/projects/${p}/lessons`),tests=await api(`/projects/${p}/v2/test-runs`);
  for(const l of lessons.filter(x=>x.status==='approved')){
   const a=el('article',l.title,root),path=`/v56/projects/${p}/lessons/${l.id}/feedback`;
   show(a,await api(path));const t=field(a,'后续测试','select');el('option','请选择',t).value='';
   for(const x of tests.filter(x=>x.id!==l.test_id))el('option',`#${x.id} ${x.status}`,t).value=x.id;
   const o=field(a,'人工评价','select');for(const [v,label] of Object.entries({helpful:'有效',unhelpful:'无效',uncertain:'不确定'}))el('option',label,o).value=v;
   button(a,'提交经验反馈',async()=>{if(!t.value)throw Error('请选择测试');if(confirm('确认人工归因？测试结果不证明因果关系。')){await api(path,'POST',{test_id:Number(t.value),outcome:o.value});await render()}});
  }return true;
 }
 if(page==='任务拆解'){await taskPlan20(root,pid());return true}
 if(page==='自动修复'){
  const p=pid(),rows=await api(`/projects/${p}/v2/proposals`),profiles=await api('/ai-profiles'),sel=field(root,'修复模型','select');el('option','请选择',sel).value='';
  for(const m of profiles)el('option',`#${m.id} ${m.model}`,sel).value=m.id;
  for(const r of rows){const a=el('article',`#${r.id} ${r.title} · ${r.status}`,root),path=`/projects/${p}/v2/proposals/${r.id}`;
   button(a,'查看质量门禁',async()=>show(a,await api(path+'/quality')));
   const history=el('div','',a);
   button(a,'查看修复记录',async()=>repairHistory20(history,await api(path+'/repairs'),rows));
   if(r.status==='pending'){
    const cap=field(a,'累计修复上限（含已有尝试）','select');
    for(const n of [1,2,3])el('option',n+' 次',cap).value=String(n);
    button(a,'授权修复',async()=>{if(!sel.value)throw Error('请选择模型');if(confirm('确认向所选模型发送代码补丁及测试日志？累计上限 '+cap.value+' 次。云端可能产生费用。')){
     const result=await api(path+'/repair','POST',{profile_id:Number(sel.value),max_attempts:Number(cap.value),approved:true});
     repairHistory20(history,result.attempts,await api('/projects/'+p+'/v2/proposals'));
    }});
    button(a,'预览修复后审查',async()=>{const url=`/v52/projects/${p}/proposals/${r.id}/review`,v=await api(url);const b=el('article','独立人工审查',a);show(b,v);button(b,'执行独立本地 AI 审查',async()=>{if(!sel.value)throw Error('请选择独立审查模型');if(confirm('确认向所选本地模型发送补丁？'))show(b,await api(`/v62/projects/${p}/proposals/${r.id}/review`,'POST',{profile_id:Number(sel.value),fingerprint:v.fingerprint,approved:true}))});const note=field(b,'审查意见','textarea');button(b,'确认重新审查',async()=>{if(note.value.trim()&&confirm('确认已审查此补丁？这不是正式交付批准。')){show(b,await api(url,'POST',{fingerprint:v.fingerprint,note:note.value,approved:true}));}})});
   }
  }return true;
 }

 if(page==='项目创建'){
  const name=field(root,'项目名称'),slug=field(root,'英文标识（小写字母、数字、下划线或短横线）'),description=field(root,'项目简介','textarea');
  button(root,'创建项目',async()=>{if(!confirm('确认创建独立项目记录？'))return;const r=await api('/projects','POST',{name:name.value,slug:slug.value,description:description.value});await loadProjects(r.id);page='访谈';await render()});
  el('p','Python 工程初始化仍需停止 UDF 后执行 python -m app.bootstrap 项目ID --confirm-offline。',root);return true;
 }
 if(page==='模型评测'||page==='自动研发'){
  const profiles=await api('/ai-profiles');
  const selector=field(root,'模型配置','select');el('option','请选择模型',selector).value='';
  for(const p of profiles)el('option',`#${p.id} ${p.model}`,selector).value=p.id;
  function profileId(){const id=Number(selector.value);if(!profiles.some(p=>p.id===id))throw Error('请选择模型');return id}
  if(page==='模型评测'){
   button(root,'运行本地基础评测',async()=>{const id=profileId();if(confirm('确认运行三道本地评测题？'))show(root,await api(`/v45/evaluate/${id}`,'POST'))});
   button(root,'运行六维本地评测',async()=>{const p=pid(),id=profileId();if(confirm('确认运行六道本地评测题？'))show(root,await api(`/v82/projects/${p}/benchmark/${id}`,'POST',{approved:true}))});
   button(root,'查看六维评测历史',async()=>show(root,await api(`/v82/projects/${pid()}/benchmark/${profileId()}`)));
   button(root,'查看历史评测',async()=>show(root,await api(`/v45/evaluations/${profileId()}`)));return true;
  }
  const p=pid(),runs=await api(`/projects/${p}/v2/workflows`),autos=await api('/v41/workflows');
  el('p','自动调度默认关闭。启动前需配置 UDF_ENABLE_SCHEDULER=1；产物仍须人工审批。',root);
  for(const r of runs){const wid=r.workflow.id,a=el('article',`#${wid} ${r.workflow.title}`,root),auto=autos.find(x=>x.workflow_id===wid);show(a,{workflow:r.workflow,steps:r.steps,automation:auto||null});
   if(!auto)button(a,'预览六岗位模型计划',async()=>{
    const path=`/v63/workflows/${wid}`,req={minimum_rating:3,minimum_passed:3};
    const expected=await api(path+'/preview','POST',req),b=el('article','待批准模型计划',a);show(b,expected);
    button(b,'批准此模型计划',async()=>{if(confirm('确认按此计划执行本地研发？')){await api(path+'/authorize','POST',{...req,expected,approved:true});await render()}});
   });
   if(!auto)button(a,'授权本地自动研发',async()=>{const id=profileId();if(confirm(`确认工作流 ${wid} 使用模型 ${id} 自动生成草案？`)){await api(`/v41/workflows/${wid}/authorize`,'POST',{profile_id:id,approved:true});await render()}});
   if(auto&&['ready','waiting_approval'].includes(auto.state))button(a,'取消自动研发',async()=>{if(confirm('确认取消？')){await api(`/v41/workflows/${wid}/cancel`,'POST');await render()}});
   const validation=`/v43/projects/${p}/workflows/${wid}/validation`;
   button(a,'查询验证状态',async()=>show(a,await api(validation)));
   button(a,'预览代码变更',async()=>{const preview=await api(`/v34/projects/${p}/workflows/${wid}/proposal-preview`);const review=el('article','待验证代码变更',a);show(review,preview);const b=button(review,'确认暂存并运行隔离测试',async()=>{if(confirm(`确认验证工作流 ${wid}？不会正式交付。`)){show(review,await api(validation,'POST',{fingerprint:preview.fingerprint}));b.remove()}})});
  }return true;
 }
 return false;
}
function newProjectDraftPanel(parent,p,iid){
 const a=el('section','新软件源码候选（仅审查，不执行）',parent),url=`/v91/projects/${p}/new-project-draft/${iid}`;
 el('p','先列出需要生成的文件，可手工提供草案，或在独立审批后请求本地模型生成。不会安装依赖或执行代码。',a);
 const paths=field(a,'文件白名单（每行一个）','textarea','main.py\nREADME.md\nrequirements.txt\ntests/test_main.py');
 const ctx=el('div','',a),draft=field(a,'草案 JSON（根据上下文手动填写或粘贴）','textarea'),result=el('div','',a);
 const starterId=field(a,'已写入待办的任务草案编号（不是选型编号）');
 const template=field(a,'本地模板','select');
 el('option','Python 命令行骨架（原样输出）',template).value='skeleton';
 el('option','演示工具 · 文本逐行去重',template).value='unique';
 el('p','每个需求版本只保存一份候选。请在独立演示项目中尝试去重工具。plan.json 含内部任务和选型，勿公开。',a);
 button(a,'从已批准任务生成模板',async()=>{
   if(draft.value.trim()&&!confirm('将替换当前未保存的草案内容，继续？'))return;
   const x=await api(url+'/starter/'+positive(starterId.value)+'/'+template.value);
   paths.value=x.paths.join('\n');draft.value=JSON.stringify(x,null,2);
   result.replaceChildren();el('p','已生成 5 个文件，请核对后使用下方预览和审批。',result);
 });
 button(a,'查询候选状态',async()=>{result.replaceChildren();show(result,await api(url))});
 button(a,'生成需求与文件上下文',async()=>{const x=await api(url+'/context','POST',{paths:paths.value.split(/\r?\n/).map(v=>v.trim()).filter(Boolean)});ctx.replaceChildren();show(ctx,x);draft.value=JSON.stringify({paths:x.context.paths,context_fingerprint:x.context_fingerprint,files:x.context.paths.map(path=>({path,content:''}))},null,2)});
 button(a,'查询本地模型生成记录',async()=>{result.replaceChildren();show(result,await api(url+'/model'))});
 button(a,'预览本地模型生成请求',async()=>{const x=await api(url+'/model/preview','POST',{paths:paths.value.split(/\r?\n/).map(v=>v.trim()).filter(Boolean)});ctx.replaceChildren();show(ctx,x);button(ctx,'批准发送本地模型',async()=>{if(!confirm('确认发送上述完整需求至本地 Ollama？请先确认服务离线。只生成草案，不执行。'))return;const r=await api(url+'/model/'+x.id+'/run','POST',{fingerprint:x.fingerprint,confirmed:true});result.replaceChildren();show(result,r.receipt);if(r.draft)draft.value=JSON.stringify(r.draft,null,2)})});
 button(a,'预览草案并人工审批',async()=>{const body=JSON.parse(draft.value),x=await api(url+'/preview','POST',body);result.replaceChildren();show(result,x);button(result,'确认保存独立审查候选',async()=>{if(!confirm('确认保存当前草案？不会运行代码或批准交付。'))return;show(result,await api(url+'/save','POST',{...body,approval:x.approval,confirmed:true}));await render()})});
 const modular=el('section','分模块研发（R11B，小型项目）',a),murl=url+'/modules',mview=el('div','',modular);
 el('p','先由本地模型建议架构并人工冻结；逐模块批准生成，成功批次保存在本机。仅当全部模块完成才允许合并。最多4个模块、24个文件；不会运行代码。',modular);
 const manualPlan=field(modular,'高级：人工模块规划 JSON（可选）','textarea',JSON.stringify({modules:[{id:'core',purpose:'业务逻辑',interface:'定义业务接口',depends_on:[],paths:['core.py']},{id:'entry',purpose:'入口与说明',interface:'调用 core 接口',depends_on:['core'],paths:['main.py','README.md','requirements.txt']}]},null,2));
 async function offerPlan(proposal){const v=await api(murl+'/plan/preview','POST',proposal);mview.replaceChildren();show(mview,v);button(mview,'确认冻结当前模块规划',async()=>{if(!confirm('冻结后不能覆盖；请先核对模块及接口。确认？'))return;await api(murl+'/plan/freeze','POST',{...proposal,fingerprint:v.fingerprint,confirmed:true});await moduleStatus()})}
 async function moduleStatus(){const s=await api(murl);mview.replaceChildren();show(mview,s);if(s.reserved)el('p','存在未确认结束的模型调用；不要重复提交，需人工排查。',mview);
  if(!s.plan){for(const id of s.architecture_proposals||[])button(mview,'恢复已生成架构草案 '+id.slice(0,8),async()=>{const r=await api(murl+'/architecture/'+id);await offerPlan(r.proposal)});return}
  if(!s.reserved)for(const m of s.modules)if(m.state==='ready')button(mview,'预览模块生成：'+m.id,async()=>{const v=await api(murl+'/batch/preview','POST',{module_id:m.id});mview.replaceChildren();show(mview,v);button(mview,'批准当前批次模型调用',async()=>{if(!confirm('确认将预览内容发送到本地模型？成功批次将保存在本机，不运行。'))return;const r=await api(murl+'/batch/'+v.id+'/run','POST',{fingerprint:v.fingerprint,confirmed:true});await moduleStatus();show(mview,r)})});
  if(s.modules.every(m=>m.state==='complete'))button(mview,'合并全部已完成模块',async()=>{const r=await api(murl+'/assemble');paths.value=r.draft.paths.join('\n');draft.value=JSON.stringify(r.draft,null,2);show(mview,{revision:r.revision,batch_receipts:r.batch_receipts});el('p','已填入上方草案，请使用“预览草案并人工审批”保存；不要修改已绑定的文件。',mview)});
 }
 button(modular,'预览AI架构设计请求',async()=>{const v=await api(murl+'/architecture/preview','POST');mview.replaceChildren();show(mview,v);button(mview,'批准本地模型设计架构',async()=>{if(!confirm('确认发送批准需求至本地 Ollama？只生成架构草案。'))return;const r=await api(murl+'/architecture/'+v.id+'/run','POST',{fingerprint:v.fingerprint,confirmed:true});if(r.proposal)await offerPlan(r.proposal);else show(mview,r)})});
 button(modular,'预览人工模块规划',async()=>offerPlan(JSON.parse(manualPlan.value)));
 button(modular,'查询模块进度／恢复草案',moduleStatus);
 const integration=el('section','跨模块检查与整改移交（R11C）',a),iv=el('div','',integration);
 el('p','静态检查仅提供线索，不会执行代码。保存候选后可人工批准创建独立只读整改项目；原始候选不变。',integration);
 button(integration,'检查完整项目的跨模块关系',async()=>{iv.replaceChildren();show(iv,await api(url+'/integration/static'))});
 const targetName=field(integration,'整改项目名称','text',''),targetSlug=field(integration,'独立项目标识（小写字母、数字、短横线）','text','');
 async function showHandoff(r){iv.replaceChildren();show(iv,r);if(r.handoff)button(iv,'进入独立整改项目',async()=>{await loadProjects(r.handoff.imported_project_id);page='导入项目检查';await render()})}
 button(integration,'查询已移交项目',async()=>showHandoff(await api(url+'/integration/handoff')));
 button(integration,'预览只读整改移交',async()=>{const body={name:targetName.value.trim(),slug:targetSlug.value.trim()},r=await api(url+'/integration/handoff/preview','POST',body);iv.replaceChildren();show(iv,r);button(iv,'批准创建独立整改项目',async()=>{if(!confirm('确认创建只读整改副本？不运行代码、不修改原项目。'))return;await showHandoff(await api(url+'/integration/handoff/confirm','POST',{...body,fingerprint:r.fingerprint,confirmed:true}))})});
 const rev=el('section','累计候选版本（R11D）',a),rv=el('div','',rev),rurl=url+'/revisions';
 el('p','移交后，对已登记当前静态通过证据的整改候选，可审批按文件合并。跨任务同一文件冲突时拒绝自动覆盖。累计包及历史包仅供复核，原始候选不变；不代表通过业务验收。',rev);
 async function revisionStatus(){const s=await api(rurl);rv.replaceChildren();show(rv,s);for(const x of [{sequence:0,revision:s.original_revision},...s.history]){const a=el('a','下载审查版本 '+x.sequence+' · '+x.revision.slice(0,12),rv);a.href='/api'+rurl+'/'+x.revision;el('p','',rv)}for(const t of s.tasks){if(t.paused||!t.repair_revision)continue;button(rv,'预览合并 '+t.code+' · '+t.issue.slice(0,8),async()=>{const body={issue:t.issue,parent_revision:s.head,repair_revision:t.repair_revision},v=await api(rurl+'/preview','POST',body);rv.replaceChildren();show(rv,v);button(rv,'人工批准保存累计审查版本',async()=>{if(!confirm('确认保存新累计审查版本？不会运行、验收或交付代码。'))return;await api(rurl+'/confirm','POST',{...body,fingerprint:v.fingerprint,confirmed:true});await revisionStatus()})})}}
 button(rev,'查询累计版本和可选整改任务',revisionStatus);
 const ct=el('section','完整累计版本测试（R11E）',a),ctview=el('div','',ct),cturl=url+'/cumulative-tests';
 el('p','先完成整改移交及问题登记。只能批准当前版本。固定 pytest 运行策略；候选代码自行控制输出，不能作为独立业务验收。网页不执行代码，须停止 UDF 服务后在独立测试机使用本机命令。',ct);
 const image=field(ct,'本机可信镜像 ID（sha256: 后64位十六进制）','input');
 async function showTests(){ctview.replaceChildren();const data=await api(cturl);for(const t of data.tests){const item=el('article','测试 '+t.id.slice(0,12)+' · '+t.state,ctview);show(item,t);if(t.state==='approved'&&t.current_version_verified){el('p','请先关闭 UDF Web 服务；在项目目录 PowerShell 中操作：',item);el('pre',`$env:UDF_ENABLE_R11E_LOCAL_RUNNER='1'\n.\\.venv\\Scripts\\python.exe -m app.udf25.run_cumulative_cli --project ${p} --interview ${iid} --grant ${t.id} --fingerprint ${t.fingerprint} --confirm-local-offline`,item)}if(t.state==='approved')button(item,'撤销尚未执行的授权',async()=>{if(!confirm('确认撤销？'))return;await api(cturl+'/'+t.id+'/revoke','POST',{fingerprint:t.fingerprint,confirmed:true});await showTests()});if(['started','stop_requested','cleanup_unconfirmed'].includes(t.state))el('p','执行或清理未确认：禁止继续运行。请在独立测试机人工排查；本入口不提供自动解锁。运行中可按 docs/R11E_CUMULATIVE_TEST.md 使用本机停止命令。',item);if(t.diagnosis&&t.diagnosis.manual_review_candidate)button(item,'进入整改项目人工定位失败',async()=>{await loadProjects(t.plan.scope.imported_project_id);page='整改工作区';await render()})}}
 button(ct,'查询累计测试记录',showTests);
 button(ct,'预览当前累计版本测试',async()=>{const s=await api(rurl),v=await api(cturl+'/preview','POST',{revision:s.head,image_id:image.value.trim()});ctview.replaceChildren();show(ctview,v);button(ctview,'人工批准一次性本机测试',async()=>{if(!confirm('批准当前累计版本的隔离测试？不自动执行、不代表业务验收。'))return;await api(cturl+'/'+v.id+'/approve','POST',{fingerprint:v.fingerprint,confirmed:true});await showTests()})});

 const oracle=el('section','独立业务用例（R12C）',a),ov=el('div','',oracle),ourl=url+'/business-oracle';
 el('p','先人工制定并冻结已批准需求的用例。只支持 main.py 命令行参数及完整 UTF-8 合并输出（stdout + stderr）的精确匹配。预期答案留在 UDF 中，不放入候选源码或模型请求。只使用虚构数据。每个用例单独申请本机测试；不能替代正式验收。',oracle);
 const ocases=el('textarea','',oracle);ocases.rows=9;ocases.value=JSON.stringify([{id:'case1',requirement:'示例：输出预期数字（请按真实需求替换）',args:[],expected_output:'2\n'}],null,2);
 async function oracleStatus(){const s=await api(ourl);ov.replaceChildren();show(ov,s);if(!s.spec)return;for(const c of s.spec.cases){button(ov,'预览独立用例 '+c.id,async()=>{const h=await api(rurl),v=await api(cturl+'/preview','POST',{revision:h.head,image_id:image.value.trim(),oracle_case:c.id});ov.replaceChildren();show(ov,v);button(ov,'人工批准此用例的本机执行',async()=>{if(!confirm('批准固定 main.py 隔离测试？不执行、不授权正式交付。'))return;await api(cturl+'/'+v.id+'/approve','POST',{fingerprint:v.fingerprint,confirmed:true});await showTests();await oracleStatus()})})}}
 button(oracle,'预览独立用例冻结',async()=>{const body={cases:JSON.parse(ocases.value)},v=await api(ourl+'/preview','POST',body);ov.replaceChildren();show(ov,v);button(ov,'人工确认冻结，不允许覆盖',async()=>{if(!confirm('确认输入、预期输出与业务要求一致？冻结后不能降低标准。'))return;await api(ourl+'/freeze','POST',{...body,fingerprint:v.fingerprint,confirmed:true});await oracleStatus()})});
 button(oracle,'查询冻结方案及版本比较',oracleStatus);
 const exp=el('section','独立结果经验（R12D）',a),ev=el('div','',exp),eurl=url+'/review-experiences';
 el('p','同一冻结用例、同一镜像、相邻版本，全部用例前后均有确定且一致的结果才可登记改善或退化观察。只限本项目，不自动学习或发送模型，不表示根因已证实。',exp);
 async function experienceStatus(){ev.replaceChildren();const data=await api(eurl);show(ev,data);for(const x of data.experiences){if(!x.withdrawn)button(ev,'撤回观察 '+x.id.slice(0,8),async()=>{if(!confirm('确认撤回该观察？历史仍保留。'))return;await api(eurl+'/'+x.id+'/withdraw','POST',{fingerprint:x.fingerprint,confirmed:true});await experienceStatus()})}}
 button(exp,'查询经验及证据有效性',experienceStatus);
 button(exp,'预览相邻版本改善或退化',async()=>{const body={image_id:image.value.trim()},v=await api(eurl+'/preview','POST',body);ev.replaceChildren();show(ev,v);button(ev,'人工审核登记观察',async()=>{if(!confirm('仅登记有限用例的观察，不认定根因、模型能力或正式验收。确认？'))return;await api(eurl+'/approve','POST',{...body,fingerprint:v.fingerprint,confirmed:true});await experienceStatus()})});
 const knowledge=el('section','跨项目通用研发建议（R12E）',a),kv=el('div','',knowledge),kurl=url+'/review-knowledge';
 el('p','仅将有效改善或退化观察映射到固定的回归检查建议，不复制来源项目源码、名称、日志或预期答案。指定目标整改项目编号，人工审批后才能选用；不是已经验证的修复方法。',knowledge);
 const kid=field(knowledge,'来源 R12D 观察 ID'),ktarget=field(knowledge,'目标项目数字 ID');
 async function knowledgeStatus(){kv.replaceChildren();const data=await api(kurl);show(kv,data);for(const x of data.shares){if(!x.revoked)button(kv,'撤回共享 '+x.id.slice(0,8),async()=>{if(!confirm('确认撤回？未保存的带引用草案将失效。'))return;await api(kurl+'/'+x.id+'/revoke','POST',{fingerprint:x.fingerprint,confirmed:true});await knowledgeStatus()})}}
 button(knowledge,'查询共享及证据有效性',knowledgeStatus);
 button(knowledge,'预览指定目标的通用建议',async()=>{const body={experience_id:kid.value.trim(),target_project_id:positive(ktarget.value)},v=await api(kurl+'/preview','POST',body);kv.replaceChildren();show(kv,v);button(kv,'人工批准共享通用建议',async()=>{if(!confirm('只批准所示固定建议用于目标项目，不认定根因或修复成功。确认？'))return;await api(kurl+'/approve','POST',{...body,fingerprint:v.fingerprint,confirmed:true});await knowledgeStatus()})});
 const link=el('a','下载已保存源码 ZIP（仅供审查）',a);link.href='/api'+url+'/download';
}
async function loadProjects(id=project.value){const rows=await api('/projects');project.replaceChildren();if(!rows.length)el('option','尚无项目，请创建或导入',project).value='';for(const r of rows)el('option',r.name,project).value=r.id;if(rows.some(r=>String(r.id)===String(id)))project.value=String(id);return rows;}
async function reload(){await loadProjects();await render()}
for(const name of ['研发首页','开源选型','统一研发','项目创建','任务拆解','导入项目检查','整改工作区','访谈','审批','研发总览','代码与测试','恢复与交付','环境与备份','模型配置中心','模型用量','自动研发','调度','自动修复','经验','经验反馈','组件仓库','成员管理','策略实验','研发策略','模型评测'])button($('nav'),name,async()=>{page=name;await render()});project.onchange=()=>{if(!busy)render()};$('reload').onclick=async()=>{if(busy)return;busy=true;project.disabled=true;$('reload').disabled=true;try{await reload()}catch(e){$('status').textContent=e.message}finally{busy=false;project.disabled=false;$('reload').disabled=false}};reload().catch(e=>$('status').textContent=e.message);

async function resourcePanel(root){
 const section=el('article','',root);
 el('h3','本机资源与后台任务',section);
 const values=el('div','',section);
 const gib=n=>(n/(1024**3)).toFixed(1)+' GiB';
 const reasons={cpu_busy:'CPU 使用率偏高',memory_low:'可用内存不足',disk_low:'运行盘剩余空间不足',invalid_resource_mode:'资源模式配置无效',resource_probe_failed:'资源采样失败'};
 async function refresh(){
   values.replaceChildren();
   el('p','正在读取本机资源…',values);
   try{
     const data=await api('/v78/resources');
     values.replaceChildren();
     const mode=data.mode==='office'?'办公':data.mode==='development'?'开发':'未知';
     el('strong',mode+'模式 · '+(data.allowed?'资源条件允许调度':'暂缓新后台任务'),values);
     const m=data.metrics;
     if(Number.isFinite(m.cpu_percent))el('p','CPU 使用率 '+m.cpu_percent.toFixed(1)+'%　可用内存 '+gib(m.memory_available_bytes)+'　运行盘可用 '+gib(m.disk_free_bytes),values);
     for(const key of data.reasons)el('p',reasons[key]||'资源检查未通过',values);
     if(data.gpu.status==='ok' && data.gpu.devices.length){
       data.gpu.devices.forEach((d,i)=>el('p','GPU '+i+' 使用率 '+d.utilization_percent+'%　空闲显存 '+(d.memory_total_mib-d.memory_used_mib)+' / '+d.memory_total_mib+' MiB',values));
     }else el('p','未读取到 NVIDIA 显存数据，当前空闲显存未知。',values);
     el('p','采样时间 '+new Date().toLocaleTimeString()+'。显存只用于观察。资源检查不会自行启动调度或终止正在运行的任务。',values);
   }catch{values.replaceChildren();el('p','资源读取失败，请稍后刷新。',values)}
 }
 button(section,'刷新资源状态',refresh);
 await refresh();
}

function symbolPanel(root){
 const box=el('article','',root);
 el('h3','已登记项目 · Python 调用影响',box);
 el('p','分析顶部所选项目登记时的源码快照，不读取本机后续修改或下方待上传文件。同名调用可能误报，动态调用可能漏报，仍需完整回归。',box);
 const content=el('div','',box);
 button(box,'读取或刷新定义列表',async()=>{
  content.replaceChildren();
  const id=pid(), path='/project-inspection/projects/'+id+'/symbol-analysis';
  const data=await api(path,'POST',{});
  const cache=data.cache;
  el('p', '项目 #'+id+' · Python 文件 '+data.files+' · 跳过 '+data.skipped+' · 其他语言 '+data.unsupported+
   (data.partial?' · 仅部分覆盖':'')+(!cache||cache.cache_unavailable?' · 缓存不可用，已重新分析':' · 复用 '+cache.hits+'，新解析 '+cache.parsed),content);
  if(!data.definitions.length){el('p','没有可选的 Python 函数或类。',content);return;}
  const search=field(content,'按名称或路径筛选'), select=field(content,'选择定义（最多显示前 200 项）','select');
  const count=el('small','',content), result=el('div','',content);
  result.setAttribute('aria-live','polite');
  let revision=0;
  select.onchange=()=>{revision++;result.replaceChildren()};
  search.oninput=()=>{
   select.onchange();select.replaceChildren();
   let total=0;
   const query=search.value.trim().toLowerCase();
   data.definitions.forEach((d,i)=>{
    const label=d.name+' · '+d.path+' 第 '+d.line+' 行';
    if(label.toLowerCase().includes(query)&&++total<=200)el('option',label,select).value=String(i);
   });
   count.textContent='匹配 '+total+' 项';
  };
  search.oninput();
  button(content,'查看可能受影响的调用和测试',async()=>{
   if(pid()!==id||!select.value)throw Error('请重新选择项目和定义');
   const version=revision;
   result.replaceChildren();
   const {context:c}=await api(path,'POST',{snapshot:data.snapshot,target:data.definitions[select.value]});
   if(version!==revision||id!==pid())return;
   el('h3',c.target.name+' · 候选调用 '+c.candidate_count+' 处，候选测试 '+c.test_candidate_count+' 个',result);
   if(c.truncated)el('p','每类仅显示前 40 项。',result);
   if(!c.candidate_count)el('p','未发现同名调用，仍需检查动态调用和未覆盖文件。',result);
   for(const s of c.candidate_sites)el('p',s.path+' 第 '+s.line+' 行 · '+(s.scope||'模块顶层')+' · 距离 '+s.distance+' 层 · '+(s.basis==='import_alias'?'导入别名推测':'名称匹配'),result);
   for(const path of c.test_candidates)el('p','建议检查 '+path,result);
  });
 });
}

async function usagePanel20(root){
 const p=project.value?pid():null;
 const total=await api('/v36/usage-summary');
 el('h3','全部项目 · '+total.day_utc+' UTC',root);
 el('p','调用 '+total.calls+' 次，云端 '+total.cloud_calls+' 次，用量未确认 '+total.uncertain_usage+' 次。',root);
 el('p','输入 '+total.prompt_tokens+' tokens，输出 '+total.completion_tokens+' tokens。费用预留为估算，请与服务商账单核对。',root);
 if(!p){el('p','请先选择项目查看明细。',root);return;}
 const base='/v27/attempts?project_id='+p;
 const labels={reserved:'已预留，结果待核对',policy_denied:'授权或内容检查未通过',connect_failed:'连接未建立',transport_unknown:'传输结果未知',http_error:'服务返回错误',invalid_response:'响应无法使用',success:'完成',usage_unknown:'完成，用量未知',timeout_unknown:'超时，结果未知',cancelled_unknown:'取消，结果未知'};
 const line=r=>'#'+r.id+' · '+r.day+' · '+(r.cloud?'云端':'本地')+'模型 #'+r.profile_id+' · '+(labels[r.outcome]||'未知')+' · 预留 $'+(r.reserved_micros/1e6).toFixed(6);
 const pending=await api(base+'&pending=true');
 if(pending.length){
  el('h3','待核对的云端请求（最多显示 100 条）',root);
  el('p','请先到服务商核对记录。确认后允许再次提交相同消息，不会自动重发或退回额度。',root);
  for(const row of pending){
   const box=el('article',line(row),root);
   button(box,'已核对该请求',async()=>{
    if(pid()!==p||!confirm('已核对项目 #'+p+' 请求 #'+row.id+'，允许今后再次提交相同消息？'))return;
    await api('/v27/projects/'+p+'/attempts/'+row.id+'/review','POST',{confirmed:true});
    await render();
   });
  }
 }
 el('h3','当前项目 · 新版最近 100 次调用',root);
 for(const row of await api(base))el('p',line(row)+(row.reviewed?' · 已核对':'')+(row.prompt_tokens===null?'':' · 输入 '+row.prompt_tokens+'，输出 '+row.completion_tokens),root);
}

function localDraft20(root,p){
 const area=el('article','',root);
 el('h3','普通开发项目 · 双本地模型需求草案',area);
 el('p','仅在主模型连接未建立时切换一次。超时、取消、授权失败均停止。此入口不使用云端。',area);
 const form=el('div','',area);
 button(area,'选择本地模型',async()=>{
  form.replaceChildren();
  const options=await api('/projects/'+p+'/local-options');
  if(options.length<2){el('p','需要两个不同且已获授权的本地配置。',form);return;}
  const a=field(form,'主模型','select'),b=field(form,'备用模型','select');
  for(const x of options)for(const s of [a,b])el('option',x.name+' · '+x.model+' · '+x.endpoint,s).value=String(x.id);
  b.selectedIndex=1;
  const input=field(form,'需求描述（至少 10 个字符）','textarea');
  const out=el('div','',form);
  button(form,'确认模型并生成需求草案',async()=>{
   const first=options.find(x=>x.id===Number(a.value)),second=options.find(x=>x.id===Number(b.value));
   if(pid()!==p||first.id===second.id||input.value.trim().length<10)throw Error('请核对项目、两个不同的本地模型和需求描述');
   if(!confirm('将项目名称、说明及需求发给 '+first.name+'，连接建立失败时允许转给 '+second.name+' 一次？'))return;
   out.replaceChildren();
   const x=await api('/projects/'+p+'/ai/prd','POST',{profile_id:first.id,input_text:input.value,local_switch:{project_id:p,primary:first.pin,backup_id:second.id,backup:second.pin,approved:true}});
   el('h3','已保存草案 · '+x.model_name,out);el('pre',x.content,out);
  });
 });
}

async function taskPlan20(root,p){
 const path='/projects/'+p, models=await api(path+'/local-options');
 el('p','普通项目使用本地模型拆解需求。先审核依赖和验收要求，再单独确认写入。写入后任务状态为待办，不会自动运行。',root);
 if(models.length){
  const choose=field(root,'本地拆解模型','select');
  for(const m of models)el('option',m.name+' · '+m.model+' · '+m.endpoint,choose).value=String(m.id);
  const input=field(root,'项目需求（至少 10 个字符）','textarea');
  button(root,'生成任务草案',async()=>{
   const m=models.find(x=>x.id===Number(choose.value));
   if(input.value.trim().length<10)throw Error('请补充需求');
   if(pid()!==p||!confirm('向本机模型 '+m.name+' 发送项目名称、说明和本次需求？'))return;
   await api(path+'/ai/tasks','POST',{profile_id:m.id,local_primary_pin:m.pin,input_text:input.value});
   await render();
  });
 }else el('p','请先到模型配置中心设置可用的本地模型。',root);
 const tasks=(await api(path+'/artifacts')).filter(x=>x.artifact_type==='tasks');
 for(const row of tasks){
  const card=el('article','#'+row.id+' · '+row.model_name+' · '+row.status,root);
  const url=path+'/artifacts/'+row.id, plan=url+'/task-plan',out=el('div','',card);
  button(card,'查看原始草案',async()=>{out.replaceChildren();el('pre',row.content,out)});
  if(row.status==='approved' && row.model_name.startsWith('选型 #')){
   el('p','写入待办后，到访谈页最新已批准需求的源码候选区，输入任务草案编号 '+row.id+' 生成本地模板。',card);
   button(card,'进入访谈与源码候选',async()=>{page='访谈';await render()});
  }
  if(row.status==='rejected')continue;
  button(card,'检查依赖与验收条件',async()=>{
   out.replaceChildren();
   const x=await api(plan);
   x.levels.forEach((items,i)=>el('h3','第 '+(i+1)+' 批 · '+items.join('、'),out));
   for(const t of x.tasks){
    el('p',t.code+' · '+t.title+' · '+t.priority,out);
    el('pre',[t.description,'前置任务 '+(t.depends_on.join('、')||'无'),'验收要求 '+t.acceptance].join('\n'),out);
   }
   if(x.status==='draft')button(out,'批准已预览草案',async()=>{
    if(pid()!==p||!confirm('批准这份任务草案？稍后还需手动确认写入。'))return;
    await api(url+'/decision','POST',{approved:true,approver:'owner',task_fingerprint:x.fingerprint});
    await render();
   });
   else button(out,'写入项目待办',async()=>{
    if(pid()!==p||!confirm('确认写入 '+x.tasks.length+' 个任务及其依赖？'))return;
    const y=await api(plan,'POST',{approved:true,fingerprint:x.fingerprint});
    out.replaceChildren();el('p','已写入 '+y.created+' 个待办、'+y.dependencies+' 条依赖。未执行。',out);
   });
  });
 }
}

function repairHistory20(box,attempts,rows){
 box.replaceChildren();
 const reasons={repeated_patch:'补丁与历史版本重复',repeated_workspace:'应用后文件与历史版本或原项目相同',stale_evidence:'测试证据、模型或源码已变化',invalid_patch:'补丁格式或修改范围不符合要求',model_failed:'模型调用未完成',stage_failed:'暂存失败',runner_failed:'测试环境异常',runner_or_evidence:'测试环境异常或缺少有效证据',failed:'测试未通过',passed:'测试通过，仍需独立审核'};
 if(!attempts.length)el('p','暂无修复尝试。',box);
 for(const a of attempts){
  let x={};try{x=JSON.parse(a.report)||{}}catch{}
  el('h3','第 '+a.number+' 次 · '+(reasons[x.reason]||a.status),box);
  if(Number.isFinite(x.elapsed_ms))el('p','耗时 '+x.elapsed_ms+' 毫秒 · 预算预留 '+(Number.isFinite(x.reserved_micros)?'$'+(x.reserved_micros/1e6).toFixed(6):'未取得')+' · 非实际账单',box);
  const detail=el('details','',box);el('summary','比较前后补丁',detail);
  for(const [label,id] of [['修复前',a.parent_id],['修复后',a.child_id]]){
   const r=rows.find(item=>item.id===id);
   if(r){el('p',label+' #'+id,detail);el('pre',r.patch_text||'未返回补丁',detail)}
  }
 }
}
