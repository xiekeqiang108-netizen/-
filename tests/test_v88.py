from test_v20 import client

def test_new_workbench_contract():
    js=client.get('/static/workbench.js').text
    for label in ['组件仓库','成员管理','策略实验','运行六维本地评测','清除令牌显示','app.upgrade_recovery --help']:
        assert label in js
    paths=client.get('/openapi.json').json()['paths']
    for path,method in [('/api/v84/projects/{pid}/packages','post'),('/api/v84/projects/{pid}/packages/preview','post'),('/api/v85/admin/members','post'),('/api/v85/admin/members/{mid}/projects/{pid}','delete'),('/api/v86/projects/{pid}/experiments','post'),('/api/v82/projects/{project_id}/benchmark/{profile_id}','post')]:
        assert method in paths[path]
    assert 'localStorage' not in js and 'innerHTML' not in js
