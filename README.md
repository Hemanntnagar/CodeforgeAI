# CodeForgeAI

CodeForgeAI turns a Git snapshot into feature-development benchmarks with public requirements, independently generated verifier tests, a reference patch, and Docker and Harbor validation.

## Setup

On macOS or Linux, use Python 3.11 or newer, Git, Docker with Compose, and Harbor 0.25.0. Run the commands from the project root.

```sh
git submodule update --init
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt pytest
uv tool install 'harbor==0.25.0'
harbor --version
docker info
export PYTHONPATH=src
```

For new task generation, set `CURSOR_API_KEY` (or `GEMINI_API_KEY`) in the shell environment or the project's ignored `.env`. See `.env.example`. `AI_MODEL` overrides the provider default. Execution settings, gate timeouts, retry limits, and the 2 easy / 2 medium / 1 hard target live in `configs/execution.yaml`. Repository layouts and build commands live in `configs/repositories.yaml`.

## Run

```sh
python -m pytest -q
python -m codeforge status
python -m codeforge analyze click
python -m codeforge run click --limit 1
for repo in click zod jsoncpp; do python -m codeforge run "$repo"; done
python -m codeforge serve
```

Open `http://127.0.0.1:8765` for repository generation, progress events, gate results, logs, patches, and downloads. The server binds to loopback. `run` returns zero when the requested target is met, two for a partial run, and one for a command or setup failure. Existing verified packages are reused when their commit and content fingerprint match.

A public GitHub HTTPS URL can be passed to `run`. The factory reads the cloned HEAD from a temporary checkout. For a repository outside the configured set, select a matching `--layout click`, `--layout zod`, or `--layout jsoncpp`. Repositories with different source paths or build systems require a matching adapter configuration.

## Reproduce the first task

```sh
task=tasks/click/custom-help-section-ordering
harbor lint --json "$task"
harbor run -p "$task" -a oracle -y
harbor run -p "$task" -a nop -y
```

The existing package and these verification commands require no Gemini credential. [Architecture](docs/ARCHITECTURE.md) · [Submission notes](docs/SUBMISSION.md) · [Project status](PROJECT_STATUS.md) · [Click recheck evidence](evidence/click/recheck/)

## Deploy the public dashboard to Vercel

From the project root with the virtual environment active, build into an empty
directory and deploy that directory with the Vercel CLI:

```sh
PYTHONPATH=src python -m codeforge.public_dashboard dist
vercel --cwd dist
```

For a production deployment, use `vercel --cwd dist --prod`. Use a fresh
output directory for each build. The exporter includes the verified task
catalog, gate outcomes, and downloadable instructions. Use the local dashboard
for live generation, logs, reference patches, and complete operator ZIPs.
Generation requires a configured model provider, Docker, and Harbor on the
machine running it. The published dashboard requires no runtime credentials.
