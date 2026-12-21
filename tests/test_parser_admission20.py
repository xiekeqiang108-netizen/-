import pytest
from app import parser_admission as p, resources, parser_gateway

@pytest.mark.parametrize('mode,allowed',[('office',False),('unknown',True)])
def test_denied(monkeypatch,mode,allowed):
    monkeypatch.setattr(resources,'admission',lambda:dict(mode=mode,allowed=allowed))
    with pytest.raises(RuntimeError):
        with p.parser_slot(): pass

@pytest.mark.parametrize('mode,limit',[('office',1),('development',2)])
def test_slots(monkeypatch,mode,limit):
    from contextlib import ExitStack
    monkeypatch.setattr(resources,'admission',lambda:dict(mode=mode,allowed=True))
    with ExitStack() as stack:
        for _ in range(limit): stack.enter_context(p.parser_slot())
        with pytest.raises(RuntimeError):
            with p.parser_slot(): pass
    assert p._active == 0

def test_release(monkeypatch):
    monkeypatch.setattr(resources,'admission',lambda:dict(mode='office',allowed=True))
    with pytest.raises(ValueError):
        with p.parser_slot(): raise ValueError()
    assert p._active == 0

def test_scheduled(monkeypatch):
    monkeypatch.setattr(resources,'admission',lambda:dict(mode='office',allowed=True))
    monkeypatch.setattr(parser_gateway,'locate_trusted',lambda *a,**kw:kw)
    with pytest.raises(PermissionError): p.locate_scheduled('.', 'a.py',1,0)
    with pytest.raises(ValueError): p.locate_scheduled('.', 'a.py',1,0,trusted=True,timeout=11)
    assert p.locate_scheduled('.', 'a.py',1,0,trusted=True)['trusted'] is True
