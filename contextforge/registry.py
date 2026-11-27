"""Plugin Registry with Python entry_points discovery for Parsers, Stages, Exporters, and Optional LLM Providers."""

from __future__ import annotations

from importlib import metadata as importlib_metadata
from typing import Any, Callable, Dict, List, Optional


class PluginRegistry:
    """Extensible central registry enabling zero-core-edit third-party plugins.

    Third-party packages can register via pyproject.toml entry points:
      [project.entry-points."contextforge.parsers"]
      my_parser = "my_pkg.parser:MyParserAdapter"
    """

    def __init__(self) -> None:
        self._parsers: Dict[str, Any] = {}
        self._stages: Dict[str, Callable[..., Any]] = {}
        self._exporters: Dict[str, Callable[..., Any]] = {}
        self._llm_providers: Dict[str, Any] = {}
        self._entry_points_loaded = False

    def register_parser(self, name: str, adapter: Any) -> None:
        self._parsers[name] = adapter

    def register_stage(self, name: str, stage_fn: Callable[..., Any]) -> None:
        self._stages[name] = stage_fn

    def register_exporter(self, name: str, exporter_fn: Callable[..., Any]) -> None:
        self._exporters[name] = exporter_fn

    def register_llm_provider(self, name: str, provider: Any) -> None:
        self._llm_providers[name] = provider

    def get_parser(self, name: str) -> Optional[Any]:
        return self._parsers.get(name)

    def get_stage(self, name: str) -> Optional[Callable[..., Any]]:
        return self._stages.get(name)

    def get_exporter(self, name: str) -> Optional[Callable[..., Any]]:
        return self._exporters.get(name)

    def get_llm_provider(self, name: str) -> Optional[Any]:
        return self._llm_providers.get(name)

    def list_plugins(self) -> Dict[str, List[str]]:
        return {
            "parsers": sorted(self._parsers.keys()),
            "stages": sorted(self._stages.keys()),
            "exporters": sorted(self._exporters.keys()),
            "llm_providers": sorted(self._llm_providers.keys()),
        }

    def discover_entry_points(self) -> int:
        """Discover installed third-party plugins via importlib.metadata.entry_points."""
        if self._entry_points_loaded:
            return 0
        self._entry_points_loaded = True
        loaded = 0
        groups = [
            ("contextforge.parsers", self.register_parser),
            ("contextforge.stages", self.register_stage),
            ("contextforge.exporters", self.register_exporter),
            ("contextforge.llm_providers", self.register_llm_provider),
        ]
        for group, registrar in groups:
            try:
                eps = importlib_metadata.entry_points(group=group)
            except TypeError:
                eps = importlib_metadata.entry_points().get(group, [])  # type: ignore[attr-defined]
            for ep in eps:
                try:
                    obj = ep.load()
                    registrar(ep.name, obj() if isinstance(obj, type) else obj)
                    loaded += 1
                except Exception:
                    continue
        return loaded


default_registry = PluginRegistry()
