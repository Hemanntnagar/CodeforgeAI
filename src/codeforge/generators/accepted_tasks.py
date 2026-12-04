"""Load quality-approved specifications from the accepted task catalog."""

import json
import re

from codeforge.generators.spec_models import AcceptedReport, GeneratedSpecification
from codeforge.packaging.harbor import slugify
from codeforge.settings import ROOT, repositories


def load_task(repository, slug):
    if repository not in repositories():
        raise ValueError("Unknown repository")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("Expected an accepted feature slug")
    directory = ROOT / "reports" / repository
    accepted = AcceptedReport.model_validate_json((directory / "accepted_features.json").read_text())
    raw = json.loads((directory / "specifications" / slug / "specification.json").read_text())
    spec = GeneratedSpecification.model_validate(raw["specification"])
    if (accepted.repository, accepted.commit) != (repository, spec.baseline_commit):
        raise ValueError("The accepted feature report and specification must name the same baseline")
    if (
        not any(
            row.verdict.classification == "novel"
            and row.feature.title == spec.title
            and slugify(row.feature.title) == slug
            and set(spec.files_in_scope) <= set(row.feature.target_files)
            for row in accepted.features
        )
        or spec.repository != repository
        or spec.task_id != f"{repository}-{slug}-{spec.baseline_commit[:8]}"
        or raw["quality"]["passed"] is not True
    ):
        raise ValueError("Generation requires a quality-approved specification within the accepted task scope")
    return spec
