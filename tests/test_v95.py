from app import main
from test_v20 import client, project_and_profile


def test_attempt_metrics_and_project_boundary(monkeypatch):
    project, profile = project_and_profile()
    other, _ = project_and_profile()
    created = client.post(f"/api/projects/{project['id']}/v2/workflows", json={'title':'Efficiency test','input_text':'A synthetic workflow requirement'}).json()
    wid = created['workflow']['id']; sid = created['steps'][0]['id']
    path = f'/api/v95/projects/{project["id"]}/workflows/{wid}/efficiency'
    assert client.get(path).json()['measured_attempts'] == 0
    async def fail(*args): raise RuntimeError('synthetic failure')
    monkeypatch.setattr(main, '_call_ai', fail)
    step = f'/api/v2/workflows/{wid}/steps/{sid}/run'
    assert client.post(step,json={'profile_id':profile}).status_code == 502
    async def success(*args): return 'synthetic result'
    monkeypatch.setattr(main, '_call_ai', success)
    assert client.post(step,json={'profile_id':profile}).status_code == 200
    report = client.get(path).json(); first=report['steps'][0]
    assert report['measured_attempts']==2 and first['failed_attempts']==1
    assert first['input_chars']>0 and first['output_chars']==len('synthetic result')
    assert first['elapsed_ms']>=0 and report['tokens_estimated'] is False
    assert 'synthetic result' not in str(report)
    assert client.get(f'/api/v95/projects/{other["id"]}/workflows/{wid}/efficiency').status_code==404
    assert client.post(step,json={'profile_id':profile}).status_code==409
    assert client.get(path).json()['measured_attempts']==2
