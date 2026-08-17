"""Adapter registry. Register a new source here and the pipeline picks it up."""

from __future__ import annotations

from .amazon import AmazonAdapter
from .ashby import AshbyAdapter
from .base import BaseAdapter, to_utc
from .github import GitHubAdapter
from .greenhouse import GreenhouseAdapter
from .lever import LeverAdapter
from .netflix import NetflixAdapter
from .workday import WorkdayAdapter

_REGISTRY: dict[str, type[BaseAdapter]] = {
    GreenhouseAdapter.source: GreenhouseAdapter,
    LeverAdapter.source: LeverAdapter,
    AshbyAdapter.source: AshbyAdapter,
    WorkdayAdapter.source: WorkdayAdapter,
    AmazonAdapter.source: AmazonAdapter,
    NetflixAdapter.source: NetflixAdapter,
    GitHubAdapter.source: GitHubAdapter,
}


def register(adapter_cls: type[BaseAdapter]) -> None:
    _REGISTRY[adapter_cls.source] = adapter_cls


def get_adapter(source: str) -> BaseAdapter | None:
    cls = _REGISTRY.get(source)
    return cls() if cls else None


def available_sources() -> list[str]:
    return sorted(_REGISTRY)


__all__ = [
    "AmazonAdapter",
    "AshbyAdapter",
    "BaseAdapter",
    "GitHubAdapter",
    "GreenhouseAdapter",
    "LeverAdapter",
    "NetflixAdapter",
    "WorkdayAdapter",
    "available_sources",
    "get_adapter",
    "register",
    "to_utc",
]
