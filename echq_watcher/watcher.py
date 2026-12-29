"""Watchlist runner: detect change -> extract -> QA-gate handoff.

Modes
-----
- ``firecrawl`` (default): scrape each watchlist URL via the Firecrawl API
  (``FIRECRAWL_API_KEY`` from the environment).
- ``--direct``: fetch the page with plain HTTPS and convert the results
  tables it contains to markdown locally. Key-free demo/fallback path;
  the production path is Firecrawl, which handles JS rendering and
  anti-bot friction this fallback does not.
- ``--fixture PATH``: read a saved markdown snapshot instead of fetching.
  Fully offline; used by the tests and the bundled demo.
- ``--dry-run``: run detection + extraction and print the summary, but
  write no state and no output files.

Change detection is a SHA-256 hash of the normalized markdown, stored per
event in a JSON state file. A page that has not changed produces no new
handoff — silence means "still not published / nothing new", which is the
signal a results desk actually needs.

Every emitted row carries ``source_url`` + ``fetched_at`` and
``qa_status: "unverified"``. The watcher never marks its own homework:
a human QA gate flips rows to verified against the official source
before anything is published.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from .extract import extract_results
from .firecrawl_client import FirecrawlError, scrape_markdown

CSV_FIELDS = [
    "category", "division", "round", "rank", "program", "team",
    "raw_score", "deductions", "performance_score", "event_score",
    "source_url", "fetched_at", "qa_status",
]


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def content_hash(markdown: str) -> str:
    normalized = re.sub(r"\s+", " ", markdown).strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def load_watchlist(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    events = data["events"] if isinstance(data, dict) else data
    for event in events:
        for key in ("name", "results_url"):
            if not event.get(key):
                raise ValueError(f"watchlist entry missing {key!r}: {event}")
        event.setdefault("check_interval_minutes", 30)
    return events


def load_state(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def fetch_direct_markdown(url: str, timeout: int = 30) -> str:
    """Key-free fallback: fetch HTML, lift embedded results JSON to markdown.

    Official Varsity TV results pages embed their division tables as JSON
    in the page payload. This converts that payload into the same markdown
    shape Firecrawl returns, so extraction downstream is identical.
    Pages without that payload raise — the fallback never guesses.
    """
    import requests  # local import: fixture mode needs no network stack

    resp = requests.get(url, headers={"User-Agent": "echq-watcher/0.1"}, timeout=timeout)
    resp.raise_for_status()
    return html_results_to_markdown(resp.text)


def html_results_to_markdown(html: str) -> str:
    seg = html
    for _ in range(3):  # payload may be multiply-escaped
        if '\\"' in seg:
            seg = seg.replace('\\\\"', '\\"').replace('\\"', '"')
        else:
            break
    marker = seg.find('"results":{"results":[')
    if marker == -1:
        raise ValueError("no embedded results payload found; use Firecrawl mode for this page")
    start = seg.find("[", marker)
    depth, in_str, esc, end = 0, False, False, None
    for k in range(start, len(seg)):
        c = seg[k]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                end = k + 1
                break
    if end is None:
        raise ValueError("embedded results payload is truncated")
    categories = json.loads(seg[start:end])
    lines: list[str] = []
    for cat in categories:
        lines += [f"## {cat.get('title', '')}", ""]
        for div in cat.get("divisions", []):
            for rnd in div.get("rounds", []):
                lines += [f"### {div.get('title', '')} — {rnd.get('title', '')}", ""]
                lines += ["| RNK | Program | Team | RS | DED | PS | ES |",
                          "| --- | --- | --- | --- | --- | --- | --- |"]
                for item in rnd.get("items", []):
                    lines.append(
                        "| {rank} | {program} | {team} | {rs} | {ded} | {ps} | {es} |".format(
                            rank=item.get("rank", ""), program=item.get("programName", ""),
                            team=item.get("teamName", ""), rs=item.get("rawScore", ""),
                            ded=item.get("deductions", ""), ps=item.get("performanceScore", ""),
                            es=item.get("eventScore", ""),
                        )
                    )
                lines.append("")
    return "\n".join(lines)


def qa_handoff_markdown(event: dict, rows: list[dict], fetched_at: str, mode: str) -> str:
    divisions = sorted({(r["category"], r["division"], r["round"]) for r in rows})
    lines = [
        f"# QA handoff — {event['name']}",
        "",
        f"- Source (official): {event['results_url']}",
        f"- Fetched: {fetched_at} (mode: {mode})",
        f"- Rows extracted: {len(rows)} across {len(divisions)} division-rounds",
        "- QA status: **unverified** — every row must be checked against the",
        "  official source above before publication. Held, not guessed.",
        "",
        "## Division-rounds in this handoff",
        "",
    ]
    lines += [f"- {cat} / {div} / {rnd}" for cat, div, rnd in divisions]
    lines += ["", "## Top score per division-round (spot-check targets)", ""]
    for cat, div, rnd in divisions:
        group = [r for r in rows if (r["category"], r["division"], r["round"]) == (cat, div, rnd)]
        scored = [r for r in group if isinstance(r["event_score"], (int, float))]
        if scored:
            top = max(scored, key=lambda r: r["event_score"])
            lines.append(
                f"- {div} ({rnd}): {top['program']} {top['team']} — {top['event_score']}"
            )
    lines.append("")
    return "\n".join(lines)


def check_event(event: dict, mode: str, fixture: Path | None, state: dict,
                out_dir: Path, dry_run: bool) -> dict:
    fetched_at = utcnow()
    change_status = "n/a"
    if mode == "fixture":
        markdown = fixture.read_text(encoding="utf-8")
    elif mode == "direct":
        markdown = fetch_direct_markdown(event["results_url"])
    else:
        result = scrape_markdown(event["results_url"])
        markdown, change_status = result["markdown"], result["change_status"]

    digest = content_hash(markdown)
    previous = state.get(event["name"], {}).get("content_hash")
    changed = digest != previous

    extraction = extract_results(markdown, source_url=event["results_url"], fetched_at=fetched_at)
    rows = [r.as_dict() for r in extraction.rows]

    summary = {
        "event": event["name"],
        "source_url": event["results_url"],
        "mode": mode,
        "fetched_at": fetched_at,
        "changed_since_last_check": changed,
        "firecrawl_change_status": change_status,
        "tables_seen": extraction.tables_seen,
        "tables_accepted": extraction.tables_accepted,
        "rows": len(rows),
        "division_rounds": extraction.divisions,
        "qa_status": "unverified",
    }

    if changed and not dry_run:
        slug = re.sub(r"[^a-z0-9]+", "-", event["name"].lower()).strip("-")
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{slug}.json").write_text(
            json.dumps({"summary": summary, "rows": rows}, indent=2) + "\n", encoding="utf-8")
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
        (out_dir / f"{slug}.csv").write_text(buf.getvalue(), encoding="utf-8")
        (out_dir / f"{slug}-qa-handoff.md").write_text(
            qa_handoff_markdown(event, rows, fetched_at, mode), encoding="utf-8")
        state[event["name"]] = {
            "content_hash": digest,
            "last_checked_at": fetched_at,
            "last_changed_at": fetched_at,
            "rows": len(rows),
        }
    elif not dry_run:
        entry = state.setdefault(event["name"], {})
        entry["last_checked_at"] = fetched_at
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="echq-watcher", description=__doc__)
    parser.add_argument("--watchlist", default="watchlist.json", help="watchlist JSON path")
    parser.add_argument("--state", default=".watcher-state.json", help="state file path")
    parser.add_argument("--out", default="out", help="output directory for QA handoffs")
    parser.add_argument("--fixture", help="read markdown from this file instead of fetching")
    parser.add_argument("--direct", action="store_true",
                        help="key-free direct fetch fallback instead of Firecrawl")
    parser.add_argument("--dry-run", action="store_true",
                        help="detect + extract only; write nothing")
    args = parser.parse_args(argv)

    mode = "fixture" if args.fixture else ("direct" if args.direct else "firecrawl")
    events = load_watchlist(Path(args.watchlist))
    state_path = Path(args.state)
    state = load_state(state_path)

    exit_code = 0
    for event in events:
        try:
            summary = check_event(event, mode, Path(args.fixture) if args.fixture else None,
                                  state, Path(args.out), args.dry_run)
        except (FirecrawlError, ValueError, OSError) as exc:
            print(f"[{event['name']}] ERROR: {exc}", file=sys.stderr)
            exit_code = 1
            continue
        verdict = "CHANGED — QA handoff written" if summary["changed_since_last_check"] \
            else "unchanged — nothing new to hand off"
        if args.dry_run:
            verdict += " (dry run, nothing written)"
        print(f"[{summary['event']}] {verdict}")
        print(f"  source: {summary['source_url']}")
        print(f"  mode={summary['mode']} fetched_at={summary['fetched_at']} "
              f"tables={summary['tables_accepted']}/{summary['tables_seen']} "
              f"rows={summary['rows']} division_rounds={summary['division_rounds']} "
              f"qa_status={summary['qa_status']}")

    if not args.dry_run:
        state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
