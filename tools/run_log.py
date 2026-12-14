"""RUN-LOG.md, every enclave deploy of the demo: its Totals and Receipts published lines, and its receipts (stdlib
only). A job that ran the published job code reads "ran", and its receipt is published; one that ran an earlier
version reads EARLIER, and its receipt is listed but not published.

The README (tools/readme.py) and the Hub cards (hub/hub.py) take their counts from here, and the
consistency check compares the log with the receipts on the Hub.
"""

from __future__ import annotations

import re
from pathlib import Path

RUN_LOG = Path(__file__).resolve().parents[1] / "RUN-LOG.md"
TOTALS = re.compile(r"^Totals: (\d+) deploys; (\d+) jobs \((\d+) rehearsals, (\d+) result runs\); "
                    r"(\d+) failed attempts; (\d+) witness trigger", re.M)
PUBLISHED = re.compile(r"^Receipts published: (\d+) \((\d+) rehearsals?, (\d+) result runs?\); "
                       r"not published: (\d+) \((\d+) rehearsals?, (\d+) result runs?\)\.$", re.M)
EARLIER = "ran an earlier version of the job code; receipt not published"
ROW = re.compile(r"^\| (\d+) \| [^|]+ \| ([^|]+) \| [^|]+ \| ([^|]+) \| (?:`([0-9a-f]{64})`|none) \| ([^|]+) \|$", re.M)


def totals(text: str) -> dict:
    """{deploys, jobs, rehearsals, runs, failed, triggers, published, published_rehearsals, published_runs,
    unpublished, unpublished_rehearsals, unpublished_runs}; refuses totals that do not add up."""
    m = TOTALS.search(text)
    if not m:
        raise ValueError("RUN-LOG.md has no Totals line")
    t = dict(zip(("deploys", "jobs", "rehearsals", "runs", "failed", "triggers"), map(int, m.groups())))
    if t["deploys"] != t["jobs"] + t["failed"] + t["triggers"] or t["jobs"] != t["rehearsals"] + t["runs"]:
        raise ValueError("RUN-LOG.md's totals do not add up")
    m = PUBLISHED.search(text)
    if not m:
        raise ValueError("RUN-LOG.md has no Receipts published line")
    t.update(zip(("published", "published_rehearsals", "published_runs", "unpublished", "unpublished_rehearsals",
                  "unpublished_runs"), map(int, m.groups())))
    if (t["published"] != t["published_rehearsals"] + t["published_runs"]
            or t["unpublished"] != t["unpublished_rehearsals"] + t["unpublished_runs"]
            or t["rehearsals"] != t["published_rehearsals"] + t["unpublished_rehearsals"]
            or t["runs"] != t["published_runs"] + t["unpublished_runs"]):
        raise ValueError("RUN-LOG.md's published counts do not add up")
    return t


def receipts(text: str) -> dict:
    """{receipt sha256: {"deploy": n, "purpose": ..., "log_index": int or None, "published": bool}} for every row
    with a receipt. Refuses a row with a receipt whose Job cell is neither "ran" nor EARLIER."""
    found = {}
    for number, purpose, job, sha, rekor in ROW.findall(text):
        if sha:
            if job.strip() not in ("ran", EARLIER):
                raise ValueError(f"RUN-LOG.md deploy {number}: a receipt, but the Job cell says neither 'ran' nor "
                                 f"'{EARLIER}'")
            index = re.match(r"\s*(\d+)", rekor)
            found[sha] = {"deploy": int(number), "purpose": purpose.strip(),
                          "log_index": int(index.group(1)) if index else None, "published": job.strip() == "ran"}
    return found


def published(text: str) -> dict:
    """receipts(text), only the published ones."""
    return {sha: r for sha, r in receipts(text).items() if r["published"]}


def check(text: str) -> dict:
    """The totals, after checking that the table agrees with them: one row per deploy, one receipt per job."""
    t = totals(text)
    rows = ROW.findall(text)
    found = receipts(text)
    if len(rows) != t["deploys"] or len(found) != t["jobs"]:
        raise ValueError(f"RUN-LOG.md lists {len(rows)} deploys and {len(found)} receipts; its Totals line says "
                         f"{t['deploys']} and {t['jobs']}")
    if sum(1 for r in found.values() if r["purpose"].startswith("rehearsal")) != t["rehearsals"]:
        raise ValueError("RUN-LOG.md's rehearsal rows do not match its Totals line")
    shown = published(text)
    if (len(shown) != t["published"]
            or sum(1 for r in shown.values() if r["purpose"].startswith("rehearsal")) != t["published_rehearsals"]):
        raise ValueError("RUN-LOG.md's published rows do not match its Receipts published line")
    if any(r["log_index"] is None for r in shown.values()):
        raise ValueError("RUN-LOG.md: a published receipt has no Rekor entry")
    return t
