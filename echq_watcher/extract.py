"""Extract division result tables from scraped markdown.

The watcher treats Firecrawl's markdown as the canonical page
representation: headings carry the category / division / round context,
and each results table becomes structured rows. The parser is deliberately
conservative — a table is only accepted as a results table when its header
matches the known official-results shape (rank, program, team, scores).
Anything else is ignored rather than guessed at, mirroring the editorial
rule behind this tool: held, not guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Header aliases seen on official results pages (Varsity TV glossary:
# RNK=Rank, RS=Raw Score, DED=Deductions, PS=Performance Score,
# ES=Event Score). Keys are normalized header text.
HEADER_ALIASES = {
    "rnk": "rank",
    "rank": "rank",
    "program": "program",
    "team": "team",
    "program / team": None,  # combined duplicate column; dropped
    "rs": "raw_score",
    "raw score": "raw_score",
    "ded": "deductions",
    "deductions": "deductions",
    "ps": "performance_score",
    "performance score": "performance_score",
    "es": "event_score",
    "event score": "event_score",
    "replay": None,
}

REQUIRED_FIELDS = {"rank", "program", "team", "event_score"}

ROUND_WORDS = ("finals", "prelims", "semi-finals", "semifinals", "round 1", "round 2")


@dataclass
class ResultRow:
    category: str
    division: str
    round: str
    rank: str
    program: str
    team: str
    raw_score: str = ""
    deductions: str = ""
    performance_score: str = ""
    event_score: str = ""
    source_url: str = ""
    fetched_at: str = ""
    qa_status: str = "unverified"

    def as_dict(self) -> dict:
        return {
            "category": self.category,
            "division": self.division,
            "round": self.round,
            "rank": self.rank,
            "program": self.program,
            "team": self.team,
            "raw_score": _num(self.raw_score),
            "deductions": _num(self.deductions),
            "performance_score": _num(self.performance_score),
            "event_score": _num(self.event_score),
            "source_url": self.source_url,
            "fetched_at": self.fetched_at,
            "qa_status": self.qa_status,
        }


@dataclass
class Extraction:
    rows: list[ResultRow] = field(default_factory=list)
    tables_seen: int = 0
    tables_accepted: int = 0

    @property
    def divisions(self) -> int:
        return len({(r.category, r.division, r.round) for r in self.rows})


def _num(value: str):
    """Return float when the cell is numeric, else the raw string."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _split_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _is_separator(line: str) -> bool:
    cells = _split_row(line)
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells)


def extract_results(markdown: str, source_url: str = "", fetched_at: str = "") -> Extraction:
    """Parse markdown into structured result rows.

    Heading context rules (matching how official results pages render):
    - ``## X`` sets the category (e.g. "Level 1", "Novice").
    - ``### Division — Round`` sets division + round in one heading.
    - ``#### Finals`` / ``#### Prelims`` sets only the round; the division
      stays whatever the previous division heading set (or "" if none —
      the row is still emitted, with the gap visible to QA).
    - A "Glossary" heading resets round context; glossary text is never
      parsed as data.
    """
    out = Extraction()
    category = ""
    division = ""
    round_name = ""
    lines = markdown.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            level, text = len(heading.group(1)), heading.group(2).strip()
            low = text.lower()
            if low == "glossary":
                round_name = ""
            elif level == 2:
                category, division, round_name = text, "", ""
            elif level == 3:
                if " — " in text:
                    division, round_name = [p.strip() for p in text.split(" — ", 1)]
                elif low in ROUND_WORDS:
                    round_name = text
                else:
                    division, round_name = text, ""
            elif level >= 4 and low in ROUND_WORDS:
                round_name = text
            i += 1
            continue

        if line.startswith("|") and i + 1 < len(lines) and _is_separator(lines[i + 1]):
            headers = [h.lower() for h in _split_row(line)]
            fields = [HEADER_ALIASES.get(h, "") for h in headers]
            out.tables_seen += 1
            i += 2
            body = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                body.append(_split_row(lines[i]))
                i += 1
            if not REQUIRED_FIELDS.issubset({f for f in fields if f}):
                continue  # not a results table; ignore, never guess
            out.tables_accepted += 1
            for cells in body:
                record = {}
                for field_name, cell in zip(fields, cells):
                    if field_name:
                        record[field_name] = cell
                if not record.get("program") and not record.get("team"):
                    continue
                out.rows.append(
                    ResultRow(
                        category=category,
                        division=division,
                        round=round_name,
                        rank=record.get("rank", ""),
                        program=record.get("program", ""),
                        team=record.get("team", ""),
                        raw_score=record.get("raw_score", ""),
                        deductions=record.get("deductions", ""),
                        performance_score=record.get("performance_score", ""),
                        event_score=record.get("event_score", ""),
                        source_url=source_url,
                        fetched_at=fetched_at,
                    )
                )
            continue

        i += 1
    return out
