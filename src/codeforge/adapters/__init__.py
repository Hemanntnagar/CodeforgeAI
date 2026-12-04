"""Adapter registration and selection for execution and packaging."""

from .base import BaseAdapter, ExecutionTimeouts, LanguageSpec, TestSummary
from .languages import CppAdapter, GenericAdapter, PythonAdapter, TypeScriptAdapter


_registry: dict[str, type[BaseAdapter]] = {}


def register_adapter(adapter: type[BaseAdapter]) -> None:
    if not issubclass(adapter, BaseAdapter):
        raise TypeError("An adapter must inherit BaseAdapter")
    if adapter.language in _registry:
        raise ValueError(f"Adapter already registered: {adapter.language}")
    _registry[adapter.language] = adapter


def get_adapter(language: str) -> BaseAdapter:
    try:
        return _registry[language]()
    except KeyError as exc:
        raise ValueError(f"Unknown adapter: {language}") from exc


def select_adapter(config, files=()) -> BaseAdapter:
    """Use an explicit override, then language metadata, then tracked files."""
    if config.get("adapter"):
        return get_adapter(config["adapter"])
    language = config.get("language")
    if language in _registry:
        return get_adapter(language)
    files = tuple(files)
    scores = [(get_adapter(name).detection_score(files), name)
              for name in _registry if name != "generic"]
    best = max((score for score, _ in scores), default=(0, 0))
    matches = [name for score, name in scores if score == best]
    return get_adapter(matches[0] if best != (0, 0) and len(matches) == 1 else "generic")


for _adapter in (PythonAdapter, TypeScriptAdapter, CppAdapter, GenericAdapter):
    register_adapter(_adapter)
