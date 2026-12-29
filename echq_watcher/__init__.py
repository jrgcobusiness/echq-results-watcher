"""ECHQ official-results watcher.

Monitors cheer event/results pages for changes, extracts division tables
into structured data when they publish, and hands clean, source-linked
tables to a human QA gate. Nothing here publishes anything: every row
leaves the watcher marked ``unverified`` until a human checks it against
the official source.
"""

__version__ = "0.1.0"
