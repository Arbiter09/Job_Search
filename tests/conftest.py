from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from atspoll.config import Config
from atspoll.models import Posting

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def config() -> Config:
    return Config.load(FIXTURES / "config.test.yaml")


@pytest.fixture
def store(tmp_path):
    from atspoll.store import Store

    with Store(tmp_path / "test.db") as s:
        yield s


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text("utf-8"))


def make_posting(
    title: str = "Software Engineer I",
    body: str = "",
    *,
    company: str = "acme",
    source: str = "greenhouse",
    job_id: str = "1",
    days_old: float = 1.0,
    location: str = "San Francisco, CA",
    **kwargs,
) -> Posting:
    return Posting(
        company=company,
        source=source,
        job_id=job_id,
        title=title,
        location=location,
        url=f"https://example.com/{job_id}",
        posted_at=datetime.now(timezone.utc) - timedelta(days=days_old),
        description_text=body,
        **kwargs,
    )
