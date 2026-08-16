"""Command line entry point."""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Sequence

from rich.console import Console

from . import pipeline
from .adapters import available_sources
from .cache import ResponseCache
from .classify import make_classifier
from .config import Config
from .logging_setup import setup_logging
from .models import AppStatus, GradWindow, Region, Sponsorship, Tier
from .render import render_summary, render_table, write_csv
from .store import Store

VERDICTS = [str(v) for v in Sponsorship]
TIERS = [str(t) for t in Tier]
GRADS = [str(g) for g in GradWindow]
REGIONS = [str(r) for r in Region]
STATUSES = [str(s) for s in AppStatus]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="atspoll",
        description="Poll public ATS APIs for early-career SWE roles and classify "
                    "visa sponsorship language from the requisition text.",
    )
    parser.add_argument("--config", help="path to config.yaml (default: ./config.yaml)")
    parser.add_argument("--log-level", default="INFO",
                        choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    parser.add_argument("--log-format", default="text", choices=["text", "json"])
    parser.add_argument("--serve", action="store_true",
                        help=argparse.SUPPRESS)  # alias for the serve subcommand
    sub = parser.add_subparsers(dest="command")

    def add_filters(p: argparse.ArgumentParser) -> None:
        p.add_argument("--days", type=int, default=None,
                       help="only show postings newer than N days (default 14)")
        p.add_argument("--verdict", action="append", choices=VERDICTS,
                       help="repeatable; default is everything except NO")
        p.add_argument("--tier", action="append", choices=TIERS, help="repeatable")
        p.add_argument("--company", action="append", help="repeatable")
        p.add_argument("--source", action="append", choices=available_sources(),
                       help="repeatable")
        p.add_argument("--grad", action="append", choices=GRADS, help="repeatable")
        p.add_argument("--region", action="append", choices=REGIONS,
                       help="repeatable; default is US and unspecified/remote")
        p.add_argument("--all-regions", action="store_true",
                       help="include non-US locations")
        p.add_argument("--search", help="substring match on title, company, location")
        p.add_argument("--new-only", action="store_true",
                       help="only postings first seen in the last 24 hours")
        p.add_argument("--include-dismissed", action="store_true")
        p.add_argument("--all", action="store_true",
                       help="include postings not seen in the most recent run")
        p.add_argument("--sort", default="default",
                       choices=["default", "newest", "oldest", "tier", "company",
                                "grad", "applied"])
        p.add_argument("--limit", type=int)
        p.add_argument("--evidence", action="store_true",
                       help="print the matched sponsorship clause under each row")
        p.add_argument("--csv", dest="csv_path", metavar="PATH")

    poll = sub.add_parser("poll", help="fetch every configured board, then print")
    add_filters(poll)
    poll.add_argument("--no-cache", action="store_true",
                      help="ignore the on-disk response cache")

    show = sub.add_parser("show", help="print from the local database without fetching")
    add_filters(show)

    detail = sub.add_parser("detail", help="print one posting with full evidence")
    detail.add_argument("key", help="source:company:job_id")

    mark = sub.add_parser("mark", help="set application status on a posting")
    mark.add_argument("key")
    mark.add_argument("status", choices=STATUSES)

    dismiss = sub.add_parser("dismiss", help="hide a posting from future views")
    dismiss.add_argument("key")
    dismiss.add_argument("--undo", action="store_true")

    serve = sub.add_parser("serve", help="run the local triage web UI")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--reload", action="store_true")

    cfg = sub.add_parser("config", help="inspect configuration")
    cfg.add_argument("action", choices=["dump", "path", "companies"])

    cache = sub.add_parser("cache", help="manage the on-disk response cache")
    cache.add_argument("action", choices=["clear", "path"])

    sub.add_parser("stats", help="print database summary")
    return parser


def _query_kwargs(args: argparse.Namespace, config: Config) -> dict:
    verdicts = args.verdict
    if not verdicts:
        hidden = set(config.section("output").get("hide_verdicts") or [])
        verdicts = [v for v in VERDICTS if v not in hidden]
    return {
        "days": args.days if args.days is not None else config.default_days,
        "verdicts": verdicts,
        "tiers": args.tier or [t for t in TIERS if t != str(Tier.NOT_EARLY_CAREER)],
        "companies": args.company,
        "sources": args.source,
        "grad_windows": args.grad,
        "regions": () if args.all_regions else args.region,
        "search": args.search,
        "include_dismissed": args.include_dismissed,
        "only_new": args.new_only,
        "live_only": not args.all,
        "sort": args.sort,
        "limit": args.limit,
        "new_window_hours": config.new_window_hours,
    }


def cmd_poll(args: argparse.Namespace, config: Config, console: Console) -> int:
    with Store(config.db_path) as store:
        result = asyncio.run(pipeline.poll(
            config, store,
            sources=args.source,
            companies=args.company,
            use_cache=not args.no_cache,
            classifier=make_classifier(config),
        ))
        rows = store.query(**_query_kwargs(args, config))
        render_table(rows, console, show_evidence=args.evidence)
        render_summary(console, result, store.summary(
            new_window_hours=config.new_window_hours))
        if args.csv_path:
            count = write_csv(rows, args.csv_path)
            console.print(f"\nwrote {count} rows to [bold]{args.csv_path}[/]")
        if result.unresolved:
            return 1
    return 0


def cmd_show(args: argparse.Namespace, config: Config, console: Console) -> int:
    with Store(config.db_path) as store:
        rows = store.query(**_query_kwargs(args, config))
        render_table(rows, console, show_evidence=args.evidence)
        if args.csv_path:
            count = write_csv(rows, args.csv_path)
            console.print(f"\nwrote {count} rows to [bold]{args.csv_path}[/]")
        if not rows:
            console.print("[dim]no postings matched; run `atspoll poll` first[/]")
    return 0


def cmd_detail(args: argparse.Namespace, config: Config, console: Console) -> int:
    with Store(config.db_path) as store:
        row = store.get(args.key)
        if row is None:
            console.print(f"[red]no posting with key[/] {args.key}")
            return 1
        console.print(f"[bold]{row['title']}[/] - {row['company']} ({row['source']})")
        console.print(f"{row['location']}  posted {row['posted_at']} "
                      f"(from {row['posted_at_field']})")
        console.print(f"[link={row['url']}]{row['url']}[/link]")
        console.print(f"tier={row['early_career_tag']} "
                      f"sponsorship={row['sponsorship_verdict']} "
                      f"grad={row['grad_window']} yoe={row['stated_yoe']}")
        import json as _json
        for item in _json.loads(row["matched_evidence"] or "[]"):
            console.print(f"  [cyan]{item['kind']}[/] /{item['pattern']}/")
            console.print(f"    {item['snippet']}")
    return 0


def cmd_mark(args: argparse.Namespace, config: Config, console: Console) -> int:
    with Store(config.db_path) as store:
        if store.get(args.key) is None:
            console.print(f"[red]no posting with key[/] {args.key}")
            return 1
        store.set_status(args.key, args.status)
        console.print(f"{args.key} -> [bold]{args.status}[/]")
    return 0


def cmd_dismiss(args: argparse.Namespace, config: Config, console: Console) -> int:
    with Store(config.db_path) as store:
        if store.get(args.key) is None:
            console.print(f"[red]no posting with key[/] {args.key}")
            return 1
        store.set_dismissed(args.key, not args.undo)
        console.print(f"{args.key} {'restored' if args.undo else 'dismissed'}")
    return 0


def cmd_stats(args: argparse.Namespace, config: Config, console: Console) -> int:
    with Store(config.db_path) as store:
        summary = store.summary(new_window_hours=config.new_window_hours)
        console.print(f"database: {config.db_path}")
        console.print(f"last run: {summary['last_run_at']} (#{summary['last_run_id']})")
        console.print(f"live postings: [bold]{summary['total_live']}[/]  "
                      f"new this run: [bold yellow]{summary['new_since_last_run']}[/]  "
                      f"new in {summary['new_window_hours']}h: "
                      f"[bold yellow]{summary['new_in_window']}[/]")
        console.print(f"by verdict: {summary['by_verdict']}")
        console.print(f"by tier: {summary['by_tier']}")
        console.print(f"applied in last {summary['applied_window_days']}d: "
                      f"{summary['applied_last_days']}")
    return 0


def cmd_config(args: argparse.Namespace, config: Config, console: Console) -> int:
    if args.action == "dump":
        sys.stdout.write(config.dump())
    elif args.action == "path":
        console.print(str(config.path) if config.path else "(no config.yaml found)")
    else:
        for source, slugs in config.companies.items():
            console.print(f"[bold]{source}[/] ({len(slugs)})")
            for slug in slugs:
                console.print(f"  - {slug}")
    return 0


def cmd_cache(args: argparse.Namespace, config: Config, console: Console) -> int:
    cache = ResponseCache(config.cache_dir, config.cache_ttl)
    if args.action == "clear":
        console.print(f"removed {cache.clear()} cached responses")
    else:
        console.print(str(config.cache_dir))
    return 0


def cmd_serve(args: argparse.Namespace, config: Config, console: Console) -> int:
    try:
        from .web.server import serve
    except ImportError as exc:
        console.print(f"[red]web UI unavailable:[/] {exc}")
        return 1
    serve(config, host=args.host, port=args.port, reload=args.reload)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    raw = list(argv) if argv is not None else sys.argv[1:]
    parser = build_parser()
    args = parser.parse_args(raw)
    if args.serve and not args.command:
        args = parser.parse_args([a for a in raw if a != "--serve"] + ["serve"])
    if not args.command:
        parser.print_help()
        return 0

    setup_logging(args.log_level, args.log_format)
    console = Console(stderr=False)
    try:
        config = Config.load(args.config)
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[red]config error:[/] {exc}")
        return 2

    handlers = {
        "poll": cmd_poll, "show": cmd_show, "detail": cmd_detail, "mark": cmd_mark,
        "dismiss": cmd_dismiss, "stats": cmd_stats, "config": cmd_config,
        "cache": cmd_cache, "serve": cmd_serve,
    }
    return handlers[args.command](args, config, console)


if __name__ == "__main__":
    raise SystemExit(main())
