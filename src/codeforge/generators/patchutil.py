"""Build unified Git diffs from pinned source blobs and structured edits."""

from difflib import unified_diff
from pathlib import PurePosixPath


def files_to_patch(git, files):
    patches = []
    seen = set()
    for rewrite in files:
        path = PurePosixPath(rewrite.path)
        if (path.is_absolute() or ".." in path.parts or ".git" in path.parts
                or str(path) != rewrite.path or any(char in rewrite.path for char in "\n\r\t\\")):
            raise ValueError(f"Unsafe repository path: {rewrite.path!r}")
        if path in seen:
            raise ValueError(f"Duplicate rewrite: {path}")
        seen.add(path)
        original = git.read_text(rewrite.path)
        if not original.endswith("\n"):
            raise ValueError(f"Source file requires a final newline: {path}")
        patches.extend(unified_diff(
            original.splitlines(keepends=True),
            (rewrite.content.rstrip("\n") + "\n").splitlines(keepends=True),
            fromfile=f"a/{path}", tofile=f"b/{path}",
        ))
    return "".join(patches)
