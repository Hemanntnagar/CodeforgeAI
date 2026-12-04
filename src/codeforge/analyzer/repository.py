"""Index tracked repository content at a fixed Git revision."""

import json
from collections import Counter
from dataclasses import asdict
from functools import cached_property
from pathlib import Path, PurePosixPath

from codeforge.adapters import select_adapter
from codeforge.analyzer.context import ContextRetrievalEngine
from codeforge.analyzer.git_source import GitSource
from codeforge.analyzer.index import (
    MANIFESTS, build_index, documentation_index, package_exports, resolve_dependencies, test_links,
)
from codeforge.analyzer.parsers import parse_source
from codeforge.settings import ROOT, repositories


EXTENSIONS = {"python": {".py", ".pyi"}, "typescript": {".ts", ".tsx", ".mts", ".cts"},
              "cpp": {".h", ".hh", ".hpp", ".hxx", ".c", ".cc", ".cpp", ".cxx", ".inl"}}


class RepositoryAnalyzer:
    def __init__(self, repository, *, config=None, commit=None):
        self.repository = repository
        self.config = repositories()[repository] if config is None else config
        self.repo_path = (ROOT / self.config["path"]).resolve()
        if not (self.repo_path / ".git").exists():
            raise ValueError(f"{repository} checkout missing. Initialize the Git submodules.")
        if commit is None and config is None:
            entry = GitSource(ROOT, "HEAD").git(
                "ls-tree", "HEAD", "--", self.config["path"]
            )
            if entry.startswith("160000 commit "):
                commit = entry.split("\t", 1)[0].split()[-1]
        self.commit = GitSource(self.repo_path, "HEAD").git(
            "rev-parse", "--verify", "--end-of-options", f"{commit or 'HEAD'}^{{commit}}"
        )
        self.git_source = GitSource(self.repo_path, self.commit)

    def git(self, *args):
        return self.git_source.git(*args)

    @cached_property
    def blobs(self):
        entries = self.git("ls-tree", "-r", "-z", self.commit).split("\0")
        return {path: metadata.split()[-1] for entry in entries
                if entry.startswith(("100644 blob ", "100755 blob "))
                for metadata, path in [entry.split("\t", 1)]}

    @cached_property
    def files(self):
        return set(self.blobs)

    @cached_property
    def adapter(self):
        return select_adapter(self.config, self.files)

    def _history(self):
        limit = "100"
        rows = self.git("log", "-n", limit, "--format=%H%x00%cs%x00%s", self.commit).splitlines()
        commits = []
        for row in rows:
            oid, date, subject = row.split("\0", 2)
            commits.append({"commit": oid, "date": date, "subject": subject})
        changed = self.git("log", "-n", limit, "--format=", "--name-only", "-z", self.commit)
        touched = Counter(path for path in changed.split("\0") if path in self.files)
        return commits, [{"path": path, "changes": count} for path, count in touched.most_common(30)]

    @cached_property
    def _report(self):
        language = self.config.get("language") or self.adapter.language
        extensions = self.config.get("source_extensions", EXTENSIONS.get(language, ()))
        source_root = self.config["source_dir"].rstrip("/")
        if source_root == ".":
            source_root = ""
        test_root = self.config["test_dir"].rstrip("/")
        source_roots = [source_root]
        if language == "cpp":
            source_roots.append("include")
        source, tests, docs, manifests = [], [], [], []
        for path in sorted(self.files):
            local = PurePosixPath(path)
            name = local.name.lower()
            suffix = local.suffix.lower()
            test = (not test_root or path.startswith(test_root + "/")) and (
                language != "typescript"
                or any(part in {"tests", "__tests__"} for part in local.parts[:-1])
                or any(marker in name for marker in (".test.", ".spec."))
            )
            if suffix in extensions:
                if test:
                    tests.append(path)
                elif any(not root or path.startswith(root + "/") for root in source_roots):
                    source.append(path)
            if suffix in {".md", ".rst", ".mdx", ".adoc"} or name == "readme":
                docs.append(path)
            if name in MANIFESTS:
                manifests.append(path)

        annotations = self.config.get("cpp_annotation_macros", ())
        parsed = {path: parse_source(language, path, self.git_source.read_text(path),
                                     cpp_annotations=annotations) for path in source + tests}
        symbols = [{"path": path, **asdict(symbol)}
                   for path in source for symbol in parsed[path].symbols]
        public = [item for item in symbols if item["public"]]
        packages = package_exports(manifests, self.git_source.read_text) if language == "typescript" else {}
        dependencies = {
            path: list(resolve_dependencies(language, path, result.imports, self.files,
                                            source_root, packages))
            for path, result in parsed.items() if result.imports
        }
        history, hotspots = self._history()
        counts = Counter(path.split("/", 1)[0] for path in self.files)
        directories = Counter(str(PurePosixPath(path).parent) for path in self.files)
        return {
            "repository": self.repository, "language": language, "commit": self.commit,
            "source_files": source, "source_file_count": len(source),
            "test_files": tests, "test_file_count": len(tests),
            "documentation": docs, "documentation_count": len(docs),
            "symbols": symbols, "public_api": public,
            "api_files": sorted({item["path"] for item in public}),
            "structure": dict(sorted(counts.items())),
            "directory_file_counts": dict(sorted(directories.items())),
            "tracked_file_count": len(self.files),
            "dependencies": dependencies,
            "parsing": {path: {"parser": result.parser, "fallback": result.fallback,
                               "syntax_errors": result.syntax_errors}
                        for path, result in parsed.items()},
            "test_mapping": test_links(tests, source, dependencies, parsed),
            "documentation_index": documentation_index(docs, self.git_source.read_text),
            "build_system": {
                **build_index(manifests, self.git_source.read_text),
                "install_command": self.adapter.dependency_command(self.config),
                "build_command": self.adapter.build_command(self.config),
                "test_command": self.adapter.native_test_command(self.config),
            },
            "functionality_index": sorted({item["name"] for item in public}),
            "git_history": [f"{item['commit']} {item['subject']}" for item in history],
            "git_history_index": {"limit": 100, "commits": history, "frequently_changed_paths": hotspots},
            "provenance": {"content_source": "git", "commit": self.commit},
            "indexed_blobs": {path: self.blobs[path] for path in source + tests + docs + manifests},
            "classification_summary": {"source": len(source), "test": len(tests), "docs": len(docs)},
        }

    def analyze(self):
        return self._report

    @cached_property
    def _context(self):
        return ContextRetrievalEngine(self.git_source, self._report)

    def context_engine(self):
        return self._context

    def save_report(self):
        path = ROOT / "reports" / self.repository / "analysis.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self._report, indent=2) + "\n")
        return path
