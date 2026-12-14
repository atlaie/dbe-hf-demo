"""The public README (rendered from tools/readme_template.md and hub/hub.json) and the offline guard."""

import json
import re
import subprocess
import sys

from conftest import ROOT
from tools import readme

PATTERNS = json.loads((ROOT / "tools" / "scrub_patterns.json").read_text())
ALLOWED_EMAILS = {"benchmark_owner@openmined.org", "model_owner@openmined.org"}


def test_the_readme_is_up_to_date(capsys):
    assert readme.main(["--check"]) == 0, capsys.readouterr().out


def test_the_readme_carries_no_path_hostname_or_personal_email():
    text = (ROOT / "README.md").read_text()
    assert not [f for f in PATTERNS["forbidden"] if f in text]
    assert set(re.findall(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", text)) <= ALLOWED_EMAILS


def test_the_readme_says_what_verified_means_and_its_limits():
    text = (ROOT / "README.md").read_text()
    for phrase in ("## What VERIFIED means", "## Limits", "Only as good as the job review", "Every job is listed",
                   "OpenMined's test accounts played both owners", "as submitted and\n  approved",
                   "The tokenizer files", "but not that the key came from the enclave",
                   "pins tinfoil 0.16.0 and cryptography 51.0.1", "Give the Rekor entry",
                   "public adapter standing in for a private one"):
        assert phrase in text, phrase


def test_the_offline_guard_refuses_a_connection(tmp_path):
    script = tmp_path / "connect.py"
    script.write_text("import socket\nsocket.create_connection(('example.org', 443), timeout=5)\n")
    proc = subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "offline.py"), str(script)],
                          capture_output=True, text=True)
    assert proc.returncode != 0 and "network refused" in proc.stderr
