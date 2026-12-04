"""Build cross-file indexes from committed paths and parsed declarations."""

import json
import posixpath
import re
import tomllib
from pathlib import PurePosixPath


def package_exports(manifests, read_text):
    """Index exact workspace package exports, including tracked source conditions."""
    def targets(value):
        if isinstance(value, str):
            if value.startswith("./"):
                yield value
        elif isinstance(value, dict):
            for child in value.values():
                yield from targets(child)
        elif isinstance(value, list):
            for child in value:
                yield from targets(child)

    modules = {}
    for path in manifests:
        if PurePosixPath(path).name != "package.json":
            continue
        try:
            package = json.loads(read_text(path))
            name = package.get("name")
            exports = package.get("exports")
            if not isinstance(name, str) or not name:
                continue
            if not isinstance(exports, dict) or not any(key.startswith(".") for key in exports):
                exports = {".": exports or [package.get(key) for key in ("types", "module", "main")]}
            for subpath, value in exports.items():
                if subpath == "." or (subpath.startswith("./") and "*" not in subpath):
                    module = name if subpath == "." else name + subpath[1:]
                    modules.setdefault(module, []).extend(
                        posixpath.join(posixpath.dirname(path), target) for target in targets(value)
                    )
        except (ValueError, AttributeError, RecursionError):
            continue
    return modules


def typescript_candidates(stem):
    stem = re.sub(r"\.(?:js|mjs|cjs|jsx)$", "", stem)
    return [stem] + [prefix + suffix for prefix in (stem, stem + "/index")
                     for suffix in (".ts", ".tsx", ".mts", ".cts", ".d.ts")]


def resolve_dependencies(language, path, imports, files, source_root, packages):
    """Annotate imports with tracked local targets when statically resolvable."""
    parent = posixpath.dirname(path)
    python_root = posixpath.dirname(source_root.rstrip("/"))
    for item in imports:
        module = item.get("module")
        if language == "python":
            base = parent if item.get("level") else python_root
            for _ in range(max(0, item.get("level", 0) - 1)):
                base = posixpath.dirname(base)
            modules = [module] if module else item.get("names", [])
            if module:
                modules += [f"{module}.{name}" for name in item.get("names", [])]
            bases = (base,) if item.get("level") else (base, source_root, "")
            stems = [posixpath.join(root, name.replace(".", "/")) for root in bases for name in modules]
            if item.get("level") and not module:
                stems.append(base)
            candidates = [name for stem in stems for name in (stem + ".py", stem + "/__init__.py")]
        elif language == "typescript" and module:
            stems = [posixpath.join(parent, module)] if module.startswith(".") else packages.get(module, ())
            candidates = [candidate for stem in stems for candidate in typescript_candidates(stem)]
        elif language == "cpp" and module:
            candidates = [posixpath.join(directory, module) for directory in
                          (parent, "include", source_root, "")]
        else:
            candidates = []
        targets = dict.fromkeys(posixpath.normpath(name) for name in candidates)
        yield {**item, "targets": [name for name in targets if name in files]}


def test_links(tests, sources, dependencies, parsed):
    sources = set(sources)
    source_names = {}
    public_names = {}
    for path in sources:
        source_names.setdefault(PurePosixPath(path).stem, set()).add(path)
        for symbol in parsed[path].symbols:
            if symbol.public and len(symbol.name) >= 4:
                public_names.setdefault(symbol.name, set()).add(path)

    mapping = {}
    for test in tests:
        links = {}
        for item in dependencies.get(test, []):
            for target in item["targets"]:
                if target in sources:
                    links.setdefault(target, set()).add("import/include")
        if test.endswith((".h", ".hpp", ".cc", ".cpp", ".cxx")):
            # A test that includes an umbrella header also depends on the
            # local public headers reached via that header.
            pending = list(links)
            while pending:
                for item in dependencies.get(pending.pop(), []):
                    for target in item["targets"]:
                        if target in sources and target.startswith("include/") and target not in links:
                            links[target] = {"transitive include"}
                            pending.append(target)
        stem = PurePosixPath(test).stem
        stem = re.sub(r"^test_|[._-](?:test|specs?)$", "", stem)
        matches = source_names.get(stem, ())
        parent = PurePosixPath(test).parent
        if parent.name in {"tests", "__tests__"}:
            parent = parent.parent
        for path in matches:
            if PurePosixPath(path).parent == parent or (test.endswith(".py") and len(matches) == 1):
                links.setdefault(path, set()).add("matching filename")
        for symbol in parsed[test].symbols:
            if re.match(r"test_", symbol.name):
                for token in symbol.name.split("_")[1:]:
                    matches = public_names.get(token, ())
                    if len(matches) == 1:
                        links.setdefault(next(iter(matches)), set()).add("test name mentions API")
        mapping[test] = {path: sorted(reasons) for path, reasons in sorted(links.items())}
    return mapping


def documentation_index(paths, read_text):
    entries = []
    for path in paths:
        text = read_text(path)
        lines = text.splitlines()
        headings = []
        fenced = False
        for index, line in enumerate(lines):
            if line.lstrip().startswith(("```", "~~~")):
                fenced = not fenced
            if fenced:
                continue
            match = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", line)
            if match:
                headings.append({"line": index + 1, "title": match[1][:240]})
            elif line.strip() and index + 1 < len(lines) and re.fullmatch(
                r"\s*(?:={3,}|-{3,})\s*", lines[index + 1]
            ):
                headings.append({"line": index + 1, "title": line.strip()[:240]})
        entries.append({"path": path, "line_count": len(lines), "headings": headings[:100]})
    return entries


MANIFESTS = {
    "pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "pipfile", "pipfile.lock",
    "uv.lock", "poetry.lock", "pdm.lock", "package.json", "package-lock.json", "npm-shrinkwrap.json",
    "yarn.lock", "pnpm-lock.yaml", "pnpm-workspace.yaml", "nub-lock.yaml", "bun.lock", "bun.lockb",
    "tsconfig.json", "cmakelists.txt", "cmakepresets.json", "meson.build", "makefile",
    "build.bazel", "workspace", "workspace.bazel", "module.bazel", "conanfile.py", "conanfile.txt",
    "vcpkg.json",
}


def build_index(manifests, read_text, config):
    systems, managers, declarations = {}, {}, {}

    def record(index, name, path):
        index.setdefault(name, set()).add(path)

    detections = {
        "cmakelists.txt": ("CMake", None), "cmakepresets.json": ("CMake", None),
        "meson.build": ("Meson", None), "makefile": ("Make", None),
        "build.bazel": ("Bazel", None), "module.bazel": ("Bazel", None),
        "workspace.bazel": ("Bazel", None), "workspace": ("Bazel", None),
        "setup.py": ("setuptools", None), "setup.cfg": ("setuptools", None),
        "requirements.txt": (None, "pip"), "pipfile": (None, "pipenv"),
        "pipfile.lock": (None, "pipenv"), "uv.lock": (None, "uv"),
        "poetry.lock": (None, "poetry"), "pdm.lock": (None, "pdm"),
        "package-lock.json": (None, "npm"), "npm-shrinkwrap.json": (None, "npm"),
        "yarn.lock": (None, "yarn"), "pnpm-lock.yaml": (None, "pnpm"),
        "pnpm-workspace.yaml": (None, "pnpm"), "nub-lock.yaml": (None, "nub"),
        "bun.lock": (None, "bun"), "bun.lockb": (None, "bun"),
        "conanfile.txt": (None, "conan"), "conanfile.py": (None, "conan"),
        "vcpkg.json": (None, "vcpkg"), "tsconfig.json": ("TypeScript project", None),
    }
    for path in manifests:
        name = PurePosixPath(path).name.lower()
        system, manager = detections.get(name, (None, None))
        if name == "pyproject.toml":
            try:
                manifest = tomllib.loads(read_text(path))
                backend = manifest.get("build-system", {}).get("build-backend")
                system = backend if isinstance(backend, str) else "pyproject"
            except (ValueError, AttributeError):
                system = "pyproject"
        if name == "package.json":
            try:
                manifest = json.loads(read_text(path))
                declared = manifest.get("packageManager")
                if isinstance(declared, str) and declared:
                    declarations[path] = declared
                    manager = declared.split("@", 1)[0]
                if isinstance(manifest.get("scripts"), dict) and "build" in manifest["scripts"]:
                    system = "package.json build script"
            except (ValueError, AttributeError, RecursionError):
                pass
        if system:
            record(systems, system, path)
        if manager:
            record(managers, manager, path)
    return {
        "manifests": manifests,
        "build_tools": {name: sorted(paths) for name, paths in systems.items()},
        "package_managers": {name: sorted(paths) for name, paths in managers.items()},
        "declared_package_managers": declarations,
        **{key: config.get(key) for key in ("install_command", "build_command", "test_command")},
    }
