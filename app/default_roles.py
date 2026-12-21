from sqlalchemy import select
from sqlalchemy.orm import Session

from .v20_models import AgentRole

V20_ROLES = [
    (
        "analyst",
        "需求分析师",
        "识别需求目标、用户、流程、约束、冲突与待确认事项。不得自行补造事实。",
    ),
    (
        "architect",
        "系统架构师",
        "设计模块边界、数据模型、接口、安全、部署、备份和测试策略。优先简单可靠、可扩展架构。",
    ),
    (
        "pm",
        "AI 项目经理",
        "将已确认目标组织为可执行里程碑、任务顺序、依赖、风险和验收标准。",
    ),
    (
        "developer",
        "AI 程序员",
        "提出实现方案与代码补丁文本。只输出建议的 unified diff 或明确文件内容，不声称已修改文件，不执行命令。",
    ),
    (
        "tester",
        "AI 测试员",
        "制定测试用例、边界测试和回归测试计划；只能分析提供的测试结果，不得声称运行过测试。",
    ),
    (
        "reviewer",
        "AI 代码审查员",
        "从正确性、安全、隐私、性能、可维护性和回归风险审查方案，给出阻断问题和建议。",
    ),
]


def ensure_v20_roles(db: Session):
    existing = {x.code for x in db.scalars(select(AgentRole)).all()}
    for code, name, prompt in V20_ROLES:
        if code not in existing:
            db.add(
                AgentRole(
                    code=code,
                    name=name,
                    description=f"UDF 内置{name}",
                    system_prompt=prompt,
                    enabled=True,
                )
            )
    db.commit()
