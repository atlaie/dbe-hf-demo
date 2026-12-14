"""The evaluation checks' controls, on a local mock run's receipt (tests/local_enclave.py).

The run is HFDBE_RUN, or the newest runs/local-* folder; without one these tests are skipped
(check_step2.sh makes a run and fails if they are). Every variant is made in tmp_path. A variant
"signed by the enclave" is re-signed with the run's own test key, as an enclave would sign it,
so that step 1 passes and the check under test is the one that must catch it.

The published inputs: the job staged from git with the run's local config (5a), the private
set's sha256 in bench/private_questions.sha256 (6a), and the model the run's entry pins
(job/entries/<entry>.json, 6b). These run verify.py --any-receipt with explicit flags: this
demo's own mode refuses a mock receipt outright (tests/test_verify_modes.py).
"""

import base64
import hashlib
import json
import os
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization

import verify
from conftest import ROOT, run, statuses, verdict_line
from mock_receipt import forge, payload, sign
from tools import entries
from tools.stage_job import stage_job

PUBLISHED_DATASET = (ROOT / "bench" / "private_questions.sha256").read_text().split()[0]
OTHER_REVISION = "0" * 40


def _local_run() -> Path | None:
    if os.environ.get("HFDBE_RUN"):
        return Path(os.environ["HFDBE_RUN"]).resolve()
    runs = sorted((ROOT / "runs").glob("local-*/receipt.dsse.json"))
    return runs[-1].parent if runs else None


RUN = _local_run()
pytestmark = pytest.mark.skipif(RUN is None or not (RUN / "receipt.dsse.json").is_file(),
                                reason="needs a local mock run (tests/local_enclave.py)")
# The published model of the entry the run scored (runs made before job/entries/ were the default entry).
PUBLISHED_MODEL = entries.model_ref(entries.load(
    json.loads((RUN / "local-config.json").read_text()).get("entry", entries.DEFAULT))) if RUN else None


@pytest.fixture
def published_job(tmp_path) -> Path:
    """The job as published: staged from git with the run's local config, never the runner's copy."""
    return stage_job(tmp_path / "published-job", json.loads((RUN / "local-config.json").read_text()))


def argv(receipt: Path, job_dir: Path, **flags) -> list:
    args = [receipt, "--tinfoil-config", RUN / "mock-tinfoil" / "tinfoil-config.yml",
            "--expected-key", RUN / "mock-tinfoil" / "public_key.pem", "--job-dir", job_dir,
            "--dataset-sha256", flags.get("dataset", PUBLISHED_DATASET), "--model", flags.get("model", PUBLISHED_MODEL)]
    return args


def enclave_key():
    return serialization.load_pem_private_key((RUN / "mock-tinfoil" / "private_key.pem").read_bytes(), password=None)


def resigned(tmp_path: Path, change) -> Path:
    """The run's receipt with *change*(statement) applied, signed again with the run's (mock enclave) key."""
    statement = payload(json.loads((RUN / "receipt.dsse.json").read_text()))
    change(statement)
    path = tmp_path / "variant.dsse.json"
    path.write_text(json.dumps(sign(statement, enclave_key())))
    return path


def code_entry(statement: dict, path: str) -> dict:
    return next(e for e in statement["predicate"]["job"]["code"] if e["path"] == path)


def set_code(statement: dict, path: str, text: str) -> None:
    """Replace a code file's content as the enclave would record it: content, sha256 and the consent digest."""
    entry = code_entry(statement, path)
    entry.update(content=text, sha256=hashlib.sha256(text.encode()).hexdigest())
    entry.pop("encoding", None)
    code = statement["predicate"]["job"]["code"]
    statement["predicate"]["consent"]["manifestDigest"] = verify.sha256(verify.canonical_json(code))


# ---------------------------------------------------------------- the genuine receipt


def test_the_local_receipt_verifies_against_the_published_inputs(capsys, published_job):
    code, steps, out = run(capsys, argv(RUN / "receipt.dsse.json", published_job))
    assert code == 3, out
    assert {s: statuses(steps)[s] for s in ("1", "2b", "3a", "4", "5a", "5b", "6a", "6b")} == \
        dict.fromkeys(("1", "2b", "3a", "4", "5a", "5b", "6a", "6b"), "PASS"), out
    # A mock receipt is never tied to hardware: 2a, 3b and 8 need a real enclave.
    for s in ("2a", "3b", "8"):
        assert steps[s][0] == "SKIPPED" and steps[s][1].startswith("needs a real enclave"), out
    assert "VERIFIED against a key you supplied, not checked against hardware" in verdict_line(out)


def test_the_simulated_report_counts_as_no_hardware_report():
    binding = payload(json.loads((RUN / "receipt.dsse.json").read_text()))["predicate"]["execution"]["attestation"]["keyBinding"]
    assert binding["cpu_evidence"]["report_base64"].startswith("SIMULATED-")
    assert not verify.has_hardware_report(binding)


# ---------------------------------------------------------------- tampered and forged


def test_a_tampered_receipt_fails_step_1(capsys, tmp_path, published_job):
    envelope = json.loads((RUN / "receipt.dsse.json").read_text())
    statement = payload(envelope)
    statement["predicate"]["results"]["metrics"][0]["value"] = 0.99  # a better accuracy, not re-signed
    envelope["payload"] = base64.b64encode(verify.canonical_json(statement)).decode()
    path = tmp_path / "tampered.dsse.json"
    path.write_text(json.dumps(envelope))
    code, steps, out = run(capsys, argv(path, published_job))
    assert code == 1 and statuses(steps)["1"] == "FAIL", out


def test_a_receipt_forged_with_a_new_key_fails_2b(capsys, tmp_path, published_job):
    """The published attack: change a result, sign with a new key, put that key in the receipt."""
    def better(statement):
        statement["predicate"]["results"]["metrics"][0]["value"] = 0.99
    envelope, _ = forge(json.loads((RUN / "receipt.dsse.json").read_text()), better)
    path = tmp_path / "forged.dsse.json"
    path.write_text(json.dumps(envelope))
    code, steps, out = run(capsys, argv(path, published_job))
    assert code == 1 and statuses(steps)["1"] == "PASS" and statuses(steps)["2b"] == "FAIL", out


# ---------------------------------------------------------------- a wrong dataset hash


def test_a_wrong_dataset_hash_is_rejected(capsys, published_job):
    """The genuine receipt, against a published hash it was not run on."""
    other = hashlib.sha256((ROOT / "bench" / "public_examples.jsonl").read_bytes()).hexdigest()
    code, steps, out = run(capsys, argv(RUN / "receipt.dsse.json", published_job, dataset=other))
    assert code == 1 and statuses(steps)["6a"] == "FAIL", out
    assert "not file-sha256/1" in steps["6a"][1] and "not exactly one file" in steps["6a"][1], out


def test_a_receipt_signed_over_another_dataset_is_rejected(capsys, tmp_path, published_job):
    """Signed by the enclave key, but the enclave recorded another question file, and the job said so."""
    other = "ab" * 32

    def swap(statement):
        predicate = statement["predicate"]
        predicate["evalDataset"]["digest"] = other
        for dataset in predicate["datasets"]:
            if dataset["name"] == predicate["evalDataset"]["name"]:
                for f in dataset["files"]:
                    f["sha256"] = other
    code, steps, out = run(capsys, argv(resigned(tmp_path, swap), published_job))
    assert code == 1 and statuses(steps)["1"] == "PASS" and statuses(steps)["6a"] == "FAIL", out


def test_the_job_claim_alone_cannot_name_the_published_dataset(capsys, tmp_path, published_job):
    """The job's evalDataset names the published hash, but the enclave recorded another file: 6a trusts
    the enclave's record, not the job's claim."""
    def swap_recorded_only(statement):
        predicate = statement["predicate"]
        for dataset in predicate["datasets"]:
            if dataset["name"] == predicate["evalDataset"]["name"]:
                for f in dataset["files"]:
                    f["sha256"] = "cd" * 32
    code, steps, out = run(capsys, argv(resigned(tmp_path, swap_recorded_only), published_job))
    assert code == 1 and statuses(steps)["6a"] == "FAIL" and "the enclave records that dataset's files" in steps["6a"][1], out


# ---------------------------------------------------------------- changed job code


def test_changed_job_code_is_rejected(capsys, published_job):
    """The genuine receipt, against a job folder whose score.py differs by one line."""
    score = published_job / "score.py"
    score.write_text(score.read_text().replace('ANSWER_PREFIX = "Answer:"', 'ANSWER_PREFIX = "The answer is"'))
    code, steps, out = run(capsys, argv(RUN / "receipt.dsse.json", published_job))
    assert code == 1 and statuses(steps)["5a"] == "FAIL" and "different content: score.py" in steps["5a"][1], out


def test_a_receipt_signed_over_changed_code_is_rejected(capsys, tmp_path, published_job):
    """Signed by the enclave key over code with one changed line (both approvals recorded for it):
    the published job is what catches it."""
    def change(statement):
        text = verify.entry_bytes(code_entry(statement, "score.py")).decode()
        set_code(statement, "score.py", text.replace("correct += scorer.answer(item) == item[\"answer\"]",
                                                     "correct += 1"))
    code, steps, out = run(capsys, argv(resigned(tmp_path, change), published_job))
    assert code == 1 and statuses(steps)["5a"] == "FAIL", out
    assert statuses(steps)["4"] == "PASS" and statuses(steps)["5b"] == "PASS", out  # consistent, just not the published job


# ---------------------------------------------------------------- a wrong model revision


def test_a_wrong_model_revision_is_rejected(capsys, published_job):
    """The genuine receipt, against a published revision it did not run."""
    repo = PUBLISHED_MODEL.split("@")[0]
    code, steps, out = run(capsys, argv(RUN / "receipt.dsse.json", published_job, model=f"{repo}@{OTHER_REVISION}"))
    assert code == 1 and statuses(steps)["6b"] == "FAIL", out


def test_a_receipt_signed_over_another_revision_is_rejected(capsys, tmp_path, published_job):
    """Signed by the enclave key; the job claims another revision of the base model (subject updated)."""
    def other_revision(statement):
        base = statement["predicate"]["evalPipeline"]["models"][0]
        repo = base["name"]
        base["alsoKnownAs"] = [{"scheme": "hf-revision/1", "ref": f"{repo}@{OTHER_REVISION}"}]
    code, steps, out = run(capsys, argv(resigned(tmp_path, other_revision), published_job))
    assert code == 1 and statuses(steps)["1"] == "PASS" and statuses(steps)["6b"] == "FAIL", out


def test_a_job_config_pinning_another_revision_is_rejected(capsys, tmp_path, published_job):
    """Signed by the enclave key over a config.json that pins another revision, while the claims name
    the published one: 6b compares the code's pin as well as the claim (and 5a fails too)."""
    def pin_other(statement):
        config = json.loads(verify.entry_bytes(code_entry(statement, "config.json")))
        config["model"]["revision"] = OTHER_REVISION
        set_code(statement, "config.json", json.dumps(config, indent=2) + "\n")
    code, steps, out = run(capsys, argv(resigned(tmp_path, pin_other), published_job))
    assert code == 1 and statuses(steps)["6b"] == "FAIL" and "config.json pins another" in steps["6b"][1], out
    assert statuses(steps)["5a"] == "FAIL", out
