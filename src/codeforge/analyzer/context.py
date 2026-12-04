"""Rank committed source, test, and documentation excerpts for a feature."""

import json
import re
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
from functools import cached_property, lru_cache


KINDS = ("source_files", "test_files", "documentation")
STOPWORDS = frozenset("""
    and are can could does for from has have into its more must new only should that
    the their them then these this those use using when where which will with without
""".split())


@dataclass(frozen=True)
class ContextLimits:
    max_files: int = 12
    max_bytes: int = 24_000
    max_symbols: int = 30
    excerpt_lines: int = 80
    max_payload_bytes: int = 48_000

    def __post_init__(self):
        if min(self.max_files, self.max_bytes, self.max_symbols, self.excerpt_lines) < 0:
            raise ValueError("Context limits must be nonnegative")
        if self.max_payload_bytes < 256:
            raise ValueError("Serialized context needs at least 256 bytes for metadata")


def terms(text):
    words = re.sub(r"([A-Z])([A-Z][a-z])", r"\1 \2", text)
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", words)
    return set(re.findall(r"[a-z][a-z0-9]+", words.lower())) - STOPWORDS


class ContextRetrievalEngine:
    def __init__(self, git, report, *, limits=ContextLimits()):
        if report.get("commit", git.commit) != git.commit:
            raise ValueError("Context report and Git reader must use the same commit")
        self.git, self.report, self.limits = git, report, limits
        self._cached_query = lru_cache(maxsize=48)(self._retrieve)

    @cached_property
    def _symbols(self):
        result = defaultdict(list)
        for item in self.report["symbols"]:
            result[item["path"]].append((terms(item["name"]), item))
        return result

    @cached_property
    def _search_index(self):
        index = defaultdict(lambda: defaultdict(set))
        for kind in KINDS:
            for path in self.report[kind]:
                for number, line in enumerate(self.git.read_text(path).splitlines()[:20_000]):
                    for word in terms(line[:2048]):
                        index[word][path].add(number)
        return index

    def for_query(self, query, *, target_files=()):
        keywords = tuple(sorted(terms(query[:8000])))
        targets = tuple(sorted(set(target_files)))
        return deepcopy(self._cached_query(keywords, targets, False))

    def for_feature(self, feature, *, focus=""):
        query = " ".join((feature.title, focus, feature.description,
                          *feature.acceptance_criteria, *feature.edge_cases))
        return self.for_query(query, target_files=feature.target_files)

    def for_discovery_overview(self):
        keywords = tuple(sorted(terms(
            f"{self.report['repository']} readme usage public api core schema value"
        )))
        return deepcopy(self._cached_query(keywords, (), True))

    def _retrieve(self, keywords, targets, overview):
        result = {kind: {} for kind in KINDS}
        result.update(symbols=[], byte_budget_used=0, commit=self.git.commit)
        limits = self.limits
        if not all((limits.max_files, limits.max_bytes, limits.excerpt_lines)):
            return result

        keywords, targets = set(keywords), set(targets)
        matches = defaultdict(lambda: defaultdict(float))
        for word in sorted(keywords):
            hits = self._search_index.get(word, {})
            weight = 1 / (1 + len(hits) ** 0.5)
            for path, lines in hits.items():
                for line in lines:
                    matches[path][line] += weight
        mapping = self.report.get("test_mapping", {})
        readme = None
        if overview:
            readmes = [path for path in self.report["documentation"]
                       if path.rsplit("/", 1)[-1].lower() in {"readme", "readme.md", "readme.rst"}]
            readme = min(readmes, key=lambda path: (path.count("/"), path), default=None)
        options = {}
        for kind in KINDS:
            ranked = []
            for path in self.report[kind]:
                lines = matches.get(path, {})
                number = max(lines, key=lambda line: (lines[line], -line), default=0)
                matching = [(len(item_terms & keywords), item)
                            for item_terms, item in self._symbols.get(path, [])]
                matching = sorted((pair for pair in matching if pair[0]),
                                  key=lambda pair: (-pair[0], not pair[1].get("public"), pair[1]["line"]))
                if matching and (not lines or matching[0][0] >= 2):
                    number = matching[0][1]["line"] - 1
                filename_score = len(terms(path.rsplit("/", 1)[-1]) & keywords)
                score = (10 * (path in targets) + 3 * filename_score
                         + 2 * (matching[0][0] if matching else 0) + 4 * lines.get(number, 0))
                if kind == "test_files" and targets.intersection(mapping.get(path, {})):
                    score += 3
                if path == readme:
                    score += 10
                if score:
                    ranked.append((score, kind, path, number, matching))
            options[kind] = sorted(ranked, key=lambda item: (-item[0], item[2]))

        ranked_options = [(rank, *item) for ranked in options.values()
                          for rank, item in enumerate(ranked)]
        ranked_options.sort(key=lambda item: (item[3] not in targets, item[0], -item[1], item[3]))
        selected = ranked_options[:limits.max_files]

        def fits_payload():
            return len(json.dumps(result, separators=(",", ":"))) <= limits.max_payload_bytes

        symbols = []
        for index, (_, _, kind, path, number, matching) in enumerate(selected):
            lines = self.git.read_text(path).splitlines()
            start = max(0, number - min(7, limits.excerpt_lines // 3))
            remaining = limits.max_bytes - result["byte_budget_used"]
            budget = remaining // (len(selected) - index)
            # Preserve the relevant line when leading context would consume the excerpt.
            if len("\n".join(lines[start:number + 1]).encode()) > budget:
                start = number
            encoded = "\n".join(lines[start:start + limits.excerpt_lines]).encode()
            chunk = encoded[:budget].decode(errors="ignore")
            if not chunk:
                continue
            end = start + len(chunk.split("\n"))
            provenance = self.git.provenance(path)
            blob = self.report.get("indexed_blobs", {}).get(path)
            if blob:
                provenance = {**provenance, "blob": blob}
            result[kind][path] = {"start_line": start + 1, "end_line": end, "content": chunk,
                                  "provenance": provenance}
            size = len(chunk.encode())
            result["byte_budget_used"] += size
            if not fits_payload():
                del result[kind][path]
                result["byte_budget_used"] -= size
                continue
            matched_symbols = sorted(matching, key=lambda pair: not start < pair[1]["line"] <= end)
            symbols.extend({**item, "provenance": provenance} for _, item in
                           matched_symbols[:limits.max_symbols])
        for item in symbols:
            if len(result["symbols"]) == limits.max_symbols:
                break
            result["symbols"].append(item)
            if not fits_payload():
                result["symbols"].pop()
        return result
