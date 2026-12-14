"""Render README.md from tools/readme_template.md and the settings in hub/hub.json.

    python3 tools/readme.py          # write README.md
    python3 tools/readme.py --check  # exit 1 if README.md is not what the template and settings give

The Hub namespaces and the code repo's URL change at publication. Until they are set,
the README shows placeholders: <benchmark org>, <model org>, <code repo URL>.
"""

from __future__ import annotations

import json
import string
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import licences, limits, run_log  # noqa: E402
from tools.entries import ADAPTER_SOURCE  # noqa: E402
from verify_all import PYTHON_VERSION  # noqa: E402

TEMPLATE = ROOT / "tools" / "readme_template.md"
README = ROOT / "README.md"


def values() -> dict:
    s = json.loads((ROOT / "hub" / "hub.json").read_text())
    namespace = {k: (f"<{k} org>" if v == "@token-account" else v) for k, v in s["namespace"].items()}
    ids = {key: f"{namespace[r['namespace']]}/{r['name']}" for key, r in s["repos"].items()}

    def url(key: str) -> str:
        return "https://huggingface.co/" + ("datasets/" if s["repos"][key]["type"] == "dataset" else "") + ids[key]

    t = run_log.check(run_log.RUN_LOG.read_text())  # every enclave deploy; the README's counts come from it
    if t["published_runs"] != len(s["entries"]) or t["published_rehearsals"] != len(s["rehearsals"]):
        raise SystemExit("RUN-LOG.md's published receipts do not match hub/hub.json's entries and rehearsals")
    return {
        "benchmark_repo": ids["benchmark"], "benchmark_url": url("benchmark"),
        "results_repo": ids["results"], "results_url": url("results"),
        "model_repo": ids["model"], "model_url": url("model"),
        "code_repo_url": s.get("code_repo_url") or "<code repo URL>",
        # the folder `git clone URL` makes: the URL's last part
        "code_repo_name": (s.get("code_repo_url") or "<code repo name>").rstrip("/").rsplit("/", 1)[-1].removesuffix(".git"),
        "enclave_release": s["enclave_release"], "entry_count": len(s["entries"]),
        "python_version": PYTHON_VERSION, **t,
        "adapter_repo": ADAPTER_SOURCE[0], "adapter_revision": ADAPTER_SOURCE[1],
        # The limits: one list, tools/limits.md, also rendered as LIMITS.md in the results repo.
        "limits": limits.items().rstrip("\n"), "limit_count": limits.count(),
        "licence_rule": licences.RULE, "licence_third_party": licences.THIRD_PARTY,
        "rehearsal_count": f"{len(s['rehearsals'])} rehearsal{'' if len(s['rehearsals']) == 1 else 's'}",
        "entry_names": ", ".join(f"`{e}`" for e in s["entries"]),
        "rehearsal_names": ", ".join(f"`{n}`" for n in s["rehearsals"]),
    }


def render() -> str:
    return string.Template(TEMPLATE.read_text()).substitute(values())


def main(argv: list[str]) -> int:
    text = render()
    if "--check" in argv:
        ok = README.is_file() and README.read_text() == text
        print("README.md: " + ("up to date" if ok else "STALE: run python3 tools/readme.py"))
        return 0 if ok else 1
    README.write_text(text)
    print("wrote README.md")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
