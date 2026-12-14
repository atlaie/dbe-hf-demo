"""verify.py step 8: a Rekor entry, checked offline; and the time it hands to step 2a.

Two kinds of test:
- The three enclave receipt copies with their entries (the two 17 Oct ones as
  saved when they were logged, the registry fixture's as Rekor's own answer for its log
  index), and Rekor's key pinned in tools/rekor/rekor-keys.json; untouched they pass, and
  tampered copies fail. Skipped without receipts/, which is not in the repo.
- A mock receipt in a small fake log signed by a test key, to show each check can fail on its
  own. Adapted from an earlier enclave demo's tests.
"""

import base64
import hashlib
import json
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

import mock_receipt
import verify
from conftest import FIXTURE, OCT17, REAL, RECORD_9OCT, REHEARSAL, ROOT, needs, run, statuses

ENCLAVES = [*OCT17, FIXTURE, RECORD_9OCT]


# ------------------------------------------------------------------ the enclave receipts


@needs(*ENCLAVES)
@pytest.mark.parametrize("e", ENCLAVES, ids=[e.name for e in ENCLAVES])
def test_a_logged_receipt_passes_step_8_and_reports_its_time(capsys, e):
    saved = verify.load_rekor_entry(e.rekor)
    code, steps, out = run(capsys, [e.receipt, "--rekor-entry", e.rekor, "--job-dir", e.job_dir])
    status, line = steps["8"]
    logged = datetime.fromtimestamp(saved["integratedTime"], timezone.utc)
    assert status == "PASS", out
    assert f"logIndex {saved['logIndex']}, integratedTime {logged:%Y-%m-%dT%H:%M:%SZ}" in line
    assert "inclusion proof leads to a checkpoint it signed" in line


@needs(FIXTURE)
def test_rekor_s_own_answer_reads_like_a_saved_entry():
    raw = json.loads(FIXTURE.rekor.read_text())
    saved = verify.load_rekor_entry(FIXTURE.rekor)
    assert list(raw) == [saved["uuid"]] and saved["logIndex"] == 3129204433
    assert saved["entry"] is not None and saved["integratedTime"] == raw[saved["uuid"]]["integratedTime"]


@needs(REAL, REHEARSAL)
@pytest.mark.parametrize("tamper, error", [
    ("time", "signed entry timestamp does not verify"),
    ("proof", "inclusion proof does not lead"),
    ("checkpoint", "checkpoint is not signed"),
    ("other receipt", "envelope hash is not this receipt's"),
])
def test_a_tampered_copy_of_a_logged_entry_fails_step_8(capsys, tmp_path, tamper, error):
    saved = json.loads(REAL.rekor.read_text())
    proof = saved["entry"]["verification"]["inclusionProof"]
    receipt = REAL.receipt
    if tamper == "time":
        saved["integratedTime"] = saved["entry"]["integratedTime"] = saved["entry"]["integratedTime"] - 3600
    elif tamper == "proof":
        proof["hashes"][0] = ("0" if proof["hashes"][0][0] != "0" else "1") + proof["hashes"][0][1:]
    elif tamper == "checkpoint":
        text, _, sig = proof["checkpoint"].partition("\n\n")
        proof["checkpoint"] = text + "\n\n" + sig.replace(sig.split(" ")[-1][:8], "AAAAAAAA", 1)
    elif tamper == "other receipt":
        receipt = REHEARSAL.receipt
    copied = tmp_path / "rekor-entry.json"
    copied.write_text(json.dumps(saved))
    code, steps, out = run(capsys, [receipt, "--rekor-entry", copied])
    assert code == 1 and steps["8"][0] == "FAIL" and error in steps["8"][1], out


# ------------------------------------------------------------------ a fake log, a test key


def mth(leaves: list[bytes]) -> bytes:
    if len(leaves) == 1:
        return leaves[0]
    k = 1 << ((len(leaves) - 1).bit_length() - 1)
    return hashlib.sha256(b"\x01" + mth(leaves[:k]) + mth(leaves[k:])).digest()


def audit_path(m: int, leaves: list[bytes]) -> list[bytes]:
    if len(leaves) == 1:
        return []
    k = 1 << ((len(leaves) - 1).bit_length() - 1)
    if m < k:
        return audit_path(m, leaves[:k]) + [mth(leaves[k:])]
    return audit_path(m - k, leaves[k:]) + [mth(leaves[:k])]


def dsse_body(envelope: dict, signer_pem: bytes) -> bytes:
    """A Rekor dsse 0.0.1 entry body for *envelope*, as Rekor stores what upload_to_rekor sends (json.dumps)."""
    return json.dumps({"apiVersion": "0.0.1", "kind": "dsse", "spec": {
        "envelopeHash": {"algorithm": "sha256", "value": hashlib.sha256(json.dumps(envelope).encode()).hexdigest()},
        "payloadHash": {"algorithm": "sha256", "value": hashlib.sha256(base64.b64decode(envelope["payload"])).hexdigest()},
        "signatures": [{"signature": envelope["signatures"][0]["sig"],
                        "verifier": base64.b64encode(signer_pem).decode()}],
    }}, sort_keys=True, separators=(",", ":")).encode()


def fake_entry(envelope: dict, signer_pem: bytes, key, integrated: int, index: int = 3, size: int = 7) -> dict:
    """A Rekor-shaped entry for *envelope*, at *index* in a log of *size*, signed by *key*."""
    body = dsse_body(envelope, signer_pem)
    leaf = hashlib.sha256(b"\x00" + body).digest()
    leaves = [hashlib.sha256(b"\x00other %d" % i).digest() for i in range(size)]
    leaves[index] = leaf
    root = mth(leaves)
    der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    log_id = hashlib.sha256(der).hexdigest()
    entry = {"body": base64.b64encode(body).decode(), "integratedTime": integrated, "logID": log_id,
             "logIndex": 1000 + index}
    signed = json.dumps(entry, sort_keys=True, separators=(",", ":")).encode()
    note = f"test-log - 42\n{size}\n{base64.b64encode(root).decode()}\n"
    note_sig = bytes.fromhex(log_id)[:4] + key.sign(note.encode(), ec.ECDSA(hashes.SHA256()))
    entry["verification"] = {
        "signedEntryTimestamp": base64.b64encode(key.sign(signed, ec.ECDSA(hashes.SHA256()))).decode(),
        "inclusionProof": {"logIndex": index, "treeSize": size, "rootHash": root.hex(),
                           "hashes": [h.hex() for h in audit_path(index, leaves)],
                           "checkpoint": note + "\n— test-log " + base64.b64encode(note_sig).decode() + "\n"}}
    return {"schema": verify.REKOR_ENTRY_SCHEMA, "uuid": "00" * 8 + leaf.hex(), "logIndex": entry["logIndex"],
            "integratedTime": integrated, "url": "test", "entry": entry}


def test_log_key(tmp_path, monkeypatch):
    """A test key, pinned in place of Rekor's for this test."""
    key = ec.generate_private_key(ec.SECP256R1())
    der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    keys = tmp_path / "rekor-keys.json"
    keys.write_text(json.dumps({"tlogs": [{"baseUrl": "test", "publicKey": {
        "rawBytes": base64.b64encode(der).decode(), "keyDetails": "PKIX_ECDSA_P256_SHA_256"},
        "logId": {"keyId": base64.b64encode(hashlib.sha256(der).digest()).decode()}}]}))
    monkeypatch.setattr(verify, "REKOR_KEYS", keys)
    return key


test_log_key.__test__ = False  # a helper, not a test


@pytest.fixture
def test_log(tmp_path, monkeypatch):
    return test_log_key(tmp_path, monkeypatch)


@pytest.fixture
def mock(tmp_path):
    return mock_receipt.write_mock(tmp_path / "mock")


def write(tmp_path, saved) -> str:
    path = tmp_path / "entry.json"
    path.write_text(json.dumps(saved))
    return str(path)


def now() -> int:
    return int(datetime.now(timezone.utc).timestamp())


def entry_for(mock, key, integrated, **kw):
    envelope = json.loads(mock["receipt"].read_text())
    return fake_entry(envelope, mock["key"].read_bytes(), key, integrated, **kw)


@pytest.mark.parametrize("size, index", [(1, 0), (2, 1), (7, 3), (7, 6), (16, 9)])
def test_an_entry_in_a_fake_log_passes(mock, test_log, tmp_path, capsys, size, index):
    saved = entry_for(mock, test_log, now(), index=index, size=size)
    code, steps, out = run(capsys, [mock["receipt"], "--rekor-entry", write(tmp_path, saved)])
    assert steps["8"][0] == "PASS", out


def test_rekor_s_raw_answer_format_passes_too(mock, test_log, tmp_path, capsys):
    saved = entry_for(mock, test_log, now())
    code, steps, out = run(capsys, [mock["receipt"], "--rekor-entry", write(tmp_path, {saved["uuid"]: saved["entry"]})])
    assert steps["8"][0] == "PASS", out


@pytest.mark.parametrize("change, error", [
    ("moved time", "signed entry timestamp does not verify"),
    ("wrong sibling", "inclusion proof does not lead"),
    ("before the job finished", "is before the job finished"),
    ("unpinned log", "no pinned Rekor key"),
    ("saved time differs", "saved integratedTime differs"),
])
def test_each_check_on_a_fake_entry_can_fail(mock, test_log, tmp_path, capsys, monkeypatch, change, error):
    saved = entry_for(mock, test_log, 0 if change == "before the job finished" else now())
    if change == "moved time":
        saved["integratedTime"] = saved["entry"]["integratedTime"] = saved["entry"]["integratedTime"] + 60
    elif change == "wrong sibling":
        saved["entry"]["verification"]["inclusionProof"]["hashes"][1] = "00" * 32
    elif change == "unpinned log":
        monkeypatch.setattr(verify, "REKOR_KEYS", ROOT / "tools" / "rekor" / "rekor-keys.json")
    elif change == "saved time differs":
        saved["integratedTime"] += 1
    code, steps, out = run(capsys, [mock["receipt"], "--rekor-entry", write(tmp_path, saved)])
    assert code == 1 and steps["8"][0] == "FAIL" and error in steps["8"][1], out


def test_an_entry_for_another_receipt_fails(mock, test_log, tmp_path, capsys):
    other = mock_receipt.write_mock(tmp_path / "other")
    saved = entry_for(other, test_log, now())
    code, steps, out = run(capsys, [mock["receipt"], "--rekor-entry", write(tmp_path, saved)])
    assert code == 1 and steps["8"][0] == "FAIL"
    assert "payload hash is not this receipt's" in steps["8"][1] and "signature is not this receipt's" in steps["8"][1]


def test_an_unreadable_entry_fails_step_8_without_crashing(mock, tmp_path, capsys):
    code, steps, out = run(capsys, [mock["receipt"], "--rekor-entry", write(tmp_path, {"a": 1, "b": 2})])
    assert code == 1 and steps["8"][0] == "FAIL" and "could not check" in steps["8"][1], out


def test_without_an_entry_step_8_says_what_to_pass(mock, capsys):
    code, steps, out = run(capsys, [mock["receipt"]])
    assert steps["8"] == ("SKIPPED", "needs a real enclave: Rekor (a local mock receipt; only an enclave receipt "
                                     "is worth logging)")
    assert statuses(steps)["1"] == "PASS"
