"""Local-only fixed-answer benchmark; never executes generated code."""
import json, time
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.orm import Session, Mapped, mapped_column
from sqlalchemy import Text, select
from .db import Base, get_db
from .models import AIProfile
from .model_gateway import complete, local_endpoint
from .routing import identity
router=APIRouter(prefix='/api/v45')
CASES=(('Return only JSON: an object with key count and integer value 3.', {'count':3}), ('Return only JSON: an array of the integers 2, 4, 6 in order.', [2,4,6]), ('Return only JSON: the integer result of Python len(set([1,1,2,3])).', 3))
class Evaluation(Base):
    __tablename__='evaluation_v45'
    id: Mapped[int]=mapped_column(primary_key=True)
    profile_id: Mapped[int]=mapped_column()
    identity: Mapped[str]=mapped_column(Text)
    report: Mapped[str]=mapped_column(Text)

@router.post('/evaluate/{pid}')
async def evaluate(pid:int, db:Session=Depends(get_db)):
    p=db.get(AIProfile,pid)
    if not p: raise HTTPException(404,'Unknown profile')
    if not local_endpoint(p.base_url): raise HTTPException(403,'Local benchmark only')
    results=[]
    for prompt, expected in CASES:
        start=time.monotonic()
        try:
            raw=await complete(p,[{'role':'user','content':prompt}],max_tokens=128)
            try:
                actual=json.loads(raw)
                passed=json.dumps(actual,sort_keys=True)==json.dumps(expected,sort_keys=True)
            except ValueError: passed=False
            status='passed' if passed else 'incorrect'
        except Exception:
            status='error'
        results.append({'status':status,'seconds':round(time.monotonic()-start,3)})
        if status=='error': break
    report={'suite':'fixed-json-v1','passed':sum(r['status']=='passed' for r in results),'total':len(CASES),'results':results}
    row=Evaluation(profile_id=pid,identity=identity(p),report=json.dumps(report)); db.add(row); db.commit()
    return report

@router.get('/evaluations/{pid}')
def history(pid:int, db:Session=Depends(get_db)):
    p=db.get(AIProfile,pid)
    if not p: raise HTTPException(404,'Unknown profile')
    return [dict(id=r.id,current=r.identity==identity(p),**json.loads(r.report)) for r in db.scalars(select(Evaluation).where(Evaluation.profile_id==pid).order_by(Evaluation.id.desc()).limit(50))]
