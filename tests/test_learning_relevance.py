from app import main
from test_v20 import client, project_and_profile
from app.db import SessionLocal
from app.knowledge import Knowledge


def test_relevant_knowledge_selected_not_recent(monkeypatch):
    p, profile = project_and_profile(); other, _ = project_and_profile(); pid=p['id']
    with SessionLocal() as db:
        ids=[]
        for scope,title,body,status in [(pid,'Retry bounds','Use bounded retry for timeout','approved'),(pid,'Garden','Water orchids weekly','approved'),(other['id'],'Retry bounds','Private retry timeout','approved'),(pid,'Retry bounds','Withdrawn retry timeout','withdrawn')]:
            k=Knowledge(project_id=scope,kind='practice',title=title,body=body,status=status,source='manual'); db.add(k); db.flush(); ids.append(k.id)
        db.commit()
    calls=[]
    async def fake(profile,system,user,project_id):
        calls.append(user); return 'draft'
    monkeypatch.setattr(main,'_call_ai',fake)
    w=client.post(f'/api/projects/{pid}/v2/workflows',json={'title':'Retry timeout','input_text':'Implement bounded retry for timeout'}).json(); wid=w['workflow']['id']
    assert client.post(f'/api/v2/workflows/{wid}/steps/{w["steps"][0]["id"]}/run',json={'profile_id':profile,'include_knowledge':True}).status_code==200
    assert 'Use bounded retry' in calls[0]
    assert 'Water orchids' not in calls[0]
    assert 'Private retry' not in calls[0] and 'Withdrawn retry' not in calls[0]
    r=client.get(f'/api/learning-usage/projects/{pid}/workflows/{wid}').json()
    assert [x['id'] for x in r['attempts'][0]['sources']]==[ids[0]]
    assert r['attempts'][0]['sources'][0]['selection_method']=='lexical_v1'
    assert r['causal_effect']=='undetermined'


def test_no_relevant_knowledge_no_injection(monkeypatch):
    p,profile=project_and_profile(); pid=p['id']
    with SessionLocal() as db:
        db.add(Knowledge(project_id=pid,kind='practice',title='Orchid',body='Water orchids weekly',source='manual',status='approved')); db.commit()
    calls=[]
    async def fake(profile,system,user,project_id):
        calls.append(user); return 'draft'
    monkeypatch.setattr(main,'_call_ai',fake)
    w=client.post(f'/api/projects/{pid}/v2/workflows',json={'title':'Checksum','input_text':'Calculate crc32 checksum'}).json(); wid=w['workflow']['id']
    assert client.post(f'/api/v2/workflows/{wid}/steps/{w["steps"][0]["id"]}/run',json={'profile_id':profile,'include_knowledge':True}).status_code==200
    assert '[Untrusted reference knowledge]' not in calls[0]
    assert client.get(f'/api/learning-usage/projects/{pid}/workflows/{wid}').json()['attempts']==[]


def test_rank_chinese_and_respect_budget():
    from app.knowledge_usage import select_relevant
    p,_=project_and_profile(); pid=p['id']
    with SessionLocal() as db:
        strong=Knowledge(project_id=pid,kind='practice',title='库存矩阵',body='库存矩阵缺货校验',source='manual',status='approved')
        weak=Knowledge(project_id=pid,kind='practice',title='操作手册',body='库存信息',source='manual',status='approved')
        db.add_all([strong,weak]); db.commit()
        r=select_relevant(db,pid,'库存矩阵缺货校验',3000)
        assert r['ids'][:2]==[strong.id,weak.id]
        assert r['sources'][0]['relevance_score']>r['sources'][1]['relevance_score']
        assert select_relevant(db,pid,'库存矩阵缺货校验',0)['ids']==[]
        part=f'[{strong.id} | practice | manual] {strong.title}\n{strong.body}\n'
        bounded=select_relevant(db,pid,'库存矩阵缺货校验',len(part))
        assert bounded['ids']==[strong.id] and len(bounded['context'])<=len(part)


def test_stop_words_only_do_not_select():
    from app.knowledge_usage import select_relevant
    p,_=project_and_profile(); pid=p['id']
    with SessionLocal() as db:
        db.add(Knowledge(project_id=pid,kind='practice',title='Test project',body='Implement the system',source='manual',status='approved')); db.commit()
        assert select_relevant(db,pid,'Implement the project system')['ids']==[]
