'use strict';
// Only read user-selected reports. No source upload, network or storage.
function compareReviews(previous, current) {
  const check = ok => { if (!ok) throw Error('报告格式不完整，请使用分批检查下载的 JSON。'); };
  const label = s => typeof s === 'string' && s.length>0 && s.length<=1024 && !/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/u.test(s);
  const count = n => Number.isSafeInteger(n) && n>=0;
  function validate(d) {
    check(d && d.schema===1 && d.mode==='read_only' && d.test_evidence===false &&
      d.execution_allowed===false && d.production_ready===false && typeof d.archive_sha256==='string' &&
      /^[a-f0-9]{64}$/.test(d.archive_sha256) && count(d.read) && d.read<=6000 &&
      count(d.task_total) && Array.isArray(d.tasks) && d.tasks.length===Math.min(d.task_total,500) &&
      typeof d.graph_partial==='boolean' && count(d.skipped_total));
    if (d.ruleset!==undefined || d.coverage!==undefined) {
      check(['batch-16','deep-20k'].includes(d.ruleset) && d.coverage && typeof d.coverage==='object' && !Array.isArray(d.coverage));
      const entries=Object.entries(d.coverage);
      check(entries.length===d.read && entries.every(([p,v])=>label(p)&&['imports','sql','basic','partial'].includes(v)));
    }
    if(d.ruleset==='deep-20k'){
      check(d.deep && d.deep.coverage && typeof d.deep.coverage==='object' && !Array.isArray(d.deep.coverage));
      check(Object.entries(d.deep.coverage).every(([p,s])=>Object.hasOwn(d.coverage,p)&&['ok','partial','syntax','limit','unavailable'].includes(s)));
    }
    for (const t of d.tasks) {
      check(t && t.execution_allowed===false && ['P0','P1','P2'].includes(t.priority) &&
        label(t.code) && label(t.title) && label(t.retest) && (t.path===null || label(t.path)) &&
        (t.line===null || count(t.line)) && Array.isArray(t.related) && count(t.related_count) &&
        t.related.length===Math.min(t.related_count,20) && t.related.every(label));
    }
  }
  validate(previous);
  validate(current);
  const warnings=[];
  const mixed=previous.ruleset!==current.ruleset;
  if(mixed)warnings.push('检查规则版本不同，不能据此确认新增或消失。请用同一模式重扫。');
  if (previous.archive_sha256===current.archive_sha256) warnings.push('两个报告来自同一压缩包。');
  if (!previous.coverage || !current.coverage) warnings.push('第 16 批报告没有逐文件覆盖记录，无法确认的差异会单列。');
  if ([previous,current].some(r=>r.tasks.length<r.task_total || r.graph_partial))
    warnings.push('存在截断或未完成的扫描。未列出的线索不能直接认定为新增或消失。');
  if (previous.coverage && current.coverage && previous.read && current.read &&
      !Object.keys(previous.coverage).some(k=>Object.hasOwn(current.coverage,k)))
    warnings.push('两个报告没有相同的已读路径，请检查是否选错项目或修改了压缩包根目录。');
  const key=t=>JSON.stringify([t.code,t.path,t.related_count,[...t.related].sort()]);
  function groups(d) {
    const m=new Map();
    for (const t of d.tasks) {
      const k=key(t);
      if(!m.has(k))m.set(k,[]);
      m.get(k).push(t);
    }
    return m;
  }
  function covered(t,report) {
    if(mixed || !report.coverage || report.tasks.length!==report.task_total || !t.path ||
       t.related_count>t.related.length || t.code==='sql_partial') return false;
    if(['cycle','indirect_cycle'].includes(t.code) && report.graph_partial) return false;
    return [t.path,...t.related].every(path=>{
      if(!Object.hasOwn(report.coverage,path))return false;
      const state=report.coverage[path];
      if(report.ruleset==='deep-20k' && ['web_parse','py_tree_parse','clone_body','long_function','dynamic_ref','ambiguous_ref','unresolved_ref','cycle','indirect_cycle'].includes(t.code)){
        if(!Object.hasOwn(report.deep.coverage,path)||report.deep.coverage[path]!=='ok')return false;
      }
      if(['cycle','indirect_cycle','parse'].includes(t.code))return state==='imports';
      if(['missing_table','missing_column','duplicate_table','no_key'].includes(t.code))return state==='sql';
      return state!=='partial';
    });
  }
  const before=groups(previous),after=groups(current);
  const rows=[];
  for(const k of new Set([...before.keys(),...after.keys()])) {
    const a=before.get(k)||[], b=after.get(k)||[];
    // Compare repeated findings as a multiset. Prefer exact line matches.
    const remaining=[];
    for(const old of a) {
      const idx=b.findIndex(item=>item.line===old.line);
      if(idx>=0){rows.push(['仍有提示',old,b.splice(idx,1)[0]]);continue;}
      remaining.push(old);
    }
    for(const old of remaining){
      if(b.length){rows.push(['仍有提示',old,b.shift()]);continue;}
      rows.push([covered(old,current)?'本次未再检出':'本次覆盖不足',old,null]);
    }
    for(const item of b) rows.push([covered(item,previous)?'新增提示':'首次观察',null,item]);
  }
  const repeated=new Map();
  if(!mixed && previous.archive_sha256!==current.archive_sha256){
    for(const [status,,t] of rows){
      if(status!=='仍有提示'||!t.path)continue;
      const entry=repeated.get(t.code)||{title:t.title,count:0,retest:t.retest};
      entry.count++;repeated.set(t.code,entry);
    }
  }
  return {warnings,rows,repeated:[...repeated.values()].sort((a,b)=>b.count-a.count)};
}

function reviewComparePanel(root,el,field,button) {
  const box=el('details','',root);
  el('summary','整改前后对比 · 选择两份 JSON 报告',box);
  el('p','选择同一项目、同一路径结构的两份分批检查报告，只在浏览器内对比。未再检出仍需复测。',box);
  const files=['整改前 JSON','整改后 JSON'].map(name=>{
    const f=field(box,name); f.type='file';f.accept='.json,application/json';return f;
  });
  const output=el('div','',box);
  for(const input of files)input.onchange=()=>output.replaceChildren();
  button(box,'对比整改结果',async()=>{
    output.replaceChildren();
    files.forEach(x=>x.disabled=true);
    try{
      const [prev,cur]=await Promise.all(files.map(async input=>{
        const f=input.files[0];
        if(!f || f.size>24000000) throw Error('请选择两份各不超过 24 MB 的 JSON 报告。');
        try{return JSON.parse(await f.text())}catch{throw Error('无法读取报告，请检查 JSON 文件。')}
      }));
      const {warnings,rows,repeated}=compareReviews(prev,cur);
      const header=['UDF · 整改前后对比','整改前  '+prev.archive_sha256,'整改后  '+cur.archive_sha256,
        '读取文件 '+prev.read+' → '+cur.read+'　跳过 '+prev.skipped_total+' → '+cur.skipped_total,
        '按规则、路径与关联文件匹配，行号只作定位。首次观察可能来自新文件或旧报告覆盖不足。未再检出不能证明修复完成。',
        ...warnings,...repeated.map(x=>'连续两版命中 · '+x.title+' × '+x.count+' · 建议保留回归项 '+x.retest)];
      for(const line of header)el('p',line,output).style.overflowWrap='anywhere';
      const lines=[...header];
      for(const category of ['新增提示','仍有提示','首次观察','本次覆盖不足','本次未再检出']){
        const items=rows.filter(row=>row[0]===category);
        const group=el('details','',output);
        const title=category+' · '+items.length+' 条';
        el('summary',title,group);lines.push('',title);
        for(const [,old,now] of items){
          const t=now||old;
          const msg=[t.priority+'　'+t.title+'　'+(t.path||'项目范围'),
            '行号 '+(old?.line??'—')+' → '+(now?.line??'—'),'复测　'+t.retest].join('　');
          el('p',msg,group).style.overflowWrap='anywhere';lines.push(msg);
        }
      }
      button(output,'下载对比结果（TXT）',()=>{
        const href=URL.createObjectURL(new Blob(['\uFEFF'+lines.join('\r\n')],{type:'text/plain;charset=utf-8'}));
        const a=document.createElement('a');a.href=href;a.download='UDF-diff-'+cur.archive_sha256.slice(0,12)+'.txt';a.click();
        setTimeout(()=>URL.revokeObjectURL(href),1000);
      });
    }catch(e){el('p',e.message,output);throw e}
    finally{files.forEach(x=>x.disabled=false)}
  });
}
if(typeof module!=='undefined')module.exports=compareReviews;
