"""Apply scoped candidate changes in a disposable, hook-free Git checkout."""

from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
import tempfile

from codeforge.generators.artifacts import apply_edits, rewrites
from codeforge.generators.patchutil import files_to_patch

SOURCE_ROOTS = {
    "click": ("src/click/",),
    "zod": ("packages/zod/src/",),
    "jsoncpp": ("src/lib_json/", "include/json/"),
}
EXTENSIONS = {"click": {".py"}, "zod": {".ts"}, "jsoncpp": {".cpp", ".h", ".inl"}}
PROTECTED = re.compile(r"(?:^|[./_-])(?:tests?|spec|fixtures?|snapshots?|verifiers?|rewards?|"
                       r"benchmarks?|scripts?|build)(?:$|[./_-])", re.I)


def check_scope(analyzer, paths):
    repo = analyzer.repository
    if not paths or len(paths) != len(set(paths)):
        raise ValueError("The specification working set must be nonempty and contain unique paths")
    for path in paths:
        if (not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", path)
                or any(part.startswith(".") for part in path.split("/"))
                or not path.startswith(SOURCE_ROOTS[repo])
                or Path(path).suffix not in EXTENSIONS[repo]
                or PROTECTED.search(path) or path not in analyzer.files):
            raise ValueError(f"Path is not an approved tracked production source file: {path!r}")


class Checkout:
    def __init__(self, path):
        self.path = path
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_TERMINAL_PROMPT="0", LC_ALL="C")

    def git(self, *args, input=None):
        result = subprocess.run(
            ["git", "--no-replace-objects", "-c", "core.hooksPath=" + os.devnull,
             "-c", "core.autocrlf=false", "-c", "core.quotePath=true",
             "-C", str(self.path), *args],
            input=input, capture_output=True, env=self.env, timeout=120,
        )
        if result.returncode:
            raise ValueError(f"git {args[0]} failed: {result.stderr.decode(errors='replace')[-2000:]}")
        return result.stdout

    def read_text(self, path):
        return self.git("show", f"HEAD:{path}").decode("utf-8")

    def changes(self):
        data = self.git("diff", "--cached", "--name-status", "--no-renames", "-z").decode()
        fields = data.rstrip("\0").split("\0") if data else []
        return dict((path, status) for status, path in zip(fields[::2], fields[1::2]))

    def check_patch(self, patch, *, reverse=False):
        args = ["apply", "--check", "--index", "--whitespace=error"]
        if reverse:
            args.append("--reverse")
        self.git(*args, input=patch)

    def apply_candidate(self, edits, original):
        if self.git("status", "--porcelain", "--untracked-files=all"):
            raise ValueError("The isolated checkout must start clean")
        modified = apply_edits(edits, original)
        changed = {path for path in modified if modified[path] != original[path]}
        proposed = files_to_patch(self, rewrites(original, modified)).encode()
        if not changed or not proposed:
            raise ValueError("Candidate has no effective source changes")
        if b"\x00" in proposed:
            raise ValueError("NUL and binary edits are outside source patch scope")
        if len(proposed) > 200_000 or len(proposed.splitlines()) > 1200:
            raise ValueError("Candidate exceeds the focused patch size limit")
        self.check_patch(proposed)
        self.git("apply", "--index", "--whitespace=error", input=proposed)
        if self.git("diff", "--cached", "--summary"):
            raise ValueError("File additions, removals, renames and mode changes are forbidden")
        if self.changes() != dict.fromkeys(changed, "M"):
            raise ValueError("Candidate changes must be in-place edits to approved source files")

        patch = self.git("diff", "--cached", "--no-ext-diff", "--no-textconv",
                         "--no-renames", "--full-index", "--src-prefix=a/", "--dst-prefix=b/")
        self.git("diff", "--cached", "--check")
        self.check_patch(patch, reverse=True)
        stats = self.git("diff", "--cached", "--numstat", "--no-renames", "-z")
        details = []
        for record in stats.decode().rstrip("\0").split("\0"):
            added, removed, path = record.split("\t")
            if not added.isdecimal() or not removed.isdecimal():
                raise ValueError("Binary patch rejected")
            content = self.git("show", f":{path}")
            if content != (modified[path].rstrip("\n") + "\n").encode():
                raise ValueError(f"Patched content differs from the structured edit in {path}")
            if path.endswith(".py"):
                compile(content, path, "exec")
            details.append({"path": path, "status": "modified", "added_lines": int(added),
                            "removed_lines": int(removed)})
        return patch, details


@contextmanager
def isolated_checkout(source, commit):
    if not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", commit):
        raise ValueError("An exact pinned Git commit is required")
    with tempfile.TemporaryDirectory(prefix="codeforge-reference-") as scratch:
        checkout = Checkout(Path(scratch))
        object_format = "sha256" if len(commit) == 64 else "sha1"
        checkout.git("init", "--quiet", "--template=", f"--object-format={object_format}")
        checkout.git("-c", "protocol.file.allow=always", "fetch", "--quiet", "--no-tags",
                     "--depth=1", str(source), commit)
        checkout.git("checkout", "--quiet", "--detach", commit)
        if checkout.git("rev-parse", "HEAD").decode().strip() != commit:
            raise ValueError("Isolated checkout does not match the specification commit")
        yield checkout
