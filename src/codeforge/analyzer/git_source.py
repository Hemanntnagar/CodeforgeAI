"""Read from an immutable Git revision."""

import subprocess
from functools import lru_cache


class GitSource:
    def __init__(self, path, commit):
        self.path = path
        self.commit = commit

    def git(self, *args):
        return subprocess.check_output(
            ["git", "--no-optional-locks", "--no-replace-objects", "-C", str(self.path), *args],
            text=True, errors="replace", timeout=60,
        ).rstrip("\n")

    @lru_cache(maxsize=256)
    def read_text(self, path):
        # Preserve final newlines so the blob can be converted to a Git patch.
        return subprocess.check_output(
            ["git", "--no-optional-locks", "--no-replace-objects", "-C", str(self.path), "show",
             f"{self.commit}:{path}"], text=True, errors="replace", timeout=60,
        )

    def provenance(self, path):
        return {"commit": self.commit, "path": path, "content_source": "git"}
