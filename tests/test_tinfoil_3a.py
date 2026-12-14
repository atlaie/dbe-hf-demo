"""Step 3a from public fields only (verify.py uses no tinfoil internals), and the pinned versions.

tinfoil 0.16.0's verified_facts.config is None for a code release. So 3a reads the release's
tinfoil-deployment.json, a public asset of its GitHub release (kept in tools/tinfoil/ here, fetched otherwise):
its sha256 must be the code digest 2a verifies (verified_facts.code_digest) and its snp_measurement
the verified code measurement; it carries the measured kernel command line and the config. Until
14 Dec 2026, verify.py read the release's Sigstore statement through tinfoil internals instead;
it now uses none.
"""

import base64
import hashlib
import importlib.metadata
import json
import re

import pytest

import mock_receipt
import verify
from conftest import REAL, ROOT, STEP4, needs, run, statuses, verdict_line

# The release files come from tools/tinfoil/ here, or from the releases in the public export.
pytestmark = pytest.mark.usefixtures("release_files")

# The pins (verify-requirements.lock; the README's limit "Not free of trust").
PINNED = {"tinfoil": "0.16.0", "cryptography": "51.0.1"}
KEPT = {"v0.1.28": STEP4, "v0.1.29": REAL}


def full(e, extra=()):
    return [e.receipt, "--tinfoil-release", e.release, "--rekor-entry", e.rekor, "--job-dir", e.job_dir, *extra]


def verified(e):
    envelope = json.loads(e.receipt.read_text())
    binding = mock_receipt.payload(envelope)["predicate"]["execution"]["attestation"]["keyBinding"]
    return verify.appraise(binding, e.release, verify.rekor_check(e.rekor, envelope, binding, {})["time"]).verified_facts


@pytest.mark.parametrize("package", sorted(PINNED))
def test_the_installed_version_is_the_pinned_one(package):
    installed = importlib.metadata.version(package)
    assert installed == PINNED[package], (
        f"{package} {installed} is installed; verify.py is pinned to {PINNED[package]} "
        "(install verify-requirements.lock with --require-hashes)")


def test_verify_py_uses_no_tinfoil_internals():
    source = (ROOT / "verify.py").read_text()
    assert not re.search(r"tinfoil(\.verifier)?\._", source), "verify.py imports a tinfoil internal (3a must use public fields only)"


@pytest.mark.parametrize("tag", sorted(KEPT))
def test_each_kept_release_file_carries_its_config_and_the_config_s_hash(tag):
    deployment = verify.release_deployment(verify.deployment_path(f"OpenMined/syft-enclave-tinfoil@{tag}").read_bytes())
    digest = hashlib.sha256(deployment["config"]).hexdigest()
    assert f"tinfoil-config-hash={digest}" in deployment["cmdline"].split()
    assert verify.pinned_data_owners(deployment["config"].decode()) == sorted(verify.OPENMINED_ACCOUNTS)


@pytest.mark.parametrize("tag", sorted(KEPT))
def test_each_kept_release_file_hashes_to_the_code_digest_2a_verifies(tag):
    e = KEPT[tag]
    if not e.available():
        pytest.skip("needs the enclave receipt copies in receipts/ (git-ignored, not in the repo)")
    facts = verified(e)
    raw = verify.deployment_path(e.release).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == facts.code_digest
    assert verify.release_deployment(raw)["snp_measurement"] == facts.code_measurement.launch.hex()
    assert facts.config is None, (
        "tinfoil now returns a config for a code release: 3a could read it from verified_facts directly")


@needs(REAL)
def test_3a_passes_from_public_fields_and_says_so(capsys):
    code, steps, out = run(capsys, full(REAL))
    assert code == 0 and statuses(steps)["3a"] == "PASS", out
    assert "whose sha256 is the code digest 2a verified (950c96304326...)" in steps["3a"][1]


# ------------------------------------------------------------------ controls


def changed_copy(tmp_path, e, change):
    deployment = json.loads(verify.deployment_path(e.release).read_bytes())
    change(deployment)
    path = tmp_path / "tinfoil-deployment.json"
    path.write_text(json.dumps(deployment))
    return path


@needs(REAL)
def test_control_a_changed_release_file_fails_3a(capsys, tmp_path):
    path = changed_copy(tmp_path, REAL, lambda d: d.update(cmdline=d["cmdline"] + " extra=1"))
    code, steps, out = run(capsys, full(REAL, ["--tinfoil-deployment", path]))
    assert code == 1 and statuses(steps)["3a"] == "FAIL" and "not the code digest 2a verified" in steps["3a"][1], out


@needs(REAL)
def test_control_another_release_s_file_fails_3a(capsys):
    other = verify.deployment_path("OpenMined/syft-enclave-tinfoil@v0.1.28")
    code, steps, out = run(capsys, full(REAL, ["--tinfoil-deployment", other]))
    assert code == 1 and statuses(steps)["3a"] == "FAIL" and "not the code digest 2a verified" in steps["3a"][1], out


@needs(REAL)
def test_control_a_config_that_is_not_the_release_s_fails_3a(capsys, tmp_path):
    config = tmp_path / "tinfoil-config.yml"
    config.write_bytes(verify.release_deployment(verify.deployment_path(REAL.release).read_bytes())["config"] + b"# x\n")
    code, steps, out = run(capsys, full(REAL, ["--tinfoil-config", config]))
    assert code == 1 and "is not the config the release file carries" in steps["3a"][1], out


@needs(REAL)
def test_control_without_a_release_file_3a_does_not_run(capsys, tmp_path):
    code, steps, out = run(capsys, full(REAL, ["--tinfoil-deployment", tmp_path / "missing.json"]))
    assert code == 2 and statuses(steps)["3a"] == "SKIPPED" and "no --tinfoil-deployment" in steps["3a"][1], out
    assert verdict_line(out).startswith("VERDICT: NOT VERIFIED: not given: --tinfoil-release (with its "
                                        "--tinfoil-deployment) or --tinfoil-config"), out


@needs(REAL)
def test_control_without_2a_the_release_file_is_only_a_supplied_file(capsys):
    """At the current time 2a is not current: 3a still reads the file, says it is not authenticated, and the
    verdict is not VERIFIED."""
    code, steps, out = run(capsys, [REAL.receipt, "--tinfoil-release", REAL.release, "--job-dir", REAL.job_dir])
    assert code == 2 and statuses(steps)["2a"] == "SKIPPED", out
    assert statuses(steps)["3a"] == "PASS" and "NOT authenticated: 2a did not pass" in steps["3a"][1], out
