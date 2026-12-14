"""The verdict line: a VERIFIED without step 8 never reads like the Rekor-anchored one."""

import pytest

import verify


def verdict(capsys, anchor, passed):
    report = verify.Report()
    report.passed = set(passed)
    code = verify.verdict(report, anchor, "a caveat")
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("VERDICT"))
    return code, line


def test_with_step_8_the_verdict_is_plain_verified(capsys):
    code, line = verdict(capsys, "hardware", {"1", "2a", "8"})
    assert code == 0 and line.startswith("VERDICT: VERIFIED, signer tied to hardware; caveat: a caveat")


def test_without_step_8_the_verdict_says_it_was_not_checked_against_rekor(capsys):
    code, line = verdict(capsys, "hardware", {"1", "2a"})
    assert code == 0 and line.startswith(
        "VERDICT: VERIFIED at the current time; NOT checked against Rekor (step 8 skipped: no Rekor entry), signer "
        "tied to hardware; caveat: a caveat")


@pytest.mark.parametrize("passed, rekor", [({"1", "8"}, False), ({"1"}, True)])
def test_a_supplied_key_verdict_says_so_too(capsys, passed, rekor):
    code, line = verdict(capsys, "supplied key", passed)
    assert code == 3 and line.startswith("VERDICT: VERIFIED against a key you supplied, not checked against hardware")
    assert ("NOT checked against Rekor" in line) == rekor
