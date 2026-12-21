"""R09B opt-in offline Chromium DOM smoke with disposable DB. Requires pytest, playwright, Chromium.
Run from project root; UDF_TEST_CHROMIUM may specify executable. No real model/Docker.
"""
import io,json,os,sys,tempfile,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
TOKEN='test-only-token-012345678901234567890'
def main():
    import pytest
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory(prefix='udf-r09b-browser-') as tmp:
        os.environ.update(UDF_RUNTIME_ROOT=tmp,UDF_ENABLE_SCHEDULER='0',UDF_OWNER_TOKEN=TOKEN)
        from app.main import app
        from app.db import engine
        from test_udf25_r06d import setup_chain
        from test_udf25_authorization import client
        from test_udf25_r07 import FakeDocker,claimed
        from test_udf25_r07b import failure
        from app.udf25 import isolated_runner as runner
        mp=pytest.MonkeyPatch();results=[]
        try:
            with sync_playwright() as pw:
                executable=os.getenv('UDF_TEST_CHROMIUM')
                browser=pw.chromium.launch(headless=True,**({'executable_path':executable} if executable else {}))
                ctx=browser.new_context(http_credentials={'username':'owner','password':TOKEN},viewport={'width':420,'height':900},accept_downloads=True)
                page=ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.on('dialog',lambda d:d.accept());page.set_default_timeout(12000)
                def click(label):page.get_by_role('button',name=label,exact=True).click()
                def visible(text):page.get_by_text(text,exact=False).first.wait_for()
                def nav(label):page.locator('#nav').get_by_role('button',name=label,exact=True).click()
                def ok():assert not page.locator('#status').inner_text(),page.locator('#status').inner_text()
                def refresh(pid):
                    click('刷新项目');page.wait_for_function('(id)=>Array.from(document.querySelector("#project").options).some(o=>o.value===id)&&!document.querySelector("#project").disabled',arg=str(pid));page.locator('#project').select_option(str(pid))
                # In-memory DOM fixture: no network or navigation, explicit ASGI bridge.
                def dispatch(method,target,headers,body):
                    resp=client.request(method,target,headers=headers,content=bytes(body) if body is not None else None)
                    return {'status':resp.status_code,'headers':dict(resp.headers),'body':list(resp.content)}
                page.expose_function('testASGI',dispatch)
                html=(ROOT/'app/static/workbench.html').read_text(encoding='utf-8')
                import re
                page.set_content(re.sub(r'<script[^>]*src=[^>]*></script>','',html))
                page.evaluate("""() => {window.fetch=async (url,opts={})=>{const raw=opts.body;const b=raw===undefined?null:Array.from(new Uint8Array(raw instanceof Blob?await raw.arrayBuffer():new TextEncoder().encode(raw)));const x=await window.testASGI(opts.method||'GET',url,opts.headers||{},b);return new Response(new Uint8Array(x.body),{status:x.status,headers:x.headers});};}""")
                for script in ('guided_workbench.js','workbench.js'):page.add_script_tag(content=(ROOT/'app/static'/script).read_text(encoding='utf-8'))
                visible('尚未创建或导入项目');click('打开创建新软件');page.get_by_label('项目名称',exact=True).fill('浏览器研发项目');page.get_by_label('英文标识（小写字母、数字、下划线或短横线）').fill('browser-new');page.get_by_label('项目简介').fill('测试工作台创建流程');click('创建项目');visible('保存需求草案');ok();assert page.locator('#project option:checked').inner_text()=='浏览器研发项目';results.append('empty_home_create_to_interview')
                nav('导入项目检查');visible('上传已有软件');out=io.BytesIO()
                with zipfile.ZipFile(out,'w') as z:z.writestr('main.py','def run():\n    pass\n')
                page.get_by_label('选择源码 ZIP',exact=True).set_input_files({'name':'sample.zip','mimeType':'application/zip','buffer':out.getvalue()});page.get_by_label('登记项目名称').fill('浏览器导入项目');page.get_by_label('项目英文标识（小写字母、数字、下划线或短横线）').fill('browser-import');click('预览正式登记（仅审查基线）');click('批准登记并保存基线');click('打开刚导入的项目');page.wait_for_function('document.querySelector("#project option:checked").textContent==="浏览器导入项目"');ok();results.append('import_preview_register_select')
                pid,issue,path,route,rev=setup_chain(Path(tmp),mp);refresh(pid);nav('整改工作区');visible('先冻结独立验收标准');visible('定义验收用例')
                pickers=page.locator('.source-picker');pickers.first.wait_for();assert pickers.count()==2
                pickers.nth(0).get_by_role('button',name='加载可选源码文件').click();pickers.nth(0).get_by_text('main.py (',exact=False).wait_for();pickers.nth(0).get_by_role('checkbox').check();pickers.nth(0).get_by_role('button',name='应用所选源码路径').click();assert page.get_by_label('基线 Python 文件白名单（每行一个路径）').input_value()=='main.py';click('生成本地源码上下文');page.wait_for_function('document.querySelectorAll("textarea").length>0 && Array.from(document.querySelectorAll("textarea")).some(t=>t.value.includes("context_fingerprint"))');ok();results.append('baseline_visual_picker_and_context')
                pickers.nth(1).get_by_role('button',name='加载可选源码文件').click();pickers.nth(1).get_by_text('other.py (',exact=False).wait_for();pickers.nth(1).get_by_label('按文件名筛选').fill('other');pickers.nth(1).get_by_role('checkbox').check();pickers.nth(1).get_by_role('button',name='应用所选源码路径').click();assert 'other.py' in page.get_by_label('允许修改的现有 Python 文件（每行一个）').input_value();results.append('parent_visual_picker_filter')
                from test_udf25_r06d import draft
                d=draft(route,rev,2);page.get_by_label('粘贴 AI JSON 草案（含 parent_revision）').fill(json.dumps(d));click('预览连续修复与累计影响');visible('以下为代码差异预览');visible('+    return 2');assert page.get_by_text('查看完整技术报告',exact=True).count()==1;ok();results.append('visual_diff_preview_without_save')
                forms=page.locator('.case-form');assert forms.count()==2;forms.nth(0).get_by_label('验收需求').fill('主模块语法正确');forms.nth(0).get_by_label('相对源码路径').fill('main.py');forms.nth(1).get_by_label('验收需求').fill('外部独立业务测试');click('预览冻结验收标准');click('人工确认预览冻结验收标准');visible('验收标准已冻结');ok();assert client.get(path+'/independent-acceptance').json()['plan']['cases'][1]['kind']=='business_test';results.append('freeze_acceptance_via_fields')
                page.get_by_label('测试操作步骤').fill('独立测试机验证 run 返回值');page.get_by_label('预期结果').fill('返回1');click('预览冻结外部测试步骤');click('人工确认预览冻结外部测试步骤');visible('外部业务测试步骤已冻结');click('计算当前候选静态证据');click('确认登记静态证据');page.wait_for_function('!document.querySelector("#project").disabled');visible('登记真实外部测试结果');ok();assert client.get(path+'/independent-acceptance').json()['records'][0]['current'];results.append('freeze_external_spec_and_static_evidence')
                page.get_by_label('独立测试环境').fill('仅浏览器测试的模拟声明');page.get_by_label('修复前结果').select_option('fail');page.get_by_label('修复后结果').select_option('pass');page.get_by_label('外部报告 SHA-256（64位小写十六进制）').fill('a'*64);click('预览人工业务结果');click('人工确认预览人工业务结果');visible('已满足审查包前置条件');ok();click('预览仅供复核的候选审查包');
                with page.expect_download() as info:click('确认下载审查包（非正式交付）')
                with zipfile.ZipFile(info.value.path()) as z:
                    m=json.loads(z.read('manifest.json'));assert m['review_only'] and not m['production_ready'] and not m['delivery_allowed']
                results.append('review_only_download')
                mp.setenv('UDF_ENABLE_R07_LOCAL_RUNNER','1');mp.setattr(runner,'LocalDocker',FakeDocker)
                pid2,issue2,auth,p,fp=claimed(Path(tmp),mp);failure(mp);runner.run(pid2,issue2,p['id'],fp)
                refresh(pid2);nav('整改工作区');click('查看R07B失败诊断与恢复提示（只读）');visible('预览待审核失败观察（R08C）');ok();assert not errors,errors;results.append('failure_diagnosis_learning_entry')
                print(json.dumps({'passed':results,'browser':browser.version,'transport':'Chromium in-memory DOM + explicit test fetch bridge -> real ASGI TestClient','page_errors':errors,'real_docker':False,'real_model':False,'business_results_synthetic':True},ensure_ascii=False));browser.close()
        finally:
            mp.undo();engine.dispose()
if __name__=='__main__':main()
