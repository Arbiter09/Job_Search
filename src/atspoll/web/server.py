"""Local triage UI. Polling stays on the CLI; this page is for reading and deciding."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from ..classify import make_classifier
from ..config import Config
from ..models import AppStatus, GradWindow, Region, Sponsorship, Tier
from ..people import people_search_urls
from ..pipeline import poll as poll_boards
from ..render import age_days, structural_gate_label
from ..store import Store

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

DEFAULT_VERDICTS = [str(Sponsorship.YES), str(Sponsorship.SILENT)]
DEFAULT_TIERS = [
    str(Tier.TIER_1_EXPLICIT),
    str(Tier.TIER_2_ADJACENT),
    str(Tier.TIER_3_UNTITLED),
]
DEFAULT_DAYS = 7
DEFAULT_SORT = "newest"
TRACKER_STATUSES = [
    str(AppStatus.APPLIED),
    str(AppStatus.SCREENING),
    str(AppStatus.REJECTED),
    str(AppStatus.OFFER),
]
TRACKER_SORT = "applied"

TIER_SHORT = {
    "TIER_1_EXPLICIT": "T1",
    "TIER_2_ADJACENT": "T2",
    "TIER_3_UNTITLED": "T3",
    "TIER_4_STRETCH": "T4",
    "UNCLASSIFIED": "--",
}
TIER_HINT = {
    "TIER_1_EXPLICIT": "new grad / I / associate",
    "TIER_2_ADJACENT": "adjacent / founding",
    "TIER_3_UNTITLED": "untitled SWE",
    "TIER_4_STRETCH": "II / stretch",
}
GRAD_SHORT = {
    "INSIDE": "in",
    "NONE_STATED": "—",
    "OUTSIDE": "out",
}
STATUS_LABEL = {
    "not_applied": "not applied",
    "applied": "applied",
    "screening": "screening",
    "rejected": "rejected",
    "offer": "offer",
}
CANONICAL_QS = urlencode([
    ("verdict", v) for v in DEFAULT_VERDICTS
] + [
    ("tier", t) for t in DEFAULT_TIERS
] + [
    ("days", DEFAULT_DAYS),
    ("sort", DEFAULT_SORT),
], doseq=False)
TRACKER_QS = urlencode([
    ("tab", "tracker"),
    ("sort", TRACKER_SORT),
] + [("status", s) for s in TRACKER_STATUSES], doseq=False)


def create_app(config: Config) -> FastAPI:
    app = FastAPI(title="atspoll", docs_url=None, redoc_url=None)
    app.state.config = config

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        if not request.query_params:
            return RedirectResponse(f"/?{CANONICAL_QS}", status_code=302)
        filters = _filters(request)
        with Store(config.db_path) as store:
            rows = [_decorate(r) for r in store.query(
                **filters["query"], new_window_hours=config.new_window_hours)]
            summary = store.summary(new_window_hours=config.new_window_hours)
            companies = store.companies_seen()
        return TEMPLATES.TemplateResponse(request, "index.html", {
            "rows": rows,
            "shown": len(rows),
            "summary": _display_summary(summary),
            "companies": companies,
            "filters": filters["ui"],
            "tab": filters["ui"]["tab"],
            "query_string": str(request.query_params),
            "tier_short": TIER_SHORT,
            "tier_hint": TIER_HINT,
            "grad_short": GRAD_SHORT,
            "status_label": STATUS_LABEL,
            "all_verdicts": [str(v) for v in Sponsorship],
            "all_tiers": [str(t) for t in Tier if t != Tier.NOT_EARLY_CAREER],
            "all_grads": [str(g) for g in GradWindow],
            "all_statuses": [str(s) for s in AppStatus],
            "tracker_statuses": TRACKER_STATUSES,
            "canonical_qs": CANONICAL_QS,
            "tracker_qs": TRACKER_QS,
        })

    @app.get("/tracker")
    def tracker():
        return RedirectResponse(f"/?{TRACKER_QS}", status_code=302)

    @app.post("/postings/{key:path}/status")
    def set_status(key: str, status: str = Form(...), next: str = Form("")):
        if status not in {str(s) for s in AppStatus}:
            return RedirectResponse(_safe_next(next), status_code=303)
        with Store(config.db_path) as store:
            store.set_status(key, status)
        return RedirectResponse(_safe_next(next), status_code=303)

    @app.post("/postings/{key:path}/dismiss")
    def dismiss(key: str, next: str = Form(""), undo: str = Form("")):
        with Store(config.db_path) as store:
            store.set_dismissed(key, dismissed=not undo)
        return RedirectResponse(_safe_next(next), status_code=303)

    @app.post("/poll")
    async def poll_now(next: str = Form("")):
        with Store(config.db_path) as store:
            await poll_boards(config, store, classifier=make_classifier(config))
        return RedirectResponse(_safe_next(next), status_code=303)

    return app


def app_from_cwd() -> FastAPI:
    """Factory for `uvicorn --reload`. Reloads config.yaml from the working dir."""
    return create_app(Config.load())


def serve(config: Config, host: str = "127.0.0.1", port: int = 8765,
          reload: bool = False) -> None:
    import uvicorn

    if reload:
        uvicorn.run("atspoll.web.server:app_from_cwd", factory=True,
                    host=host, port=port, reload=True)
        return
    uvicorn.run(create_app(config), host=host, port=port, reload=False)


def _display_summary(summary: dict[str, Any]) -> dict[str, Any]:
    data = dict(summary)
    raw = data.get("last_run_at")
    data["last_run_display"] = _fmt_run(raw) if raw else ""
    return data


def _fmt_run(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%b %d %H:%M UTC")
    except ValueError:
        return iso


def _safe_next(next_url: str) -> str:
    if next_url.startswith("/?") or next_url in {"/", "/tracker"}:
        return next_url
    return f"/?{CANONICAL_QS}"


def _multi(request: Request, name: str) -> list[str]:
    values = [v for v in request.query_params.getlist(name) if v]
    if len(values) == 1 and "," in values[0]:
        return [p.strip() for p in values[0].split(",") if p.strip()]
    return values


def _filters(request: Request) -> dict[str, Any]:
    tab = request.query_params.get("tab") if request.query_params.get("tab") == "tracker" else "inbox"
    tracker = tab == "tracker"
    all_verdicts = [str(v) for v in Sponsorship]
    all_tiers = [str(t) for t in Tier if t != Tier.NOT_EARLY_CAREER]
    verdicts = _multi(request, "verdict") or (
        all_verdicts if tracker else list(DEFAULT_VERDICTS))
    tiers = _multi(request, "tier") or (
        all_tiers if tracker else list(DEFAULT_TIERS))
    companies = _multi(request, "company")
    grads = _multi(request, "grad")
    statuses = _multi(request, "status") or (
        list(TRACKER_STATUSES) if tracker else [str(AppStatus.NOT_APPLIED)])
    days_raw = request.query_params.get("days")
    if tracker:
        days = None if days_raw in (None, "", "0") else int(days_raw)
    else:
        days = DEFAULT_DAYS if days_raw in (None, "") else int(days_raw)
    sort = request.query_params.get("sort") or (
        TRACKER_SORT if tracker else DEFAULT_SORT)
    search = request.query_params.get("q") or request.query_params.get("search")
    only_new = request.query_params.get("new") in {"1", "true", "on"}
    include_dismissed = request.query_params.get("dismissed") in {"1", "true", "on"} or tracker
    all_regions = request.query_params.get("all_regions") in {"1", "true", "on"}
    regions = () if all_regions else (
        _multi(request, "region") or [str(Region.US), str(Region.UNKNOWN)])
    return {
        "query": {
            "days": days,
            "verdicts": verdicts,
            "tiers": tiers,
            "companies": companies or None,
            "grad_windows": grads or None,
            "statuses": statuses,
            "regions": regions,
            "search": search or None,
            "only_new": only_new,
            "include_dismissed": include_dismissed,
            "live_only": not tracker,
            "sort": sort,
        },
        "ui": {
            "tab": tab,
            "verdicts": verdicts,
            "tiers": tiers,
            "companies": companies,
            "grads": grads,
            "statuses": statuses,
            "days": days if days is not None else "",
            "sort": sort,
            "q": search or "",
            "new": only_new,
            "dismissed": include_dismissed,
            "regions": list(regions) if regions else [str(r) for r in Region],
            "all_regions": all_regions,
        },
    }


def _decorate(row) -> dict[str, Any]:
    data = dict(row)
    try:
        evidence = json.loads(data.get("matched_evidence") or "[]")
    except ValueError:
        evidence = []
    data["evidence"] = evidence
    data["sponsor_evidence"] = [
        e for e in evidence if e.get("kind") in (
            "sponsorship_no", "sponsorship_yes", "clearance", "itar")
    ]
    data["gate_label"] = structural_gate_label(data)
    data["yoe_evidence"] = [e for e in evidence if e.get("kind") == "yoe"]
    data["grad_evidence"] = [e for e in evidence if e.get("kind") == "grad"]
    data["age_days"] = age_days(data["posted_at"])
    data["is_new"] = bool(data.get("is_new"))
    data["yoe_conflict"] = bool(data.get("yoe_conflict"))
    posted = data.get("posted_at") or ""
    try:
        dt = datetime.fromisoformat(posted)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        data["posted_short"] = dt.astimezone(timezone.utc).strftime("%Y-%m-%d")
    except ValueError:
        data["posted_short"] = posted
    applied = data.get("applied_at") or ""
    if applied:
        try:
            dt = datetime.fromisoformat(applied)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            data["applied_short"] = dt.astimezone(timezone.utc).strftime("%Y-%m-%d")
        except ValueError:
            data["applied_short"] = applied
    else:
        data["applied_short"] = ""
    searches = people_search_urls(
        company=data.get("company_name") or data.get("company"),
        title=data.get("title"),
        location=data.get("location"),
        department=data.get("department"),
        early_career_tag=data.get("early_career_tag"),
    )
    data["linkedin_search"] = searches["linkedin"]
    data["google_search"] = searches["google"]
    return data
