# ECHQ Official-Results Watcher

**Know the minute official cheer results publish — and never publish a
score you can't trace back to the official page.**

Built for [Elite Cheer HQ](https://www.instagram.com/elitecheerhq), a cheer
media operation that publishes a weekly Weekend Scoreboard: the top scores
from every all-star division across that weekend's competitions, plus
championship bid tracking. Powered by [Firecrawl](https://www.firecrawl.dev).

## The problem

Official results are the bottleneck of cheer media. Events publish division
tables on their own sites at unpredictable times — sometimes Sunday night,
sometimes days later, sometimes division by division. Meanwhile, unofficial
numbers circulate immediately, and they are wrong often enough that posting
them burns credibility a small outlet can't afford.

Elite Cheer HQ's editorial rule is **held, not guessed**: if official
results haven't published, the event is held as *named-pending* — named in
the coverage, with no scores attached — rather than filled in from
trackers, screenshots, or vibes. In a single December 2026 week, four
events and two bid sets were held pending official publication.

That rule creates a monitoring problem: someone (or something) has to keep
checking official pages, notice the moment tables appear or change, and
turn them into clean data a human can verify fast. That is this watcher.

## How it works

```
watchlist.json ──► Firecrawl scrape ──► change detection ──► extraction ──► QA handoff
 (events + URLs)    (markdown +          (content hash +      (division      (JSON + CSV +
                     changeTracking)      state file)          tables →       handoff note,
                                                                structured     all rows
                                                                rows)          "unverified")
```

1. **Watchlist.** A JSON config of events: name, official results URL,
   check interval. One entry per event being tracked that weekend.
2. **Scrape.** Each URL goes through Firecrawl's scrape endpoint
   (`POST https://api.firecrawl.dev/v1/scrape`) requesting `markdown` +
   `changeTracking` formats. Firecrawl handles the JavaScript rendering
   and page friction; the watcher only ever deals with clean markdown.
3. **Change detection.** The markdown is hashed (SHA-256, whitespace-
   normalized) and compared against a per-event state file, cross-checked
   with Firecrawl's own change status. No change → no output. Silence is
   the signal: *still not published, nothing new to check.*
4. **Extraction.** Division tables are parsed into structured rows —
   category, division, round, rank, program, team, raw score, deductions,
   performance score, event score. The parser is conservative: a table is
   only accepted when its header matches the known official-results shape.
   Anything else is ignored, never guessed at.
5. **QA-gate handoff.** On change, the watcher writes three files per
   event: JSON, CSV, and a human-readable handoff note listing every
   division-round plus the top score in each as spot-check targets.
   **Every row carries its `source_url`, a `fetched_at` timestamp, and
   `qa_status: "unverified"`.** The watcher never marks its own homework —
   a human flips rows to verified against the official source before
   anything is published.

## Quickstart

```bash
git clone <this-repo> && cd firecrawl-echq-watcher
pip install -r requirements.txt

# 1. Try it offline first — no API key, no network.
#    Runs against a bundled snapshot of a real official results page.
python3 -m echq_watcher.watcher \
  --fixture fixtures/spirit-sports-pittsburgh-2026-results.md --out demo
# [2026 Spirit Sports Pittsburgh Nationals] CHANGED — QA handoff written
#   rows=83 division_rounds=43 qa_status=unverified
# Run it again: "unchanged — nothing new to hand off"

# 2. Point it at a live page without a key (direct-fetch fallback).
python3 -m echq_watcher.watcher --direct --out out

# 3. Production mode: Firecrawl.
export FIRECRAWL_API_KEY="fc-..."   # from firecrawl.dev — never commit this
cp watchlist.example.json watchlist.json   # edit: this weekend's events
python3 -m echq_watcher.watcher --out out
```

Schedule step 3 on whatever cadence the weekend needs (cron, a scheduled
agent job, CI). `--dry-run` detects and extracts without writing anything.

## Demo: a real event weekend page

`demo/` contains an actual run against the live official results page for
the **2026 Spirit Sports Pittsburgh Nationals**
(<https://tv.varsity.com/events/14592256/results>), captured
2026-12-29. The watcher extracted **83 team rows across 43
division-rounds** (29 divisions, prelims + finals) — every row
source-linked, timestamped, and marked unverified for the QA gate:

```csv
category,division,round,rank,program,team,raw_score,deductions,performance_score,event_score,source_url,fetched_at,qa_status
Level 1,L1 Mini,Finals,1,XCA,Cadets,45.1667,0.0,98.1884,98.1453,https://tv.varsity.com/events/14592256/results,2026-12-29T20:41:18Z,unverified
Level 3,L3 Junior - Flex,Finals,1,Top Gun All Stars,Code Black,48.8,0.0,97.6,97.6667,https://tv.varsity.com/events/14592256/results,2026-12-29T20:41:18Z,unverified
```

The bundled fixture (`fixtures/`) is a markdown snapshot of that same live
page, converted to the shape Firecrawl returns, so the demo and tests run
offline. The live direct-fetch run and the fixture produce identical row
sets — that's checked, not assumed.

Run the self-checks (offline, no key):

```bash
python3 -m unittest discover -s tests -v   # 8 tests
```

## Design choices worth stealing

- **Held, not guessed, enforced in code.** Unknown table shapes are
  dropped, rows leave as `unverified`, and the handoff note leads with
  the official source URL. The editorial standard is a property of the
  pipeline, not a promise in a style guide.
- **Silence as a feature.** Change detection means the tool only speaks
  when official data actually moved. A results desk doesn't need another
  feed to babysit.
- **Markdown as the contract.** Extraction works on Firecrawl's markdown,
  so the same parser runs in production, in the offline fixture, and in
  tests. The direct-fetch fallback converts a page's embedded results
  payload into the identical markdown shape.
- **No key, still runnable.** Fixture and direct modes mean anyone can
  clone this and see it work before signing up for anything.

## Roadmap

- [ ] Bid-award detection: watch official bid declarations alongside
      results, and flag when a division's scores imply a bid pass-down.
- [ ] Multi-producer watchlists: Varsity TV today; FullOut and other
      official results hosts next, same markdown contract.
- [ ] Diff summaries in the handoff: "3 divisions added, 1 score
      corrected" instead of a fresh full table.
- [ ] Webhook/agent handoff: post the QA note straight into the
      newsroom chat when a held event finally publishes.
- [ ] Scoreboard builder: verified rows → top-3-per-division tables,
      ready for layout.

## License

MIT. Scores in `demo/` and `fixtures/` are reproduced from the official
results page linked above, for demonstration; all event data belongs to
its publisher.
