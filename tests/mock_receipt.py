"""Synthetic receipts for the tests: the shape of a syft-enclave receipt v3, signed with a test key.

A mock receipt's key binding has no hardware report (no cpu_evidence), like a local mock
run's, so step 2a cannot pass and only a supplied key (2b) anchors it.
Nothing here needs PySyft. forge() does to a copy of a real receipt what the published
attack did: change a result, sign with a new key, and put that key in the receipt.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import verify

OWNERS = ["benchmark_owner@openmined.org", "model_owner@openmined.org"]
IMAGE = "sha256:" + "ab" * 32
MOCK_CONFIG = f"""\
containers:
  - name: syft-enclave
    image: "ghcr.io/example/syft-enclave@{IMAGE}"
    env:
      - SYFT_ENCLAVE_DATA_OWNERS: "{','.join(OWNERS)}"
"""
JOB_FILES = {"main.py": "print('scoring')\n", "run.sh": "#!/bin/bash\nexec python main.py\n"}


def b64json(value) -> str:
    return base64.b64encode(json.dumps(value).encode()).decode()


def spki_hex(public_key) -> str:
    return public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo).hex()


def key_binding(public_key) -> dict:
    """A key binding that lists *public_key*, with consistent report data and no hardware report."""
    binding = {
        "format": "https://tinfoil.sh/predicate/attestation/v3",
        "challenge": {"nonce": "ab" * 32, "report_data_algorithm": verify.REPORT_DATA_V1},
        "crypto_material": b64json({"format": verify.CRYPTO_MATERIAL_V1, "items": [
            {"id": verify.ATTESTED_KEY_ID, "format": verify.KEY_SPKI_V1, "data": spki_hex(public_key)}]}),
        "device_evidence": b64json({"format": "https://tinfoil.sh/device-evidence/v1", "items": []}),
    }
    binding["challenge"]["report_data"] = verify.expected_report_data(binding)
    return binding


def file_entry(path: str, content: str) -> dict:
    return {"path": path, "content": content, "sha256": verify.sha256(content.encode())}


def receipt(public_key) -> dict:
    code = [file_entry(p, c) for p, c in sorted(JOB_FILES.items())]
    return {
        "_type": "https://in-toto.io/Statement/v1",
        "predicateType": verify.PREDICATE_TYPE,
        "subject": [{"name": "eval", "digest": {"sha256": "cd" * 32}}],
        "predicate": {
            "job": {"code": code},
            "consent": {"manifestDigest": verify.sha256(verify.canonical_json(code)),
                        "approvals": [{"party": o, "approvedAt": "2026-12-09T10:00:00Z"} for o in OWNERS]},
            "execution": {"attestation": {"keyBinding": key_binding(public_key),
                                          "referenceValue": {"repo": "github.com/OpenMined/syft-enclave-tinfoil",
                                                             "tag": "v0.1.28"}},
                          "configDigest": verify.sha256(MOCK_CONFIG.encode()),
                          "runtimeImage": {"scheme": "oci/1", "digest": IMAGE},
                          "startedAt": "2026-12-09T10:01:00Z", "finishedAt": "2026-12-09T10:02:00Z"},
            "outputs": [file_entry("results.json", '{"accuracy": 0.5}\n')],
            "results": {"metrics": {"accuracy": 0.5}},
        },
    }


def sign(statement: dict, private_key) -> dict:
    """A DSSE envelope over *statement*, signed by *private_key* (as PySyft 2374773 signs)."""
    payload = verify.canonical_json(statement)
    raw = private_key.public_key().public_bytes_raw()
    return {"payloadType": verify.PAYLOAD_TYPE, "payload": base64.b64encode(payload).decode(),
            "signatures": [{"keyid": hashlib.sha256(raw).hexdigest(),
                            "sig": base64.b64encode(private_key.sign(verify.pae(verify.PAYLOAD_TYPE, payload))).decode()}]}


def pem(public_key) -> bytes:
    return public_key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def write_mock(folder: Path, private_key=None) -> dict:
    """A signed mock receipt in *folder*, with its config, job folder and public key. Returns the paths."""
    private_key = private_key or Ed25519PrivateKey.generate()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "receipt.dsse.json").write_text(json.dumps(sign(receipt(private_key.public_key()), private_key)))
    (folder / "tinfoil-config.yml").write_text(MOCK_CONFIG)
    (folder / "public_key.pem").write_bytes(pem(private_key.public_key()))
    job = folder / "job"
    job.mkdir(exist_ok=True)
    for path, content in JOB_FILES.items():
        (job / path).write_text(content)
    return {"receipt": folder / "receipt.dsse.json", "config": folder / "tinfoil-config.yml",
            "key": folder / "public_key.pem", "job": job, "private_key": private_key}


def payload(envelope: dict) -> dict:
    return json.loads(base64.b64decode(envelope["payload"]))


def put_key_in_binding(binding: dict, public_key) -> None:
    """Replace the attested key the binding lists, and recompute every unsigned field that commits to it:
    the crypto_material hash and the challenge's report data. Only the hardware-signed REPORT_DATA,
    inside the report itself, still commits to the original key."""
    material = json.loads(base64.b64decode(binding["crypto_material"]))
    for item in material["items"]:
        if item["id"] == verify.ATTESTED_KEY_ID:
            item["data"] = spki_hex(public_key)
    binding["crypto_material"] = base64.b64encode(json.dumps(material).encode()).decode()
    if "endorsed" in binding.get("cpu_evidence", {}):  # a real report's sidecar (not the SIMULATED stand-in)
        binding["cpu_evidence"]["endorsed"]["crypto_material_hash"] = hashlib.sha256(
            base64.b64decode(binding["crypto_material"])).hexdigest()
    binding["challenge"]["report_data"] = verify.expected_report_data(binding)


def forge(envelope: dict, change) -> tuple[dict, Ed25519PrivateKey]:
    """The published attack: change something with *change*(statement), sign with a new key, and put
    that key in the receipt's key binding. Returns the new envelope and the forger's key."""
    statement = payload(envelope)
    change(statement)
    forger = Ed25519PrivateKey.generate()
    put_key_in_binding(statement["predicate"]["execution"]["attestation"]["keyBinding"], forger.public_key())
    return sign(statement, forger), forger
