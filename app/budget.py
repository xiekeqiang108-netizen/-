"""Conservative estimated USD reservations, not provider billing guarantees."""
import os,json
from decimal import Decimal, ROUND_CEILING
from sqlalchemy import String,Integer,select,func
from sqlalchemy.orm import Mapped,mapped_column
from .db import Base

class BudgetReservation(Base):
    __tablename__='budget_reservation_v55'
    id: Mapped[int]=mapped_column(primary_key=True)
    day: Mapped[str]=mapped_column(String(10))
    project_id: Mapped[int]=mapped_column(Integer)
    micros: Mapped[int]=mapped_column(Integer)

def amount(value):
    d=Decimal(str(value))
    if not d.is_finite() or not 0<=d<=100000: raise ValueError('Invalid budget amount')
    return d

def check_budget(db,profile,project_id,day,messages,output):
    """Return estimated microdollars without reserving or changing the database."""
    # Explicit opt-in configuration; missing configuration blocks cloud calls.
    cfg=json.loads(os.environ.get('UDF_USD_BUDGET','{}'), parse_float=Decimal)
    price=cfg['prices'][str(profile.id)]
    if price['endpoint']!=profile.base_url or price['model']!=profile.model: raise ValueError('Stale price')
    if type(output) is not int or not 1<=output<=2048: raise ValueError('Invalid output limit')
    tokens=len(json.dumps(messages,ensure_ascii=False).encode('utf-8'))+256
    rates = amount(price['input']), amount(price['output'])
    if not all(rates):
        raise ValueError('Positive estimated prices required')
    cost = int((tokens*rates[0]+output*rates[1]).to_integral_value(rounding=ROUND_CEILING))
    if any(cost > row['remaining'] for row in balances(db, project_id, day).values()):
        raise ValueError('Estimated USD budget exceeded')
    return cost

def reserve(db,profile,project_id,day,messages,output):
    cost=check_budget(db,profile,project_id,day,messages,output)
    db.add(BudgetReservation(day=day,project_id=project_id,micros=cost))
    return cost


def balances(db, project_id, day):
    """Current UTC reservations, in integer micro-USD. Never expose raw config."""
    cfg = json.loads(os.environ.get('UDF_USD_BUDGET', '{}'), parse_float=Decimal)
    month = BudgetReservation.day.like(day[:7] + '-%')
    result = {}
    for period, conditions, cap in [
        ('daily', [BudgetReservation.day == day], cfg['daily']),
        ('monthly', [month], cfg['monthly']),
        ('project', [month, BudgetReservation.project_id == project_id],
         cfg['projects'][str(project_id)])
    ]:
        used = db.scalar(select(func.coalesce(func.sum(BudgetReservation.micros), 0)).where(*conditions))
        limit = int(amount(cap) * 1000000)
        result[period] = dict(limit=limit, reserved=used, remaining=max(0, limit-used))
    return result
