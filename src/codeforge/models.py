"""Shared pipeline models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from codeforge.discovery.features import Feature


class RequirementSpec(BaseModel):
    task_id: str = ""
    title: str
    repository: str = ""
    baseline_commit: str = ""
    difficulty: Literal["easy", "medium", "hard"] | None = None
    feature_category: str = ""
    problem_statement: str
    background: str
    expected_behavior: list[str] = Field(default_factory=list)
    public_api: list[str] = Field(min_length=1)
    functional_requirements: list[str] = Field(default_factory=list)
    non_functional_requirements: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(min_length=2)
    edge_cases: list[str] = Field(min_length=1)
    error_handling: list[str] = Field(default_factory=list)
    backward_compatibility: str
    implementation_constraints: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    files_in_scope: list[str] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_shape(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        if data.get("constraints") and not data.get("implementation_constraints"):
            data["implementation_constraints"] = data["constraints"]
        if data.get("non_goals") and not data.get("out_of_scope"):
            data["out_of_scope"] = data["non_goals"]
        if not data.get("expected_behavior") and data.get("acceptance_criteria"):
            data["expected_behavior"] = data["acceptance_criteria"][:2]
        if not data.get("functional_requirements") and data.get("acceptance_criteria"):
            data["functional_requirements"] = data["acceptance_criteria"]
        if not data.get("non_functional_requirements"):
            data["non_functional_requirements"] = [
                "Preserve behavior for existing callers that do not opt into the new feature."
            ]
        if not data.get("error_handling"):
            data["error_handling"] = [
                "Invalid configuration or input raises existing library exception types."
            ]
        return data

    @property
    def constraints(self) -> list[str]:
        return self.implementation_constraints

    @property
    def non_goals(self) -> list[str]:
        return self.out_of_scope


class GeneratedTests(BaseModel):
    language: Literal["python", "typescript", "cpp"]
    filename: str
    source: str = Field(min_length=20)
    runner_hint: str = ""


class FileRewrite(BaseModel):
    path: str
    content: str = Field(min_length=1)


class SurgicalEdit(BaseModel):
    path: str
    old_code: str = Field(min_length=8)
    new_code: str = Field(min_length=1)


class GeneratedSolution(BaseModel):
    summary: str
    edits: list[SurgicalEdit] = Field(default_factory=list)
    files: list[FileRewrite] = Field(default_factory=list)
    patch: str = ""
    notes: str = ""


class GateResult(BaseModel):
    name: str
    passed: bool
    expected: str
    observed: str
    duration_sec: float = 0
    log_excerpt: str = ""
    log_path: str | None = None


class ValidationReport(BaseModel):
    passed: bool
    gates: list[GateResult]
    heal_attempts: int = 0
    harbor_lint: dict | None = None
    harbor_oracle: dict | None = None
    harbor_nop: dict | None = None


class PipelineTask(BaseModel):
    repository: str
    commit: str
    slug: str
    difficulty: Literal["easy", "medium", "hard"]
    feature: Feature
    requirements: RequirementSpec | None = None
    tests: GeneratedTests | None = None
    solution: GeneratedSolution | None = None
    validation: ValidationReport | None = None
    task_dir: str | None = None
    status: str = "pending"
    error: str | None = None
