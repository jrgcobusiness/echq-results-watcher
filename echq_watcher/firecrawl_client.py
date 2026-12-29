"""Minimal Firecrawl scrape client (REST, requests + stdlib only).

Uses the documented scrape endpoint:

    POST https://api.firecrawl.dev/v1/scrape
    Authorization: Bearer <FIRECRAWL_API_KEY>
    {"url": "...", "formats": ["markdown", "changeTracking"], ...}

The ``changeTracking`` format asks Firecrawl to report whether the page
changed since its last scrape of that URL; the watcher also keeps its own
content hash, so change detection works the same in fixture/direct mode
and never depends on a single signal.

The API key is read from the ``FIRECRAWL_API_KEY`` environment variable
and is never logged or written to disk.
"""

from __future__ import annotations

import os

import requests

API_BASE = os.environ.get("FIRECRAWL_API_BASE", "https://api.firecrawl.dev/v1")


class FirecrawlError(RuntimeError):
    pass


def scrape_markdown(url: str, api_key: str | None = None, timeout: int = 60) -> dict:
    """Scrape one URL to markdown. Returns {markdown, change_status, metadata}."""
    key = api_key or os.environ.get("FIRECRAWL_API_KEY", "")
    if not key:
        raise FirecrawlError(
            "FIRECRAWL_API_KEY is not set. Export it, or run with "
            "--fixture / --direct for a key-free demo."
        )
    resp = requests.post(
        f"{API_BASE}/scrape",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={
            "url": url,
            "formats": ["markdown", "changeTracking"],
            "onlyMainContent": True,
        },
        timeout=timeout,
    )
    if resp.status_code != 200:
        # Status + short body only; never echo headers (they carry the key).
        raise FirecrawlError(f"Firecrawl scrape failed: HTTP {resp.status_code}: {resp.text[:300]}")
    payload = resp.json()
    data = payload.get("data") or {}
    markdown = data.get("markdown") or ""
    if not markdown:
        raise FirecrawlError(f"Firecrawl returned no markdown for {url}")
    change = data.get("changeTracking") or {}
    return {
        "markdown": markdown,
        "change_status": change.get("changeStatus", "unknown"),
        "metadata": data.get("metadata") or {},
    }
