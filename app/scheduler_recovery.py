import argparse
from sqlalchemy import select
from .db import SessionLocal
from .scheduler import Schedule
from .coordinator import QueueEntry

def recover(db):
    count=0
    for s in db.scalars(select(Schedule).where(Schedule.state=="running")):
        s.state="error"
        q=db.get(QueueEntry,s.workflow_id)
        if q and q.state=="running": q.state="paused"
        count+=1
    db.commit()
    return count

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--confirm-all-services-stopped",action="store_true",required=True)
    p.parse_args()
    from .runtime_lock import exclusive
    with exclusive(), SessionLocal() as db: print("Interrupted schedules marked error:",recover(db))
