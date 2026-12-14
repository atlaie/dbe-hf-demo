"""The demo's limits: one list (tools/limits.md), rendered into README.md and into LIMITS.md in the results repo.

Both renderings take their values from here, so the README and the Hub can never state different limits.
The counts come from RUN-LOG.md (tools/run_log.py); the release and the stand-in adapter from hub/hub.json
and tools/entries.py.
"""

from __future__ import annotations

import json
import string
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import run_log  # noqa: E402
from tools.entries import ADAPTER_SOURCE  # noqa: E402

LIST = ROOT / "tools" / "limits.md"
TITLE = "# The limits of this demo"
INTRO = ("These are the limits of this double-blind evaluation demo. They apply to every receipt and every score in "
         "these repos. The code repo's README carries the same list, under \"Limits\".")


def values() -> dict:
    s = json.loads((ROOT / "hub" / "hub.json").read_text())
    text = run_log.RUN_LOG.read_text()
    t = run_log.check(text)
    if t["published_runs"] != len(s["entries"]) or t["published_rehearsals"] != len(s["rehearsals"]):
        raise SystemExit("RUN-LOG.md's published receipts do not match hub/hub.json's entries and rehearsals")
    return {**t, "enclave_release": s["enclave_release"],
            "adapter_repo": ADAPTER_SOURCE[0], "adapter_revision": ADAPTER_SOURCE[1]}


def items() -> str:
    """The list, rendered: markdown bullets."""
    return string.Template(LIST.read_text()).substitute(values())


def count() -> int:
    return sum(1 for line in LIST.read_text().splitlines() if line.startswith("- "))


def limits_md() -> str:
    """LIMITS.md, as the results repo holds it."""
    return (f"{TITLE}\n\n<!-- Rendered from tools/limits.md in the code repo; the README renders the same list. -->\n\n"
            f"{INTRO}\n\n{items()}")
