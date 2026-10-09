"""Validation at the model-to-orchestrator boundary; no provider or graph dependencies."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from tw.llm import LLMError

TOKEN_BUDGET = 120_000  # cumulative input + output, checked before each model call


class Requirement(BaseModel):
    model_config = ConfigDict(strict=True)
    id: str = Field(pattern=r"^R-[0-9]{2}$")
    text: str
    mandatory: bool
    points: float | None = None


class MatrixEntry(BaseModel):
    model_config = ConfigDict(strict=True)
    req_id: str = Field(pattern=r"^R-[0-9]{2}$")
    status: Literal["covered", "partial", "gap", "out_of_scope"]
    section: str = ""
    evidence: list[str] = Field(default_factory=list)


class FinalAnswer(BaseModel):
    model_config = ConfigDict(strict=True)
    requirements: list[Requirement]
    matrix: list[MatrixEntry]
    draft: str
    gaps: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)

    @field_validator("draft")
    @classmethod
    def nonempty_draft(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("draft must contain text")
        return value


def object_list(value, field: str) -> list[dict]:
    """Reject malformed collections before graph nodes dereference their contents."""
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise LLMError(f"model field {field} must be a list of objects")
    return value


def string_list(value, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise LLMError(f"model field {field} must be a list of strings")
    return value
