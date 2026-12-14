"""Stage a job folder for submission: job/'s code plus one config and one lockfile.

    .venv-pysyft/bin/python tools/stage_job.py CONFIG.json DEST_DIR

The staged folder is exactly what the approvers approve and what the receipt's job.code
lists: run.sh, score.py, the given config as config.json, and only the lockfile that config
names. Used by tests/local_enclave.py and, later, for the enclave submissions, so every route
stages the same way. To check a receipt's code (verify.py --job-dir), stage the published
config with this script from git, never from the runner's folder.
Adapted from an earlier enclave demo's staging script.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JOB_DIR = ROOT / "job"
CODE_FILES = ("run.sh", "score.py")


def stage_job(dest: Path, config: dict) -> Path:
    """Write *config* as config.json next to job/'s code and the lockfile it names."""
    lockfile = config["install"]["lockfile"]
    if "/" in lockfile or not (JOB_DIR / lockfile).is_file():
        raise SystemExit(f"STOP: config names lockfile {lockfile!r}, not in job/")
    dest.mkdir(parents=True)
    for name in (*CODE_FILES, lockfile):
        shutil.copy2(JOB_DIR / name, dest / name)
    (dest / "config.json").write_text(json.dumps(config, indent=2) + "\n")
    return dest


def main(config_path: str, dest: str) -> None:
    folder = stage_job(Path(dest), json.loads(Path(config_path).read_text()))
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        print(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(folder)}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
