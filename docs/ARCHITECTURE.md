# Architecture

CodeForgeAI is a staged factory. Each stage writes JSON under `reports/` so a run can resume.

```
Git clone (pinned HEAD)
        │
        ▼
 Repository intelligence (GitSource, parsers, context)
        │
        ▼
 Feature discovery (Gemini / configured provider, structured JSON)
        │
        ▼
 Novelty + regeneration (git grep, history, semantic review)
        │
        ▼
 Requirements  ──► Independent tests (no patch)
        │                    │
        ▼                    ▼
 Reference unified diff     Hidden tests
        │                    │
        └──────────┬─────────┘
                   ▼
         Harbor package (instruction, Dockerfile, tests, solve.sh)
                   │
                   ▼
     Isolated Docker gates + bounded patch repair
                   │
                   ▼
         harbor lint / oracle / nop evidence
```

## Isolation rules

- Tests are generated from the requirement spec, not from the patch.
- The solution generator does not receive hidden test source on the first attempt. Repair passes only failing logs.
- Docker validation copies tests into the container at runtime. The agent image does not `COPY` tests or `solve.sh` (Harbor `agent-image-test-leak`).
- `git archive` snapshots the commit into `environment/repo.tar`. Working trees are not modified.

## Language adapters

`python`, `typescript`, and `cpp` adapters own Dockerfile fragments, verifier scripts, regression commands, and mutation heuristics so the pipeline is not Click-specific.

## Dashboard

`codeforge.api` serves `dashboard/` and `/api/*`. `/api/status` is `collect_status()` over files on disk.
