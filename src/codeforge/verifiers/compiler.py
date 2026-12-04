"""Compile validated test plans into framework-native, statically checked suites."""

import ast
import json
import re

from codeforge.analyzer.parsers import grammar
from codeforge.verifiers.expressions import ExpressionCompiler, ROOTS


ERRORS = {
    "click": {"BadParameter": "click.BadParameter", "UsageError": "click.UsageError",
              "MissingParameter": "click.MissingParameter", "TypeError": "TypeError",
              "ValueError": "ValueError"},
    "zod": {"ZodError": "z.ZodError"},
    "jsoncpp": {"LogicError": "Json::LogicError", "RuntimeError": "Json::RuntimeError"},
}


ZOD_DESTINATION = "packages/zod/src/v4/classic/tests/codeforge-independent.test.ts"
CPP_CMAKE = """cmake_minimum_required(VERSION 3.16)
project(CodeForgeVerifier LANGUAGES CXX)
enable_testing()
set(JSONCPP_WITH_TESTS OFF CACHE BOOL "" FORCE)
set(JSONCPP_WITH_POST_BUILD_UNITTEST OFF CACHE BOOL "" FORCE)
set(BUILD_STATIC_LIBS ON CACHE BOOL "" FORCE)
add_subdirectory(".." jsoncpp)
add_executable(codeforge_verifier independent.cpp)
target_link_libraries(codeforge_verifier PRIVATE jsoncpp_static)
target_compile_features(codeforge_verifier PRIVATE cxx_std_14)
"""


def layout(adapter):
    if adapter == "click":
        destination = "_codeforge_verifier/test_independent.py"
        return ("test_independent.py", destination, [
            ["python", "-m", "pip", "install", "-e", ".", "pytest"],
        ], ["python", "-m", "pytest", "--collect-only", "-q", destination],
            ["python", "-m", "pytest", "-q", destination])
    if adapter == "zod":
        return ("independent.test.ts", ZOD_DESTINATION, [
            ["npm", "install", "-g", "@nubjs/nub@0.8.3"], ["nub", "install"],
        ], ["nub", "exec", "--node", "vitest", "list", ZOD_DESTINATION],
            ["nub", "exec", "--node", "vitest", "run", ZOD_DESTINATION])
    return ("independent.cpp", "_codeforge_verifier/independent.cpp", [
        ["cmake", "-S", "_codeforge_verifier", "-B", "_codeforge_build"],
        ["cmake", "--build", "_codeforge_build"],
    ], ["ctest", "--test-dir", "_codeforge_build", "-N"],
        ["ctest", "--test-dir", "_codeforge_build", "--output-on-failure"])


def assert_code(adapter, compiler, check):
    actual = compiler.expression(check.actual)
    expected = compiler.expression(check.expected)
    if not actual.observed:
        raise ValueError("Assertion must observe the public API")
    if check.op == "raises":
        errors = ERRORS[adapter]
        if (actual.canonical[:1] != ("call",)
                or expected.canonical[:2] != ("literal", "str") or expected.canonical[2] not in errors):
            raise ValueError("Exception assertions require a public call and a supported error name")
        error = errors[expected.canonical[2]]
        if adapter == "click":
            return f"with pytest.raises({error}):\n    {actual.code}"
        if adapter == "zod":
            return f"expect(() => {actual.code}).toThrow({error});"
        return (f"[](auto&& check) {{ try {{ check(); }} catch (const {error}&) {{ return; }} "
                f'throw std::runtime_error("expected {error}"); }}([&] {{ {actual.code}; }});')
    if actual.canonical == expected.canonical:
        raise ValueError("Self-comparison is not a meaningful assertion")
    if check.op in {"contains", "not_contains"}:
        if expected.canonical[:2] != ("literal", "str") or not expected.canonical[2]:
            raise ValueError("Substring checks require a nonempty string literal")
    a, b = actual.code, expected.code
    if adapter == "zod":
        matchers = {"eq": "toEqual", "ne": "not.toEqual", "lt": "toBeLessThan",
                    "contains": "toContain", "not_contains": "not.toContain"}
        return f"expect({a}).{matchers[check.op]}({b});"
    if adapter == "click":
        operators = {"eq": "==", "ne": "!=", "lt": "<"}
        if check.op in operators:
            return f"assert {a} {operators[check.op]} {b}"
        operator = "in" if check.op == "contains" else "not in"
        return f"assert {b} {operator} {a}"
    if check.op in {"contains", "not_contains"}:
        operator = "!=" if check.op == "contains" else "=="
        predicate = f"std::string({a}).find({b}) {operator} std::string::npos"
    else:
        operator = {"eq": "==", "ne": "!=", "lt": "<"}[check.op]
        if expected.canonical[:2] == ("literal", "str"):
            a, b = f"std::string({a})", f"std::string({b})"
        predicate = f"{a} {operator} {b}"
    return f"if (!({predicate})) throw std::runtime_error(\"assertion failed at line \" + std::to_string(__LINE__));"


def compile_case(adapter, case):
    compiler = ExpressionCompiler(adapter)
    lines = []
    for binding in case.setup:
        name = binding.name
        if name in compiler.bindings or name in ROOTS[adapter] or name in {"int", "str", "len", "helper"}:
            raise ValueError(f"Duplicate or reserved binding: {name}")
        value = compiler.expression(binding.expression)
        compiler.bindings[name] = value
        if adapter == "click":
            lines.append(f"v_{name} = {value.code}")
        elif adapter == "zod":
            lines.append(f"const v_{name} = {value.code};")
        elif value.canonical[:1] == ("call",) and value.canonical[1][-1] in {
            "append", "clear", "removeMember", "resize",
        }:
            # These APIs can return void or a borrowed reference, so discard the result.
            del compiler.bindings[name]
            lines.append(f"{value.code};")
        else:
            lines.append(f"auto v_{name} = {value.code};")
    lines.extend(assert_code(adapter, compiler, check) for check in case.checks)
    return "\n".join("    " + line for statement in lines for line in statement.split("\n"))


def syntax_check(adapter, filename, source):
    if adapter == "click":
        compile(source, filename, "exec")
        return
    from tree_sitter import Parser

    language = "typescript" if adapter == "zod" else "cpp"
    if Parser(grammar(language)).parse(source.encode("utf-8")).root_node.has_error:
        raise ValueError(f"Invalid generated {language} syntax")


def compile_suite(adapter, suite, criteria):
    if adapter not in ROOTS:
        raise ValueError(f"Unsupported verifier adapter: {adapter}")
    coverage = {f"AC-{index}": {"criterion": text, "tests": []}
                for index, text in enumerate(criteria, 1)}
    cases = {}
    discovery = []
    for case in suite.cases:
        if case.name in cases:
            raise ValueError(f"Duplicate case: {case.name}")
        for index in set(case.criteria):
            criterion = f"AC-{index}"
            if criterion not in coverage:
                raise ValueError(f"{case.name}: unknown acceptance criterion {criterion}")
            coverage[criterion]["tests"].append(case.name)
        try:
            cases[case.name] = compile_case(adapter, case)
        except ValueError as exc:
            raise ValueError(f"{case.name}: {exc}") from exc
        discovery.append({"name": case.name, "categories": case.categories,
                          "criteria": [f"AC-{index}" for index in sorted(set(case.criteria))]})
    missing = [key for key, value in coverage.items() if not value["tests"]]
    if missing:
        raise ValueError(f"Uncovered acceptance criteria: {', '.join(missing)}")
    required = {"positive", "negative", "boundary", "edge_case", "error_handling", "backward_compatibility"}
    categories = {category for case in suite.cases for category in case.categories}
    if required - categories:
        raise ValueError(f"Missing categories: {', '.join(sorted(required - categories))}")
    filename, destination, setup, collect, execute = layout(adapter)
    auxiliary = {}
    if adapter == "click":
        source = "import click\nfrom click.testing import CliRunner\n"
        if any(check.op == "raises" for case in suite.cases for check in case.checks):
            source += "import pytest\n"
        source += "\n"
        source += "\n".join(f"\ndef test_{name}():\n{body}\n" for name, body in cases.items())
        for row in discovery:
            row["selector"] = f"{destination}::test_{row['name']}"
    elif adapter == "zod":
        source = 'import { expect, test } from "vitest";\nimport * as z from "zod/v4";\n\n'
        source += "\n".join(f"test({json.dumps(name)}, () => {{\n{body}\n}});\n" for name, body in cases.items())
        for row in discovery:
            row["selector"] = row["name"]
    else:
        source = "#include <json/json.h>\n#include <iostream>\n#include <stdexcept>\n#include <string>\n\n"
        source += "\n".join(f"void test_{name}() {{\n{body}\n}}\n" for name, body in cases.items())
        source += "\nint main(int argc, char** argv) {\n    if (argc != 2) return 2;\n    try {\n"
        for name in cases:
            source += f'        if (std::string(argv[1]) == "{name}") {{ test_{name}(); return 0; }}\n'
        source += "    } catch (const std::exception& error) {\n        std::cerr << error.what() << '\\n';\n"
        source += "        return 1;\n    }\n    return 2;\n}\n"
        auxiliary["CMakeLists.txt"] = CPP_CMAKE + "".join(
            f"add_test(NAME {name} COMMAND codeforge_verifier {name})\n" for name in cases)
        for row in discovery:
            row["selector"] = row["name"]
    if re.search(r"[\ud800-\udfff]", source):
        raise ValueError("Invalid Unicode in generated test source")
    syntax_check(adapter, filename, source)
    staging = {filename: destination}
    if auxiliary:
        staging["CMakeLists.txt"] = "_codeforge_verifier/CMakeLists.txt"
    return {filename: source, **auxiliary}, {
        "acceptance_criterion_coverage": coverage,
        "expected_discovery": {"count": len(discovery), "tests": discovery},
        "execution": {"status": "NOT_RUN", "reason": "Phase 4 uses static validation only.",
                      "working_directory": "isolated copy of the pinned baseline repository",
                      "staging": staging, "setup_argv": setup, "discovery_argv": collect,
                      "test_argv": execute},
    }
