"""Explicit operations provided by the application to the workflow services."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pydantic import BaseModel, Field


class RepairRequest(BaseModel):
    profile_id: int
    max_attempts: int = Field(default=3, strict=True, ge=1, le=3)
    approved: bool = Field(default=False,strict=True)


@dataclass(frozen=True)
class Actions:
    step: Callable[..., Awaitable]
    repair: Callable[..., Awaitable]
    ask: Callable[..., Awaitable]
    stage: Callable
    validate: Callable
    test: Callable
    quality: Callable
    workspace: Callable
    staged_workspace: Callable


_actions: Actions | None = None


def bind(actions: Actions):
    global _actions
    _actions = actions


def actions() -> Actions:
    if _actions is None:
        raise RuntimeError("Workflow operations are not initialized")
    return _actions
