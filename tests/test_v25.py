import shutil
import pytest
from app.delivery import git, clean, deliver
from app.quality import manifest,digest

@pytest.fixture
def workspace(tmp_path):
    r=tmp_path/'project'; r.mkdir(); git(r,'init'); git(r,'config','user.name','Test'); git(r,'config','user.email','test@example.invalid'); (r/'app.py').write_text('x=1\n'); git(r,'add','.'); git(r,'commit','-m','base'); s=tmp_path/'stage'; shutil.copytree(r,s,ignore=shutil.ignore_patterns('.git')); (s/'app.py').write_text('x=2\n'); return r,s,tmp_path/'journal'

def test_delivery(workspace):
    r,s,j=workspace; token=digest([manifest(r),manifest(s),'patch',clean(r)]); result=deliver(r,s,'patch',token,j); assert result['state']=='delivered'; assert (r/'app.py').read_text()=='x=2\n'; assert clean(r)==result['after']; assert (j/'0.original').read_text()=='x=1\n'

def test_stale(workspace):
    r,s,j=workspace
    with pytest.raises(ValueError): deliver(r,s,'patch','wrong',j)
    assert (r/'app.py').read_text()=='x=1\n'

def test_new_file_delivered(workspace):
    r,s,j=workspace; (s/'new.py').write_text('pass'); token=digest([manifest(r),manifest(s),'patch',clean(r)])
    result=deliver(r,s,'patch',token,j)
    assert result['added']==['new.py'] and (r/'new.py').read_text()=='pass'

def test_dirty_blocked(workspace):
    r,s,j=workspace; (r/'app.py').write_text('dirty')
    with pytest.raises(ValueError): clean(r)
