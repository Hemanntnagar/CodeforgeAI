from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated

from codeforge.discovery.features import Feature
from codeforge.models import RequirementSpec
from codeforge.validation.novelty import Classification

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Items = Annotated[list[Text], Field(min_length=1)]


class RequirementDraft(BaseModel):
    """Complete observable contract before repository metadata is attached."""

    model_config = ConfigDict(extra="forbid")

    # Optional identity fields keep existing standalone draft callers working.
    title: Text | None = None
    problem_statement: Text
    background: Text
    expected_behavior: Items
    public_api: Items
    functional_requirements: Items
    non_functional_requirements: Items
    acceptance_criteria: Annotated[list[Text], Field(min_length=2)]
    edge_cases: Items
    error_handling: Items
    backward_compatibility: Text
    implementation_constraints: Items
    out_of_scope: Items
    files_in_scope: Items


class AcceptedVerdict(BaseModel):
    # Historical reports may use evidence kinds absent from the current validator.
    classification: Classification


class AcceptedFeature(BaseModel):
    feature: Feature
    verdict: AcceptedVerdict


class AcceptedReport(BaseModel):
    repository: Text
    commit: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{40}([a-f0-9]{24})?$")]
    features: Annotated[list[AcceptedFeature], Field(min_length=1)]


class GeneratedSpecification(RequirementSpec):
    task_id: Text
    title: Text
    repository: Text
    baseline_commit: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{40}([a-f0-9]{24})?$")]
    feature_category: Text
