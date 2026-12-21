"""Restricted member API. All legacy routes remain owner-only."""
import hashlib
import secrets
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import String, ForeignKey, select
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .models import Project, Task, AuditLog

router = APIRouter(prefix='/api/v85')

class Member(Base):
    __tablename__ = 'members_v85'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    enabled: Mapped[bool] = mapped_column(default=True)

class Membership(Base):
    __tablename__ = 'memberships_v85'
    member_id: Mapped[int] = mapped_column(ForeignKey('members_v85.id'), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    role: Mapped[str] = mapped_column(String(20))

class CreateMember(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r'^[a-zA-Z0-9_-]+$')

class Grant(BaseModel):
    role: Literal['viewer', 'task_reader']


def hash_token(token):
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def record(db, action, target):
    db.add(AuditLog(action=action, target=str(target), detail='actor=owner'))
    db.commit()

@router.post('/admin/members')
def create_member(body: CreateMember, response: Response, db: Session = Depends(get_db)):
    if body.name.lower() == 'owner' or db.scalar(select(Member).where(Member.name == body.name)):
        raise HTTPException(409, 'Name unavailable')
    token = secrets.token_urlsafe(32)
    member = Member(name=body.name, token_hash=hash_token(token))
    db.add(member); db.flush()
    record(db, 'member_create', member.id)
    response.headers['Cache-Control'] = 'no-store'
    return {'id': member.id, 'name': member.name, 'token': token}

@router.put('/admin/members/{mid}/projects/{pid}')
def grant(mid: int, pid: int, body: Grant, db: Session = Depends(get_db)):
    member = db.get(Member, mid)
    if not member or not member.enabled or not db.get(Project, pid):
        raise HTTPException(404, 'Not found')
    row = db.get(Membership, (mid, pid))
    if row: row.role = body.role
    else: db.add(Membership(member_id=mid, project_id=pid, role=body.role))
    record(db, 'member_grant', f'{mid}:{pid}:{body.role}')
    return {'role': body.role}

@router.delete('/admin/members/{mid}/projects/{pid}')
def revoke(mid: int, pid: int, db: Session = Depends(get_db)):
    row = db.get(Membership, (mid,pid))
    if not row: raise HTTPException(404, 'Not found')
    db.delete(row); record(db, 'member_revoke', f'{mid}:{pid}')
    return {'revoked': True}

@router.post('/admin/members/{mid}/disable')
def disable(mid: int, db: Session = Depends(get_db)):
    member = db.get(Member, mid)
    if not member: raise HTTPException(404, 'Not found')
    member.enabled = False; record(db, 'member_disable', mid)
    return {'disabled': True}


@router.post('/admin/members/{mid}/rotate-token')
def rotate_token(mid: int, response: Response, db: Session = Depends(get_db)):
    member = db.get(Member, mid)
    if not member or not member.enabled:
        raise HTTPException(404, 'Active member not found')
    token = secrets.token_urlsafe(32)
    member.token_hash = hash_token(token)
    record(db, 'member_token_rotate', mid)
    response.headers['Cache-Control'] = 'no-store'
    return {'id': member.id, 'name': member.name, 'token': token}


def principal(request: Request, db: Session = Depends(get_db)):
    auth = request.headers.get('authorization','')
    scheme, _, token = auth.partition(' ')
    if scheme.lower() != 'bearer' or len(token) != 43 or not token.isascii():
        raise HTTPException(401, 'Member authentication required')
    member = db.scalar(select(Member).where(Member.token_hash == hash_token(token), Member.enabled == True))
    if not member: raise HTTPException(401, 'Member authentication required')
    return member

@router.get('/member/projects')
def projects(response: Response, member: Member = Depends(principal), db: Session = Depends(get_db)):
    response.headers['Cache-Control'] = 'no-store'
    rows = db.execute(select(Project, Membership.role).join(Membership, Membership.project_id == Project.id).where(Membership.member_id == member.id, Membership.role.in_(['viewer', 'task_reader']))).all()
    return [{'id': p.id, 'name': p.name, 'status': p.status, 'role': role} for p, role in rows]

@router.get('/member/projects/{pid}/tasks')
def tasks(pid: int, response: Response, member: Member = Depends(principal), db: Session = Depends(get_db)):
    row = db.get(Membership, (member.id,pid))
    if not row or row.role != 'task_reader' or not db.get(Project,pid):
        raise HTTPException(404, 'Not found')
    response.headers['Cache-Control'] = 'no-store'
    return [{'id': t.id, 'code': t.code, 'title': t.title, 'status': t.status} for t in db.scalars(select(Task).where(Task.project_id == pid)).all()]
