from app.quality import manifest, findings, digest

def test_protected_test_change(tmp_path):
    p=tmp_path/'test_app.py'; p.write_text('assert True'); before=manifest(tmp_path)
    p.write_text('pass'); assert findings(before,manifest(tmp_path)) == ['test_app.py']

def test_protected_config_addition(tmp_path):
    before=manifest(tmp_path); (tmp_path/'pytest.ini').write_text('[pytest]')
    assert findings(before,manifest(tmp_path)) == ['pytest.ini']

def test_source_fingerprint_changes(tmp_path):
    p=tmp_path/'app.py'; p.write_text('x=1'); before=digest(manifest(tmp_path)); p.write_text('x=2')
    assert before != digest(manifest(tmp_path))
