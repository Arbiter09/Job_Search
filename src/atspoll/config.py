"""Config loading: packaged defaults deep-merged with the user's YAML."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from .textutil import compile_patterns

DEFAULT_CONFIG_NAMES = ("config.yaml", "config.yml")


def _load_defaults() -> dict[str, Any]:
    text = resources.files("atspoll").joinpath("defaults.yaml").read_text("utf-8")
    return yaml.safe_load(text) or {}


def deep_merge(base: dict, override: dict) -> dict:
    """Dicts merge key by key. Lists and scalars replace wholesale."""
    out = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def find_config(explicit: str | Path | None = None) -> Path | None:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"config file not found: {path}")
        return path
    for name in DEFAULT_CONFIG_NAMES:
        candidate = Path.cwd() / name
        if candidate.exists():
            return candidate
    return None


@dataclass
class Config:
    data: dict[str, Any]
    path: Path | None = None

    @classmethod
    def load(cls, path: str | Path | None = None) -> Config:
        found = find_config(path)
        user = {}
        if found:
            user = yaml.safe_load(found.read_text("utf-8")) or {}
        return cls(deep_merge(_load_defaults(), user), found)

    @property
    def root(self) -> Path:
        return self.path.parent if self.path else Path.cwd()

    def section(self, name: str) -> dict[str, Any]:
        value = self.data.get(name) or {}
        return value if isinstance(value, dict) else {}

    def resolve_path(self, value: str | Path) -> Path:
        p = Path(value).expanduser()
        return p if p.is_absolute() else (self.root / p)

    # -- runtime ---------------------------------------------------------

    @property
    def db_path(self) -> Path:
        return self.resolve_path(self.section("runtime").get("db_path", "atspoll.db"))

    @property
    def cache_dir(self) -> Path:
        return self.resolve_path(self.section("runtime").get("cache_dir", ".cache/atspoll"))

    @property
    def cache_ttl(self) -> int:
        return int(self.section("runtime").get("cache_ttl_seconds", 3600))

    @property
    def default_days(self) -> int:
        return int(self.section("runtime").get("default_days", 14))

    @property
    def new_window_hours(self) -> int:
        return int(self.section("runtime").get("new_window_hours", 24))

    # -- sources ---------------------------------------------------------

    @property
    def companies(self) -> dict[str, list[str]]:
        raw = self.section("companies")
        out: dict[str, list[str]] = {}
        for source, slugs in raw.items():
            cleaned = [str(s).strip() for s in (slugs or []) if s and str(s).strip()]
            out[str(source)] = sorted(dict.fromkeys(cleaned))
        return out

    # -- classifier ------------------------------------------------------

    @property
    def graduation_date(self) -> tuple[int, int] | None:
        raw = self.section("graduation").get("date")
        if not raw:
            return None
        if isinstance(raw, date):
            return raw.year, raw.month
        text = str(raw).strip()
        m = re.match(r"^(\d{4})[-/](\d{1,2})", text)
        if not m:
            raise ValueError(f"graduation.date must look like YYYY-MM, got {raw!r}")
        return int(m.group(1)), int(m.group(2))

    @cached_property
    def title_patterns(self) -> dict[str, list[re.Pattern[str]]]:
        titles = self.section("titles")
        return {key: compile_patterns(titles.get(key, [])) for key in (
            "exclude", "exclude_functions",
            "tier_1_explicit", "tier_2_adjacent", "tier_3_untitled",
            "stretch_markers", "level_markers", "tier_4_stretch",
        )}

    @cached_property
    def sponsorship_patterns(self) -> dict[str, list[re.Pattern[str]]]:
        sp = self.section("sponsorship")
        return {
            "negative": compile_patterns(sp.get("negative", [])),
            "positive": compile_patterns(sp.get("positive", [])),
            "clearance": compile_patterns(sp.get("clearance", [])),
            "itar": compile_patterns(sp.get("itar", [])),
        }

    @cached_property
    def region_patterns(self) -> dict[str, list[re.Pattern[str]]]:
        section = self.section("region")
        return {
            "us": compile_patterns(section.get("us", [])),
            "non_us": compile_patterns(section.get("non_us", [])),
        }

    @cached_property
    def yoe_pattern(self) -> re.Pattern[str]:
        from .textutil import phrase_to_regex

        section = self.section("years_of_experience")
        return phrase_to_regex(section.get("pattern", r"re:(\d{1,2})\+?\s*years?"))

    def dump(self) -> str:
        return yaml.safe_dump(self.data, sort_keys=False, allow_unicode=True)
