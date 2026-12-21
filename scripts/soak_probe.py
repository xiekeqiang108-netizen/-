"""Bounded synthetic SQLite concurrency probe. Never opens a production database."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time
import psutil


def run(output: Path, seconds: float = 60, workers: int = 4, interval: float = 1):
    if not 0 < seconds <= 86400 or not 1 <= workers <= 8 or not .05 <= interval <= 60:
        raise ValueError('invalid probe bounds')
    output.mkdir(parents=True, exist_ok=False)
    path = output / 'synthetic.db'
    report = {'status': 'running', 'production_ready': False, 'scope': 'synthetic SQLite only',
              'requested_seconds': seconds, 'workers': workers, 'rounds': 0, 'rows': 0}
    def save():
        tmp = output/'report.tmp'
        tmp.write_text(json.dumps(report, indent=2), encoding='utf-8')
        tmp.replace(output/'report.json')
    save()
    start = time.monotonic()
    proc = psutil.Process()
    try:
        with closing(sqlite3.connect(path)) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE orders (project INTEGER, seq INTEGER, value INTEGER, PRIMARY KEY(project,seq))')
            db.commit()
        def worker(project, seq):
            with closing(sqlite3.connect(path, timeout=10)) as db:
                with db:
                    db.execute('INSERT INTO orders VALUES (?,?,?)', (project, seq, project*100+seq))
                rows = db.execute('SELECT seq,value FROM orders WHERE project=? ORDER BY seq',(project,)).fetchall()
                if rows != [(n,project*100+n) for n in range(seq+1)]:
                    raise RuntimeError('project data mismatch')
        with ThreadPoolExecutor(max_workers=workers) as pool, (output/'samples.jsonl').open('x',encoding='utf-8') as samples:
            while report['rounds']==0 or time.monotonic()-start < seconds:
                seq=report['rounds']
                list(pool.map(lambda p: worker(p,seq),range(workers)))
                report['rounds']+=1
                report['rows']=report['rounds']*workers
                samples.write(json.dumps({'elapsed_seconds': round(time.monotonic()-start,3),'rows':report['rows'], 'rss_bytes':proc.memory_info().rss,'available_memory_bytes':psutil.virtual_memory().available})+'\n')
                samples.flush(); save()
                time.sleep(min(interval,max(0,seconds-(time.monotonic()-start))))
        with closing(sqlite3.connect(path)) as db:
            if db.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:
                raise RuntimeError('integrity check failed')
            actual=db.execute('SELECT project,COUNT(*) FROM orders GROUP BY project ORDER BY project').fetchall()
            if actual != [(p,report['rounds']) for p in range(workers)]:
                raise RuntimeError('row count mismatch')
        report['status']='passed'
    except Exception as exc:
        report['status']='failed'; report['error_type']=type(exc).__name__
    finally:
        report['elapsed_seconds']=round(time.monotonic()-start,3); save()
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--seconds',type=float,default=60)
    parser.add_argument('--workers',type=int,default=4)
    parser.add_argument('--interval',type=float,default=1)
    a=parser.parse_args()
    result=run(a.output,a.seconds,a.workers,a.interval)
    print(json.dumps(result,indent=2))
    return 0 if result['status']=='passed' else 1

if __name__=='__main__':
    raise SystemExit(main())
