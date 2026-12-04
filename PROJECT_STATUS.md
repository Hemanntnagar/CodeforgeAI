# CodeForgeAI project status

Today's date: 4 December 2026.

## Phase 3 complete — automatic requirement generation

Structured task specifications now exist for **all five accepted Click features**. Each bundle lives under `reports/click/specifications/<slug>/` as:

| Slug | Task ID | Quality gate |
| --- | --- | --- |
| `custom-help-section-ordering` | `click-custom-help-section-ordering-08b803cf` | passed (0 issues) |
| `configurable-default-command-for-groups-via-context-settings` | `click-configurable-default-command-for-groups-via-context-settings-08b803cf` | passed |
| `interactive-command-selection-for-groups` | `click-interactive-command-selection-for-groups-08b803cf` | passed |
| `custom-paramtype-for-environment-variable-parsing` | `click-custom-paramtype-for-environment-variable-parsing-08b803cf` | passed |
| `asynchronous-command-support-for-click-commands-and-groups` | `click-asynchronous-command-support-for-click-commands-and-groups-08b803cf` | passed |

Every bundle includes `specification.json` (full Pydantic schema + quality report) and `instruction.md` (agent-facing, no hidden-test or solution leakage). Manifest: `reports/click/specifications/manifest.json`.

### Engine (`src/codeforge/generators/`)

- **`engine.py`** — `RequirementGenerationEngine` + `generate_all_specifications()` with metadata merge, ambiguity resolution, deduplication, and bounded AI retries.
- **`spec_models.py`** — `RequirementDraft`, `QualityIssue`, `QualityReport`.
- **`quality.py`** — contradiction, vagueness, duplicate, implementation-lock, and API reference checks.
- **`ambiguity.py`** — deterministic clarifications (help section baseline order, default group command, interactive TTY rules, env-var conversion, async behavior).
- **`instruction.py`** — shared Markdown renderer (also used by Harbor packaging).
- **`requirements.py`** — thin adapter used by the downstream pipeline.

Extended **`RequirementSpec`** in `models.py` covers task ID, repository, baseline commit, difficulty, category, expected behavior, functional / non-functional requirements, error handling, implementation constraints, and out-of-scope items (legacy `constraints` / `non_goals` JSON still loads).

### How to regenerate Phase 3 only

```sh
PYTHONPATH=src .venv/bin/python -m codeforge repo requirements click
```

Gemini returned **HTTP 503** on several calls during the latest run; the engine fell back to structured drafts from `accepted_features.json`, then applied ambiguity fixes and quality gates. No solutions or hidden tests were generated in this phase.

**Unit tests:** 33 passed (2026-12-04), including `tests/test_requirement_generation.py`.

## Validated Harbor tasks (unchanged from prior work)

| Repository | Packaged | `harbor lint` clean | Fully gated (no-op + oracle + regression + mutation + repeatability) |
| --- | ---: | ---: | ---: |
| Click | 1 | 1 | **0** |
| Zod | 0 | 0 | **0** |
| JsonCpp | 0 | 0 | **0** |
| **Total** | **1** | **1** | **0** |

One Harbor task directory exists (`tasks/click/custom-help-section-ordering/`) from an earlier partial pipeline run; it was **not** updated in Phase 3.

## Phase 2 intelligence (context for specs)

| Repository | Commit | Source files | Symbols |
| --- | --- | ---: | ---: |
| Click | `08b803cf32ceb2ae6a772c62d5da42757a897d44` | 19 | 671 |
| Zod | `d40c329910436e528d3c26cb1b9179e05abebf05` | 142 | 1712 |
| JsonCpp | `93acc7b155048f1a66c43235cc205519f1e7a6ea` | 22 | 2396 |

Accepted feature inventory: `reports/click/accepted_features.json` (2 easy, 2 medium, 1 hard).

## Next phases (not started here)

- Phase 4: independent hidden tests from requirement specs (no patch in prompt).
- Phase 5+: reference solutions, Harbor packaging refresh, Docker gates, healing.