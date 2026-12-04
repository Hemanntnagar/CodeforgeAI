"""Extract Python syntax and index declarations in C++ and TypeScript."""

import ast
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Symbol:
    name: str
    line: int
    kind: str


@dataclass
class ParsedSource:
    symbols: list[Symbol]
    imports: list[dict]
    parser: str
    fallback: bool


def parse_source(language, path, text):
    if language == "python":
        try:
            tree = ast.parse(text, filename=path)
        except SyntaxError:
            return ParsedSource([], [], "ast", True)
        symbols, imports = [], []
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                symbols.append(Symbol(node.name, node.lineno, type(node).__name__))
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                imports.append({"names": [item.name for item in node.names],
                                "module": getattr(node, "module", None), "line": node.lineno})
        return ParsedSource(symbols, imports, "ast", False)
    symbols, imports = [], []
    declaration = re.compile(r"\b(class|struct|enum|interface|type|function|namespace)\s+(\w+)")
    cpp_method = re.compile(r"\b([A-Za-z_]\w*)\s*\([^;{}]*\)\s*(?:const\s*)?[{;]\s*$")
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(("#include ", "import ", "export *")):
            imports.append({"line": number, "statement": line.strip()})
        match = declaration.search(line)
        if match:
            symbols.append(Symbol(match[2], number, match[1]))
        elif language == "cpp" and (match := cpp_method.search(line)):
            if match[1] not in {"if", "switch", "for", "while", "return"}:
                symbols.append(Symbol(match[1], number, "function"))
    return ParsedSource(symbols, imports, "declaration index", True)
