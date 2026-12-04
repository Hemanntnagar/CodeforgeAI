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
    run = commands.add_parser("run")
    run.add_argument("repository", help="Configured repository or HTTPS GitHub URL")
    run.add_argument("--layout", choices=repositories(), help="Build and test layout for a GitHub URL")
    run.add_argument("--limit", type=int, default=5)
    run.add_argument("--refresh", action="store_true")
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
        return 0 if output.get("complete", True) else 2
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
