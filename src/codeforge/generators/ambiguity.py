"""Resolve proposal ambiguities before a specification is published."""

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from codeforge.generators.spec_models import RequirementDraft
from codeforge.packaging.harbor import slugify


@lru_cache(maxsize=1)
def _click_review():
    path = Path(__file__).with_name("reviewed") / "click.json"
    return json.loads(path.read_text(encoding="utf-8"))

def reviewed_draft(repository, commit, feature):
    """Return a reviewed contract only for the exact proposal and revision."""
    if repository != "click":
        return None
    reviewed = _click_review()
    if commit != reviewed["commit"]:
        return None
    candidate = reviewed["features"].get(slugify(feature.title))
    fingerprint = hashlib.sha256(feature.model_dump_json().encode()).hexdigest()
    if candidate and candidate["proposal_sha256"] == fingerprint:
        return RequirementDraft.model_validate(candidate["draft"]), candidate["proposed_api_names"]
    return None
