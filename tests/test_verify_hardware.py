"""verify.py on the enclave receipt copies: the general checks at Rekor's time, and the controls.

What must hold:
- each receipt passes the general checks with exit 0 (the two 17 Oct receipts, pinned to
  v0.1.29; the registry's fixture, pinned to v0.1.28, the tag its referenceValue names).
  The fixture is a known exception: tinfoil 0.16.0 rejects its platform endorsements, which
  come from a source Tinfoil no longer trusts. The test below holds that exact reason, so any
  other failure, or a pass, shows. OpenMined's 9 Oct registry record, whose endorsements come
  from the current source, passes;
- each control is rejected: the current time, the wrong tag, one flipped bit in the hardware
  report, a wrong nonce, and a receipt forged as in the published attack.

Hardware (2a) runs the real tinfoil 0.16.0 verifier, offline. Every tampered receipt is a copy
in tmp_path.
"""

import base64
import copy
import json
from datetime import timedelta

import pytest
from tinfoil.verifier import VerifyError

import mock_receipt
import verify
from conftest import FIXTURE, OCT17, REAL, RECORD_9OCT, needs, run, statuses, verdict_line

GENERAL = {"1": "PASS", "2a": "PASS", "2b": "SKIPPED", "3a": "PASS", "3b": "PASS", "4": "PASS", "5a": "PASS",
           "5b": "PASS", "8": "PASS"}
# What tinfoil 0.16.0 says about the registry fixture (7 Oct): its platform endorsements were signed from
# tinfoilsh/platform-endorsements (tag v0.0.16), and tinfoil 0.16.0 accepts only tinfoilsh/cvmimage.
FIXTURE_PLATFORM_ERROR = ("verifying platform endorsements: platform endorsements repo "
                          "'tinfoilsh/platform-endorsements' does not equal 'tinfoilsh/cvmimage'")
OCT17_IDS = [e.name for e in OCT17]


def general(steps: dict) -> dict:
    """The general steps' statuses (2c, the GPU evidence, is reported only when the report carries some;
    6a and 6b are the eval checks, reported for eval receipts only)."""
    return {s: status for s, status in statuses(steps).items() if s not in ("2c", "6a", "6b")}


def full(e, receipt=None, release=None, rekor=True, job_dir=True, extra=()):
    argv = [receipt or e.receipt, "--tinfoil-release", release or e.release]
    argv += ["--rekor-entry", e.rekor] if rekor else []
    argv += ["--job-dir", e.job_dir] if job_dir else []
    return argv + list(extra)


def envelope_of(e) -> dict:
    return json.loads(e.receipt.read_text())


def binding_of(envelope: dict) -> dict:
    return mock_receipt.payload(envelope)["predicate"]["execution"]["attestation"]["keyBinding"]


def rekor_time(e):
    return verify.rekor_check(e.rekor, envelope_of(e), binding_of(envelope_of(e)), {})["time"]


def write(tmp_path, envelope: dict, name="receipt.dsse.json"):
    path = tmp_path / name
    path.write_text(json.dumps(envelope))
    return path


# ------------------------------------------------------------------ the receipts at Rekor's time


@needs(*OCT17)
@pytest.mark.parametrize("e", OCT17, ids=OCT17_IDS)
def test_a_17_oct_receipt_passes_the_general_checks_at_its_rekor_time(capsys, e):
    code, steps, out = run(capsys, full(e))
    assert code == 0, out
    assert general(steps) == GENERAL, out
    assert statuses(steps)["2c"] == "SKIPPED" and "not appraised" in steps["2c"][1]  # the GPU is never claimed
    assert f"at Rekor's integratedTime {rekor_time(e):%Y-%m-%dT%H:%M:%SZ} (step 8)" in steps["2a"][1]
    assert "OpenMined/syft-enclave-tinfoil@v0.1.29" in steps["2a"][1]
    assert verdict_line(out).startswith(
        "VERDICT: VERIFIED, signer tied to hardware; caveat: both approvers and the operator are OpenMined; this "
        "receipt is only as good as the review of every job approved on that boot ("), out


@needs(RECORD_9OCT)
def test_the_9_oct_registry_record_passes_the_general_checks_at_its_rekor_time(capsys):
    """Signed two days after the fixture, its platform endorsements already come from tinfoilsh/cvmimage."""
    code, steps, out = run(capsys, full(RECORD_9OCT))
    assert code == 0 and general(steps) == GENERAL, out
    assert "at Rekor's integratedTime 2026-10-09T10:58:33Z (step 8)" in steps["2a"][1]
    assert out.startswith("receipt receipt.dsse.json: sha256 967d05c6ba48ee08cee034ccd5d3e4c6036969b8db8648bab1b7bdc0131a1913")


@needs(FIXTURE)
def test_the_registry_fixture_fails_only_2a_and_only_on_its_platform_endorsements(capsys):
    """The known exception, pinned exactly: any other failure, or a pass, shows up. Not worked around:
    accepting the old endorsement source would change what the verifier trusts."""
    code, steps, out = run(capsys, full(FIXTURE))
    assert code == 1
    assert general(steps) == {**GENERAL, "2a": "FAIL"} and "2c" not in steps, out
    assert "at Rekor's integratedTime 2026-10-07T10:27:55Z" in steps["2a"][1]
    assert FIXTURE_PLATFORM_ERROR in steps["2a"][1], out
    # 2a fails, so 3a reads the release file as a file you supplied and says so.
    assert "NOT authenticated: 2a did not pass" in steps["3a"][1], out


@needs(FIXTURE)
def test_the_registry_fixture_names_v0_1_28():
    reference = mock_receipt.payload(envelope_of(FIXTURE))["predicate"]["execution"]["attestation"]["referenceValue"]
    assert reference["tag"] == "v0.1.28"


# ------------------------------------------------------------------ control: the current time


@needs(*OCT17)
@pytest.mark.parametrize("e", OCT17, ids=OCT17_IDS)
def test_control_the_current_time_is_rejected(capsys, e):
    """Without Rekor's time, 2a is judged now: the freshness witnesses are stale, so it is not verified."""
    with pytest.raises(VerifyError, match="freshness witness is stale"):
        verify.appraise(binding_of(envelope_of(e)), e.release, verify.utcnow())

    code, steps, out = run(capsys, full(e, rekor=False))
    assert code == 2 and statuses(steps)["2a"] == "SKIPPED", out
    assert "not current now" in steps["2a"][1] and "at the current time" in steps["2a"][1]
    assert verdict_line(out).startswith("VERDICT: NOT VERIFIED: signer not tied to hardware")


@needs(REAL)
def test_control_a_rekor_time_moved_by_an_hour_is_not_used(capsys, tmp_path):
    """integratedTime is used only once Rekor's signature over it verifies (step 8). A Rekor entry that
    fails leaves 2a with no time: it is not judged at the current time instead. Exit 1."""
    saved = json.loads(REAL.rekor.read_text())
    saved["integratedTime"] = saved["entry"]["integratedTime"] = saved["entry"]["integratedTime"] - 3600
    entry = tmp_path / "rekor-entry.json"
    entry.write_text(json.dumps(saved))
    code, steps, out = run(capsys, [REAL.receipt, "--tinfoil-release", REAL.release, "--rekor-entry", entry,
                                    "--job-dir", REAL.job_dir])
    assert code == 1 and statuses(steps)["8"] == "FAIL" and "signed entry timestamp" in steps["8"][1], out
    assert statuses(steps)["2a"] == "SKIPPED" and steps["2a"][1].startswith("no authenticated time"), out
    assert "at the current time" not in steps["2a"][1] and "VERDICT: FAIL" in out


@needs(REAL)
def test_control_eight_days_after_the_rekor_time_the_witnesses_are_stale():
    """The 7-day freshness bound, judged at Rekor's time plus 8 days: rejected."""
    with pytest.raises(VerifyError, match="freshness witness is stale"):
        verify.appraise(binding_of(envelope_of(REAL)), REAL.release, rekor_time(REAL) + timedelta(days=8))


# ------------------------------------------------------------------ control: the wrong tag


@needs(*OCT17)
@pytest.mark.parametrize("e", OCT17, ids=OCT17_IDS)
def test_control_the_wrong_tag_is_rejected(capsys, e):
    code, steps, out = run(capsys, full(e, release="OpenMined/syft-enclave-tinfoil@v0.1.28"))
    assert code == 1 and statuses(steps)["2a"] == "FAIL", out
    assert "code source ref 'refs/tags/v0.1.29' does not match tag 'v0.1.28'" in steps["2a"][1]
    # 3a reads v0.1.28's release file as a file you supplied (2a failed): its config is not this receipt's.
    assert statuses(steps)["3a"] == "FAIL" and "the receipt's configDigest is" in steps["3a"][1]


@needs(FIXTURE)
def test_control_the_wrong_tag_is_rejected_on_the_fixture(capsys):
    code, steps, out = run(capsys, full(FIXTURE, release="OpenMined/syft-enclave-tinfoil@v0.1.29"))
    assert code == 1 and "code source ref 'refs/tags/v0.1.28' does not match tag 'v0.1.29'" in steps["2a"][1], out


@needs(REAL)
def test_control_another_repository_is_rejected():
    with pytest.raises(VerifyError):
        verify.appraise(binding_of(envelope_of(REAL)), "tinfoilsh/confidential-model-router@v0.0.155", rekor_time(REAL))


# ------------------------------------------------------------------ control: one flipped bit in the report


def flip_report_bit(binding: dict, offset: int = 0x90) -> None:
    """One bit of the SEV-SNP report (0x90: MEASUREMENT, inside the AMD-signed part)."""
    report = bytearray(base64.b64decode(binding["cpu_evidence"]["report_base64"]))
    report[offset] ^= 0x01
    binding["cpu_evidence"]["report_base64"] = base64.b64encode(bytes(report)).decode()


@needs(*OCT17)
@pytest.mark.parametrize("e", OCT17, ids=OCT17_IDS)
@pytest.mark.parametrize("offset", [0x90, 0x50], ids=["measurement", "report-data"])
def test_control_one_flipped_bit_in_the_hardware_report_is_rejected_by_2a(e, offset):
    binding = copy.deepcopy(binding_of(envelope_of(e)))
    verify.appraise(binding, e.release, rekor_time(e))  # untouched, it passes
    flip_report_bit(binding, offset)
    with pytest.raises(VerifyError, match="quote"):
        verify.appraise(binding, e.release, rekor_time(e))


@needs(REAL)
def test_control_one_flipped_bit_in_a_receipt_s_report_fails_the_receipt(capsys, tmp_path):
    """In the receipt itself the report is signed too, so step 1 fails first."""
    envelope = envelope_of(REAL)
    statement = mock_receipt.payload(envelope)
    flip_report_bit(statement["predicate"]["execution"]["attestation"]["keyBinding"])
    envelope["payload"] = base64.b64encode(verify.canonical_json(statement)).decode()
    code, steps, out = run(capsys, full(REAL, receipt=write(tmp_path, envelope)))
    assert code == 1 and statuses(steps)["1"] == "FAIL", out


# ------------------------------------------------------------------ control: a wrong nonce


@needs(*OCT17)
@pytest.mark.parametrize("e", OCT17, ids=OCT17_IDS)
def test_control_a_wrong_nonce_is_rejected_by_2a(e):
    binding = binding_of(envelope_of(e))
    nonce = bytearray(bytes.fromhex(binding["challenge"]["nonce"]))
    nonce[0] ^= 0x01
    with pytest.raises(VerifyError):
        verify.appraise(binding, e.release, rekor_time(e), nonce=bytes(nonce))


@needs(REAL)
def test_control_a_wrong_nonce_in_the_receipt_fails_it(capsys, tmp_path):
    envelope = envelope_of(REAL)
    statement = mock_receipt.payload(envelope)
    challenge = statement["predicate"]["execution"]["attestation"]["keyBinding"]["challenge"]
    challenge["nonce"] = ("0" if challenge["nonce"][0] != "0" else "1") + challenge["nonce"][1:]
    envelope["payload"] = base64.b64encode(verify.canonical_json(statement)).decode()
    code, steps, out = run(capsys, full(REAL, receipt=write(tmp_path, envelope)))
    assert code == 1 and statuses(steps)["1"] == "FAIL" and "report data" in steps["1"][1], out


# ------------------------------------------------------------------ control: the published attack


def change_result(statement: dict) -> None:
    statement["predicate"]["results"]["val_loss"] = 1.0


@needs(*OCT17)
@pytest.mark.parametrize("e", OCT17, ids=OCT17_IDS)
def test_control_the_published_attack_is_rejected_by_2a_at_the_rekor_time(e):
    """Change a result, sign with a new key, put the new key in the receipt: the hardware report's own
    REPORT_DATA still commits to the enclave's key, so tinfoil rejects the forged binding."""
    forged, _ = mock_receipt.forge(envelope_of(e), change_result)
    with pytest.raises(VerifyError, match="REPORT_DATA"):
        verify.appraise(binding_of(forged), e.release, rekor_time(e))


@needs(*OCT17)
@pytest.mark.parametrize("e", OCT17, ids=OCT17_IDS)
def test_control_a_receipt_forged_as_in_the_published_attack_is_rejected(capsys, tmp_path, monkeypatch, e):
    """The whole receipt. The signature, the consent digest, the code and the config all pass: only
    2a catches it, whatever the forger does about Rekor."""
    forged, forger = mock_receipt.forge(envelope_of(e), change_result)
    receipt = write(tmp_path, forged)

    # With the real receipt's Rekor entry: step 8 fails (the entry is not this receipt's), so 2a gets no
    # authenticated time and is not judged. Exit 1.
    code, steps, out = run(capsys, full(e, receipt=receipt))
    assert code == 1 and statuses(steps)["8"] == "FAIL", out
    assert statuses(steps)["2a"] == "SKIPPED" and steps["2a"][1].startswith("no authenticated time"), out
    assert {s: statuses(steps)[s] for s in ("1", "3a", "3b", "4", "5a", "5b")} == dict.fromkeys(
        ("1", "3a", "3b", "4", "5a", "5b"), "PASS"), out

    # With no Rekor entry: judged now, 2a is "not current now" before tinfoil reaches the key (it stops
    # at the first layer that fails): NOT VERIFIED, exit 2.
    code, steps, out = run(capsys, full(e, receipt=receipt, rekor=False))
    assert code == 2 and statuses(steps)["2a"] == "SKIPPED" and "NOT VERIFIED" in out, out

    # With an entry for the forged receipt in a log we pinned, at the real receipt's time (the forger
    # cannot get Rekor to sign an old time; a test log can): 2a runs then, and fails on REPORT_DATA.
    from test_verify_rekor import fake_entry, test_log_key

    key = test_log_key(tmp_path, monkeypatch)
    entry = tmp_path / "forged-rekor-entry.json"
    entry.write_text(json.dumps(fake_entry(forged, mock_receipt.pem(forger.public_key()), key,
                                           int(rekor_time(e).timestamp()))))
    code, steps, out = run(capsys, [receipt, "--tinfoil-release", e.release, "--rekor-entry", entry,
                                    "--job-dir", e.job_dir])
    assert code == 1 and general(steps) == {**GENERAL, "2a": "FAIL"}, out
    assert "at Rekor's integratedTime" in steps["2a"][1] and "REPORT_DATA" in steps["2a"][1], out

    # Without --tinfoil-release nothing ties the key to hardware: not verified.
    code, steps, out = run(capsys, [receipt, "--job-dir", e.job_dir])
    assert code == 2 and statuses(steps)["1"] == "PASS" and "NOT VERIFIED" in out, out


@needs(REAL)
def test_control_the_forger_s_own_key_as_expected_key_is_only_a_supplied_key(capsys, tmp_path):
    """Handed the forger's key (and the release's real config), the forgery is VERIFIED against a key
    you supplied: exit 3, never 0. Asked for hardware, 2a still fails it."""
    forged, forger = mock_receipt.forge(envelope_of(REAL), change_result)
    receipt = write(tmp_path, forged)
    pem = tmp_path / "forger.pem"
    pem.write_bytes(mock_receipt.pem(forger.public_key()))
    config = tmp_path / "tinfoil-config.yml"
    config.write_bytes(verify.release_deployment(verify.deployment_path(REAL.release).read_bytes())["config"])
    code, steps, out = run(capsys, [receipt, "--expected-key", pem, "--job-dir", REAL.job_dir, "--tinfoil-config", config])
    assert code == 3 and statuses(steps)["2b"] == "PASS" and statuses(steps)["2a"] == "SKIPPED", out
    assert "--expected-key is only as trustworthy as the place you got the key from." in out
    assert verdict_line(out).startswith("VERDICT: VERIFIED against a key you supplied, not checked against hardware")

    # With --tinfoil-release too, but no Rekor time: 2a is "not current now", so the supplied key is still
    # the only anchor (exit 3). The hardware rejection needs a time: see the test above.
    code, steps, out = run(capsys, full(REAL, receipt=receipt, rekor=False, extra=["--expected-key", pem]))
    assert code == 3 and statuses(steps)["2a"] == "SKIPPED" and statuses(steps)["2b"] == "PASS", out


# ------------------------------------------------------------------ time-bound or not


def test_only_time_bound_messages_count_as_not_current():
    assert verify.time_bound(Exception("provenance: verifying code freshness: freshness witness is stale"))
    assert verify.time_bound(Exception("quote: amd-crl collateral is outside its validity window (...)"))
    assert not verify.time_bound(Exception("quote: report signature verification error"))
    assert not verify.time_bound(Exception(FIXTURE_PLATFORM_ERROR))


def test_the_caveat_says_only_what_verify_py_knows():
    owners = sorted(verify.OPENMINED_ACCOUNTS)
    review = "this receipt is only as good as the review of every job approved on that boot"
    assert verify.trust_caveat(owners, None) is None
    assert verify.trust_caveat(owners, "hardware") == verify.trust_caveat(owners, "supplied key")
    assert verify.trust_caveat(owners, "hardware") == f"both approvers and the operator are OpenMined; {review}"
    assert verify.trust_caveat(["a@example.org", "b@example.net"], "hardware") == review
    assert verify.trust_caveat([], "hardware") == review
