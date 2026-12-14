"""verify.py's two modes and the rule that a stand-in report never verifies.

This demo's mode (the default) reads the expected dataset hash and model revisions from the
published files, requires 6a and 6b, and refuses outright a receipt whose key binding carries no
hardware report or the registry's stand-in for one. --any-receipt keeps the general behaviour.
The mock receipt is a local run's (HFDBE_RUN, or the newest runs/local-*); the hardware receipt
is the 17 Oct real run's copy. Tests that need one are skipped without it.
"""

import json
import os
import shutil
from pathlib import Path

import pytest

import verify
from conftest import REAL, ROOT, needs, run, statuses
from mock_receipt import payload, sign
from test_eval_controls import RUN, enclave_key, published_job  # noqa: F401  (a fixture)
from tools import entries

needs_run = pytest.mark.skipif(RUN is None, reason="needs a local mock run (tests/local_enclave.py)")
PUBLISHED_DATASET = (ROOT / "bench" / "private_questions.sha256").read_text().split()[0]


def mock_argv(receipt: Path, job_dir: Path, *extra) -> list:
    return [receipt, "--tinfoil-config", RUN / "mock-tinfoil" / "tinfoil-config.yml",
            "--expected-key", RUN / "mock-tinfoil" / "public_key.pem", "--job-dir", job_dir, *extra]


def with_cpu_evidence(tmp_path: Path, evidence) -> Path:
    """The run's receipt with another cpu_evidence (outside the report data), re-signed with the run's key."""
    statement = payload(json.loads((RUN / "receipt.dsse.json").read_text()))
    binding = statement["predicate"]["execution"]["attestation"]["keyBinding"]
    if evidence is None:
        binding.pop("cpu_evidence", None)
    else:
        binding["cpu_evidence"] = evidence
    path = tmp_path / "variant.dsse.json"
    path.write_text(json.dumps(sign(statement, enclave_key())))
    return path


STAND_INS = ["SIMULATED-local-mock-enclave-no-hardware", "PLACEHOLDER-no-report", "SIMULATED-"]


# ---------------------------------------------------------------- the published expected values


def test_the_published_values_are_the_bench_hash_and_every_entrys_revision():
    digest, models = verify.published_expectations(ROOT)
    assert digest == PUBLISHED_DATASET
    assert models == sorted({entries.model_ref(entries.load(n)) for n in entries.names()})
    assert len(entries.names()) == 4 and len(models) == 3  # two TinyLlama entries share one revision


def test_an_entry_pinning_another_dataset_makes_the_published_files_unusable(tmp_path):
    shutil.copytree(ROOT / "bench", tmp_path / "bench")
    shutil.copytree(ROOT / "job" / "entries", tmp_path / "job" / "entries")
    path = tmp_path / "job" / "entries" / f"{entries.DEFAULT}.json"
    config = json.loads(path.read_text())
    config["benchmark"]["sha256"] = "ab" * 32
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError, match="pinning that dataset sha256"):
        verify.published_expectations(tmp_path)


def test_this_demos_mode_takes_no_expected_values_on_the_command_line(capsys, tmp_path):
    for flag in (["--dataset-sha256", PUBLISHED_DATASET], ["--model", "a/b@c"]):
        with pytest.raises(SystemExit) as e:
            verify.main([str(tmp_path / "r.json"), *flag])
        assert e.value.code == 2
        assert "only with --any-receipt" in capsys.readouterr().err


# ---------------------------------------------------------------- a stand-in report is refused


@needs_run
def test_this_demos_mode_refuses_the_local_receipt_outright(capsys, published_job):
    code, steps, out = run(capsys, mock_argv(RUN / "receipt.dsse.json", published_job), demo=True)
    assert code == 1, out
    assert statuses(steps) == {"1": "PASS", "2a": "FAIL"}, out  # nothing else runs
    assert "stand-in 'SIMULATED-" in steps["2a"][1] and "refuses it" in steps["2a"][1], out


@needs_run
@pytest.mark.parametrize("evidence", [*STAND_INS, None], ids=[*STAND_INS, "no-cpu-evidence"])
def test_this_demos_mode_refuses_every_receipt_without_a_hardware_report(capsys, tmp_path, published_job, evidence):
    cpu = None if evidence is None else {"format": "https://tinfoil.sh/format/sev-snp-report/v1",
                                         "report_base64": evidence}
    code, steps, out = run(capsys, mock_argv(with_cpu_evidence(tmp_path, cpu), published_job), demo=True)
    assert code == 1 and statuses(steps) == {"1": "PASS", "2a": "FAIL"}, out
    assert ("stand-in" if evidence else "no hardware report") in steps["2a"][1], out


@needs_run
@pytest.mark.parametrize("stand_in", STAND_INS)
@pytest.mark.parametrize("flags", [[], ["--tinfoil-release", "OpenMined/syft-enclave-tinfoil@v0.1.28"],
                                   ["--dataset-sha256", PUBLISHED_DATASET]],
                         ids=["no-release", "with-release", "with-6a"])
@pytest.mark.parametrize("key", [True, False], ids=["with-key", "no-key"])
def test_a_stand_in_report_never_gets_exit_0_in_any_mode(capsys, tmp_path, published_job, monkeypatch,
                                                          stand_in, flags, key):
    """--any-receipt, every combination of the flags that could anchor it: never exit 0. The hardware
    verifier is replaced by one that would accept anything, and is never reached."""
    def must_not_run(*_, **__):
        raise AssertionError("appraise reached for a stand-in report")
    monkeypatch.setattr(verify, "appraise", must_not_run)
    receipt = with_cpu_evidence(tmp_path, {"format": "https://tinfoil.sh/format/sev-snp-report/v1",
                                           "report_base64": stand_in})
    argv = mock_argv(receipt, published_job, *flags)
    if not key:
        i = argv.index("--expected-key")
        del argv[i:i + 2]
    code, steps, out = run(capsys, argv)
    assert code != 0, out
    assert "appraise reached" not in out and "VERIFIED, signer tied to hardware" not in out, out
    want = 1 if "--tinfoil-release" in flags else (3 if key else 2)
    assert code == want, out
    if "--tinfoil-release" in flags:
        assert steps["2a"] == ("FAIL", "--tinfoil-release was given, but the key binding carries no hardware report"), out
    else:
        assert steps["2a"][0] == "SKIPPED" and steps["2a"][1].startswith("needs a real enclave"), out


def test_the_stand_in_rule_matches_the_registrys(tmp_path):
    for report in STAND_INS:
        assert not verify.has_hardware_report({"cpu_evidence": {"report_base64": report}})
        assert verify.sentinel_report({"cpu_evidence": {"report_base64": report}}) == report
    assert not verify.has_hardware_report({})
    assert verify.has_hardware_report({"cpu_evidence": {"report_base64": "AAAA"}})
    assert verify.sentinel_report({"cpu_evidence": {"report_base64": "AAAA"}}) is None


# ---------------------------------------------------------------- 6a and 6b required, published values


@needs_run
def test_the_published_values_pass_6a_and_6b_on_the_local_receipt():
    """The checks this demo's mode runs, on the mock receipt's predicate (the mode itself refuses the receipt)."""
    predicate = payload(json.loads((RUN / "receipt.dsse.json").read_text()))["predicate"]
    report = verify.Report()
    digest, models = verify.published_expectations(ROOT)
    verify.eval_checks(report, predicate, digest, models, published=True)
    assert report.failed == 0 and not report.skipped_for_flag


@needs_run
def test_an_unpublished_revision_fails_6b_in_this_demos_mode(capsys):
    predicate = payload(json.loads((RUN / "receipt.dsse.json").read_text()))["predicate"]
    base = predicate["evalPipeline"]["models"][0]
    base["alsoKnownAs"] = [{"scheme": "hf-revision/1", "ref": f"{base['name']}@{'0' * 40}"}]
    report = verify.Report()
    verify.eval_checks(report, predicate, *verify.published_expectations(ROOT), published=True)
    out = capsys.readouterr().out
    assert report.failed == 1 and "FAIL     6b   its hf-revision/1 alias is" in out and "published entries" in out, out


@needs(REAL)
def test_a_receipt_of_another_job_fails_6a_and_6b_in_this_demos_mode(capsys):
    """The 17 Oct training receipt: exit 0 with --any-receipt (test_verify_hardware), exit 1 here."""
    argv = [REAL.receipt, "--tinfoil-release", REAL.release, "--rekor-entry", REAL.rekor, "--job-dir", REAL.job_dir]
    code, steps, out = run(capsys, argv, demo=True)
    assert code == 1 and statuses(steps)["6a"] == "FAIL" and statuses(steps)["6b"] == "FAIL", out
    assert statuses(steps)["2a"] == "PASS", out
    code, steps, out = run(capsys, argv)
    assert code == 0 and "6a" not in steps and "6b" not in steps, out
