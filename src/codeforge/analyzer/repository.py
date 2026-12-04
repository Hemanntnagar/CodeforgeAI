"""Analyze the tracked source, docs, tests, dependency manifests, and history."""

import json
from collections import Counter
from dataclasses import asdict
from functools import cached_property
from pathlib import Path

from codeforge.analyzer.context import ContextRetrievalEngine
from codeforge.analyzer.git_source import GitSource
from codeforge.analyzer.parsers import parse_source
from codeforge.settings import ROOT, repositories


class RepositoryAnalyzer:
    def __init__(self, repository, *, config=None, commit=None):
        self.repository = repository
        self.config = repositories()[repository] if config is None else config
        self.repo_path = (ROOT / self.config["path"]).resolve()
        if not (self.repo_path / ".git").exists():
            raise ValueError(f"{repository} checkout missing. Initialize the Git submodules.")
        self.commit = commit or GitSource(self.repo_path, "HEAD").git("rev-parse", "HEAD")
        self.commit = GitSource(self.repo_path, self.commit).git(
            "rev-parse", "--verify", "--end-of-options", f"{self.commit}^{{commit}}"
        )
        self.git_source = GitSource(self.repo_path, self.commit)

    def git(self, *args):
        return self.git_source.git(*args)

    @cached_property
    def files(self):
        tracked = self.git("ls-tree", "-r", "-z", self.commit).split("\0")
        return {entry.split("\t", 1)[1] for entry in tracked
                if entry.startswith(("100644 blob ", "100755 blob "))}

    @cached_property
    def _report(self):
        language = self.config["language"]
        extensions = {"python": {".py"}, "typescript": {".ts", ".tsx"},
                      "cpp": {".h", ".hpp", ".c", ".cpp", ".inl"}}
        source_root = self.config["source_dir"].rstrip("/") + "/"
        test_root = self.config["test_dir"].rstrip("/") + "/"
        source, tests, docs, manifests = [], [], [], []
        for path in sorted(self.files):
            name = Path(path).name.lower()
            suffix = Path(path).suffix.lower()
            test = path.startswith(test_root) and (
                language != "typescript" or ".test." in path or "/tests/" in path
            )
            if suffix in extensions[language]:
                if test:
                    tests.append(path)
                elif path.startswith(source_root) or (language == "cpp" and path.startswith("include/")):
                    source.append(path)
            if suffix in {".md", ".rst", ".mdx"}:
                docs.append(path)
            if name in {"pyproject.toml", "package.json", "cmakelists.txt", "meson.build",
                        "pnpm-lock.yaml", "nub-lock.yaml", "uv.lock"}:
                manifests.append(path)
        symbols, dependencies, parsing = [], {}, {}
        for path in source:
            parsed = parse_source(language, path, self.git_source.read_text(path))
            symbols.extend({"path": path, **asdict(symbol)} for symbol in parsed.symbols)
            if parsed.imports:
                dependencies[path] = parsed.imports
            parsing[path] = {"parser": parsed.parser, "fallback": parsed.fallback}
        public = [item for item in symbols if not item["name"].startswith("_")]
        counts = Counter(path.split("/", 1)[0] for path in self.files)
        return {
            "repository": self.repository, "language": language, "commit": self.commit,
            "source_files": source, "source_file_count": len(source),
            "test_files": tests, "test_file_count": len(tests),
            "documentation": docs, "documentation_count": len(docs),
            "symbols": symbols, "public_api": public,
            "api_files": sorted({item["path"] for item in public}),
            "structure": dict(counts), "dependencies": dependencies, "parsing": parsing,
            "test_mapping": {str(Path(path).parent): [test for test in tests
                             if Path(test).parent == Path(path).parent] for path in tests},
            "documentation_index": docs, "build_system": {
                "manifests": manifests,
                **{key: self.config.get(key) for key in
                   ("install_command", "build_command", "test_command")},
            },
            "functionality_index": sorted({item["name"] for item in public}),
            "git_history": self.git("log", "-n", "100", "--format=%H %s", self.commit).splitlines(),
            "provenance": {"content_source": "git", "commit": self.commit},
            "classification_summary": {"source": len(source), "test": len(tests), "docs": len(docs)},
        }

    def analyze(self):
        return self._report

    def context_engine(self):
        return ContextRetrievalEngine(self.git_source, self._report)

    def save_report(self):
        path = ROOT / "reports" / self.repository / "analysis.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self._report, indent=2) + "\n")
        return path
