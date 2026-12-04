# Hackathon submission notes

**Event:** Innodata AI Hackathon 2026, Challenge 01 — Coding Task Factory  
**Harbor:** 0.25.0 (`schema_version = "1.4"`)  
**Deadline context:** registration/submission 6 December 2026 11:59 PM IST

## What to submit

Working pipeline source, setup instructions, sample Harbor packages, and **genuine** validation evidence (logs and reports). Do not paste API keys.

## Official alignment

Hack2Skill asks for a reusable system that:

1. Generates realistic feature-development tasks from an existing codebase
2. Produces requirements, a working reference, and automated tests
3. Shows that tasks are different, reliable, and repeatable

This repository maps those needs to Harbor packages and five Docker gates (no-op, oracle, regression, mutation, repeatability).

## Designated local snapshots

Click is the primary public example used in related write-ups (`pallets/click` at `08b803cf32ceb2ae6a772c62d5da42757a897d44`). Zod and JsonCpp are additional adapters in `configs/repositories.yaml`.

## Evidence locations

| Path | Contents |
| --- | --- |
| `reports/{repo}/analysis.json` | Intelligence report |
| `reports/{repo}/features.json` | Discovery proposals |
| `reports/{repo}/accepted_features.json` | Novelty-accepted slots |
| `reports/{repo}/tasks/{slug}.json` | Per-task generation + gate results |
| `tasks/{repo}/{slug}/` | Harbor task directory |
| `logs/{repo}/{slug}/` | Container logs |
| `PROJECT_STATUS.md` | Count of **actually** validated tasks |

If a stage was blocked (LLM HTTP 429, Docker daemon down), say so in `PROJECT_STATUS.md` instead of inventing pass counts.
