from app.main import app  # initialize isolated test schema before direct budget calls
import json
from types import SimpleNamespace
import pytest
from app.budget import reserve
from app.db import SessionLocal

def test_budget_reservation(monkeypatch):
    p=SimpleNamespace(id=987,base_url='https://example.org/v1',model='m')
    cfg={'daily':0.001,'monthly':1,'projects':{'987':1},'prices':{'987':{'endpoint':p.base_url,'model':'m','input':1,'output':1}}}
    monkeypatch.setenv('UDF_USD_BUDGET',json.dumps(cfg))
    with SessionLocal() as db:
        reserve(db,p,987,'2099-01-01',[],400); db.commit()
        with pytest.raises(ValueError,match='budget exceeded'): reserve(db,p,987,'2099-01-01',[],400)
        p.model='changed'
        with pytest.raises(ValueError,match='Stale price'): reserve(db,p,987,'2099-01-02',[],400)
