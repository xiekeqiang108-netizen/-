"""Validate template references before starting a new managed project."""
from graphlib import TopologicalSorter, CycleError
import re

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from .models import AuditLog
from .outbound_policy import reject_credentials
from . import project_recovery


def copyable(key, value):
    if re.search(r'secret|password|token|api[_. -]?key|credential|passwd|private[_. -]?key',key,re.I):
        return False
    try:
        reject_credentials(value)
    except ValueError:
        return False
    return True


def validate_template(data):
    try:
        codes = {}
        for section, field in [('tasks','title'),('requirements','title'),('modules','name')]:
            rows = data.get(section, [])
            if not isinstance(rows, list):
                raise ValueError
            codes[section] = set()
            for row in rows:
                if not isinstance(row,dict) or not all(isinstance(v,str) or
                        (k=='module_code' and v is None) for k,v in row.items()):
                    raise ValueError
                code = row['code']
                if not code.strip() or not row[field].strip() or code in codes[section]:
                    raise ValueError
                codes[section].add(code)
        for task in data.get('tasks', []):
            if task.get('module_code') is not None and task['module_code'] not in codes['modules']:
                raise ValueError
        graph = TopologicalSorter()
        seen = set()
        if not isinstance(data.get('dependencies',[]),list):
            raise ValueError
        for edge in data.get('dependencies', []):
            pair = edge['task_code'], edge['depends_on_code']
            if pair in seen or not set(pair) <= codes['tasks']:
                raise ValueError
            graph.add(*pair)
            seen.add(pair)
        graph.prepare()
        settings = data.get('settings',{})
        if not isinstance(settings,dict) or any(not isinstance(v,str) or not copyable(k,v)
                                                 for k,v in settings.items()):
            raise ValueError
    except (KeyError,TypeError,ValueError,CycleError,AttributeError):
        raise HTTPException(422,'请检查模板字段、重复编号、敏感设置、缺失引用及循环依赖。') from None


def finish_project(db, root, project, action, description):
    """Flush all rows and audit before reserving files. Never overwrite a directory."""
    try:
        audit = AuditLog(action=action, target=project.slug, detail=f"project={project.id}")
        db.add(audit)
        db.flush()
        marker = project_recovery.begin(root, project, audit, description)
        db.commit()
    except (FileExistsError,ValueError):
        db.rollback()
        raise HTTPException(409,'目录冲突，请检查项目路径。') from None
    except OSError:
        db.rollback()
        raise HTTPException(500,'创建目录失败，数据库写入已回滚。请检查残留文件。') from None
    except project_recovery.PendingCreation:
        db.rollback()
        raise HTTPException(409, '存在未完成的建档操作，请停服检查。') from None
    except BaseException:
        db.rollback()
        raise
    try:
        project_recovery.finish(marker)
    except OSError:
        raise HTTPException(503, '项目已提交，恢复标记清理异常。请勿重试，停服后核对。') from None
    db.refresh(project)


def insert_project(db, project):
    db.add(project)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, '项目名称或标识已存在。') from None
