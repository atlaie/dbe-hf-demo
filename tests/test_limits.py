"""The limits: one list (tools/limits.md), in the README and in the results repo's LIMITS.md."""

from conftest import ROOT
from tools import limits


def test_the_readme_carries_the_whole_list():
    assert limits.items().rstrip("\n") in (ROOT / "README.md").read_text()


def test_limits_md_is_the_same_list_under_a_title():
    text = limits.limits_md()
    assert text.startswith(limits.TITLE) and text.endswith(limits.items())
    assert limits.count() == sum(1 for line in text.splitlines() if line.startswith("- **")) == 4


def test_the_list_points_to_the_job_code_and_the_run_log():
    text = limits.items()
    assert "read the job's code in\n  `job-as-approved/`" in text and "`RUN-LOG.md` lists every\n  deploy" in text
    # Tinfoil's reply of 15 Dec: with the pinned verifier a receipt checks offline, indefinitely.
    flat = " ".join(text.split())
    assert "**Checkable with the pinned verifier.**" in flat and "Tinfoil's roots as shipped in tinfoil 0.16.0" in flat
    assert "With that pinned verifier, a receipt can be checked offline, indefinitely." in flat
