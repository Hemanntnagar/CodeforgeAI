"""Retrieve relevant committed excerpts within explicit prompt budgets."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ContextLimits:
    max_files: int = 12
    max_bytes: int = 24_000
    max_symbols: int = 30
    excerpt_lines: int = 80


def terms(text):
    return set(re.findall(r"[a-z][a-z0-9_]{2,}", text.lower()))


class ContextRetrievalEngine:
    def __init__(self, git, report, *, limits=ContextLimits()):
        self.git, self.report, self.limits = git, report, limits

    def for_query(self, query):
        keywords = terms(query)
        result = {"source_files": {}, "test_files": {}, "documentation": {},
                  "symbols": [], "byte_budget_used": 0, "commit": self.git.commit}
        symbols = self.report["symbols"]
        by_file = {}
        for item in symbols:
            by_file.setdefault(item["path"], []).append(item)
        options = []
        for key in ("source_files", "test_files", "documentation"):
            for path in self.report[key]:
                search = path + " " + " ".join(item["name"] for item in by_file.get(path, []))
                options.append((len(terms(search) & keywords), key, path))
        options.sort(key=lambda item: (-item[0], item[2]))
        selected = list(options[:self.limits.max_files])
        for _, key, path in selected:
            text = self.git.read_text(path).splitlines()
            start = 0
            matching = [item for item in by_file.get(path, [])
                        if terms(item["name"]) & keywords]
            if matching:
                start = max(0, matching[0]["line"] - 8)
            encoded = "\n".join(text[start:start + self.limits.excerpt_lines]).encode()
            budget = self.limits.max_bytes - result["byte_budget_used"]
            chunk = encoded[:budget].decode(errors="ignore")
            result[key][path] = {"start_line": start + 1, "content": chunk}
            result["byte_budget_used"] += len(chunk.encode())
            result["symbols"].extend(matching[:max(0, self.limits.max_symbols - len(result["symbols"]))])
            if result["byte_budget_used"] >= self.limits.max_bytes:
                break
        return result

    def for_discovery_overview(self):
        return self.for_query(f"{self.report['repository']} readme usage public api core schema value")
