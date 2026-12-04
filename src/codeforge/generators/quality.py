"""Deterministic checks for common requirement defects."""

import re

from pydantic import BaseModel


class QualityIssue(BaseModel):
    code: str
    message: str


class QualityReport(BaseModel):
    passed: bool
    issues: list[QualityIssue]


SECTIONS = (
    "expected_behavior", "public_api", "functional_requirements",
    "non_functional_requirements", "acceptance_criteria", "edge_cases",
    "error_handling", "implementation_constraints", "out_of_scope",
)
VAGUE = re.compile(
    r"\b(?:works? (?:properly|correctly|as expected)|as appropriate|"
    r"handle(?:s|d)? (?:it )?gracefully|minimal overhead|high performance|"
    r"noticeable overhead|appropriate error|expected output|or equivalent|otherwise handle|as needed)\b", re.I,
)
PRESCRIPTIVE = re.compile(
    r"\b(?:use|via|using|call|implement with)\s+`?(?:inspect\.|asyncio\.run\b|"
    r"click\._|regex\b|regular expressions?\b|recursion\b)|"
    r"\b(?:modify|edit|touch) only\b|\b(?:reference (?:implementation|patch)|hidden tests?)\b",
    re.I,
)
MODAL = re.compile(r"\b(?:must|shall|should)\s+(?:(not|never)\s+)?")
OBSERVATION = re.compile(
    r"\b(?:when|if|given|with|without|omitting|calling|invoking|passing|"
    r"returns?|raises?|prints?|exits?|equals?|rejects?|accepts?|preserves?|"
    r"renders?|produces?|displays?|dispatches?|receives?|matches?|prompts?|"
    r"reports?|runs?|skips?|appears?|includes?|contains?)\b", re.I,
)


def _normalize(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def validate_requirement_spec(spec, *, known_api_names=None, proposed_api_names=(), api_namespace=None):
    issues = []
    claims = {}
    defaults = {}
    requirement_locations = {}
    api_namespace = api_namespace or spec.repository
    api_pattern = re.compile(rf"(?<![\w.]){re.escape(api_namespace)}(?:\.[a-zA-Z_]\w*)+")
    allowed = set(known_api_names or ()) | set(proposed_api_names)

    def add(code, message):
        issues.append(QualityIssue(code=code, message=message))

    if not any(item.strip() for item in spec.expected_behavior):
        add("missing_expected_behavior", "Describe the observable behavior.")
    for field in ("problem_statement", "background", "backward_compatibility"):
        if not getattr(spec, field).strip():
            add("missing_requirement", field)

    for field in SECTIONS:
        seen = set()
        for item in getattr(spec, field):
            normalized = _normalize(item)
            if normalized in seen:
                code = "duplicate_acceptance_criteria" if field == "acceptance_criteria" else "duplicate_requirement"
                add(code, f"{field}: {item}")
            seen.add(normalized)
            if field in {"expected_behavior", "functional_requirements", "non_functional_requirements",
                         "edge_cases", "error_handling", "implementation_constraints"}:
                previous = requirement_locations.setdefault(normalized, field)
                if previous != field:
                    add("duplicate_requirement", f"{field} repeats {previous}: {item}")
            if field == "acceptance_criteria" and (
                len(normalized.split()) < 4 or VAGUE.search(item) or not OBSERVATION.search(item)
            ):
                add("vague_acceptance_criteria", item)
            elif field != "public_api" and VAGUE.search(item):
                add("vague_requirement", f"{field}: {item}")

    prose = [getattr(spec, field) for field in ("background", "problem_statement", "backward_compatibility")]
    prose.extend(item for field in SECTIONS for item in getattr(spec, field))
    for item in dict.fromkeys(prose):
        if PRESCRIPTIVE.search(item):
            add("implementation_restriction", item)
        if known_api_names is not None:
            for api in sorted(set(api_pattern.findall(item))):
                relative_name = api.removeprefix(f"{api_namespace}.")
                if relative_name not in allowed:
                    add("nonexistent_api", api)

    for field in ("expected_behavior", "functional_requirements", "acceptance_criteria",
                  "error_handling", "edge_cases", "out_of_scope"):
        for item in getattr(spec, field):
            normalized = _normalize(item)
            for name, value in re.findall(
                r"\b(\w+)\s+defaults?\s+to\s+`?([^\s`.,;]+)", item, re.I
            ):
                prior = defaults.setdefault(name.casefold(), value.casefold())
                if prior != value.casefold():
                    add("contradiction", f"{name} defaults to both {prior} and {value}")
            modal = MODAL.search(normalized)
            if modal:
                claim = normalized[:modal.start()] + normalized[modal.end():]
                polarity = not modal.group(1)
                if claim in claims and claims[claim] != polarity:
                    add("contradiction", item)
                claims[claim] = polarity

    return QualityReport(passed=not issues, issues=issues)
