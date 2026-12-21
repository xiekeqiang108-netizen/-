from test_v20 import client,project_and_profile

def test_overview_no_secrets(monkeypatch):
    p,m=project_and_profile()
    monkeypatch.setenv('UDF_USD_BUDGET','{"secret":"never-display-this"}')
    r=client.get(f'/api/v57/projects/{p["id"]}/overview')
    assert r.status_code==200,r.text
    assert 'never-display-this' not in r.text
    assert r.json()['limits_usd'] is None
    assert client.get('/api/v57/projects/999999999/overview').status_code==404
    js=client.get('/static/workbench.js').text
    for label in ['研发总览','自动修复','经验反馈','恢复与交付']: assert label in js
