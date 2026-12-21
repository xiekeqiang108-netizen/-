from pydantic import BaseModel, Field

class ProjectIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,159}$")
    description: str = ""

class RequirementIn(BaseModel):
    code: str = Field(min_length=3, max_length=40)
    title: str = Field(min_length=2, max_length=200)
    description: str = ""
    priority: str = "medium"
    status: str = "draft"

class TaskIn(BaseModel):
    code: str = Field(min_length=3, max_length=40)
    title: str = Field(min_length=2, max_length=200)
    description: str = ""
    status: str = "todo"
    module_id: int | None = None
    priority: str = "medium"

class ModuleIn(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    name: str = Field(min_length=2, max_length=160)
    description: str = ""
    status: str = "planned"

class DependencyIn(BaseModel):
    depends_on_task_id: int

class SettingIn(BaseModel):
    key: str = Field(min_length=1, max_length=120, pattern=r"^[a-zA-Z0-9_.-]+$")
    value: str = ""

class ChangeRequestIn(BaseModel):
    code: str = Field(min_length=3, max_length=40)
    title: str = Field(min_length=2, max_length=200)
    reason: str = Field(min_length=3)
    impact_analysis: str = ""

class DecisionIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    rationale: str = ""

class AIProfileIn(BaseModel):
    name: str
    provider: str = "openai-compatible"
    base_url: str
    model: str
    api_key_env: str = "OPENAI_API_KEY"
