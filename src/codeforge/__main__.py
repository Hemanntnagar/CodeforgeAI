"""Command-line entry points for the task factory."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from codeforge.analyzer.repository import RepositoryAnalyzer
from codeforge.pipeline import collect_status, run_pipeline
from codeforge.settings import repositories


def remote_analyzer(url, adapter_config, checkout):
    match = re.fullmatch(r"https://github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+)", url)
    if not match:
        raise ValueError("Use an HTTPS GitHub repository URL without credentials, query, or fragment.")
    owner, project = match.groups()
    project = project.removesuffix(".git")
    if project in {"", ".", ".."}:
        raise ValueError("Invalid GitHub repository name.")
    config = dict(repositories()[adapter_config], path=str(checkout), url=url)
    # Keep clones and their generated reports separate from configured repositories.
    identity = re.sub(r"[^a-z0-9]+", "-", f"{owner}-{project}".lower()).strip("-")
    suffix = hashlib.sha256(f"{owner}/{project}".lower().encode()).hexdigest()[:12]
    name = f"{identity[:76]}-{suffix}"
    subprocess.run(
        ["git", "-c", "credential.helper=", "-c", "core.hooksPath=/dev/null",
         "clone", "--no-checkout", "--", url, str(checkout)],
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "/usr/bin/false"},
        check=True, timeout=600,
    )
    return RepositoryAnalyzer(name, config=config)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    dashboard = commands.add_parser("serve")
    dashboard.add_argument("--port", type=int, default=8765)
    analyze = commands.add_parser("analyze")
    analyze.add_argument("repository", choices=repositories())
    repo = commands.add_parser("repo")
    operations = repo.add_subparsers(dest="operation", required=True)
    requirements = operations.add_parser("requirements")
    requirements.add_argument("repository", choices=repositories())
    verifier = operations.add_parser("verifier")
    verifier.add_argument("repository", choices=("click", "zod", "jsoncpp"))
    verifier.add_argument("task", help="Accepted task slug")
    verifier.add_argument("--reviewed", action="store_true", help="Use a bundled reviewed test plan")
    solution = operations.add_parser("solution")
    solution.add_argument("repository", choices=("click", "zod", "jsoncpp"))
    solution.add_argument("task", help="Accepted task slug")
    solution.add_argument("--reviewed", action="store_true", help="Use a bundled reviewed draft")
    solution.add_argument("--docker-image", help="Pre-provisioned Click validation image pinned by digest")
    solution.add_argument("--verifier-manifest", help="Independent Click verifier manifest")
    run = commands.add_parser("run")
    run.add_argument("repository", help="Configured repository or HTTPS GitHub URL")
    run.add_argument("--layout", choices=repositories(), help="Build and test layout for a GitHub URL")
    run.add_argument("--limit", type=int, default=5)
    run.add_argument("--refresh", action="store_true")
    harbor = commands.add_parser("harbor", help="Build or export an operator task package")
    packages = harbor.add_subparsers(dest="operation", required=True)
    package = packages.add_parser("package", help="Package a task from its pipeline result JSON")
    package.add_argument("record", type=Path)
    package.add_argument("destination", type=Path)
    package.add_argument("--instruction", type=Path, help="Use an existing reviewed task instruction")
    export = packages.add_parser("export", help="Export a checked task to a ZIP, including grader inputs")
    export.add_argument("task_dir", type=Path)
    export.add_argument("destination", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            from codeforge.api import serve

            serve(args.port)
            return 0
        if args.command == "status":
            output = collect_status()
        elif args.command == "analyze":
            analyzer = RepositoryAnalyzer(args.repository)
            analyzer.save_report()
            output = analyzer.analyze()
        elif args.command == "harbor":
            from codeforge.models import PipelineTask
            from codeforge.packaging.harbor import write_task, zip_task

            if args.operation == "package":
                task = PipelineTask.model_validate_json(args.record.read_text())
                instruction = args.instruction.read_text() if args.instruction else None
                output = {"task_dir": str(write_task(
                    task, destination=args.destination, instruction=instruction,
                ))}
            else:
                output = {"archive": str(zip_task(args.task_dir, args.destination))}
        elif args.command == "repo" and args.operation == "solution":
            from codeforge.solutions.engine import generate_reference

            output = generate_reference(
                args.repository, args.task, reviewed=args.reviewed,
                image=args.docker_image, manifest=args.verifier_manifest,
            )
        elif args.command == "repo" and args.operation == "verifier":
            from codeforge.verifiers.engine import generate_verifier

            output = generate_verifier(args.repository, args.task, reviewed=args.reviewed)
        elif args.command == "repo":
            from codeforge.generators.engine import generate_all_specifications

            output = {"tasks": generate_all_specifications(args.repository)}
        elif args.repository in repositories():
            output = run_pipeline(args.repository, limit=args.limit, refresh=args.refresh)
        else:
            layout = args.layout or next(
                (name for name, config in repositories().items()
                 if args.repository.removesuffix(".git").lower() == config["url"].removesuffix(".git").lower()),
                None,
            )
            if layout is None:
                parser.error("Specify --layout for GitHub repositories outside the configured set.")
            with tempfile.TemporaryDirectory(prefix="codeforge-source-") as scratch:
                analyzer = remote_analyzer(args.repository, layout, Path(scratch) / "source")
                output = run_pipeline(analyzer.repository, limit=args.limit, analyzer=analyzer,
                                      refresh=args.refresh)
        print(json.dumps(output, indent=2))
        return 0 if output.get("complete", True) and output.get("validation_status") != "FAILED" else 2
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
