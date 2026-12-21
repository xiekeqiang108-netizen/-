"""Offline Chromium DOM + actual test ASGI, no real model or Docker."""
import json, os, re, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
TOKEN='test-only-token-012345678901234567890'

def main():
    import pytest
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory(prefix='udf-r12-browser-') as tmp:
        os.environ.update(UDF_RUNTIME_ROOT=tmp,UDF_ENABLE_SCHEDULER='0',UDF_OWNER_TOKEN=TOKEN)
        from app.main import app
        from app.db import engine
        from app.udf25 import new_project_model as nm
        from test_v20 import client
        from test_udf25_r10d import new_project
        from test_udf25_r10e import setup
        from test_udf25_r11b import plan
        from test_udf25_r11 import envelope
        from test_udf25_r11e import project
        mp=pytest.MonkeyPatch();results=[];errors=[];calls=[]
        try:
            mp.setenv('UDF_R11_ENABLE','1');mp.setenv('UDF_R06C_ENABLE','1');mp.setenv('UDF_R06C_LOCAL_MODEL','test-local:7b')
            async def fake(cfg,msg):
                calls.append(msg);ctx=json.loads(msg[1]['content'])
                payload=ctx['context']
                if 'module' not in payload:
                    return envelope({'context_fingerprint':ctx['context_fingerprint'],'modules':plan()['modules']})
                content={'core.py':'def total(x):\n    return x+1\n','main.py':'from core import total\nprint(total(2))\n','README.md':'Run python main.py after review.','requirements.txt':''}
                return envelope({'context_fingerprint':ctx['context_fingerprint'],'files':[{'path':p,'content':content[p]} for p in payload['module']['paths']]})
            mp.setattr(nm.lm,'request_model',fake)
            p=new_project();pid,i,url=setup();test_pid,test_i,test_url,rev,_,_=project()
            with sync_playwright() as pw:
                executable=os.getenv('UDF_TEST_CHROMIUM','/usr/bin/chromium')
                browser=pw.chromium.launch(headless=True,executable_path=executable)
                ctx=browser.new_context(viewport={'width':900,'height':900})
                page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)));page.on('dialog',lambda d:d.accept());page.set_default_timeout(12000)
                def click(label):page.get_by_role('button',name=label,exact=True).click()
                def visible(value):page.get_by_text(value,exact=False).first.wait_for()
                def ok():assert not page.locator('#status').inner_text(),page.locator('#status').inner_text()
                def dispatch(method,target,headers,body):
                    r=client.request(method,target,headers=headers,content=bytes(body) if body is not None else None)
                    return {'status':r.status_code,'headers':dict(r.headers),'body':list(r.content)}
                page.expose_function('testASGI',dispatch)
                html=(ROOT/'app/static/workbench.html').read_text(encoding='utf-8')
                page.set_content(re.sub(r'<script[^>]*src=[^>]*></script>','',html))
                page.evaluate("""() => {window.fetch=async (url,opts={})=>{const raw=opts.body;const b=raw===undefined?null:Array.from(new Uint8Array(raw instanceof Blob?await raw.arrayBuffer():new TextEncoder().encode(raw)));const x=await window.testASGI(opts.method||'GET',url,opts.headers||{},b);return new Response(new Uint8Array(x.body),{status:x.status,headers:x.headers});};}""")
                for script in ('guided_workbench.js','workbench.js'):page.add_script_tag(content=(ROOT/'app/static'/script).read_text(encoding='utf-8'))
                def choose(p):
                    page.wait_for_function('(id)=>Array.from(document.querySelector("#project").options).some(o=>o.value===id)&&!document.querySelector("#project").disabled',arg=str(p))
                    page.locator('#project').select_option(str(p))
                def nav():page.locator('#nav').get_by_role('button',name='统一研发',exact=True).click()
                def stage(label):visible('建议下一步：'+label);ok()
                choose(p);nav();stage('填写软件需求');results.append('new_project_guidance')
                choose(pid);stage('预览架构请求或人工规划');click('预览建议操作');visible('已准备预览，尚未批准');assert len(calls)==0
                click('刷新研发状态');stage('预览架构请求或人工规划');click('预览建议操作');visible('恢复已有预览，未新增调用');assert len(calls)==0
                click('人工确认：发送已预览需求至本地模型，生成架构草案');click('刷新并查看下一步');stage('恢复并审核架构草案');assert len(calls)==1;results.append('architecture_preview_recovery_and_confirm')
                click('预览建议操作');click('人工确认：冻结已核对架构');click('刷新并查看下一步');stage('按依赖顺序预览下一批模型请求')
                for idx,mid in enumerate(('core','entry'),2):
                    assert page.get_by_label('就绪模块').input_value()==mid
                    click('预览建议操作');click('人工确认：发送已预览模块请求至本地模型');click('刷新并查看下一步');assert len(calls)==idx
                stage('合并批次并审批保存候选');click('预览建议操作');assert not client.get(url).json()['saved'];click('人工确认：保存完整候选源码');click('刷新并查看下一步');stage('检查跨模块关系并审批移交');assert client.get(url).json()['saved'];results.append('two_module_generate_and_save')
                choose(test_pid);stage('检查本机镜像并预览累计测试授权');page.get_by_label('本机可信镜像 ID',exact=False).fill('sha256:'+'a'*64);click('预览建议操作');visible('已准备预览，尚未批准');click('人工确认：批准一次性本机测试（不执行）');click('刷新并查看下一步');stage('查看已批准的本机测试命令');assert client.get(test_url+'/cumulative-tests').json()['tests'][0]['state']=='approved';results.append('test_preview_and_approval_without_execution')
                assert not errors,errors
                print(json.dumps({'passed':results,'browser':browser.version,'transport':'offline DOM with explicit ASGI bridge','page_errors':errors,'actual_ollama':False,'actual_docker':False},ensure_ascii=False));browser.close()
        finally:
            mp.undo();engine.dispose()
if __name__=='__main__':main()
