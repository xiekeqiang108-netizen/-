from pydantic import BaseModel, Field

class LocalSwitch(BaseModel):
    project_id: int = Field(strict=True, gt=0)
    primary: str = Field(pattern=r'^[0-9a-f]{64}$')
    backup_id: int = Field(strict=True, gt=0)
    backup: str = Field(pattern=r'^[0-9a-f]{64}$')
    approved: bool = Field(strict=True)


class AIWorkRequest(BaseModel):
    local_primary_pin: str | None = Field(default=None,pattern=r"^[a-f0-9]{64}$")
    local_switch: LocalSwitch | None = None
    profile_id: int
    input_text: str = Field(min_length=10, max_length=30000)
    context: str = Field(default="", max_length=20000)

class ArtifactDecision(BaseModel):
    task_fingerprint: str | None = None
    approved: bool
    decision_note: str = Field(default="", max_length=2000)
    approver: str = Field(default="user", max_length=120)
