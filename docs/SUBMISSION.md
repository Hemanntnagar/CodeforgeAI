# Hackathon submission notes

**Event:** Innodata AI Hackathon 2026, Challenge 01 — Coding Task Factory  
**Harbor:** 0.25.0 (`schema_version = "1.4"`)  
**Public submission date:** 6 December 2026

## What to submit

Working pipeline source, setup instructions, sample Harbor packages, and **genuine** validation evidence (logs and reports). Do not paste API keys.

## Official alignment

Hack2Skill asks for a reusable system that:

1. Generates realistic feature-development tasks from an existing codebase
2. Produces requirements, a working reference, and automated tests
3. Shows that tasks are different, reliable, and repeatable

This repository maps those needs to Harbor packages and five Docker gates (no-op, oracle, regression, mutation, repeatability).

## Designated local snapshots

Click is the repository used for the verified sample (`pallets/click` at `08b803cf32ceb2ae6a772c62d5da42757a897d44`). Zod and JsonCpp are additional adapters in `configs/repositories.yaml`.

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

## Verified milestone

The public Coding Task Factory track calls for a reusable pipeline with realistic requirements, reference implementations, and tests that cover the feature and regressions. The public page identifies source code, samples, evidence, and a demo as submission materials. The team-specific kit and portal checklist were unavailable in this workspace. The 15-task difficulty matrix is this project's explicit delivery target. [Official Innodata challenge page](https://hack2skill.com/event/innodata/?sectionid=6aee108b9be15aea67016065)

The installed Harbor CLI reported 0.25.0. The Click package uses task schema 1.4 and passed the release's lint and Docker execution paths. The verified task uses a separate verifier container that receives the declared source files from the agent's workspace. The task manifest disables runtime network access. [Harbor v0.25.0 release](https://github.com/harbor-framework/harbor/releases/tag/v0.25.0)

The verified sample is Click's **Custom Help Section Ordering**. Include its ZIP, the solution patch and verifier in the package, and the fresh Docker and Harbor evidence. The recorded result is one easy Click task and zero generated, validated tasks for Zod and JsonCpp. The live demo can inspect that task's gate outcomes, show the patch and logs, and download the exact package. Live task generation requires a configured Gemini credential. [Sample package](../tasks/click/custom-help-section-ordering.zip) · [Recheck evidence](../evidence/click/recheck/)
