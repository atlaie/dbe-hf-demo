"""verify.py's general steps on synthetic receipts (tests/mock_receipt.py), with no enclave.

A mock receipt carries no hardware report, so 2a cannot pass and the best verdict is exit 3,
"VERIFIED against a key you supplied". Each tamper test changes a copy and checks which steps
fail and which exit code the verifier gives (1 a step failed, 2 not verified, 3 supplied key).
Adapted from an earlier enclave demo's verifier tests, minus the steps specific to that demo.
"""

import base64
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import mock_receipt
import verify
from conftest import run, statuses, verdict_line

ALL_PASS = {"1": "PASS", "2a": "SKIPPED", "2b": "PASS", "3a": "PASS", "3b": "SKIPPED", "4": "PASS",
            "5a": "PASS", "5b": "PASS", "8": "SKIPPED"}


@pytest.fixture
def mock(tmp_path):
    return mock_receipt.write_mock(tmp_path / "mock")


def argv(m, receipt=None, config=True, job=True, key=True, extra=()):
    out = [receipt or m["receipt"]]
    out += ["--tinfoil-config", m["config"]] if config else []
    out += ["--job-dir", m["job"]] if job else []
    out += ["--expected-key", m["key"]] if key else []
    return out + list(extra)


def load(m) -> tuple[dict, dict]:
    envelope = json.loads(m["receipt"].read_text())
    return envelope, mock_receipt.payload(envelope)


def resign(m, statement, key=None) -> None:
    m["receipt"].write_text(json.dumps(mock_receipt.sign(statement, key or m["private_key"])))


def test_untouched_mock_is_verified_only_against_the_supplied_key(capsys, mock):
    code, steps, out = run(capsys, argv(mock))
    assert code == 3 and statuses(steps) == ALL_PASS, out
    assert verdict_line(out).startswith(
        "VERDICT: VERIFIED against a key you supplied, not checked against hardware; NOT checked against Rekor (step 8 "
        "skipped: no Rekor entry); caveat: both approvers and the operator are OpenMined; this receipt is only as "
        "good as the review of every job approved on that boot (")
    assert "SKIPPED  2a   needs a real enclave" in out and "SKIPPED  8    needs a real enclave" in out
    assert "Step 1 alone accepts a receipt signed with any key" in out
    assert "Cannot be read (not in the receipt):\n  - the root launcher" in out
    assert "the registry's record id" in out.splitlines()[0]


def test_without_flags_nothing_is_claimed_and_it_is_not_verified(capsys, mock):
    code, steps, out = run(capsys, argv(mock, config=False, job=False, key=False))
    assert code == 2
    assert {s: statuses(steps)[s] for s in ("2b", "3a", "4", "5a")} == dict.fromkeys(("2b", "3a", "4", "5a"), "SKIPPED")
    assert "NOT VERIFIED: signer not tied to hardware; also not given: --job-dir, --tinfoil-release (with its --tinfoil-deployment) or --tinfoil-config" in out


def test_a_supplied_key_alone_is_not_enough(capsys, mock):
    code, steps, out = run(capsys, argv(mock, config=False, job=False))
    assert code == 2 and statuses(steps)["2b"] == "PASS"
    assert "NOT VERIFIED: not given: --job-dir, --tinfoil-release (with its --tinfoil-deployment) or --tinfoil-config, so steps 3a, 4, 5a did not run" in out
    code, _, out = run(capsys, argv(mock, job=False))
    assert code == 2 and "NOT VERIFIED: not given: --job-dir, so steps 5a did not run" in out


def test_the_release_flag_on_a_mock_receipt_fails_2a(capsys, mock):
    code, steps, out = run(capsys, argv(mock, extra=["--tinfoil-release", "OpenMined/syft-enclave-tinfoil@v0.1.28"]))
    assert code == 1 and statuses(steps)["2a"] == "FAIL" and "carries no hardware report" in out


# ------------------------------------------------------------ tampering


def test_a_byte_changed_in_the_payload_fails_the_signature(capsys, mock):
    envelope, _ = load(mock)
    payload = base64.b64decode(envelope["payload"])
    i = payload.index(b"benchmark_owner@") + 3  # still valid JSON afterwards
    envelope["payload"] = base64.b64encode(payload[:i] + bytes([payload[i] ^ 1]) + payload[i + 1:]).decode()
    mock["receipt"].write_text(json.dumps(envelope))
    code, steps, _ = run(capsys, argv(mock))
    assert code == 1 and statuses(steps)["1"] == "FAIL"


def test_a_receipt_signed_by_another_key_fails_the_signature(capsys, mock):
    _, statement = load(mock)
    resign(mock, statement, Ed25519PrivateKey.generate())
    code, steps, out = run(capsys, argv(mock))
    assert code == 1 and statuses(steps)["1"] == "FAIL" and "no signature in the envelope verifies" in out


def test_another_payload_type_or_predicate_type_fails(capsys, mock):
    envelope, statement = load(mock)
    envelope["payloadType"] = "application/json"
    mock["receipt"].write_text(json.dumps(envelope))
    assert run(capsys, argv(mock))[0] == 1
    statement["predicateType"] = "https://openmined.org/syft-enclave/receipt/v2"
    resign(mock, statement)
    code, steps, out = run(capsys, argv(mock))
    assert code == 1 and statuses(steps)["1"] == "FAIL" and "predicateType" in out


def test_report_data_not_derived_from_the_nonce_fails_the_signature(capsys, mock):
    _, statement = load(mock)
    statement["predicate"]["execution"]["attestation"]["keyBinding"]["challenge"]["nonce"] = "cd" * 32
    resign(mock, statement)
    code, steps, out = run(capsys, argv(mock))
    assert code == 1 and statuses(steps)["1"] == "FAIL" and "report data" in out


def change_code(statement) -> None:
    for entry in statement["predicate"]["job"]["code"]:
        if entry["path"] == "main.py":
            entry["content"] += "# changed after approval\n"
            entry["sha256"] = verify.sha256(entry["content"].encode())


def test_code_changed_with_a_stale_digest_fails_consent(capsys, mock):
    _, statement = load(mock)
    change_code(statement)
    resign(mock, statement)
    code, steps, _ = run(capsys, argv(mock))
    assert code == 1 and statuses(steps)["4"] == "FAIL" and statuses(steps)["5a"] == "FAIL"


def test_code_changed_with_a_recomputed_digest_fails_only_the_job_folder(capsys, mock):
    """Step 4 is a consistency check: recompute the digest and it passes. Only 5a, against a job
    folder that did not come from whoever signed, catches changed code."""
    _, statement = load(mock)
    change_code(statement)
    statement["predicate"]["consent"]["manifestDigest"] = verify.sha256(
        verify.canonical_json(statement["predicate"]["job"]["code"]))
    resign(mock, statement)
    code, steps, _ = run(capsys, argv(mock))
    assert code == 1 and statuses(steps) == {**ALL_PASS, "5a": "FAIL"}
    code, steps, _ = run(capsys, argv(mock, job=False))
    assert code == 2 and statuses(steps) == {**ALL_PASS, "5a": "SKIPPED"}


def test_content_that_does_not_hash_to_its_listed_sha256_fails_5b(capsys, mock):
    _, statement = load(mock)
    statement["predicate"]["outputs"][0]["content"] = '{"accuracy": 0.9}\n'
    resign(mock, statement)
    code, steps, out = run(capsys, argv(mock))
    assert code == 1 and statuses(steps)["5b"] == "FAIL" and "outputs results.json" in out


def test_an_approval_missing_fails_consent(capsys, mock):
    _, statement = load(mock)
    statement["predicate"]["consent"]["approvals"].pop()
    resign(mock, statement)
    code, steps, _ = run(capsys, argv(mock))
    assert code == 1 and statuses(steps)["4"] == "FAIL"


def test_a_config_other_than_the_receipt_s_fails_3a(capsys, mock):
    mock["config"].write_text(mock["config"].read_text() + "# edited\n")
    code, steps, _ = run(capsys, argv(mock))
    assert code == 1 and statuses(steps)["3a"] == "FAIL"


# ------------------------------------------------------------ forgery


def test_own_key_and_own_key_binding_fails_only_the_key_pin(capsys, mock):
    """A forger who lists their own key passes every check but the key layer (2b here, 2a on an enclave)."""
    envelope, _ = load(mock)
    forged, _ = mock_receipt.forge(envelope, lambda s: s["predicate"]["results"]["metrics"].update(accuracy=1.0))
    mock["receipt"].write_text(json.dumps(forged))
    code, steps, _ = run(capsys, argv(mock))
    assert code == 1 and statuses(steps) == {**ALL_PASS, "2b": "FAIL"}
    code, steps, out = run(capsys, argv(mock, key=False))
    assert code == 2 and statuses(steps) == {**ALL_PASS, "2b": "SKIPPED"} and "NOT VERIFIED" in out


# ------------------------------------------------------------ unreadable content


def _set_code(statement, path, **fields):
    for entry in statement["predicate"]["job"]["code"]:
        if entry["path"] == path:
            entry.update(fields)


MALFORMED = {
    "a code entry has bad base64": (lambda s: _set_code(s, "main.py", content="%%%", encoding="base64"), "5b"),
    "an approval has no party": (lambda s: s["predicate"]["consent"]["approvals"][0].pop("party"), "4"),
    "outputs is not a list": (lambda s: s["predicate"].__setitem__("outputs", {"a": 1}), "5b"),
    "job.code is not a list": (lambda s: s["predicate"]["job"].__setitem__("code", "main.py"), "5a"),
    "consent is missing": (lambda s: s["predicate"].pop("consent"), "4"),
}


@pytest.mark.parametrize("case", sorted(MALFORMED))
def test_unreadable_content_fails_a_step_instead_of_crashing(capsys, mock, case):
    mutate, failing = MALFORMED[case]
    _, statement = load(mock)
    mutate(statement)
    resign(mock, statement)
    code, steps, _ = run(capsys, argv(mock))
    assert code == 1 and statuses(steps)["1"] == "PASS" and statuses(steps)[failing] == "FAIL"


def test_a_file_that_is_not_json_fails_step_1(capsys, mock):
    mock["receipt"].write_text("{not json")
    code, steps, _ = run(capsys, argv(mock))
    assert code == 1 and statuses(steps)["1"] == "FAIL"
