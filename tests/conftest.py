"""Shared paths and the enclave receipts the tests read.

The enclave receipts are copies kept in receipts/ (git-ignored, never in the repo): the
17 Oct real-run and rehearsal receipts of an earlier OpenMined enclave demo, and the registry's
fixtures/openmined/receipt.dsse.json. Each folder holds receipt.dsse.json, its Rekor entry
(rekor-entry.json) and the job folder it ran (job-dir/). Tests that need one are skipped
without it. Every test that tampers works on a copy in tmp_path, never on receipts/.
"""

import json
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

RECEIPTS = ROOT / "receipts"
RELEASE = "OpenMined/syft-enclave-tinfoil@{}"


@dataclass(frozen=True)
class Enclave:
    """One enclave receipt copy and the release its referenceValue names."""
    name: str
    tag: str

    @property
    def dir(self) -> Path:
        return RECEIPTS / self.name

    @property
    def receipt(self) -> Path:
        return self.dir / "receipt.dsse.json"

    @property
    def rekor(self) -> Path:
        return self.dir / "rekor-entry.json"

    @property
    def job_dir(self) -> Path:
        return self.dir / "job-dir"

    @property
    def release(self) -> str:
        return RELEASE.format(self.tag)

    def available(self) -> bool:
        return self.receipt.is_file() and self.rekor.is_file() and self.job_dir.is_dir()


REAL = Enclave("real-20261017", "v0.1.29")
REHEARSAL = Enclave("rehearsal-20261017", "v0.1.29")
FIXTURE = Enclave("registry-fixture-om", "v0.1.28")
# OpenMined's 9 Oct record in the public registry (record id = its sha256, 967d05c6...), with Rekor's
# answer for its log index, 3163283364. A second receipt from before 17 Oct.
RECORD_9OCT = Enclave("openclaims-967d05c6", "v0.1.29")
OCT17 = [REAL, REHEARSAL]
# One of this demo's result-run receipts (v0.1.28, 11 Dec), for the v0.1.28 release file (3a).
STEP4 = Enclave("step4-tinyllama-base", "v0.1.28")


# The enclave releases' tinfoil-deployment.json files (public assets of their GitHub releases), by sha256: the code
# digest 2a verifies for each. A working copy may keep copies in tools/tinfoil/; the public export keeps none (they
# are Tinfoil's release assets), so there the tests fetch them from the releases.
RELEASE_REPO = "OpenMined/syft-enclave-tinfoil"
RELEASE_FILES = {"v0.1.28": "747df14f65121b5d8042bd6be493a269bfbf5471e8b5d704a811aa1e29953be2",
                 "v0.1.29": "950c963043264c392fefdeebd40f244269d76e67ae8f41bfcbf5d5e58ce8bb71"}


@pytest.fixture(scope="session")
def release_files(tmp_path_factory) -> Path:
    """The folder verify.py reads release files from (verify.DEPLOYMENTS): the copies kept in tools/tinfoil/, or
    else each file downloaded from its GitHub release (default TLS checks) and checked against its sha256."""
    import hashlib
    import urllib.request

    import verify

    if all((verify.DEPLOYMENTS / RELEASE_REPO / tag / "tinfoil-deployment.json").is_file() for tag in RELEASE_FILES):
        return verify.DEPLOYMENTS
    root = tmp_path_factory.mktemp("tinfoil")
    for tag, digest in RELEASE_FILES.items():
        url = f"https://github.com/{RELEASE_REPO}/releases/download/{tag}/tinfoil-deployment.json"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "hf-dbe-demo-tests"}),
                                    timeout=60) as response:
            data = response.read(1 << 20)
        assert hashlib.sha256(data).hexdigest() == digest, f"{url} is not the release file these tests pin"
        (root / RELEASE_REPO / tag).mkdir(parents=True)
        (root / RELEASE_REPO / tag / "tinfoil-deployment.json").write_bytes(data)
    verify.DEPLOYMENTS = root
    return root


def needs(*enclaves: Enclave):
    return pytest.mark.skipif(not all(e.available() for e in enclaves),
                              reason="needs the enclave receipt copies in receipts/ (git-ignored, not in the repo)")


def run(capsys, argv: list, demo: bool = False) -> tuple[int, dict, str]:
    """verify.main(argv): the exit code, {step: (status, text)} and the whole output. With --any-receipt
    (the general checks, flags as given) unless *demo*: this demo's mode, values from the published files."""
    import verify

    code = verify.main([str(a) for a in argv] + ([] if demo else ["--any-receipt"]))
    out = capsys.readouterr().out
    steps = {}
    for line in out.splitlines():
        parts = line.split(maxsplit=2)
        if len(parts) >= 2 and parts[0] in ("PASS", "FAIL", "SKIPPED"):
            steps[parts[1]] = (parts[0], parts[2] if len(parts) > 2 else "")
    return code, steps, out


def statuses(steps: dict) -> dict:
    return {name: status for name, (status, _) in steps.items()}


def verdict_line(out: str) -> str:
    return next(line for line in out.splitlines() if line.startswith("VERDICT"))


def load_json(path: Path) -> dict:
    return json.loads(path.read_text())
