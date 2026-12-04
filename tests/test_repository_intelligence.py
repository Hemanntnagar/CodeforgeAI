import json

import pytest

from codeforge.analyzer.context import ContextLimits, ContextRetrievalEngine
from codeforge.analyzer.git_source import GitSource
from codeforge.analyzer.parsers import parse_source
from codeforge.analyzer.repository import ROOT, RepositoryAnalyzer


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
    import subprocess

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
        limits=ContextLimits(max_files=3, max_bytes=4_000, max_symbols=5, excerpt_lines=30),
    )
    first = engine.for_query("command group option help formatting shell completion")
    second = engine.for_query("command group option help formatting shell completion")
    assert first == second
    assert first["byte_budget_used"] <= 4_000
    assert len(first["source_files"]) <= 3


def test_saved_analysis_omits_classifications_but_has_summary():
    analyzer = RepositoryAnalyzer("click")
    analyzer.save_report()
    payload = json.loads((ROOT / "reports/click/analysis.json").read_text())
    assert "classifications" not in payload
    assert payload["classification_summary"]