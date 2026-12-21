"""Offline, read-only observation of interrupted work. Never replay or unlock."""
import json
import sqlite3
from contextlib import closing
from .runtime_lock import exclusive

# Static table/column names only, no user-supplied SQL identifiers.
LEGACY = (
    ('schedules','scheduler_v31','workflow_id,id',"state='running'"),
    ('autoflows','autoflow_v41','workflow_id,id',"state='running'"),
    ('queues','coordinator_queue','workflow_id,id',"state='running'"),
    ('validations','validation_runs_v43','workflow_id,id',"state='running'"),
    ('steps','workflow_steps','workflow_id,id',"status='running'"),
    ('repairs','repair_attempts','id,root_id',"status='running'"),
    ('pipelines','pipeline_v71','workflow_id',"state='running'"),
    ('repair_flows','repair_flow_v72','workflow_id',"state='running'"),
    ('runner_tests','test_runs','id,proposal_id,project_id',"status='running' AND test_name='Docker isolated pytest'"),
    ('model_usage','model_usage_v27','id,profile_id',"status='reserved'"),
    ('repair_model','repair_model_attempts_r06c','id,project_id',"state IN ('reserved','unknown')"),
    ('new_project_model','new_project_model_r11','id,project_id',"state IN ('reserved','unknown')"),
    ('cloud_probe','cloud_probe_r10b','id,project_id',"state IN ('reserved','failed_or_unknown')"),
    ('candidate_runs','candidate_runs_r07','intent_id,project_id',"state IN ('started','cleanup_unconfirmed')"),
)


def _new_report(query, tables):
    result = {}
    for key, table, cols, where in LEGACY:
        result[key] = []
        if table not in tables:
            continue
        # Some workflow tables use workflow_id itself as their primary key.
        names = {r[1] for r in query(f'PRAGMA table_info("{table}")')}
        fields = cols.split(',')
        if fields == ['workflow_id','id'] and 'id' not in names:
            cols = 'workflow_id,workflow_id AS id'
        result[key] = [dict(zip(fields, r)) for r in query(f'SELECT {cols} FROM "{table}" WHERE {where}')]
    result['cumulative_tests'] = []
    if 'new_project_test_r11e' in tables:
        for ident,pid,raw in query('SELECT id,project_id,events FROM new_project_test_r11e'):
            try:
                events = json.loads(raw)
                kinds = [e['event'] for e in events]
                if kinds not in (['preview'], ['preview','approved'], ['preview','approved','revoked'],
                                 ['preview','approved','started'], ['preview','approved','started','stop_requested'],
                                 ['preview','approved','started','finished'], ['preview','approved','started','stop_requested','finished']):
                    raise ValueError('bad sequence')
                last = events[-1]
                status = last['event']
                if status == 'finished':
                    r = last['result']
                    if type(r['cleanup_confirmed']) is not bool: raise ValueError('bad cleanup')
                    status = 'finished' if r['cleanup_confirmed'] and r['state'] != 'cleanup_unconfirmed' else 'cleanup_unconfirmed'
            except (ValueError, KeyError, IndexError, TypeError, RecursionError):
                status = 'record_unreadable'
            if status in ('started','stop_requested','cleanup_unconfirmed','record_unreadable'):
                result['cumulative_tests'].append({'id':ident,'project_id':pid,'status':status})
    return result


def report(db):
    conn = db.connection()
    query = lambda sql: conn.exec_driver_sql(sql).fetchall()
    tables = {r[0] for r in query("SELECT name FROM sqlite_master WHERE type='table'")}
    return _new_report(query, tables)


def offline_report(root):
    from .startup_preflight import safe_path, database_state
    root = safe_path(root)
    if database_state(root) != 'ok':
        raise RuntimeError('Existing database with no pending sidecars required; no changes performed')
    path = safe_path(root/'data'/'udf.db')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=3)) as conn:
        conn.execute('PRAGMA query_only=ON')
        query = lambda sql: conn.execute(sql).fetchall()
        tables = {r[0] for r in query("SELECT name FROM sqlite_master WHERE type='table'")}
        return _new_report(query,tables)


def main():
    from .startup_preflight import runtime_root, safe_path
    root = safe_path(runtime_root())
    with exclusive(root):
        print(json.dumps(offline_report(root), indent=2))

if __name__=='__main__': main()
