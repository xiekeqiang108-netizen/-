'use strict';
const reuse20 = (() => {
  function approved(row, projectId, initial) {
    if (!row || row.project_id !== projectId || row.state !== 'approved' ||
        !row.fingerprint || row.missing?.length !== 0 || !row.data?.answers) return false;
    return !initial || (row.id === initial.id && row.fingerprint === initial.fingerprint);
  }
  function query(words, language) {
    words = words.trim().replace(/ +/g,' ');
    if (!/^[a-zA-Z0-9\u4e00-\u9fff+# .-]{2,72}$/.test(words) ||
        !/[A-Za-z\u4e00-\u9fff]/.test(words) || /(?:gh[pousr]_|github_pat|sk-|bearer |password|token|secret|[a-z0-9]{28})/i.test(words))
      throw Error('请使用简短的公开功能词，不含凭据、地址或项目资料');
    if (!['','Python','TypeScript','JavaScript','Go','Rust','Java','C#','C++','PHP'].includes(language)) throw Error('语言无效');
    return words + (language?' language:'+language:'') + ' archived:false fork:false is:public';
  }
  function rank(items, words, now=Date.now()) {
    if (!Array.isArray(items)) throw Error('结果格式错误');
    const terms=[...new Set(words.toLowerCase().split(/ +/).filter(Boolean))];
    const rows=[];
    for (const r of items.slice(0,30)) {
      if (!r || r.archived || r.disabled || r.fork || r.private !== false ||
          !/^[\w.-]+\/[\w.-]+$/.test(r.full_name) || r.full_name.split('/').some(x=>/^\.+$/.test(x))) continue;
      const description=String(r.description||'').slice(0,420);
      const corpus=[r.full_name,description,...(Array.isArray(r.topics)?r.topics:[])].join(' ').toLowerCase();
      const hits=terms.filter(w=>corpus.includes(w));
      const days=Math.floor((now-Date.parse(r.pushed_at))/86400000);
      const recent=days>=0 && days<=365;
      const license=/^[a-z0-9.+-]+$/i.test(r.license?.spdx_id||'') && r.license.spdx_id!=='NOASSERTION'?r.license.spdx_id:null;
      const stars=Number.isSafeInteger(r.stargazers_count)?r.stargazers_count:0;
      rows.push({name:r.full_name,url:'https://github.com/'+r.full_name,description,hits,license,stars,
        updated:r.pushed_at||null,score:Math.round(70*hits.length/terms.length)+(recent?15:0)+(license?10:0)+Math.min(5,Math.floor(Math.log10(1+Math.max(0,stars))))});
    }
    return rows.sort((a,b)=>b.score-a.score||a.name.localeCompare(b.name)).slice(0,8);
  }
  async function search(q) {
    const response=await fetch('https://api.github.com/search/repositories?'+new URLSearchParams({q,per_page:'30'}),{
      credentials:'omit',redirect:'error',referrerPolicy:'no-referrer',signal:AbortSignal.timeout(12000)});
    if (!response.ok) throw Error('GitHub HTTP '+response.status);
    return response.json();
  }
  return {approved,query,rank,search};
})();
if(typeof module!=='undefined')module.exports=reuse20;

async function reusePanel(root) {
  const go=target=>{page=target;return render()};
  if (!project.value) return button(root,'先创建项目',()=>go('项目创建'));
  const id=pid(), path='/v33/projects/'+id+'/interviews';
  const latest=async()=> (await api(path))[0];
  const row=await latest();
  await selectionHistory(root,id);
  el('h3','1 · 确认底座理解的项目',root);
  button(root,'补充或修订需求',()=>go('访谈'));
  if (!reuse20.approved(row,id)) {
    el('p','请先完成并审批最新需求。旧版审批不能用于新版检索。',root);
    for(const m of row?.missing||[])el('p',m.question,root);
    return;
  }
  const verify=async()=>{
    if(!reuse20.approved(await latest(),id,row)||pid()!==id||!root.isConnected)
      throw Error('项目或需求版本已变化，请刷新重新确认');
  };
  el('p','项目 #'+id+' · 已批准需求 #'+row.id,root);
  el('pre',row.data.brief,root);
  for(const [key,value] of Object.entries(row.data.answers))el('p',(questions[key]||key)+' · '+value,root);
  el('h3','2 · 先查 GitHub 可复用组件',root);
  el('p','只输入公开功能词，例如 PDF extraction。确认后浏览器直连 GitHub，网站可见你的网络地址和查询词。不要输入项目名、客户信息或密钥。',root);
  const words=field(root,'公开功能词'),lang=field(root,'语言','select');
  for(const l of ['','Python','TypeScript','JavaScript','Go','Rust','Java','C#','C++','PHP'])el('option',l||'不限',lang).value=l;
  const output=el('div','',root);
  words.oninput=lang.onchange=()=>output.replaceChildren();
  button(root,'确认理解并预览检索词',async()=>{
    output.replaceChildren();
    const terms=words.value.trim(),q=reuse20.query(terms,lang.value);
    await verify();
    if(q!==reuse20.query(words.value,lang.value))return;
    const area=el('section','',output);
    el('pre',q,area);
    button(area,'同意发送以上查询到 GitHub',async()=>{
      await verify();
      if(!area.isConnected)return;
      area.replaceChildren();
      let data;
      try {data=await reuse20.search(q)}
      catch {
        el('p','查询未完成，可能受网络或频率限制。请稍后重试或手动检索，不能据此认定无可用组件。',area);
        const link=el('a','在 GitHub 打开查询',area);
        link.href='https://github.com/search?type=repositories&q='+encodeURIComponent(q);
        link.rel='noopener noreferrer';link.target='_blank';return;
      }
      await verify();
      if(area.isConnected)reuseResults(area,row,q,terms,data,verify);
    });
  });
}

function reuseResults(area,row,q,terms,data,verify){
  const rows=reuse20.rank(data.items,terms);
  el('h3','3 · 比较候选并记录选型',area);
  el('p',q,area);
  el('p','最多比较前 30 个结果中的 8 个。关键词命中占 70 分，近一年推送 15 分，许可证标识 10 分，星数最多 5 分。排序仅供初筛。',area);
  if(data.incomplete_results)el('p','GitHub 返回的结果不完整。',area);
  if(!rows.length)el('p','当前没有可展示候选，请尝试其他公开功能词。',area);
  for(const r of rows){
    const card=el('article','',area),a=el('a',r.name,card);
    a.href=r.url;a.rel='noopener noreferrer';a.target='_blank';
    el('p',r.description,card);
    el('p',r.score+' 分 · 命中 '+(r.hits.join(' / ')||'无')+' · ★ '+r.stars+' · 最近推送 '+(r.updated||'未知')+' · '+(r.license||'许可证待确认'),card);
  }
  const choice=field(area,'下一步','select');
  for(const option of ['继续调研','自研并记录原因',...rows.filter(r=>r.license).map(r=>'隔离验证 '+r.name)])el('option',option,choice);
  const reason=field(area,'记录功能缺口、版本、许可证兼容性、测试和维护情况','textarea');
  button(area,'下载本项目选型记录',async()=>{
    await verify();
    if(!area.isConnected)return;
    if(!reason.value.trim())throw Error('请填写选型依据');
    const report={project:row.project_id,interview:row.id,fingerprint:row.fingerprint,query:q,candidates:rows,
      incomplete:!!data.incomplete_results,next:choice.value,reason:reason.value.trim(),created:new Date().toISOString(),installApproved:false};
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));
    a.download='UDF-selection-'+row.project_id+'-'+row.id+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
  });
  el("p","下载文件仅作备份。下方单独登记技术方案，不会安装仓库代码。",area);
  selectionForm(area,row,q,rows,reason,verify);
}

async function selectionHistory(root,id){
  const box=el('details','',root);
  el('summary','本项目选型台账 · 最近 100 条',box);
  try{
    const records=await api('/projects/'+id+'/selections');
    if(!records.length)el('p','暂无记录',box);
    for(const item of records){
      const s=item.selection,card=el('article','',box);
      el('h4','#'+item.id+' · '+s.module+' · '+(item.requirements_current?'当前需求':'历史需求，禁止新导入'),card);
      el('pre',['需求 #'+s.interview,'查询 '+s.query,'候选 '+s.candidates.join('、'),
        '路线 '+({reuse:'复用',adapt:'适配',custom:'自研'}[s.route]),
        s.repository+' '+s.commit+' '+s.license,'证据 '+s.evidence,'模块边界 '+s.boundary,'验收 '+s.acceptance].join('\n'),card);
    }
    button(box,'查看任务草案',async()=>{page='任务拆解';await render()});
  }catch{el('p','台账暂不可用。请确认当前项目已允许研发。',box)}
}

function selectionForm(area,row,q,rows,reason,verify){
  el('h3','4 · 登记方案并生成任务草案',area);
  el('p','请先在上方填写选型证据或自研理由。每个需求版本的同名模块仅可登记一次。登记后仍须预览、审批和确认写入。',area);
  const name=field(area,'模块名称'),route=field(area,'实施路线','select');
  for(const [k,v] of [['','请选择'],['reuse','复用'],['adapt','适配'],['custom','自研']])el('option',v,route).value=k;
  const source=el('div','',area),repo=field(source,'候选仓库','select');
  el('option','请选择',repo).value='';
  for(const r of rows)el('option',r.name,repo).value=r.name;
  const commit=field(source,'已核对的提交 SHA（40 位小写）'),license=field(source,'核对许可证原文后填写标识');
  repo.onchange=()=>{commit.value='';license.value=''};
  route.onchange=()=>{source.hidden=route.value==='custom'};
  const boundary=field(area,'接口、输入输出、权限和替换边界','textarea');
  const acceptance=field(area,'可复测的验收条件','textarea',row.data.answers.acceptance||'');
  const out=el('div','',area);
  button(area,'登记到项目并生成 5 个任务草案',async()=>{
    await verify();
    if(!area.isConnected)return;
    const custom=route.value==='custom';
    if(!route.value||!name.value.trim()||[boundary,acceptance,reason].some(x=>x.value.trim().length<6))
      throw Error('请选择路线和模块，并填写至少 6 字的证据、接口边界和验收要求');
    if(!custom&&(!repo.value||!/^[0-9a-f]{40}$/.test(commit.value.trim())||!license.value.trim()))
      throw Error('请核对仓库、提交 SHA 和许可证');
    if(!confirm('确认将此方案存入当前项目并生成草案？不自动写入待办。'))return;
    const result=await api('/projects/'+row.project_id+'/selections','POST',{
      interview:row.id,fingerprint:row.fingerprint,module:name.value,query:q,candidates:rows.map(r=>r.name),
      route:route.value,repository:custom?'':repo.value,commit:custom?'':commit.value,license:custom?'':license.value,
      evidence:reason.value,boundary:boundary.value,acceptance:acceptance.value});
    out.replaceChildren();
    el('p','已登记选型 #'+result.record+' · 任务草案 #'+result.draft,out);
    button(out,'进入任务拆解并预览',async()=>{page='任务拆解';await render()});
  });
}
