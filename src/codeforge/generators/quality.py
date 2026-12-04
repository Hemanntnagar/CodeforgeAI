"""Deterministic checks for empty, vague and duplicate criteria."""

import re

from pydantic import BaseModel


class QualityIssue(BaseModel):
    code: str
    message: str


class QualityReport(BaseModel):
    passed: bool
    issues: list[QualityIssue]


def validate_requirement_spec(spec, *, known_api_names=()):
    issues = []
    seen = set()
    for criterion in spec.acceptance_criteria:
        normalized = re.sub(r"[^a-z0-9 ]", "", criterion.lower()).strip()
        if len(normalized.split()) < 3 or re.fullmatch(
            r"(it |the feature )?(should |must )?(work|works)( properly| correctly| as expected)?",
            normalized,
        ):
            issues.append(QualityIssue(code="vague_acceptance_criteria", message=criterion))
        if normalized in seen:
            issues.append(QualityIssue(code="duplicate_acceptance_criteria", message=criterion))
        seen.add(normalized)
    for field in ("problem_statement", "background", "backward_compatibility"):
        if not getattr(spec, field).strip():
            issues.append(QualityIssue(code="missing_requirement", message=field))
    return QualityReport(passed=not issues, issues=issues)
