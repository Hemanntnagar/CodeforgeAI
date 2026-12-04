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

## Phase 2 complete — advanced repository intelligence

The analyzer reads regular tracked blobs at the commit recorded by each configured
submodule. A custom analyzer accepts an explicit commit and otherwise pins the
checkout's current HEAD when created. Repository analysis and retrieval run locally
without importing repository code or running repository build commands.

| Repository and report | Pinned commit | Source | Tests | Docs | Symbols | Public API entries | Tests linked to source |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Click](reports/click/analysis.json) | `08b803cf32ceb2ae6a772c62d5da42757a897d44` | 17 | 59 | 54 | 735 | 443 | 59 |
| [Zod](reports/zod/analysis.json) | `9758cb66f47e82328f80ca59974dad0707f9ed48` | 134 | 205 | 48 | 6,076 | 3,122 | 193 |
| [JsonCpp](reports/jsoncpp/analysis.json) | `93acc7b155048f1a66c43235cc205519f1e7a6ea` | 16 | 5 | 6 | 1,046 | 379 | 3 |

Each report includes directory counts, declarations and public API candidates,
resolved local dependencies, test links with reasons, documentation headings,
build manifests, and up to 100 commits with frequently changed paths. Symbol and
API counts include overloads and export entries. Click declares Flit and tracks
a uv lockfile. Zod declares nub and tracks a pnpm lockfile. JsonCpp tracks CMake,
Bazel, and Meson build files. The JsonCpp index includes headers in `include/json/`
and implementations in `src/`.

`RepositoryAnalyzer.context_engine()` exposes `for_query(text, target_files=...)`,
`for_feature(feature, focus=...)`, and `for_discovery_overview()`. Retrieval
uses lexical matches in paths, symbols, and content, with boosts for explicit
targets and linked tests. Results include the pinned commit, blob, and path
for each excerpt, plus line ranges and matching symbols. The default limits
are 12 files, 80 lines per excerpt, 30 symbols, 24,000 UTF-8 excerpt bytes,
and 48,000 bytes for the compact JSON result. A bounded in-process cache reuses
queries at the pinned revision. Feature discovery sends a bounded overview.
Novelty validation retrieves evidence for each proposal and passes cited
excerpts to its existing validator. Both prompts identify repository evidence
as untrusted data.

### Parsing and limitations

- Python uses the built-in AST and recognizes literal `__all__` declarations.
  TypeScript and C++ use Tree-sitter. JsonCpp's configured `JSON_API` annotation
  is masked for parsing while committed excerpts retain the original text.
- A declaration-only fallback runs on Python syntax failure or when a
  Tree-sitter grammar is unavailable. Tree-sitter keeps recoverable nodes and
  flags syntax errors. No fallback ran in these three reports. Tree-sitter
  flagged 4 Zod files and 8 JsonCpp files as having syntax errors.
- Public API visibility and test links are static estimates. Dynamic Python
  exports, TypeScript compiler aliases and wildcard package exports, and
  compiler-dependent C++ preprocessing are outside current resolution.
  Imports with no resolved local target retain an empty target list.
- Search indexes the first 20,000 lines per file and the first 2,048 characters
  per line for lexical matching. Symlinks, untracked files, and submodule
  contents nested inside an analyzed repository are excluded from its index.
  Zod's tracked package README supplies documentation in place of the root symlink.

### Verification

The automated suite passed 43 tests. Smoke queries for Click help ordering,
Zod validation and error formatting, and JsonCpp array and writer behavior
each returned source, tests, documentation, and 30 symbols. The compact
results were 36,739, 38,248, and 34,750 bytes, respectively. Discovery and
novelty integration were tested locally without live AI calls.

Reproduce the reports and automated tests from the project root.

```sh
PYTHONPATH=src .venv/bin/python -m codeforge analyze click
PYTHONPATH=src .venv/bin/python -m codeforge analyze zod
PYTHONPATH=src .venv/bin/python -m codeforge analyze jsoncpp
PYTHONPATH=src .venv/bin/python -m pytest -q
```

The existing accepted feature inventory remains in
`reports/click/accepted_features.json` (2 easy, 2 medium, 1 hard).

## Next phases (not started here)

- Phase 4: independent hidden tests from requirement specs (no patch in prompt).
- Phase 5+: reference solutions, Harbor packaging refresh, Docker gates, healing.
## 4 December 2026 — checkout reconciliation and Click recovery

The current checkout lacks the analyzer, adapters, requirement engine, CLI, validation engine and dashboard API named in the historical notes above. The historical 33-test result is not reproducible in this checkout. The tracked Click package and its failed oracle log are available. Docker 29.9.3 is reachable with approved local daemon access, and the installed Harbor CLI reports 0.25.0. No Gemini credential was available in the process environment or workspace `.env` at inspection.

### First Click task validated

`custom-help-section-ordering` is the first fully gated task. The repaired reference and verifier produced 10 passing feature tests on the oracle and both repeats. The pinned upstream regression suite reported 2,628 passed, 24 skipped, 31,000 deselected by upstream configuration, and 1 xfailed. The no-op baseline and a behavioral mutant that ignores the requested order both failed the feature verifier as expected. Harbor 0.25.0 lint returned an empty findings list, and separate Docker trials recorded Oracle reward 1.0 and Nop reward 0.0, with zero trial exceptions. See `evidence/click/docker-validation.json`, `evidence/click/harbor-verified/`, and `logs/click/custom-help-section-ordering/`.

| Repository | Fully validated | Target |
| --- | ---: | ---: |
| Click | 1 easy | 5 |
| Zod | 0 | 5 |
| JsonCpp | 0 | 5 |

## 4 December 2026 — CLI, dashboard, and independent Click recheck

- The current checkout does contain the analyzer, adapters, requirement engine, and validation code. The missing CLI and dashboard API have now been restored, and the project test suite passes (34 tests, including a guard for incomplete validation evidence).
- Harbor 0.25.0 lint, Oracle, and Nop were executed again on the tracked Click package. Lint returned zero findings. Oracle received 1.0 and Nop received 0.0, both with zero trial exceptions. Fresh Docker runs also passed the no-op, oracle, regression, mutation, and two repeat gates. The regression count was 2,628 passed, 24 skipped, 31,000 deselected, and one xfailed. See [recheck evidence](evidence/click/recheck/).
- The CLI returned a complete result for `run click --limit 1`. Full generation attempts for Click, Zod, and JsonCpp stopped at the missing `GEMINI_API_KEY` prerequisite. Current count is **Click 1 easy, Zod 0, JsonCpp 0**. Fourteen tasks remain.
- The dashboard API served real status, events, logs, the reference patch, and the validated ZIP. A local generation request returned HTTP 202. The browser preview timed out. A live Gemini generation run remains unverified.
- The HTTPS GitHub input cloned Click into a temporary directory and analyzed source, tests, and history at the pinned commit.
- The current Zod submodule is `9758cb66f47e82328f80ca59974dad0707f9ed48`. Earlier Zod evidence names `d40c329910436e528d3c26cb1b9179e05abebf05`; it is historical evidence for that revision.
- Baseline checks for the other repositories produced no generated tasks. Both Docker builds exceeded the preflight deadline. The Zod log also records an HTTP decoding error fetching `recheck-jar`. JsonCpp's corrected analyzer indexes five C++ test files. A separate native build from its Git archive passed all three CTest suites using the macOS SDK's C++ headers. See [Zod Docker output](evidence/zod/current-docker-build-tail.log), [JsonCpp Docker output](evidence/jsoncpp/current-docker-build-tail.log), and [JsonCpp native CTest output](evidence/jsoncpp/current-native-baseline.log).
