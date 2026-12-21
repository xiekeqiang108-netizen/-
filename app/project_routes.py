"""Project creation, planning, dependencies, change approvals and templates."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session

from .audited_write import decision, save_record
from .db import ROOT, get_db
from .import_issues import require_development
from .models import (
    ChangeRequest,
    Decision,
    Project,
    ProjectModule,
    ProjectSetting,
    Requirement,
    Task,
    TaskDependency,
)
from .project_writes import copyable, finish_project, insert_project, validate_template
from .schemas import (
    ChangeRequestIn,
    DecisionIn,
    DependencyIn,
    ModuleIn,
    ProjectIn,
    RequirementIn,
    SettingIn,
    TaskIn,
)
from .services import audit, make_slug
from .workspace_access import guarded_project_path

router = APIRouter()


def row_dict(row):
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}


@router.get("/api/projects")
def list_projects(db: Session = Depends(get_db)):
    return [
        row_dict(x)
        for x in db.scalars(select(Project).order_by(Project.id.desc())).all()
    ]


@router.post("/api/projects")
def create_project(payload: ProjectIn, db: Session = Depends(get_db)):
    if db.scalar(
        select(Project).where(
            (Project.slug == payload.slug) | (Project.name == payload.name)
        )
    ):
        raise HTTPException(409, "Project name or slug already exists")
    guarded_project_path(payload.slug, fresh=True)
    project = Project(**payload.model_dump())
    insert_project(db, project)
    finish_project(db, ROOT, project, "project.created", project.description)
    return row_dict(project)


@router.post("/api/projects/{project_id}/clone-template")
def clone_template(project_id: int, db: Session = Depends(get_db)):
    require_development(db, project_id)
    source = db.get(Project, project_id)
    if not source:
        raise HTTPException(404, "Project not found")
    slug = make_slug(source.slug + "-copy")
    base, n = slug, 2
    while db.scalar(select(Project).where(Project.slug == slug)):
        slug, n = f"{base}-{n}", n + 1
    guarded_project_path(slug, fresh=True)
    suffix = " Copy" if n == 2 else f" Copy {n - 1}"
    clone = Project(
        name=source.name[: 160 - len(suffix)] + suffix,
        slug=slug,
        description=source.description,
    )
    insert_project(db, clone)
    # Clone project structure and planning data; never copy secrets or runtime databases.
    module_map = {}
    for old_module in db.scalars(
        select(ProjectModule).where(ProjectModule.project_id == source.id)
    ).all():
        new_module = ProjectModule(
            project_id=clone.id,
            code=old_module.code,
            name=old_module.name,
            description=old_module.description,
            status=old_module.status,
        )
        db.add(new_module)
        db.flush()
        module_map[old_module.id] = new_module.id
    task_map = {}
    old_tasks = db.scalars(select(Task).where(Task.project_id == source.id)).all()
    for old_task in old_tasks:
        new_task = Task(
            project_id=clone.id,
            module_id=module_map.get(old_task.module_id),
            code=old_task.code,
            title=old_task.title,
            description=old_task.description,
            status="todo",
            priority=old_task.priority,
        )
        db.add(new_task)
        db.flush()
        task_map[old_task.id] = new_task.id
    for old_req in db.scalars(
        select(Requirement).where(Requirement.project_id == source.id)
    ).all():
        db.add(
            Requirement(
                project_id=clone.id,
                code=old_req.code,
                title=old_req.title,
                description=old_req.description,
                priority=old_req.priority,
                status="draft",
            )
        )
    for old_setting in db.scalars(
        select(ProjectSetting).where(ProjectSetting.project_id == source.id)
    ).all():
        # Only copy non-secret project preferences. Secret-like keys are intentionally excluded.
        if copyable(old_setting.key, old_setting.value):
            db.add(
                ProjectSetting(
                    project_id=clone.id, key=old_setting.key, value=old_setting.value
                )
            )
    for old_dep in db.scalars(select(TaskDependency)).all():
        if old_dep.task_id in task_map and old_dep.depends_on_task_id in task_map:
            db.add(
                TaskDependency(
                    task_id=task_map[old_dep.task_id],
                    depends_on_task_id=task_map[old_dep.depends_on_task_id],
                )
            )
    finish_project(db, ROOT, clone, "project.cloned", f"Cloned from {source.slug}.")
    return row_dict(clone)


@router.get("/api/projects/{project_id}/requirements")
def list_requirements(project_id: int, db: Session = Depends(get_db)):
    if not db.get(Project, project_id):
        raise HTTPException(404, "Project not found")
    return [
        row_dict(x)
        for x in db.scalars(
            select(Requirement)
            .where(Requirement.project_id == project_id)
            .order_by(Requirement.id.desc())
        ).all()
    ]


@router.post("/api/projects/{project_id}/requirements")
def add_requirement(
    project_id: int, payload: RequirementIn, db: Session = Depends(get_db)
):
    if not db.get(Project, project_id):
        raise HTTPException(404, "Project not found")
    item = Requirement(project_id=project_id, **payload.model_dump())
    save_record(
        db,
        item,
        "requirement.created",
        project_id,
        target=payload.code,
        duplicate=(
            "requirements.project_id, requirements.code",
            "本项目已存在相同需求编号，请查看原需求或更换编号。",
        ),
    )
    return row_dict(item)


@router.get("/api/projects/{project_id}/tasks")
def list_tasks(project_id: int, db: Session = Depends(get_db)):
    if not db.get(Project, project_id):
        raise HTTPException(404, "Project not found")
    return [
        row_dict(x)
        for x in db.scalars(
            select(Task).where(Task.project_id == project_id).order_by(Task.id.desc())
        ).all()
    ]


@router.post("/api/projects/{project_id}/tasks")
def add_task(project_id: int, payload: TaskIn, db: Session = Depends(get_db)):
    if not db.get(Project, project_id):
        raise HTTPException(404, "Project not found")
    values = payload.model_dump()
    if values.get("module_id") is not None:
        module = db.get(ProjectModule, values["module_id"])
        if not module or module.project_id != project_id:
            raise HTTPException(400, "Module must belong to this project")
    item = Task(project_id=project_id, **values)
    save_record(
        db,
        item,
        "task.created",
        project_id,
        target=payload.code,
        duplicate=("tasks.project_id, tasks.code", "本项目已存在该编号。"),
    )
    return row_dict(item)


@router.post("/api/projects/{project_id}/decisions")
def add_decision(project_id: int, payload: DecisionIn, db: Session = Depends(get_db)):
    if not db.get(Project, project_id):
        raise HTTPException(404, "Project not found")
    item = Decision(project_id=project_id, **payload.model_dump())
    save_record(db, item, "decision.created", project_id, target=project_id)
    return row_dict(item)


# ---------------- UDF V1.1: project governance ----------------
from datetime import datetime, timezone

from fastapi.responses import JSONResponse


@router.get("/api/projects/{project_id}/modules")
def list_modules(project_id: int, db: Session = Depends(get_db)):
    if not db.get(Project, project_id):
        raise HTTPException(404, "Project not found")
    return [
        row_dict(x)
        for x in db.scalars(
            select(ProjectModule)
            .where(ProjectModule.project_id == project_id)
            .order_by(ProjectModule.id)
        ).all()
    ]


@router.post("/api/projects/{project_id}/modules")
def create_module(project_id: int, payload: ModuleIn, db: Session = Depends(get_db)):
    if not db.get(Project, project_id):
        raise HTTPException(404, "Project not found")
    if db.scalar(
        select(ProjectModule).where(
            ProjectModule.project_id == project_id, ProjectModule.code == payload.code
        )
    ):
        raise HTTPException(409, "Module code already exists in this project")
    item = ProjectModule(project_id=project_id, **payload.model_dump())
    save_record(
        db,
        item,
        "module.created",
        project_id,
        target=payload.code,
        duplicate=(
            "project_modules.project_id, project_modules.code",
            "本项目已存在该编号。",
        ),
    )
    return row_dict(item)


@router.post("/api/projects/{project_id}/tasks/{task_id}/dependencies")
def add_task_dependency(
    project_id: int, task_id: int, payload: DependencyIn, db: Session = Depends(get_db)
):
    # Take the SQLite write reservation before reading the dependency graph.
    db.execute(sql_text("BEGIN IMMEDIATE"))
    task, prerequisite = db.get(Task, task_id), db.get(Task, payload.depends_on_task_id)
    if (
        not task
        or not prerequisite
        or task.project_id != project_id
        or prerequisite.project_id != project_id
    ):
        raise HTTPException(404, "Both tasks must exist in the same project")
    if task_id == prerequisite.id:
        raise HTTPException(400, "A task cannot depend on itself")
    # Prevent cycles: if prerequisite already depends (directly/indirectly) on task, reject.
    graph = {}
    project_tasks = select(Task.id).where(Task.project_id == project_id)
    for dep in db.scalars(
        select(TaskDependency).where(
            TaskDependency.task_id.in_(project_tasks),
            TaskDependency.depends_on_task_id.in_(project_tasks),
        )
    ):
        graph.setdefault(dep.task_id, set()).add(dep.depends_on_task_id)
    stack, seen = [prerequisite.id], set()
    while stack:
        node = stack.pop()
        if node == task.id:
            raise HTTPException(400, "Dependency would create a cycle")
        if node not in seen:
            seen.add(node)
            stack.extend(graph.get(node, ()))
    if db.scalar(
        select(TaskDependency).where(
            TaskDependency.task_id == task_id,
            TaskDependency.depends_on_task_id == prerequisite.id,
        )
    ):
        raise HTTPException(409, "Dependency already exists")
    item = TaskDependency(task_id=task_id, depends_on_task_id=prerequisite.id)
    save_record(
        db,
        item,
        "task.dependency_added",
        project_id,
        target=task_id,
        detail=f"task={task_id} depends_on={prerequisite.id}",
    )
    return row_dict(item)


@router.get("/api/projects/{project_id}/task-dependencies")
def list_task_dependencies(project_id: int, db: Session = Depends(get_db)):
    if not db.get(Project, project_id):
        raise HTTPException(404, "Project not found")
    from sqlalchemy.orm import aliased

    prerequisite = aliased(Task)
    rows = db.execute(
        select(TaskDependency, Task, prerequisite)
        .join(Task, Task.id == TaskDependency.task_id)
        .join(prerequisite, prerequisite.id == TaskDependency.depends_on_task_id)
        .where(Task.project_id == project_id, prerequisite.project_id == project_id)
    )
    result = [
        dict(
            id=dep.id,
            task_id=task.id,
            task_code=task.code,
            task_title=task.title,
            depends_on_task_id=other.id,
            depends_on_code=other.code,
            depends_on_title=other.title,
        )
        for dep, task, other in rows
    ]
    return result


@router.get("/api/projects/{project_id}/settings")
def get_project_settings(project_id: int, db: Session = Depends(get_db)):
    if not db.get(Project, project_id):
        raise HTTPException(404, "Project not found")
    return {
        x.key: x.value
        for x in db.scalars(
            select(ProjectSetting).where(ProjectSetting.project_id == project_id)
        ).all()
    }


@router.put("/api/projects/{project_id}/settings")
def set_project_setting(
    project_id: int, payload: SettingIn, db: Session = Depends(get_db)
):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    item = db.scalar(
        select(ProjectSetting).where(
            ProjectSetting.project_id == project_id, ProjectSetting.key == payload.key
        )
    )
    if item:
        item.value = payload.value
    else:
        item = ProjectSetting(project_id=project_id, **payload.model_dump())
        db.add(item)
    save_record(
        db,
        item,
        "project.setting_updated",
        project_id,
        target=project.slug,
        duplicate=(
            "project_settings.project_id, project_settings.key",
            "设置已更新，请刷新。",
        ),
    )
    return {"key": payload.key, "value": payload.value}


@router.get("/api/projects/{project_id}/change-requests")
def list_change_requests(project_id: int, db: Session = Depends(get_db)):
    if not db.get(Project, project_id):
        raise HTTPException(404, "Project not found")
    return [
        row_dict(x)
        for x in db.scalars(
            select(ChangeRequest)
            .where(ChangeRequest.project_id == project_id)
            .order_by(ChangeRequest.id.desc())
        ).all()
    ]


@router.post("/api/projects/{project_id}/change-requests")
def create_change_request(
    project_id: int, payload: ChangeRequestIn, db: Session = Depends(get_db)
):
    db.execute(sql_text("BEGIN IMMEDIATE"))
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    if db.scalar(
        select(ChangeRequest).where(
            ChangeRequest.project_id == project_id, ChangeRequest.code == payload.code
        )
    ):
        raise HTTPException(409, "Change request code already exists")
    item = ChangeRequest(project_id=project_id, **payload.model_dump())
    save_record(db, item, "change_request.created", project_id, target=payload.code)
    return row_dict(item)


from pydantic import BaseModel as ApprovalBody
from pydantic import Field as ApprovalField


class ChangeNote(ApprovalBody):
    decision_note: str = ApprovalField(max_length=5000)


@router.post("/api/projects/{project_id}/change-requests/{change_id}/decision")
def decide_change_request(
    project_id: int,
    change_id: int,
    approved: bool,
    decision_note: str = "",
    db: Session = Depends(get_db),
    note: ChangeNote | None = None,
):
    if note is not None:
        if decision_note:
            raise HTTPException(400, "请只提交一份审批意见。")
        decision_note = note.decision_note
    item = db.get(ChangeRequest, change_id)
    if not item or item.project_id != project_id:
        raise HTTPException(404, "Change request not found")
    if item.status != "pending":
        raise HTTPException(409, "Change request has already been decided")
    status = "approved" if approved else "rejected"
    with decision(
        db,
        item,
        project_id,
        "status",
        "pending",
        dict(
            status=status,
            decision_note=decision_note,
            decided_at=datetime.now(timezone.utc),
        ),
        "change_request." + status,
        snapshot=("code", "title", "reason", "impact_analysis"),
        target=item.code,
    ):
        pass
    return row_dict(item)


@router.get("/api/projects/{project_id}/template-export")
def export_project_template(project_id: int, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    payload = {
        "template_schema_version": 1,
        "project": {"name": project.name, "description": project.description},
        "modules": [
            {
                "code": x.code,
                "name": x.name,
                "description": x.description,
                "status": x.status,
            }
            for x in db.scalars(
                select(ProjectModule).where(ProjectModule.project_id == project_id)
            ).all()
        ],
        "requirements": [
            {
                "code": x.code,
                "title": x.title,
                "description": x.description,
                "priority": x.priority,
                "status": x.status,
            }
            for x in db.scalars(
                select(Requirement).where(Requirement.project_id == project_id)
            ).all()
        ],
        "tasks": [
            {
                "code": x.code,
                "title": x.title,
                "description": x.description,
                "status": x.status,
                "priority": x.priority,
                "module_code": db.get(ProjectModule, x.module_id).code
                if x.module_id
                and db.get(ProjectModule, x.module_id)
                and db.get(ProjectModule, x.module_id).project_id == project_id
                else None,
            }
            for x in db.scalars(select(Task).where(Task.project_id == project_id)).all()
        ],
        "dependencies": [
            {
                "task_code": db.get(Task, x.task_id).code,
                "depends_on_code": db.get(Task, x.depends_on_task_id).code,
            }
            for x in db.scalars(select(TaskDependency)).all()
            if db.get(Task, x.task_id)
            and db.get(Task, x.task_id).project_id == project_id
            and db.get(Task, x.depends_on_task_id)
            and db.get(Task, x.depends_on_task_id).project_id == project_id
        ],
        "settings": {
            x.key: x.value
            for x in db.scalars(
                select(ProjectSetting).where(ProjectSetting.project_id == project_id)
            ).all()
            if copyable(x.key, x.value)
        },
    }
    audit(db, "project.template_exported", project.slug, "JSON template")
    return JSONResponse(
        payload,
        headers={
            "Content-Disposition": f'attachment; filename="{project.slug}-template.json"'
        },
    )


@router.post("/api/projects/template-import")
def import_project_template(payload: dict, db: Session = Depends(get_db)):
    if payload.get("template_schema_version") != 1 or not isinstance(
        payload.get("project"), dict
    ):
        raise HTTPException(400, "Unsupported or invalid template schema")
    validate_template(payload)
    source = payload["project"]
    name = str(source.get("name", "Imported project"))[:150] + " Import"
    base_slug = make_slug(name)
    slug = base_slug
    n = 2
    while db.scalar(select(Project).where(Project.slug == slug)):
        slug = f"{base_slug}-{n}"
        n += 1
    guarded_project_path(slug, fresh=True)
    project = Project(
        name=name, slug=slug, description=str(source.get("description", ""))
    )
    insert_project(db, project)
    for x in payload.get("modules", []):
        db.add(
            ProjectModule(
                project_id=project.id,
                code=x["code"],
                name=x["name"],
                description=x.get("description", ""),
                status=x.get("status", "planned"),
            )
        )
    for x in payload.get("requirements", []):
        db.add(
            Requirement(
                project_id=project.id,
                code=x["code"],
                title=x["title"],
                description=x.get("description", ""),
                priority=x.get("priority", "medium"),
                status=x.get("status", "draft"),
            )
        )
    db.flush()
    module_codes = {
        m.code: m.id
        for m in db.scalars(
            select(ProjectModule).where(ProjectModule.project_id == project.id)
        ).all()
    }
    task_codes = {}
    for x in payload.get("tasks", []):
        item = Task(
            project_id=project.id,
            module_id=module_codes.get(x.get("module_code")),
            code=x["code"],
            title=x["title"],
            description=x.get("description", ""),
            status="todo",
            priority=x.get("priority", "medium"),
        )
        db.add(item)
        db.flush()
        task_codes[item.code] = item.id
    for x in payload.get("dependencies", []):
        task_id, prerequisite_id = (
            task_codes.get(x.get("task_code")),
            task_codes.get(x.get("depends_on_code")),
        )
        if task_id and prerequisite_id and task_id != prerequisite_id:
            db.add(TaskDependency(task_id=task_id, depends_on_task_id=prerequisite_id))
    for key, value in payload.get("settings", {}).items():
        db.add(ProjectSetting(project_id=project.id, key=str(key), value=str(value)))
    finish_project(
        db, ROOT, project, "project.template_imported", "Imported from a UDF template."
    )
    return row_dict(project)
