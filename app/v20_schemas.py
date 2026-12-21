from pydantic import BaseModel, Field

class WorkflowCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    input_text: str = Field(min_length=10, max_length=30000)

class StepRun(BaseModel):
    profile_id: int
    extra_context: str = Field(default="", max_length=20000)
    include_knowledge: bool = False

class ProposalCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    summary: str = Field(default="", max_length=10000)
    patch_text: str = Field(min_length=5, max_length=100000)
    workflow_id: int | None = None

class ProposalDecision(BaseModel):
    approved: bool
    decision_note: str = Field(default="", max_length=5000)

class TestRunCreate(BaseModel):
    test_name: str = Field(min_length=2, max_length=200)
    command: str = Field(default="", max_length=500)
    status: str = Field(pattern="^(passed|failed|not_run|blocked)$")
    exit_code: int | None = None
    output: str = Field(default="", max_length=30000)
    proposal_id: int | None = None
    workflow_id: int | None = None
