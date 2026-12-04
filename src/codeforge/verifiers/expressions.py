"""Validate and translate a small expression language without evaluating it."""

import ast
import json
import math
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Value:
    code: str
    canonical: tuple
    observed: bool = False


# The compiler owns imports and entry points. These are supported public
# operations; expanding this surface is a reviewed code change.
ROOTS = {
    "click": {
        "click": "Argument Choice Command Context Group Option argument command group option",
        "helper": "CliRunner",
    },
    "zod": {
        "z": "any array bigint boolean coerce date discriminatedUnion enum float32 float64 "
             "int intersection literal looseObject map never null nullable number object optional "
             "preprocess record set strictObject string tuple undefined union unknown",
    },
    "jsoncpp": {"Json": "Value FastWriter StyledWriter StreamWriterBuilder writeString "
                       "nullValue intValue uintValue realValue stringValue booleanValue arrayValue objectValue"},
}

CALLS = {
    "click": set("add_command get_help invoke count index split splitlines strip startswith endswith".split()),
    "zod": set("parse safeParse optional nullable nullish default catch array or and min max length "
               "positive negative nonnegative nonpositive int finite email uuid url regex startsWith "
               "endsWith trim extend pick omit partial required strict loose keyof "
               "flatten format includes indexOf".split()),
    "jsoncpp": set("append asBool asDouble asFloat asInt asUInt asInt64 asUInt64 asString clear empty "
                   "get getMemberNames isArray isBool isDouble isInt isNull isObject isString isUInt "
                   "isMember removeMember resize size toStyledString write".split()),
}
PROPERTIES = {
    "click": {"output", "stdout", "stderr", "exit_code", "return_value", "exception", "name"},
    "zod": {"issues", "code", "message", "path", "success", "data", "error", "length", "string", "number", "boolean"},
    "jsoncpp": set(),
}
KEYWORDS = set("name params callback help epilog required default type help_section_order "
               "invoke_without_command no_args_is_help add_help_option obj catch_exceptions "
               "standalone_mode terminal_width".split())


class ExpressionCompiler:
    def __init__(self, adapter):
        self.adapter = adapter
        self.bindings = {}

    def expression(self, source):
        try:
            return self.render(ast.parse(source, mode="eval").body)
        except (SyntaxError, RecursionError) as exc:
            raise ValueError(f"Invalid expression syntax: {source!r}") from exc

    def render(self, node):
        if isinstance(node, ast.Constant):
            value = node.value
            if type(value) not in {str, int, float, bool, type(None)}:
                raise ValueError("Unsupported literal")
            if isinstance(value, int) and abs(value) > 2**53 - 1:
                raise ValueError("Integer exceeds portable precision")
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("Non-finite number")
            if self.adapter == "click":
                code = repr(value)
            elif self.adapter == "jsoncpp" and value is None:
                code = "nullptr"
            else:
                if self.adapter == "jsoncpp" and isinstance(value, str) and any(ord(c) < 32 for c in value):
                    raise ValueError("C++ string literals cannot contain control characters")
                code = json.dumps(value, ensure_ascii=False)
            return Value(code, ("literal", type(value).__name__, value))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            operand = self.render(node.operand)
            if operand.canonical[:2] in {("literal", "int"), ("literal", "float")}:
                return self.render(ast.Constant(-operand.canonical[2]))
        if isinstance(node, ast.Name) and node.id in self.bindings:
            value = self.bindings[node.id]
            return Value(f"v_{node.id}", value.canonical, value.observed)
        if isinstance(node, ast.Name) and self.adapter == "click" and node.id in {"str", "int"}:
            return Value(node.id, ("builtin", node.id))
        if isinstance(node, ast.Attribute):
            return self.attribute(node)
        if isinstance(node, ast.Call):
            return self.call(node)
        if isinstance(node, (ast.List, ast.Tuple)) and self.adapter != "jsoncpp":
            items = [self.render(item) for item in node.elts]
            return Value("[" + ", ".join(item.code for item in items) + "]",
                         ("list", *(item.canonical for item in items)), any(item.observed for item in items))
        if isinstance(node, ast.Dict) and self.adapter != "jsoncpp":
            if any(not isinstance(key, ast.Constant) or not isinstance(key.value, str)
                   or key.value == "__proto__" for key in node.keys):
                raise ValueError("Object keys must be ordinary string literals")
            items = [(self.render(key), self.render(value)) for key, value in zip(node.keys, node.values)]
            return Value("{" + ", ".join(f"{key.code}: {value.code}" for key, value in items) + "}",
                         ("dict", *((key.canonical, value.canonical) for key, value in items)),
                         any(value.observed for _, value in items))
        if isinstance(node, ast.Subscript):
            base, index = self.render(node.value), self.render(node.slice)
            # JsonCpp overloads subscript for strings and array indices.
            if self.adapter == "jsoncpp" and index.canonical[:2] == ("literal", "int"):
                if not 0 <= index.canonical[2] < 2**31:
                    raise ValueError("Invalid JsonCpp array index")
                index = Value(f"Json::ArrayIndex({index.code})", index.canonical)
            if self.adapter != "click" and index.canonical[:2] == ("literal", "str"):
                if not re.fullmatch(r"[A-Za-z0-9 -]+", index.canonical[2]):
                    raise ValueError("Unsupported object key")
            return Value(f"{base.code}[{index.code}]", ("index", base.canonical, index.canonical),
                         base.observed)
        raise ValueError(f"Unsupported or unknown expression: {ast.unparse(node)}")

    def attribute(self, node, *, call=False):
        member = node.attr
        root = node.value.id if isinstance(node.value, ast.Name) else None
        roots = ROOTS[self.adapter]
        if root in roots:
            if member not in roots[root].split():
                raise ValueError(f"Unknown public import or API: {root}.{member}")
            prefix = {"helper": "CliRunner", "Json": "Json", "click": "click", "z": "z"}[root]
            separator = "::" if root == "Json" else "."
            observed = False
            code = prefix if root == "helper" else prefix + separator + member
            return Value(code, ("api", root, member), observed)
        base = self.render(node.value)
        if member not in (CALLS if call else PROPERTIES)[self.adapter]:
            raise ValueError(f"Unknown or private member: {member}")
        return Value(f"{base.code}.{member}", ("member", base.canonical, member), base.observed)

    def call(self, node):
        if isinstance(node.func, ast.Attribute):
            target = self.attribute(node.func, call=True)
            observed = target.observed or target.canonical[:2] in {
                ("api", "click"), ("api", "z"), ("api", "Json"),
            }
            if self.adapter == "click" and node.func.attr == "invoke" and target.canonical[0] == "member":
                observed = target.canonical[1][:2] == ("call", ("api", "helper", "CliRunner"))
            if node.func.attr == "resize" and self.adapter == "jsoncpp":
                if (len(node.args) != 1 or not isinstance(node.args[0], ast.Constant)
                        or type(node.args[0].value) is not int or not 0 <= node.args[0].value <= 1000):
                    raise ValueError("JsonCpp resize requires a literal size between zero and 1000")
        elif isinstance(node.func, ast.Name) and self.adapter == "click" and node.func.id in {"str", "int", "len"}:
            target = Value(node.func.id, ("builtin", node.func.id))
            observed = False
        else:
            raise ValueError("Calls must use a supported public API")
        args = [self.render(arg) for arg in node.args]
        keywords = []
        for keyword in node.keywords:
            if self.adapter != "click" or keyword.arg not in KEYWORDS:
                raise ValueError(f"Unsupported keyword: {keyword.arg}")
            if keyword.arg == "callback":
                if not isinstance(keyword.value, ast.Name) or keyword.value.id not in {"str", "int"}:
                    raise ValueError("Callbacks must be str or int")
            keywords.append((keyword.arg, self.render(keyword.value)))
        if len(dict(keywords)) != len(keywords):
            raise ValueError("Duplicate keyword argument")
        arguments = ", ".join([*(arg.code for arg in args), *(f"{key}={value.code}" for key, value in keywords)])
        return Value(f"{target.code}({arguments})",
                     ("call", target.canonical, tuple(arg.canonical for arg in args),
                      tuple(sorted((key, value.canonical) for key, value in keywords))),
                     observed or (target.canonical[0] == "builtin" and any(arg.observed for arg in args)))
