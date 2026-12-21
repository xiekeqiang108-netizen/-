"""Request-scoped, two-profile fallback for owner-approved planning drafts."""
from fastapi import HTTPException
from sqlalchemy import select
from .db import SessionLocal
from .models import AIProfile
from .model_gateway import validate_profile
from .project_policy import authorize_project
from .secret_policy import credential
from .workflow_models import profile_hash


def pin(p,pid):
    if p is None or not validate_profile(p):
        raise ValueError('Local profile required')
    authorize_project(p,pid,True)
    credential(p)
    return profile_hash(p)


def local_options(db,pid):
    options=[]
    for p in db.scalars(select(AIProfile).order_by(AIProfile.id)):
        try:
            identity=pin(p,pid)
        except ValueError:
            continue
        options.append(dict(id=p.id,name=p.name,model=p.model,endpoint=p.base_url,pin=identity))
    return options


def check_pair(pid,primary,switch):
    with SessionLocal() as db:
        a,b=db.get(AIProfile,primary),db.get(AIProfile,switch.backup_id)
        try:
            if (not switch.approved or pid!=switch.project_id or primary==switch.backup_id
                or pin(a,pid)!=switch.primary or pin(b,pid)!=switch.backup
                or (a.base_url.rstrip('/'),a.model)==(b.base_url.rstrip('/'),b.model)):
                raise ValueError()
        except ValueError:
            raise HTTPException(409,'请重新确认当前项目的两份本地模型配置及授权') from None
        return a,b
