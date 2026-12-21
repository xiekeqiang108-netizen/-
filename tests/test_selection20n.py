from test_v20 import project_and_profile, client
from app.interview import QUESTIONS, EXTRA
import pytest


def setup_selection(requirements=None):
    p,_=project_and_profile()
    pid=p['id']
    url=f'/api/v33/projects/{pid}/interviews'
    data=dict(project_type='ai',brief='Local editor',answers={k:'Confirmed by user' for k in QUESTIONS|EXTRA['ai']})
    if requirements is not None:
        data=requirements
    r=client.post(url,json=data).json()
    assert client.post(url+f"/{r['id']}/decision",json=dict(fingerprint=r['fingerprint'],approved=True)).status_code==200
    body=dict(interview=r['id'],fingerprint=r['fingerprint'],module='parser',query='text parsing',
              candidates=['demo/example'],route='adapt',repository='demo/example',commit='a'*40,
              license='MIT',evidence='test source and license reviewed',boundary='local input to JSON',acceptance='test invalid inputs')
    return f'/api/projects/{pid}',url,body,data


def draft(base,body):
    res=client.post(base+'/selections',json=body)
    assert res.status_code==200,res.text
    path=base+'/artifacts/'+str(res.json()['draft'])
    plan=client.get(path+'/task-plan').json()
    assert len(plan['levels'])==5,plan
    return path,plan


@pytest.mark.parametrize('route',['adapt','custom','reuse'])
def test_flow(route):
    base,url,body,data=setup_selection()
    body['route']=route
    if route=='custom':
        body.update(repository='',commit='',license='')
    path,plan=draft(base,body)
    assert client.post(base+'/selections',json=body).status_code==409
    assert client.post(path+'/decision',json=dict(approved=True,approver='owner',task_fingerprint=plan['fingerprint'])).status_code==200
    plan=client.get(path+'/task-plan').json()
    payload=dict(approved=True,fingerprint=plan['fingerprint'])
    if route=='adapt':
        assert client.post(url,json=data).status_code==200
        assert not client.get(base+'/selections').json()[0]['requirements_current']
        assert client.post(path+'/task-plan',json=payload).status_code==409
    else:
        assert client.post(path+'/task-plan',json=payload).json()==dict(created=5,dependencies=4,execution_allowed=False)
        assert client.post(path+'/task-plan',json=payload).status_code==409


def test_invalid():
    base,url,body,data=setup_selection()
    for change in [dict(repository='other/pkg'),dict(commit='main'),dict(license='NOASSERTION'),dict(candidates=['../x'])]:
        assert client.post(base+'/selections',json={**body,**change}).status_code==422
    other,_=project_and_profile()
    assert client.post(f"/api/projects/{other['id']}/selections",json=body).status_code==409
    path,plan=draft(base,body)
    client.post(url,json=data)
    assert client.post(path+'/decision',json=dict(approved=True,approver='owner',task_fingerprint=plan['fingerprint'])).status_code==409
    assert client.post(base+'/selections',json=body).status_code==409
