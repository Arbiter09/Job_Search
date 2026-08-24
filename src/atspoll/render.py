"""Terminal and CSV output."""

from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from rich.console import Console
from rich.table import Table
from rich.text import Text

def structural_gate_label(row) -> str | None:
    """Short label for citizenship / clearance / ITAR gates. None if not gated."""
    if not row["clearance_gated"]:
        return None
    try:
        kinds = {i.get("kind") for i in json.loads(row["matched_evidence"] or "[]")}
    except ValueError:
        kinds = set()
    if "itar" in kinds:
        return "NO itar"
    if "clearance" in kinds:
        return "NO clr"
    return "NO gate"


VERDICT_STYLE = {
    "YES": "bold green",
    "SILENT": "yellow",
    "CONFLICTED": "magenta",
    "NO": "red",
}
TIER_STYLE = {
    "TIER_1_EXPLICIT": "bold cyan",
    "TIER_2_ADJACENT": "cyan",
    "TIER_3_UNTITLED": "white",
    "TIER_4_STRETCH": "dim white",
}
TIER_SHORT = {
    "TIER_1_EXPLICIT": "T1",
    "TIER_2_ADJACENT": "T2",
    "TIER_3_UNTITLED": "T3",
    "TIER_4_STRETCH": "T4",
    "UNCLASSIFIED": "--",
}
GRAD_SHORT = {"INSIDE": "in", "OUTSIDE": "OUT", "NONE_STATED": "-"}

CSV_FIELDS = [
    "new", "posted_at", "age_days", "company", "slug", "source", "title", "tier",
    "sponsorship", "grad_window", "stated_yoe", "location", "status", "url",
    "recruiter", "hiring_manager", "clearance_gated", "key", "evidence",
]


def age_days(posted_at: str) -> float:
    try:
        dt = datetime.fromisoformat(posted_at)
    except ValueError:
        return float("nan")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0


def _company(row: sqlite3.Row) -> str:
    keys = row.keys() if hasattr(row, "keys") else row
    if "company_name" in keys and row["company_name"]:
        return row["company_name"]
    return row["company"]


def _evidence_text(raw: str | None, kinds: Sequence[str] | None = None) -> str:
    try:
        items = json.loads(raw or "[]")
    except ValueError:
        return ""
    if kinds:
        items = [i for i in items if i.get("kind") in kinds]
    return " | ".join(f"[{i.get('kind')}] {i.get('snippet', '')}" for i in items)


def render_table(rows: Sequence[sqlite3.Row], console: Console, *,
                 title: str | None = None, show_evidence: bool = False) -> None:
    table = Table(title=title, header_style="bold", expand=False,
                  row_styles=["", "on grey11"], pad_edge=False)
    # One line per posting: this view is scanned, not read. Optional columns drop
    # out on narrow terminals so the fixed-width ones never collapse to ellipses.
    width = console.width
    show_location = width >= 110
    show_grad = width >= 92
    n_cols = 6 + 2 * show_grad + show_location
    fixed = 35 + 7 * show_grad + 24 * show_location
    title_width = max(24, min(52, width - fixed - (3 * n_cols + 1)))

    table.add_column("", width=3)                       # new marker
    table.add_column("Age", justify="right", width=4)
    table.add_column("Company", style="bold", max_width=16, no_wrap=True,
                     overflow="ellipsis")
    table.add_column("Title", width=title_width, no_wrap=True, overflow="ellipsis")
    table.add_column("Tier", width=4)
    table.add_column("Sponsor", width=8)
    if show_grad:
        table.add_column("Grad", width=4)
        table.add_column("YOE", justify="right", width=3)
    if show_location:
        table.add_column("Location", max_width=24, style="dim", no_wrap=True,
                         overflow="ellipsis")

    for row in rows:
        verdict = row["sponsorship_verdict"] or "SILENT"
        tier = row["early_career_tag"] or "UNCLASSIFIED"
        is_new = bool(row["is_new"]) if "is_new" in row.keys() else False
        days = age_days(row["posted_at"])
        title_text = Text(row["title"] or "", style=TIER_STYLE.get(tier, ""))
        if row["url"]:
            title_text.stylize(f"link {row['url']}")
        verdict_text = Text(verdict, style=VERDICT_STYLE.get(verdict, ""))
        gate = structural_gate_label(row)
        if gate:
            verdict_text = Text(gate, style="red")
        cells = [
            Text("NEW", style="bold black on bright_yellow") if is_new else "",
            f"{days:.0f}d" if days == days else "?",
            _company(row),
            title_text,
            Text(TIER_SHORT.get(tier, "?"), style=TIER_STYLE.get(tier, "")),
            verdict_text,
        ]
        if show_grad:
            cells.append(Text(GRAD_SHORT.get(row["grad_window"] or "NONE_STATED", "-"),
                              style="red" if row["grad_window"] == "OUTSIDE" else ""))
            yoe = "" if row["stated_yoe"] is None else str(row["stated_yoe"])
            conflict = bool(row["yoe_conflict"]) if "yoe_conflict" in row.keys() else False
            cells.append(Text(yoe, style="bold red") if conflict else yoe)
        if show_location:
            cells.append(row["location"] or "")
        table.add_row(*cells)

        if show_evidence:
            evidence = _evidence_text(row["matched_evidence"],
                                      ["sponsorship_no", "sponsorship_yes",
                                       "clearance", "itar"])
            if evidence:
                filler = [""] * (len(cells) - 4)
                table.add_row("", "", "", Text(evidence, style="dim italic"), *filler)

    console.print(table)


def write_csv(rows: Sequence[sqlite3.Row], path: str | Path) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                "new": int(bool(row["is_new"])) if "is_new" in row.keys() else 0,
                "posted_at": row["posted_at"],
                "age_days": round(age_days(row["posted_at"]), 1),
                "company": _company(row),
                "slug": row["company"],
                "source": row["source"],
                "title": row["title"],
                "tier": row["early_career_tag"],
                "sponsorship": row["sponsorship_verdict"],
                "grad_window": row["grad_window"],
                "stated_yoe": row["stated_yoe"],
                "location": row["location"],
                "status": row["status"],
                "url": row["url"],
                "recruiter": row["recruiter"] if "recruiter" in row.keys() else None,
                "hiring_manager": (row["hiring_manager"]
                                   if "hiring_manager" in row.keys() else None),
                "clearance_gated": int(bool(row["clearance_gated"])),
                "key": row["key"],
                "evidence": _evidence_text(row["matched_evidence"]),
            })
    return len(rows)


def render_summary(console: Console, result: Any, store_summary: dict) -> None:
    stats = result.stats()
    parts = [
        f"[bold]{stats['kept']}[/] postings kept",
        f"[bold yellow]{stats['new']}[/] new this run",
        f"[bold yellow]{store_summary.get('new_in_window', 0)}[/] "
        f"new in {store_summary.get('new_window_hours', 24)}h",
        f"{stats['dropped']} dropped",
        f"{stats['boards']} boards ({stats['cached_boards']} cached)",
    ]
    console.print("  ".join(parts))
    verdicts = store_summary.get("by_verdict", {})
    if verdicts:
        console.print("  ".join(
            f"[{VERDICT_STYLE.get(k, '')}]{k}[/]: {v}" for k, v in sorted(verdicts.items())))
    if result.unresolved:
        console.print()
        console.print("[bold red]Unresolved slugs[/] (404 on their source, fix in config.yaml):")
        for source, slug in sorted(result.unresolved):
            console.print(f"  - {source}: [bold]{slug}[/]")
    if getattr(result, "empty", None):
        console.print()
        console.print("[bold yellow]Empty boards[/] (200 with no postings; the slug has "
                      "usually moved to another ATS):")
        for source, slug in sorted(result.empty):
            console.print(f"  - {source}: [bold]{slug}[/]")
    if result.errors:
        console.print()
        console.print("[bold red]Errors[/]:")
        for source, slug, error in result.errors:
            console.print(f"  - {source}:{slug} {error}")
