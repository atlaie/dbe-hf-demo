"""RUN-LOG.md: its Totals line adds up and agrees with its table (tools/run_log.py)."""

import json

import pytest

from conftest import ROOT
from tools import run_log

TEXT = run_log.RUN_LOG.read_text()


def test_the_run_log_adds_up_and_matches_the_settings():
    t = run_log.check(TEXT)
    s = json.loads((ROOT / "hub" / "hub.json").read_text())
    assert (t["published_runs"], t["published_rehearsals"]) == (len(s["entries"]), len(s["rehearsals"]))
    found = run_log.receipts(TEXT)
    assert len(found) == t["jobs"] and sum(r["log_index"] is None for r in found.values()) == 1
    shown = run_log.published(TEXT)
    assert len(shown) == t["published"] and all(r["log_index"] is not None for r in shown.values())
    assert min(r["deploy"] for r in shown.values()) > max(r["deploy"] for r in found.values() if not r["published"])


@pytest.mark.parametrize("old, new, message", [
    ("12 jobs (4 rehearsals", "12 jobs (3 rehearsals", "do not add up"),
    ("16 deploys;", "17 deploys;", "do not add up"),
    ("| 2 | 11 Dec 13:08:08 |", "| 2 | 11 Dec 13:08:08 | x |", "lists 15 deploys"),
    ("Receipts published: 5 (1 rehearsal", "Receipts published: 5 (2 rehearsal", "published counts do not add up"),
    ("Receipts published: 5 (1 rehearsal, 4 result runs); not published: 7 (3 rehearsals, 4 result runs)",
     "Receipts published: 6 (1 rehearsal, 5 result runs); not published: 6 (3 rehearsals, 3 result runs)",
     "published rows do not match"),
    ("| tinyllama-base | ran | `59944d0f", "| tinyllama-base | ran (see note) | `59944d0f", "neither 'ran'"),
    ("4403812952 |", "not logged |", "no Rekor entry"),
    ("Receipts published:", "Receipts:", "no Receipts published line"),
])
def test_a_run_log_that_does_not_add_up_is_refused(old, new, message):
    assert old in TEXT
    with pytest.raises(ValueError, match=message):
        run_log.check(TEXT.replace(old, new))
