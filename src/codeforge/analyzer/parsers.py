"""Static language parsers. Repository code is never imported or executed."""

import ast
import re
from dataclasses import dataclass
from functools import lru_cache
from threading import local


@dataclass(frozen=True)
class Symbol:
    name: str
    line: int
    kind: str
    qualified_name: str
    public: bool = False


@dataclass
class ParsedSource:
    symbols: list[Symbol]
    imports: list[dict]
    parser: str
    fallback: bool
    syntax_errors: bool = False


def python_source(path, text):
    tree = ast.parse(text, filename=path)
    symbols, imports = [], []
    exports = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets
        ) and isinstance(node.value, (ast.List, ast.Tuple)):
            if all(isinstance(item, ast.Constant) and isinstance(item.value, str)
                   for item in node.value.elts):
                exports = {item.value for item in node.value.elts}

    class Visitor(ast.NodeVisitor):
        scope = ()
        visible = True

        def visit_declaration(self, node):
            qualified = (*self.scope, node.name)
            public = self.visible and (
                node.name in exports if not self.scope and exports is not None
                else not node.name.startswith("_")
            )
            symbols.append(Symbol(node.name, node.lineno, type(node).__name__,
                                  ".".join(qualified), public))
            previous = self.scope, self.visible
            self.scope, self.visible = qualified, public and isinstance(node, ast.ClassDef)
            self.generic_visit(node)
            self.scope, self.visible = previous

        visit_ClassDef = visit_FunctionDef = visit_AsyncFunctionDef = visit_declaration

        def visit_Import(self, node):
            imports.append({"names": [item.name for item in node.names], "module": None,
                            "level": 0, "line": node.lineno})

        def visit_ImportFrom(self, node):
            imports.append({"names": [item.name for item in node.names], "module": node.module,
                            "level": node.level, "line": node.lineno})
            if not self.scope:
                for item in node.names:
                    name = item.asname or item.name
                    if (exports is not None and name in exports) or (
                        item.asname == item.name and not name.startswith("_")
                    ):
                        symbols.append(Symbol(name, node.lineno, "reexport", name, True))

    Visitor().visit(tree)
    return ParsedSource(symbols, imports, "ast", False)


TS_DECLARATIONS = {
    "class_declaration": "class", "interface_declaration": "interface",
    "type_alias_declaration": "type", "enum_declaration": "enum",
    "function_declaration": "function", "function_signature": "function",
    "generator_function_declaration": "function", "internal_module": "namespace",
    "variable_declarator": "variable", "method_definition": "method",
    "method_signature": "method", "abstract_class_declaration": "class",
}
CPP_DECLARATIONS = {
    "class_specifier": "class", "struct_specifier": "struct",
    "enum_specifier": "enum", "namespace_definition": "namespace",
    "alias_declaration": "type",
}
_pools = local()


@lru_cache(maxsize=3)
def grammar(language):
    from tree_sitter import Language

    if language == "cpp":
        import tree_sitter_cpp
        return Language(tree_sitter_cpp.language())
    import tree_sitter_typescript as ts
    return Language(ts.language_tsx() if language == "tsx" else ts.language_typescript())


def mask_cpp_annotations(text, annotations):
    # Keep comments, directives, string literals and all original line offsets.
    tokens = re.compile(
        r'^\s*#[^\n]*(?:\\\n[^\n]*)*|//[^\n]*|/\*[\s\S]*?\*/'
        r"""|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[A-Za-z_]\w*""",
        re.MULTILINE,
    )
    names = set(annotations)
    return tokens.sub(lambda token: " " * len(token[0]) if token[0] in names else token[0], text)


def tree_source(language, path, text):
    from tree_sitter import Parser

    dialect = "tsx" if language == "typescript" and path.endswith(".tsx") else language
    if not hasattr(_pools, "parsers"):
        _pools.parsers = {}
    if dialect not in _pools.parsers:
        _pools.parsers[dialect] = Parser(grammar(dialect))
    data = text.encode()
    tree = _pools.parsers[dialect].parse(data)
    symbols, imports = [], []

    def value(node):
        return data[node.start_byte:node.end_byte].decode() if node else ""

    def visit(node, scope=(), visible=False, local_scope=False):
        kind = None
        name = node.child_by_field_name("name")
        line = node.start_point.row + 1
        if language == "typescript":
            if node.type == "export_statement":
                visible = not local_scope and (not scope or visible)
                if any(child.type == "default" for child in node.children):
                    symbols.append(Symbol("default", line, "export", ".".join((*scope, "default")),
                                          visible))
                clause = next((child for child in node.named_children
                               if child.type in {"export_clause", "namespace_export"}), None)
                if clause:
                    for entry in clause.named_children:
                        exported = value(entry.child_by_field_name("alias")
                                         or entry.child_by_field_name("name") or entry)
                        symbols.append(Symbol(exported, line, "reexport", exported, visible))
                if node.child_by_field_name("source") and not clause:
                    module = value(node.child_by_field_name("source"))[1:-1]
                    symbols.append(Symbol(f"* from {module}", line, "reexport", module, visible))
            if node.type in {"import_statement", "export_statement"}:
                module = node.child_by_field_name("source")
                if module:
                    imports.append({"module": value(module)[1:-1], "line": line,
                                    "kind": "reexport" if node.type == "export_statement" else "import"})
            elif node.type == "call_expression" and value(node.child_by_field_name("function")) in {"require", "import"}:
                args = node.child_by_field_name("arguments")
                if args and args.named_children and args.named_children[0].type == "string":
                    imports.append({"module": value(args.named_children[0])[1:-1], "line": line})
            kind = TS_DECLARATIONS.get(node.type)
            if kind in {"method", "variable"}:
                if kind == "method" and re.search(r"\b(private|protected)\b", value(node).split("(", 1)[0]):
                    visible = False
                if kind == "variable" and node.child_by_field_name("value") and (
                    node.child_by_field_name("value").type in {"arrow_function", "function_expression"}
                ):
                    kind = "function"
        else:
            if node.type == "preproc_include":
                target = node.child_by_field_name("path")
                if target:
                    imports.append({"module": value(target).strip('<>"'), "line": line})
            kind = CPP_DECLARATIONS.get(node.type)
            if node.type == "function_declarator":
                name = node.child_by_field_name("declarator")
                kind = "function"
            if node.type in {"namespace_definition", "declaration", "function_definition"}:
                if (node.type == "namespace_definition" and not name) or any(
                    child.type == "storage_class_specifier" and value(child) == "static"
                    for child in node.children
                ) and not scope:
                    visible = False

        recovered_class = False
        if language == "cpp" and node.type == "ERROR" and node.named_children:
            # Conditional access labels can put an otherwise recognizable class
            # in an error node. Recover its name and the parsed member declarations.
            match = re.match(r"(class|struct)\s+([A-Za-z_]\w*)\s*(?:[:{])", value(node))
            first = node.named_children[0]
            if match and first.type == "type_identifier" and value(first) == match[2]:
                kind, name, recovered_class = match[1], first, True

        if kind and name and name.type not in {"object_pattern", "array_pattern"}:
            label = value(name)
            public = visible and not local_scope and not label.startswith("#")
            symbols.append(Symbol(label, line, kind, ".".join((*scope, label)), public))
            if kind in {"class", "struct", "namespace", "function", "method"}:
                scope = (*scope, label)
        if language == "cpp" and kind in {"class", "struct"}:
            body = node.child_by_field_name("body")
            members = node.named_children[1:] if recovered_class else body.named_children if body else ()
            member_visible = visible and kind == "struct"
            for member in members:
                if member.type == "access_specifier":
                    member_visible = visible and value(member) == "public"
                else:
                    visit(member, scope, member_visible, local_scope)
            return
        for child in node.named_children:
            child_local = local_scope or node.type in {"function_definition", "method_definition",
                                                        "arrow_function", "function_declaration"}
            child_visible = visible
            if language == "typescript":
                if node.type == "program":
                    child_visible = False
                elif node.type == "statement_block":
                    child_visible = visible and child.type == "export_statement"
            visit(child, scope, child_visible, child_local)

    visit(tree.root_node, visible=language == "cpp" and path.startswith("include/"))
    return ParsedSource(symbols, imports, "tree-sitter-" + dialect, False, tree.root_node.has_error)


def declaration_fallback(language, path, text, *, syntax_errors=False):
    symbols, imports = [], []
    declaration = re.compile(
        r"^\s*(?P<export>export\s+(?:default\s+)?)?(?:declare\s+|async\s+|abstract\s+)*"
        r"(?P<kind>class|struct|enum|interface|type|function|namespace|def|const|let|var)\s+(?P<name>\w+)"
    )
    cpp_function = re.compile(r"^\s*(?:[\w:~*&<>]+\s+)+([\w:~]+)\s*\([^;{}]*\)\s*(?:const\s*)?[{;]")
    for number, line in enumerate(text.splitlines(), 1):
        if language == "cpp":
            dependency = re.match(r'^\s*#\s*include\s*[<"]([^>"]+)', line)
        elif language == "typescript":
            dependency = re.match(r"""^\s*(?:import|export)\b.*?['"]([^'"]+)['"]""", line)
        else:
            dependency = re.match(r"^\s*(?:from|import)\s+([\w.]+)", line)
        if dependency:
            module = dependency[1]
            imports.append({"module": module.lstrip("."), "line": number,
                            "level": len(module) - len(module.lstrip("."))})
        match = declaration.match(line)
        if match:
            label = match["name"]
            public = bool(match["export"]) if language == "typescript" else (
                not line[0].isspace() and not label.startswith("_") if language == "python"
                else path.startswith("include/") and match["kind"] in {"class", "struct", "enum"}
            )
            symbols.append(Symbol(label, number, match["kind"], label, public))
        elif language == "cpp" and (match := cpp_function.match(line)):
            symbols.append(Symbol(match[1], number, "function", match[1]))
    return ParsedSource(symbols, imports, "declaration fallback", True, syntax_errors)


def parse_source(language, path, text, *, cpp_annotations=()):
    if language == "python":
        try:
            return python_source(path, text)
        except (SyntaxError, ValueError):
            return declaration_fallback(language, path, text, syntax_errors=True)
    if language == "cpp" and cpp_annotations:
        text = mask_cpp_annotations(text, cpp_annotations)
    try:
        return tree_source(language, path, text)
    except (ImportError, ValueError):
        return declaration_fallback(language, path, text)
