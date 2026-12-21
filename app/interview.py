"""Versioned, project-scoped requirement interviews; no automatic execution."""
import hashlib
import json
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import ForeignKey, Text, select
from .audited_write import save_record, decision
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .models import Project

router = APIRouter(prefix='/api/v33/projects/{pid}/interviews')
QUESTIONS = {
    'goal': '软件解决什么问题？成功标准是什么？',
    'users': '谁使用软件？有哪些权限？',
    'scope': '必须实现什么？明确不做什么？',
    'data': '输入、输出、存储及敏感数据有哪些？',
    'security': '如何授权、隔离及保护数据？',
    'failure': '失败、超时、重试及恢复如何处理？',
    'deployment': '运行环境、依赖及资源限制是什么？',
    'acceptance': '如何验证功能、性能及安全？',
}
EXTRA = {'web': {'web_access':'访问范围、身份验证及浏览器兼容性？'}, 'ai': {'model_policy':'模型选择、预算、云端数据授权及人工审批？'}, 'automation': {'execution_policy':'允许哪些操作？如何停止、审批及防止重复执行？'}, 'general': {}}
class Interview(Base):
    __tablename__ = 'interviews_v33'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey('interviews_v33.id'), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(default='draft')
class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')
    project_type: Literal['general','web','ai','automation'] = 'general'
    brief: str = Field(min_length=1,max_length=12000)
    answers: dict[str,str] = Field(default_factory=dict,max_length=20)
    parent_id: int | None = None
class Decision(BaseModel):
    fingerprint: str
    approved: bool

def hash_body(body): return hashlib.sha256(body.encode()).hexdigest()
def report(data):
    questions = QUESTIONS | EXTRA[data['project_type']]
    return [{'key':k,'question':q} for k,q in questions.items() if not data['answers'].get(k,'').strip()]
def view(row):
    data=json.loads(row.body)
    return {'id':row.id,'project_id':row.project_id,'parent_id':row.parent_id,'state':row.state,'fingerprint':row.fingerprint,'data':data,'missing':report(data)}
def lookup(db,pid,iid):
    row=db.get(Interview,iid)
    if not row or row.project_id!=pid: raise HTTPException(404,'Interview missing')
    return row
@router.post('')
def create(pid:int,p:Input,db:Session=Depends(get_db)):
    if not db.get(Project,pid): raise HTTPException(404,'Project missing')
    if p.parent_id is not None: lookup(db,pid,p.parent_id)
    if not p.brief.strip() or any(k not in QUESTIONS | EXTRA[p.project_type] or len(v)>4000 for k,v in p.answers.items()): raise HTTPException(422,'Invalid interview content')
    body=json.dumps(p.model_dump(exclude={'parent_id'}),ensure_ascii=False,sort_keys=True)
    row=Interview(project_id=pid,parent_id=p.parent_id,body=body,fingerprint=hash_body(body),state='draft')
    save_record(db, row, "interview.created", pid)
    return view(row)
@router.get('')
def listing(pid:int,db:Session=Depends(get_db)):
    if not db.get(Project,pid): raise HTTPException(404,'Project missing')
    return [view(r) for r in db.scalars(select(Interview).where(Interview.project_id==pid).order_by(Interview.id.desc()))]
@router.post('/{iid}/decision')
def decide(pid:int,iid:int,p:Decision,db:Session=Depends(get_db)):
    row=lookup(db,pid,iid)
    if row.fingerprint!=p.fingerprint or hash_body(row.body)!=p.fingerprint: raise HTTPException(409,'Fingerprint mismatch')
    if p.approved and report(json.loads(row.body)): raise HTTPException(409,'Unanswered questions')
    state='approved' if p.approved else 'rejected'
    with decision(db, row, pid, "state", "draft", dict(state=state),
                  "interview." + state, snapshot=("fingerprint","body","parent_id")):
        pass
    return view(row)
