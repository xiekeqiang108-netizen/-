import io
import zipfile
import stat
import pytest
from local_http import TestClient
from app.main import app
from app.project_inspection import inspect_archive
from test_v20 import client


def archive(items):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
        for name, content in items:
            if isinstance(name, zipfile.ZipInfo):
                z.writestr(name,content)
            else:
                zi=zipfile.ZipInfo('entry'); zi.filename=name  # 保留原始名称，避免 Windows zipfile 自动转换反斜杠
                z.writestr(zi,content)
    return b.getvalue()


def test_inspects_without_executing_or_disclosing(tmp_path):
    target=tmp_path/'executed'
    raw=archive([('proj/main.py',f'open({str(target)!r}, "w").write("bad")\neval("1")\npassword="mysecretvalue123"'),('proj/broken.py','def f('),('proj/test_main.py','def test_ok(): pass'),('proj/.env','secret-in-env'),('proj/requirements.txt','pytest'),('proj/data/orders.json','private-customer')])
    report=inspect_archive(raw)
    assert not target.exists()
    assert report['python_files_analyzed']==3 and report['python_test_files_detected']==1
    assert {'PYTHON_PARSE_ERROR','DYNAMIC_EXECUTION_REVIEW','POSSIBLE_SENSITIVE_CONTENT','SENSITIVE_PATH'} <= {x['code'] for x in report['findings']}
    assert 'mysecretvalue123' not in str(report) and 'secret-in-env' not in str(report) and 'private-customer' not in str(report)
    assert 'proj/.env' not in report['file_sha256'] and not report['test_evidence'] and not report['production_ready']
    assert report['markers']==['requirements.txt']


@pytest.mark.parametrize('names', [['../outside.py'], ['C:/x.py'], ['a.py','A.py'], ['a','a/x.py'], ['x/CON.py'], ['a\\b.py'], ['X/a.py','x/b.py']])
def test_rejects_unsafe_names(names):
    with pytest.raises(ValueError): inspect_archive(archive([(n,'pass') for n in names]))


def test_rejects_link_and_size(monkeypatch):
    i=zipfile.ZipInfo('link.py');i.create_system=3;i.external_attr=(stat.S_IFLNK|0o777)<<16
    with pytest.raises(ValueError): inspect_archive(archive([(i,'outside')]))
    monkeypatch.setattr('app.project_inspection.MAX_FILE',8)
    with pytest.raises(ValueError): inspect_archive(archive([('x.py','x'*9)]))


def test_owner_api_and_no_store(monkeypatch):
    raw=archive([('hello.py','pass')]);path='/api/project-inspection/preview'; headers={'Content-Type':'application/zip'}
    assert TestClient(app).post(path,content=raw,headers=headers).status_code==401
    r=client.post(path,content=raw,headers=headers)
    assert r.status_code==200,r.text
    assert r.headers['cache-control']=='no-store' and r.json()['python_files_analyzed']==1
    assert client.post(path,content=b'bad zip',headers=headers).status_code==400
    assert client.post(path,content=raw).status_code==415
    monkeypatch.setattr('app.project_inspection.MAX_ARCHIVE',10)
    assert client.post(path,content=raw,headers=headers).status_code==413
