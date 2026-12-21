import sqlite3
import pytest
from app.db_migration import rehearse

@pytest.fixture
def database(tmp_path):
    p = tmp_path / 'business.db'
    with sqlite3.connect(p) as db:
        db.execute('CREATE TABLE orders (id INTEGER PRIMARY KEY, amount REAL)')
        db.execute('INSERT INTO orders VALUES (1, 12.5)')
    return p

def test_rehearsal(database):
    before = database.read_bytes()
    result = rehearse(database, [{'table':'orders','column':'note','type':'TEXT'}])
    assert result['restore_verified'] and not result['production_applied']
    assert result['before_sha256'] != result['after_sha256']
    assert database.read_bytes() == before

@pytest.mark.parametrize('plan', [[{'table':'orders','column':'x; DROP TABLE orders','type':'TEXT'}], [{'sql':'DROP TABLE orders'}], [{'table':'orders','column':'note','type':'TEXT DEFAULT 1'}]])
def test_invalid(database, plan):
    with pytest.raises(ValueError): rehearse(database, plan)

def test_failed_migration(database):
    before = database.read_bytes()
    with pytest.raises(sqlite3.OperationalError):
        rehearse(database, [{'table':'orders','column':'note','type':'TEXT'}, {'table':'orders','column':'id','type':'TEXT'}])
    assert database.read_bytes() == before
