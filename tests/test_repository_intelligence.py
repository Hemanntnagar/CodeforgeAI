import json
import subprocess
from unittest.mock import Mock

import pytest

from codeforge.analyzer.context import ContextLimits, ContextRetrievalEngine
from codeforge.analyzer.git_source import GitSource
from codeforge.analyzer.parsers import parse_source
from codeforge.analyzer.repository import RepositoryAnalyzer
from codeforge.discovery.features import Feature, FeatureDiscovery


def test_python_parser_extracts_symbols():
    sample = '''
import click
class Helper:
    pass
def exposed():
    """doc"""
async def worker():
    pass
'''
    result = parse_source("python", "mod.py", sample)
    names = {symbol.name for symbol in result.symbols}
    assert names >= {"Helper", "exposed", "worker"}
    assert result.imports and result.imports[0]["names"] == ["click"]
    assert result.parser == "ast"
    assert not result.fallback


def test_git_source_reads_pinned_commit():
    analyzer = RepositoryAnalyzer("click")
    path = "src/click/core.py"
    expected = subprocess.check_output(
        ["git", "-C", str(analyzer.repo_path), "show", f"{analyzer.commit}:{path}"],
        text=True,
        errors="replace",
    )
    source = GitSource(analyzer.repo_path, analyzer.commit)
    assert source.read_text(path) == expected
    assert source.provenance(path)["commit"] == analyzer.commit


@pytest.mark.parametrize("repo_name", ["click", "zod", "jsoncpp"])
def test_analyze_report_has_phase2_sections(repo_name):
    analyzer = RepositoryAnalyzer(repo_name)
    report = analyzer.analyze()
    for key in (
        "structure", "public_api", "symbols", "dependencies",
        "test_mapping", "documentation_index", "build_system",
        "functionality_index", "git_history", "parsing", "provenance",
    ):
        assert key in report
    assert report["provenance"]["content_source"] == "git"
    assert report["commit"] == analyzer.git("rev-parse", "HEAD")


def test_jsoncpp_includes_public_headers():
    report = RepositoryAnalyzer("jsoncpp").analyze()
    headers = [path for path in report["source_files"] if path.startswith("include/json/")]
    assert headers
    assert any(path.endswith("value.h") for path in headers)


def test_context_limits_and_cache():
    analyzer = RepositoryAnalyzer("click")
    engine = ContextRetrievalEngine(
        analyzer.git_source,
        analyzer.analyze(),
        limits=ContextLimits(max_files=3, max_bytes=4_000, max_symbols=5, excerpt_lines=30,
                             max_payload_bytes=3_000),
    )
    first = engine.for_query("command group option help formatting shell completion")
    second = engine.for_query("command group option help formatting shell completion")
    assert first == second
    assert first["byte_budget_used"] <= 4_000
    assert len(first["source_files"]) <= 3
    assert len(json.dumps(first, separators=(",", ":")).encode()) <= 3_000


def test_saved_analysis_omits_classifications_but_has_summary(tmp_path, monkeypatch):
    analyzer = RepositoryAnalyzer("click")
    monkeypatch.setattr("codeforge.analyzer.repository.ROOT", tmp_path)
    payload = json.loads(analyzer.save_report().read_text())
    assert "classifications" not in payload
    assert payload["classification_summary"]["source"] == payload["source_file_count"]


def test_python_public_api_respects_static_exports_and_scope():
    code = """
__all__ = ["Visible", "alias"]
from .other import helper as alias

def hidden():
    pass

class Visible:
    def method(self):
        def nested():
            pass
    def _internal(self):
        pass
"""
    parsed = parse_source("python", "src/pkg/__init__.py", code)
    assert {s.qualified_name for s in parsed.symbols if s.public} == {
        "alias", "Visible", "Visible.method",
    }
    assert parsed.imports[0]["level"] == 1
    assert parse_source("python", "broken.py", "def recovered():\n    ?").fallback


def test_typescript_handles_multiline_exports_and_ignores_comments():
    code = """
// export function fake() {}
import {
  helper
} from "./helper.js";
function internal() {}
export {
  internal as exposed
};
export class Public {
  private secret() {}
  run() {}
}
export const factory = () => 1;
export default factory;
"""
    result = parse_source("typescript", "index.ts", code)
    assert not result.fallback
    assert result.imports[0]["module"] == "./helper.js"
    assert {s.qualified_name for s in result.symbols if s.public} == {
        "exposed", "Public", "Public.run", "factory", "default",
    }
    assert "fake" not in {s.name for s in result.symbols}


def test_cpp_recovers_annotated_public_classes_and_methods():
    result = parse_source("cpp", "include/example.h", '''
#include "example/dependency.h"
namespace Example {
class LIB_API Widget {
public:
    int value() const;
private:
    void secret();
};
}
''', cpp_annotations=["LIB_API"])
    assert not result.fallback
    assert "example/dependency.h" == result.imports[0]["module"]
    assert {s.qualified_name for s in result.symbols if s.public} == {
        "Example", "Example.Widget", "Example.Widget.value",
    }


def test_missing_grammar_uses_documented_fallback(monkeypatch):
    def unavailable(*args):
        raise ImportError("grammar unavailable")

    monkeypatch.setattr("codeforge.analyzer.parsers.tree_source", unavailable)
    result = parse_source("typescript", "index.ts", "export function run() {}")
    assert result.fallback
    assert result.symbols[0].name == "run"


def test_local_relationships_documentation_build_and_history():
    zod = RepositoryAnalyzer("zod").analyze()
    test = "packages/zod/src/v4/classic/tests/string.test.ts"
    assert zod["test_mapping"][test]["packages/zod/src/v4/index.ts"] == ["import/include"]
    assert {"nub", "pnpm"} <= zod["build_system"]["package_managers"].keys()
    assert zod["git_history_index"]["commits"][0]["commit"] == zod["commit"]
    assert zod["git_history_index"]["frequently_changed_paths"]
    assert any(entry["path"] == "packages/zod/README.md" and entry["headings"]
               for entry in zod["documentation_index"])
    cpp = RepositoryAnalyzer("jsoncpp").analyze()
    assert "CMake" in cpp["build_system"]["build_tools"]
    assert any(item["qualified_name"] == "Json.Value.append"
               and item["path"] == "include/json/value.h" for item in cpp["public_api"])
    assert cpp["test_mapping"]["src/test_lib_json/main.cpp"]["include/json/value.h"] == [
        "transitive include",
    ]


def test_explicit_pin_ignores_dirty_tracking_and_newer_commits(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], text=True).strip()

    git("init")
    git("config", "user.name", "Analyzer test")
    git("config", "user.email", "analyzer@example.invalid")
    source = tmp_path / "example.py"
    source.write_text("def original():\n    pass\n")
    (tmp_path / "escape.py").symlink_to(source)
    git("add", "example.py", "escape.py")
    git("commit", "-m", "Original implementation")
    pin = git("rev-parse", "HEAD")
    source.write_text("def newer():\n    pass\n")
    git("commit", "-am", "Later implementation")
    source.write_text("def dirty():\n    pass\n")
    (tmp_path / "untracked.py").write_text("def untracked(): pass\n")
    analyzer = RepositoryAnalyzer("fixture", commit=pin, config={
        "path": str(tmp_path), "language": "python", "source_dir": ".", "test_dir": "tests",
    })
    report = analyzer.analyze()
    assert report["source_files"] == ["example.py"]
    assert report["functionality_index"] == ["original"]
    assert len(report["git_history"]) == 1
    excerpt = analyzer.context_engine().for_query("original")["source_files"]["example.py"]
    assert excerpt["content"].startswith("def original")
    assert excerpt["provenance"]["blob"] == git("rev-parse", f"{pin}:example.py")
    assert excerpt["provenance"]["commit"] == pin
    assert source.read_text().startswith("def dirty")


def test_feature_context_is_bounded_grounded_and_cached(monkeypatch):
    analyzer = RepositoryAnalyzer("click")
    engine = analyzer.context_engine()
    assert engine is analyzer.context_engine()
    feature = Feature(
        title="Customize help formatting", description="Change command help sections",
        category="UX", difficulty="easy", motivation="Readable output",
        target_files=["src/click/core.py"],
        acceptance_criteria=["Help section ordering", "Group options retain defaults"],
        edge_cases=["Empty sections"],
    )
    first = engine.for_feature(feature)
    assert "src/click/core.py" in first["source_files"]
    assert first["test_files"] and first["documentation"] and first["symbols"]
    assert sum(len(first[key]) for key in ("source_files", "test_files", "documentation")) <= 12
    assert first["byte_budget_used"] <= 24_000
    assert len(first["symbols"]) <= 30
    path, sample = next(iter(first["documentation"].items()))
    lines = analyzer.git_source.read_text(path).splitlines()
    assert "\n".join(lines[sample["start_line"] - 1:sample["end_line"]]).startswith(sample["content"])
    assert sample["provenance"]["path"] == path
    first["source_files"].clear()
    overview = engine.for_discovery_overview()
    monkeypatch.setattr(analyzer.git_source, "read_text", Mock(side_effect=AssertionError("cache miss")))
    assert engine.for_feature(feature)["source_files"]
    assert not engine.for_query("unmatchablezzxxyy")["source_files"]
    discovery = FeatureDiscovery("click", analyzer=analyzer, ai=Mock()).collect_context()
    assert discovery["retrieved_context"] == overview
    assert "symbols" not in discovery["analysis"]


def test_zero_context_limits():
    analyzer = RepositoryAnalyzer("click")
    engine = ContextRetrievalEngine(analyzer.git_source, analyzer.analyze(),
                                    limits=ContextLimits(max_bytes=0))
    assert engine.for_query("help")["byte_budget_used"] == 0
    assert engine.for_query("help")["source_files"] == {}


def test_configured_repository_uses_superproject_gitlink(tmp_path, monkeypatch):
    def git(path, *args):
        return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()

    checkout = tmp_path / "vendor"
    checkout.mkdir()
    for path in (tmp_path, checkout):
        git(path, "init")
        git(path, "config", "user.name", "Analyzer test")
        git(path, "config", "user.email", "analyzer@example.invalid")
    git(checkout, "commit", "--allow-empty", "-m", "Pinned revision")
    pinned = git(checkout, "rev-parse", "HEAD")
    git(tmp_path, "update-index", "--add", "--cacheinfo", f"160000,{pinned},vendor")
    git(tmp_path, "commit", "-m", "Record repository pin")
    git(checkout, "commit", "--allow-empty", "-m", "Different checkout revision")
    monkeypatch.setattr("codeforge.analyzer.repository.ROOT", tmp_path)
    monkeypatch.setattr("codeforge.analyzer.repository.repositories",
                        lambda: {"fixture": {"path": "vendor"}})
    analyzer = RepositoryAnalyzer("fixture")
    assert analyzer.commit == pinned
    assert analyzer.git("rev-parse", "HEAD") != pinned
