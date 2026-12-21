import hashlib,json,zipfile,os
import pytest
from app import paired_workspace as pair


def fixture(tmp_path):
    payload={'calc.py':b'def net(x,y): return x+y\n','helper.py':b'x=1\n','tests/test_calc.py':b'from calc import net\ndef test_net(): assert net(3,1)==2\n','pytest.ini':b'[pytest]\n'}
    package=tmp_path/'base.zip'
    with zipfile.ZipFile(package,'w') as z:
        for name,data in payload.items(): z.writestr(name,data)
        z.writestr('release_manifest.json',json.dumps({'files':pair.hashes(payload)}))
    sha=hashlib.sha256(package.read_bytes()).hexdigest()
    spec={'editable':['calc.py','helper.py'],'A':{},'B':{'calc.py':'def net(x,y): return x-y\n','helper.py':'x=2\n'}}
    return package,sha,spec


def test_independent_multifile_candidates(tmp_path):
    p,h,s=fixture(tmp_path); before=p.read_bytes(); dest=tmp_path/'pair'
    token=pair.preview(p,h,s)['fingerprint']
    result=pair.prepare(p,h,s,dest,token)
    assert result['status']=='verified_not_tested' and result['protected_file_count']==2
    assert (dest/'A/calc.py').read_text() != (dest/'B/calc.py').read_text()
    assert (dest/'A/helper.py').read_text()=='x=1\n'
    assert (dest/'B/helper.py').read_text()=='x=2\n'
    assert (dest/'A/tests/test_calc.py').read_bytes()==(dest/'B/tests/test_calc.py').read_bytes()
    assert not os.path.samefile(dest/'A/tests/test_calc.py',dest/'B/tests/test_calc.py')
    assert p.read_bytes()==before
    with pytest.raises(FileExistsError): pair.prepare(p,h,s,dest,token)


def test_test_modification_and_new_paths_rejected(tmp_path):
    p,h,s=fixture(tmp_path)
    for name in ['tests/test_calc.py','pytest.ini','../escape.py','new.py']:
        bad={**s,'B':{name:'pass'}}
        with pytest.raises(ValueError): pair.preview(p,h,bad)
        with pytest.raises(ValueError): pair.preview(p,h,{**bad,'editable':[name]})
    assert not (tmp_path/'pair').exists()


def test_stale_approval_blocks_before_creation(tmp_path):
    p,h,s=fixture(tmp_path); token=pair.preview(p,h,s)['fingerprint']; dest=tmp_path/'pair'
    with pytest.raises(ValueError): pair.prepare(p,h,{**s,'B':{}},dest,token)
    with pytest.raises(ValueError): pair.prepare(p,'0'*64,s,dest,token)
    assert not dest.exists()


def test_detects_test_tamper_extra_files_and_receipt(tmp_path):
    p,h,s=fixture(tmp_path); dest=tmp_path/'pair'; token=pair.preview(p,h,s)['fingerprint']; pair.prepare(p,h,s,dest,token)
    test=dest/'A/tests/test_calc.py'; data=test.read_bytes(); test.write_text('pass')
    with pytest.raises(ValueError): pair.verify(p,h,s,dest,token)
    test.write_bytes(data); extra=dest/'B/evil.py'; extra.write_text('pass')
    with pytest.raises(ValueError): pair.verify(p,h,s,dest,token)
    extra.unlink(); receipt=dest/'pair.json'; doc=json.loads(receipt.read_text()); doc['status']='passed'; receipt.write_text(json.dumps(doc))
    with pytest.raises(ValueError): pair.verify(p,h,s,dest,token)


def test_hardlink_rejected(tmp_path):
    p,h,s=fixture(tmp_path); dest=tmp_path/'pair'; token=pair.preview(p,h,s)['fingerprint']; pair.prepare(p,h,s,dest,token)
    target=dest/'B/tests/test_calc.py'; target.unlink(); os.link(dest/'A/tests/test_calc.py',target)
    with pytest.raises(ValueError): pair.verify(p,h,s,dest,token)


def test_trusted_fixture_real_pytest_pair(tmp_path):
    # Only the fixed developer-authored fixture above is executed, never arbitrary candidates.
    import subprocess, sys
    p,h,s=fixture(tmp_path); dest=tmp_path/'pair'; token=pair.preview(p,h,s)['fingerprint']
    pair.prepare(p,h,s,dest,token)
    env=dict(os.environ,PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',PYTHONDONTWRITEBYTECODE='1')
    for key in ('PYTEST_ADDOPTS','PYTEST_PLUGINS','PYTHONPATH'):
        env.pop(key,None)
    results=[]
    for arm in ('A','B'):
        result=subprocess.run([sys.executable,'-m','pytest','-q','-p','no:cacheprovider','tests/test_calc.py'],cwd=dest/arm,env=env,capture_output=True,text=True,timeout=20)
        results.append(result)
    assert results[0].returncode==1 and '1 failed' in results[0].stdout
    assert results[1].returncode==0 and '1 passed' in results[1].stdout
    assert pair.verify(p,h,s,dest,token)['status']=='verified_not_tested'
