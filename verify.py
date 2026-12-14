"""Check a syft-enclave receipt v3 from OpenMined's Tinfoil enclave.

    .venv-verify/bin/python -I verify.py RECEIPT --tinfoil-release OpenMined/syft-enclave-tinfoil@TAG \\
        --rekor-entry FILE --job-dir DIR [--tinfoil-deployment FILE] [--tinfoil-config FILE] [--expected-key PEM]
    .venv-verify/bin/python -I verify.py --any-receipt RECEIPT ... [--dataset-sha256 HEX] [--model REPO@REV]

Two modes:
  this demo's (the default): for receipts of this demo's evaluation. 6a and 6b always run and
      are required, with the expected values read from the published files next to this
      script (--published DIR to read them elsewhere): the dataset hash from
      bench/private_questions.sha256, the model revisions from job/entries/*.json. A receipt
      whose key binding carries no hardware report, or the registry's stand-in for one
      ("SIMULATED-..." or "PLACEHOLDER-...", as a local mock run writes), is refused outright.
  --any-receipt: for any other receipt (e.g. the 17 Oct ones). 6a and 6b run only when
      --dataset-sha256 or --model is given, and are not required.

The general checks, in the order they are printed:

  1   the DSSE signature, checked here (not with PySyft's verify_receipt): the envelope's
      signature verifies against the key the receipt's key binding lists, once the
      binding's report data checks out. On its own this accepts a receipt signed with any
      key, because a forger can list their own key; 2a is what ties the key to hardware.
  2a  the hardware chain, with the tinfoil package (0.16.0): Verifier().verify_v3_at on the
      key binding, pinned to --tinfoil-release, at Rekor's integratedTime once step 8 has
      authenticated it. If a Rekor entry is given and fails step 8, 2a is not judged at all
      (no other time stands in for it). Only with no --rekor-entry is it judged at the
      current time, this computer's clock, as for a live check. AMD's chain and CRL, the release's
      signed measurement, the platform endorsements and the freshness witnesses are judged
      at that time. The verified report must list the key that signed the receipt, and the
      receipt's referenceValue must name the same release.
  2b  a key you supplied with --expected-key (a stand-in for 2a; exit 3, never 0).
  2c  device (GPU) evidence: carried, not appraised by tinfoil 0.16.0.
  3a  the Tinfoil config, from public fields only (no tinfoil internals): the release's
      tinfoil-deployment.json, a public asset of its GitHub release (--tinfoil-deployment, or a
      copy kept in tools/tinfoil/OWNER/NAME/TAG/ if there is one), must hash to the code digest 2a verified
      (tinfoil's public verified_facts.code_digest: the Sigstore statement's subject), and its
      snp_measurement must be the verified code measurement. That file carries the measured
      kernel command line and the config: the config must hash to the receipt's configDigest,
      and the command line must carry tinfoil-config-hash=<that sha256>; and the data owners it
      pins. tinfoil 0.16.0's verified_facts.config is None for a code release, so the file
      stands in for it. --tinfoil-config (the tagged repo's tinfoil-config.yml) is a
      cross-check, or the config when the release file carries none, or the fallback without a
      release. If 2a did not pass, nothing ties the file to the release: 3a then reads it as a
      file you supplied, and says so (no exit 0 without 2a).
  3b  the runtime image the receipt names is the one that config pins.
  4   both pinned data owners approved, as the enclave reports it (a consistency check).
  5a  the code in the receipt is the job folder given with --job-dir.
  5b  every code and output file in the receipt hashes to its listed sha256.
  8   the saved Rekor entry, checked offline: it is this receipt's, Rekor's signed entry
      timestamp verifies against Rekor's pinned key (which authenticates integratedTime),
      the inclusion proof leads to a checkpoint that key signed, and integratedTime is
      after the job finished. --rekor-entry takes the entry as this demo publishes it
      (rekor-entry.json: Rekor's answer in a small wrapper), or Rekor's own answer for a log
      index ({uuid: entry}).

The checks specific to this demo's evaluation. In this
demo's mode they always run, with the published values, and are required for exit 0 or 3.
With --any-receipt they run when their flag is given, or are reported SKIPPED when the
receipt is an eval receipt (it has evalDataset or evalPipeline) and the flag is missing:

  6a  the eval dataset is the published one (--dataset-sha256): the enclave's own record of
      the dataset files (predicate.datasets) holds exactly one file of the dataset the
      job's evalDataset names, with that sha256, and evalDataset names the same digest.
      If job.code carries this demo's config.json, it must pin the same sha256.
  6b  the base model is a published revision (--model REPO@REVISION, or in this demo's mode one
      of the entries' revisions): evalPipeline's one base model is REPO, with an hf-revision/1
      alias REPO@REVISION. The job writes this
      claim; 5a ties the job to the published code. If job.code carries this demo's
      config.json, it must pin the same repo and revision.

Job code equal to the published job is step 5a, with --job-dir. The training-specific
checks of the verifier this one started from (data shards, weights) are not here.

Prints one line per step: PASS, FAIL, or SKIPPED with the kind of skip: "needs a real
enclave", "flag not provided", "not current now" (2a at the current time, rejected only
because time-bound collateral has aged; pass --rekor-entry), "no authenticated time" (2a
when the Rekor entry fails step 8), "not checked by tinfoil" (2c) or "no Rekor lookup" (8).
Exit codes:

  0  no step failed, the signer is tied to hardware (2a PASS), and 3a, 4 and 5a ran (and, in
     this demo's mode, 6a and 6b passed)
  1  a step failed, or (this demo's mode) the receipt has no hardware report
  2  no step failed, but the signer is not anchored, or 3a, 4 or 5a did not run
  3  no step failed and 3a, 4 and 5a ran, but 2a did not pass: the only anchor is a key
     you supplied with --expected-key. "VERIFIED against a key you supplied, not checked
     against hardware"

Every VERIFIED verdict (exit 0 or 3) carries a caveat on how far the receipt can be trusted. A VERIFIED
verdict without step 8 (no --rekor-entry) says so: "VERIFIED at the current time; NOT checked against
Rekor" (exit 0), or "...; NOT checked against Rekor" after "not checked against hardware" (exit 3).
Every step after 1 runs inside a guard: content that cannot be read fails that step
instead of crashing the verifier.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import yaml
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from tinfoil.verifier import Pin, Verifier, VerifyError

PAYLOAD_TYPE = "application/vnd.in-toto+json"
PREDICATE_TYPE = "https://openmined.org/syft-enclave/receipt/v3"
# The key binding (a Tinfoil v3 attestation document), as PySyft 2374773 writes and reads it.
REPORT_DATA_V1 = "https://tinfoil.sh/report-data/v1"
CRYPTO_MATERIAL_V1 = "https://tinfoil.sh/crypto-material/v1"
KEY_SPKI_V1 = "https://tinfoil.sh/key/spki/v1"
ATTESTED_KEY_ID = "enclave-signing-key"

TINFOIL_PACKAGE = "tinfoil 0.16.0"
NEEDS_ENCLAVE = "needs a real enclave"
NO_FLAG = "flag not provided"
NOT_CURRENT = "not current now"
NO_TIME = "no authenticated time"
NOT_CHECKED = "not checked by tinfoil"
NO_REKOR = "no Rekor lookup"
SKIP_KINDS = (NEEDS_ENCLAVE, NO_FLAG, NOT_CURRENT, NO_TIME, NOT_CHECKED, NO_REKOR)
# A hardware report that starts with one of these is a stand-in, not a report: the registry
# (double-blind-eval-registry, registry/spec.py) treats it as absent, and so does this verifier.
SENTINEL_PREFIXES = ("SIMULATED-", "PLACEHOLDER-")
# This demo's job config, as job/score.py reads it; 6a and 6b compare its pins when job.code carries it.
JOB_CONFIG_SCHEMA = "hf-dbe-demo/job-config/v1"
# tinfoil 0.16.0's messages for collateral judged outside its time window. Its VerificationError
# says the message is the only way to tell a stale document from a forged one.
TIME_BOUND_ERRORS = ("freshness witness is stale", "is in the future", "outside its validity window",
                     "is not valid at", "has expired", "is not yet valid")

# Each release's tinfoil-deployment.json (step 3a), as published with its GitHub release. A copy is kept for the
# releases this demo's receipts name; whatever its source, 3a checks it against 2a's verified code digest.
DEPLOYMENTS = Path(__file__).resolve().parent / "tools" / "tinfoil"

# Rekor's public keys, pinned from the Sigstore trusted root that tinfoil-go v0.16.3 embeds (step 8).
REKOR_KEYS = Path(__file__).resolve().parent / "tools" / "rekor" / "rekor-keys.json"
REKOR_ENTRY_SCHEMA = "rekor-entry/v1"
# The same format under its earlier identifier, as the entries were first saved when logged; accepted too.
REKOR_ENTRY_SCHEMAS = (REKOR_ENTRY_SCHEMA, "verified-training/rekor-entry/v1")

STEP_FLAG = {"2a": "--tinfoil-release", "2b": "--expected-key",
             "3a": "--tinfoil-release (with its --tinfoil-deployment) or --tinfoil-config",
             "4": "--tinfoil-release (with its --tinfoil-deployment) or --tinfoil-config", "5a": "--job-dir", "6a": "--dataset-sha256",
             "6b": "--model"}
REQUIRED_STEPS = ("3a", "4", "5a")
# This demo's published expected values, read in its default mode: paths under --published.
PUBLISHED_DATASET_SHA256 = Path("bench") / "private_questions.sha256"
PUBLISHED_ENTRIES = Path("job") / "entries"

# The two approvers this demo's releases pin are OpenMined test accounts, and OpenMined operates the
# enclave. A receipt cannot show who holds an account, so it is recorded here, next to the verdict.
OPENMINED_ACCOUNTS = {"benchmark_owner@openmined.org", "model_owner@openmined.org"}

HUMAN_MUST_READ = [
    "the job's code in the receipt (job.code): what it reads, what it computes, and what it reports",
    "the lockfile's package list (the installer checks the hashes, not the choice of packages)",
]
CANNOT_READ = [
    "the root launcher the enclave started, config.yaml and the approved submission hash: the receipt omits them",
]
FORGERY = [
    "Step 1 alone accepts a receipt signed with any key: a forger lists their own key in the key binding and "
    "recomputes its report data. Step 2a ties the key "
    "to an AMD SEV-SNP enclave running the release.",
    "--expected-key is only as trustworthy as the place you got the key from.",
    "Step 5a catches changed code only if the job folder came from the approvers or the published job, not from "
    "whoever ran the job.",
    "Both pinned approvers are OpenMined test accounts and OpenMined operated the enclave. The receipt cannot "
    "show that; it is why the verdict carries a caveat.",
]
NOT_PROVEN = [
    "That this was the only run: nothing shows how many runs happened.",
    "When it was signed: the Rekor time (step 8) shows the receipt existed by then, not when it was signed.",
    "That the approvers signed anything. The enclave records the approvals; step 4 shows only what it reports.",
    "That the code is good. The approvers approved it; the receipt says they did, not that the review was careful.",
    "Anything about a GPU: tinfoil 0.16.0 does not appraise device evidence (step 2c).",
    "Enclave settings that the released config leaves to deploy time: their values are not attested.",
]


class Report:
    def __init__(self) -> None:
        self.failed = 0
        self.skipped = dict.fromkeys(SKIP_KINDS, 0)
        self.skipped_for_flag: list[str] = []
        self.passed: set[str] = set()

    def line(self, status: str, step: str, reason: str) -> None:
        self.failed += status == "FAIL"
        print(f"{status:<8} {step:<4} {reason}")

    def skip(self, step: str, kind: str, what: str) -> None:
        self.skipped[kind] += 1
        if kind == NO_FLAG:
            self.skipped_for_flag.append(step)
        self.line("SKIPPED", step, f"{kind}: {what}")

    def check(self, step: str, ok: bool, passed: str, failed: str) -> bool:
        self.line("PASS" if ok else "FAIL", step, passed if ok else failed)
        if ok:
            self.passed.add(step)
        return ok

    def note(self, text: str) -> None:
        print(f"{'':<8} {'':<4} note: {text}")


@contextmanager
def step(report: Report, name: str):
    """Run one step's checks; anything that cannot be read fails the step."""
    try:
        yield
    except Exception as e:
        report.line("FAIL", name, f"could not check: {type(e).__name__}: {e}")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(value) -> bytes:
    """PySyft 2374773's canonical form for consent.manifestDigest (sorted keys, no spaces)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def entry_bytes(entry: dict) -> bytes:
    """A file entry's content as bytes (the receipt stores binary as base64)."""
    content = entry.get("content", "")
    return base64.b64decode(content) if entry.get("encoding") == "base64" else content.encode()


# ------------------------------------------------------------------ step 1: the signature


class SignatureError(Exception):
    pass


def pae(payload_type: str, payload: bytes) -> bytes:
    """DSSE's pre-authentication encoding: the bytes that are signed."""
    kind = payload_type.encode()
    return b"DSSEv1 %d %s %d %s" % (len(kind), kind, len(payload), payload)


def expected_report_data(binding: dict) -> str:
    """REPORT_DATA per report-data/v1: sha256 over the label, the nonce and both sections' hashes."""
    challenge = binding.get("challenge") or {}
    if challenge.get("report_data_algorithm") != REPORT_DATA_V1:
        raise SignatureError(f"unknown report data algorithm {challenge.get('report_data_algorithm')!r}")
    digest = hashlib.sha256(REPORT_DATA_V1.encode())
    digest.update(bytes.fromhex(challenge["nonce"]))
    for section in ("crypto_material", "device_evidence"):
        digest.update(hashlib.sha256(base64.b64decode(binding[section])).digest())
    return (digest.digest() + bytes(32)).hex()


def listed_key(items) -> bytes:
    """The raw ed25519 key listed under the attested-key id, from crypto_material items (dicts or tinfoil's records)."""
    found = []
    for item in items or []:
        get = item.get if isinstance(item, dict) else lambda k, i=item: getattr(i, k, None)
        if get("id") == ATTESTED_KEY_ID and get("format") == KEY_SPKI_V1:
            data = get("data")
            found.append(bytes(data) if isinstance(data, (bytes, bytearray)) else bytes.fromhex(data))
    if len(found) != 1:
        raise SignatureError(f"the key binding lists {len(found)} keys under {ATTESTED_KEY_ID!r}, not 1")
    key = serialization.load_der_public_key(found[0])
    if not isinstance(key, Ed25519PublicKey):
        raise SignatureError("the attested key is not an ed25519 key")
    return key.public_bytes_raw()


def binding_items(binding: dict) -> list[dict]:
    section = json.loads(base64.b64decode(binding["crypto_material"]))
    if section.get("format") != CRYPTO_MATERIAL_V1:
        raise SignatureError(f"unknown crypto_material format {section.get('format')!r}")
    return section.get("items") or []


def bound_key(binding: dict) -> bytes:
    """The receipt key the binding lists, once its report data checks out (consistency only, not hardware)."""
    if (binding.get("challenge") or {}).get("report_data") != expected_report_data(binding):
        raise SignatureError("the key binding's report data is not derived from its nonce and sections")
    return listed_key(binding_items(binding))


def check_signature(envelope: dict) -> tuple[dict, bytes]:
    """The receipt and its key, if the envelope's signature verifies against the key its binding lists."""
    if envelope.get("payloadType") != PAYLOAD_TYPE:
        raise SignatureError(f"payloadType is {envelope.get('payloadType')!r}, not {PAYLOAD_TYPE!r}")
    payload = base64.b64decode(envelope["payload"], validate=True)
    receipt = json.loads(payload)
    if receipt.get("predicateType") != PREDICATE_TYPE:
        raise SignatureError(f"predicateType is {receipt.get('predicateType')!r}, not {PREDICATE_TYPE!r}")
    binding = receipt["predicate"]["execution"]["attestation"]["keyBinding"]
    key = bound_key(binding)
    verifier = Ed25519PublicKey.from_public_bytes(key)
    for signature in envelope.get("signatures") or []:
        try:
            verifier.verify(base64.b64decode(signature["sig"], validate=True), pae(PAYLOAD_TYPE, payload))
            return receipt, key
        except (InvalidSignature, KeyError, ValueError, binascii.Error):
            continue
    raise SignatureError("no signature in the envelope verifies against the key the key binding lists")


# ------------------------------------------------------------------ step 2a: the hardware chain


def utcnow() -> datetime:
    """The verifier's clock (tests move it)."""
    return datetime.now(timezone.utc)


def appraise(binding: dict, release: str, at: datetime, nonce: bytes | None = None):
    """tinfoil's verify_v3_at on the key-binding document, pinned to *release*, judged at *at*.

    The nonce is the document's own unless given: the binding is not an answer to a
    verifier's challenge (PySyft asks for it once per boot with a random nonce). Returns
    tinfoil's VerificationReport; raises tinfoil's VerifyError if it rejects the document.
    """
    if nonce is None:
        nonce = bytes.fromhex(binding["challenge"]["nonce"])
    return Verifier().verify_v3_at(json.dumps(binding).encode(), nonce, Pin(repo=release), at)


def time_bound(error: Exception) -> bool:
    return any(text in str(error) for text in TIME_BOUND_ERRORS)


def deployment_path(release: str) -> Path:
    """The copy kept here of *release*'s tinfoil-deployment.json (OWNER/NAME@TAG)."""
    repo, _, tag = release.partition("@")
    return DEPLOYMENTS / repo / tag / "tinfoil-deployment.json"


def release_deployment(raw: bytes) -> dict:
    """A release's tinfoil-deployment.json: the measured kernel command line, the SEV-SNP launch
    measurement and, base64, the Tinfoil config (None if the release file carries no config)."""
    deployment = json.loads(raw)
    config = deployment.get("config")
    return {"cmdline": str(deployment.get("cmdline", "")), "snp_measurement": deployment.get("snp_measurement"),
            "config": base64.b64decode(config, validate=True) if config else None}


def device_evidence_ids(binding: dict) -> list[str]:
    try:
        section = json.loads(base64.b64decode(binding.get("device_evidence") or ""))
        return [f"{i.get('id')} ({str(i.get('format', '')).rsplit('/', 2)[-2]})" for i in section.get("items") or []]
    except (ValueError, AttributeError):
        return []


def pinned_images(config_text: str) -> list[str]:
    config = yaml.safe_load(config_text) or {}
    return [c["image"] for c in config.get("containers") or [] if isinstance(c, dict) and c.get("image")]


def pinned_data_owners(config_text: str) -> list[str]:
    config = yaml.safe_load(config_text) or {}
    for container in config.get("containers") or []:
        for item in container.get("env") or []:
            if isinstance(item, dict) and "SYFT_ENCLAVE_DATA_OWNERS" in item:
                return sorted(e.strip() for e in item["SYFT_ENCLAVE_DATA_OWNERS"].split(","))
    return []


# ------------------------------------------------------------------ the verifier


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("receipt", type=Path)
    ap.add_argument("--tinfoil-release", help="the release the enclave must run, OWNER/NAME@TAG (step 2a)")
    ap.add_argument("--rekor-entry", type=Path, help="this receipt's Rekor entry (step 8; 2a is judged at its time)")
    ap.add_argument("--job-dir", type=Path, help="the job folder the approvers approved, or the published job (5a)")
    ap.add_argument("--tinfoil-deployment", type=Path,
                    help="the release's tinfoil-deployment.json, a public asset of its GitHub release (3a; default: "
                         "a copy in tools/tinfoil/OWNER/NAME/TAG/, if one is kept there)")
    ap.add_argument("--tinfoil-config", type=Path, help="a Tinfoil config file: a cross-check, or 3a without a release")
    ap.add_argument("--expected-key", type=Path, help="a public key (PEM) you trust to be the enclave's (2b)")
    ap.add_argument("--dataset-sha256", help="the published sha256 of the eval dataset file (6a)")
    ap.add_argument("--model", help="the published base model, REPO@REVISION (6b)")
    ap.add_argument("--any-receipt", action="store_true",
                    help="a receipt that is not this demo's: 6a and 6b run only with their flags, and are not required")
    ap.add_argument("--published", type=Path, default=Path(__file__).resolve().parent,
                    help="this demo's mode: the folder holding bench/ and job/entries/ (default: next to verify.py)")
    args = ap.parse_args(argv)
    if not args.any_receipt and (args.dataset_sha256 or args.model):
        ap.error("this demo's mode reads the dataset hash and the model revisions from the published files; "
                 "give --dataset-sha256 or --model only with --any-receipt")
    report = Report()
    anchor = None  # "hardware" or "supplied key", once the signer is tied to one
    if args.any_receipt:
        expected_dataset, expected_models = args.dataset_sha256, [args.model] if args.model else None
        mode_line = "mode: --any-receipt (6a and 6b only with their flags; not required)"
    else:
        try:
            expected_dataset, expected_models = published_expectations(args.published)
        except Exception as e:
            print(f"this demo's published files cannot be read under {args.published}: {type(e).__name__}: {e}")
            return 1
        mode_line = (f"mode: this demo's (6a and 6b required; expected dataset sha256 {expected_dataset[:16]}... from "
                     f"{PUBLISHED_DATASET_SHA256}, {len(expected_models)} model revisions from {PUBLISHED_ENTRIES}/)")

    raw = args.receipt.read_bytes()
    print(f"receipt {args.receipt.name}: sha256 {sha256(raw)} (the registry's record id)")
    print(mode_line)

    # 1. The DSSE signature against the key the key binding lists.
    try:
        envelope = json.loads(raw)
        receipt, signer = check_signature(envelope)
        predicate = receipt["predicate"]
        execution = predicate["execution"]
        binding = execution["attestation"]["keyBinding"]
        report.line("PASS", "1", f"DSSE signature verifies against the key the key binding lists (sha256 "
                                 f"{sha256(signer)[:16]}...); on its own this accepts any key a forger lists (see 2a)")
    except Exception as e:  # nothing below can be trusted
        report.line("FAIL", "1", f"DSSE signature: {type(e).__name__}: {e}")
        return verdict(report, anchor)
    hardware_report = has_hardware_report(binding)
    if not args.any_receipt and not hardware_report:  # this demo's mode refuses it outright, before any other step
        stand_in = sentinel_report(binding)
        report.line("FAIL", "2a", ("the key binding carries the registry's stand-in " + repr(stand_in[:24] + "...")
                                   if stand_in else "the key binding carries no hardware report")
                    + "; this demo's receipts come from the enclave, so this mode refuses it (a local mock "
                      "receipt can be inspected with --any-receipt, which never gives exit 0 for it either)")
        return verdict(report, anchor)

    # 8, first: the Rekor entry, so that 2a can be judged at its authenticated time.
    # The only times 2a is ever judged at: Rekor's, once step 8 has authenticated it, or, with no
    # Rekor entry at all, the current time. A Rekor entry that fails leaves 2a with no time.
    rekor = rekor_check(args.rekor_entry, envelope, binding, execution)
    if rekor is None:
        at, at_text = utcnow(), "at the current time (no --rekor-entry given)"
    elif not rekor["problems"]:
        at, at_text = rekor["time"], f"at Rekor's integratedTime {rekor['time']:%Y-%m-%dT%H:%M:%SZ} (step 8)"
    else:
        at, at_text = None, ""

    # 2a. The hardware chain, with tinfoil 0.16.0, at that time.
    verified_digest, verified_facts = None, None
    with step(report, "2a"):
        if not args.tinfoil_release:
            if hardware_report:
                report.skip("2a", NO_FLAG, "no --tinfoil-release given (e.g. OpenMined/syft-enclave-tinfoil@v0.1.28)")
            else:
                report.skip("2a", NEEDS_ENCLAVE, "the key binding carries no hardware report (a local mock receipt)")
        elif not hardware_report:
            report.line("FAIL", "2a", "--tinfoil-release was given, but the key binding carries no hardware report")
        elif at is None:
            report.skip("2a", NO_TIME, "the Rekor entry fails step 8, so its integratedTime is not authenticated; "
                                       "2a is not judged at any other time")
        else:
            try:
                facts = appraise(binding, args.tinfoil_release, at).verified_facts
            except VerifyError as e:
                if time_bound(e) and rekor is None:
                    report.skip("2a", NOT_CURRENT, f"{TINFOIL_PACKAGE} rejects the report {at_text}, because "
                                f"time-bound collateral is no longer current ({str(e)[:200]}); pass --rekor-entry "
                                "to judge it at Rekor's time")
                else:
                    report.line("FAIL", "2a", f"{TINFOIL_PACKAGE} rejects the key-binding report {at_text}: {str(e)[:400]}")
            else:
                reference = execution["attestation"].get("referenceValue") or {}
                pin_repo, _, pin_tag = args.tinfoil_release.partition("@")
                problems = []
                if listed_key(facts.crypto_material) != signer:
                    problems.append("the verified report does not list the key that signed this receipt")
                if str(reference.get("repo", "")).removeprefix("github.com/") != pin_repo or reference.get("tag") != pin_tag:
                    problems.append(f"the receipt's referenceValue names {reference.get('repo')}@{reference.get('tag')}, "
                                    f"not {args.tinfoil_release}")
                if report.check(
                        "2a", not problems,
                        f"{TINFOIL_PACKAGE} verify_v3_at, {at_text}: AMD SEV-SNP report signed through VCEK, ASK and "
                        f"ARK, VCEK not revoked by the carried CRL; measurement is {facts.config_repo}@{facts.code_tag} "
                        f"({facts.code_digest[:12]}...); freshness witnesses valid then; the report lists the key that "
                        f"signed this receipt, and the receipt's referenceValue names this release",
                        "; ".join(problems)):
                    anchor, verified_digest, verified_facts = "hardware", facts.code_digest, facts

    # 2b. A key the user supplied.
    if not args.expected_key:
        report.skip("2b", NO_FLAG, "no --expected-key given")
    with step(report, "2b"):
        if args.expected_key:
            expected = serialization.load_pem_public_key(args.expected_key.read_bytes()).public_bytes_raw()
            if report.check("2b", signer == expected,
                            "the key binding lists the key given with --expected-key (a supplied key, not hardware)",
                            "the key binding lists a key other than the one given with --expected-key"):
                anchor = anchor or "supplied key"

    # 2c. Device (GPU) evidence: bound into the report, appraised by nothing.
    if hardware_report and device_evidence_ids(binding):
        report.skip("2c", NOT_CHECKED, f"device evidence {', '.join(device_evidence_ids(binding))} is bound into the "
                                       f"report but not appraised: {TINFOIL_PACKAGE} has no GPU check")

    # 3a. The Tinfoil config and the data owners it pins, from public fields only (no tinfoil internals).
    owners: list[str] = []
    config_bytes = None
    config_digest = execution.get("configDigest")
    deployment_file = args.tinfoil_deployment or (deployment_path(args.tinfoil_release) if args.tinfoil_release else None)
    from_release = bool(args.tinfoil_release and hardware_report and deployment_file and deployment_file.is_file())
    if not from_release and not args.tinfoil_config:
        if args.tinfoil_release and hardware_report:
            report.skip("3a", NO_FLAG, f"no --tinfoil-deployment given and no copy kept for {args.tinfoil_release} "
                                       "(the release's tinfoil-deployment.json, a public asset of its GitHub release)")
        else:
            report.skip("3a", NO_FLAG, "no --tinfoil-release or --tinfoil-config given")
    with step(report, "3a"):
        if from_release:
            raw_deployment = deployment_file.read_bytes()
            deployment = release_deployment(raw_deployment)
            supplied = args.tinfoil_config.read_bytes() if args.tinfoil_config else None
            config_bytes = deployment["config"] if deployment["config"] is not None else supplied
            problems = []
            if verified_digest is not None:
                if sha256(raw_deployment) != verified_digest:
                    problems.append(f"the release file hashes to {sha256(raw_deployment)[:16]}..., not the code digest "
                                    f"2a verified ({verified_digest[:16]}...)")
                launch = getattr(verified_facts.code_measurement, "launch", None)
                if launch is not None and str(deployment["snp_measurement"]) != launch.hex():
                    problems.append("the release file's snp_measurement is not the code measurement 2a verified")
            if config_bytes is None:
                problems.append("the release file carries no config, and no --tinfoil-config was given")
            else:
                if sha256(config_bytes) != config_digest:
                    problems.append(f"the release's config hashes to {sha256(config_bytes)[:16]}..., the receipt's "
                                    f"configDigest is {str(config_digest)[:16]}...")
                if f"tinfoil-config-hash={sha256(config_bytes)}" not in deployment["cmdline"].split():
                    problems.append("the measured kernel command line does not carry tinfoil-config-hash=<its sha256>")
                if supplied is not None and deployment["config"] is not None and supplied != deployment["config"]:
                    problems.append("the file given with --tinfoil-config is not the config the release file carries")
                owners = pinned_data_owners(config_bytes.decode())
                if not owners:
                    problems.append("the released config pins no data owners")
            source = (f"{args.tinfoil_release}'s tinfoil-deployment.json, whose sha256 is the code digest 2a verified "
                      f"({verified_digest[:12]}...) and whose snp_measurement is the verified code measurement"
                      if verified_digest is not None else
                      f"the tinfoil-deployment.json given for {args.tinfoil_release}, NOT authenticated: 2a did not "
                      f"pass, so nothing ties it to the release (a file you supplied)")
            cross = ("; --tinfoil-config is the same file" if supplied is not None and deployment["config"] is not None
                     else "; the config is the file given with --tinfoil-config" if supplied is not None else "")
            report.check("3a", not problems,
                         f"config digest {str(config_digest)[:16]}... is the config in {source}; the measured kernel "
                         f"command line carries its hash{cross}; pinned data owners: {', '.join(owners)}",
                         "; ".join(problems))
        elif args.tinfoil_config:
            config_bytes = args.tinfoil_config.read_bytes()
            owners = pinned_data_owners(config_bytes.decode())
            report.check("3a", sha256(config_bytes) == config_digest and bool(owners),
                         f"config digest matches the given config (a file you supplied, not the release's own); "
                         f"pinned data owners: {', '.join(owners)}",
                         "config digest does not match the given config, or it pins no data owners")

    # 3b. The runtime image the receipt names is the one that config pins.
    if not hardware_report:
        report.skip("3b", NEEDS_ENCLAVE, "the release's runtime image (a local mock receipt has no release)")
    elif config_bytes is None:
        report.skip("3b", NO_FLAG, "no config from step 3a to read the pinned runtime image from")
    with step(report, "3b"):
        if hardware_report and config_bytes is not None:
            image = (execution.get("runtimeImage") or {}).get("digest")
            images = pinned_images(config_bytes.decode())
            report.check("3b", bool(image) and any(i.endswith(f"@{image}") for i in images),
                         f"the receipt's runtime image {str(image)[:19]}... is the image the config pins",
                         f"the receipt's runtime image {image} is not the image the config pins ({', '.join(images) or 'none'})")

    # 4. Consent, as the enclave reports it: a consistency check, worth what 1 and 2a are worth.
    approvers: list[str] = []
    if config_bytes is None:
        report.skip("4", NO_FLAG, "no config from step 3a, so the approvals cannot be compared with the pinned owners")
    with step(report, "4"):
        if config_bytes is not None:
            consent = predicate["consent"]
            approvers = sorted(a["party"] for a in consent["approvals"] if a.get("approvedAt"))
            digest_ok = sha256(canonical_json(predicate["job"]["code"])) == consent["manifestDigest"]
            report.check("4", bool(owners) and digest_ok and approvers == owners,
                         f"consistency check: the enclave reports that both pinned owners approved this code "
                         f"({', '.join(approvers)})",
                         f"the consent record does not match: digest consistent {digest_ok}; approvals {approvers}, "
                         f"pinned owners {owners or 'none in the config'}")

    # 5a. The code in the receipt is the given job folder.
    code = {}
    with step(report, "5a"):
        code = {entry["path"]: entry for entry in predicate["job"]["code"]}
        if not args.job_dir:
            report.skip("5a", NO_FLAG, "no --job-dir given; the receipt's code was not compared with any job folder")
        else:
            given = {str(p.relative_to(args.job_dir)): sha256(p.read_bytes())
                     for p in sorted(args.job_dir.rglob("*")) if p.is_file()}
            listed = {p: e["sha256"] for p, e in code.items()}
            differ = [f"only in the folder: {p}" for p in sorted(given.keys() - listed.keys())] + \
                     [f"only in the receipt: {p}" for p in sorted(listed.keys() - given.keys())] + \
                     [f"different content: {p}" for p in sorted(given.keys() & listed.keys()) if given[p] != listed[p]]
            report.check("5a", not differ,
                         f"the code in the receipt is the job folder given with --job-dir ({len(given)} files)",
                         "the code in the receipt is not the job folder given with --job-dir: " + "; ".join(differ))

    # 5b. Every file the receipt carries hashes to its listed sha256.
    with step(report, "5b"):
        files = [("job.code", e) for e in predicate["job"]["code"]] + [("outputs", e) for e in predicate.get("outputs") or []]
        bad = [f"{where} {e.get('path')}" for where, e in files if sha256(entry_bytes(e)) != e.get("sha256")]
        report.check("5b", not bad, f"consistency check: all {len(files)} code and output files hash to their listed sha256",
                     f"content does not hash to its listed sha256: {', '.join(bad)}")

    # 6a and 6b. The eval dataset and the base model, against the published ones.
    eval_checks(report, predicate, expected_dataset, expected_models, published=not args.any_receipt)

    # 8. The Rekor entry, checked above.
    print_rekor(report, rekor, hardware_report)

    print("\nA human must still read:")
    for item in HUMAN_MUST_READ:
        print(f"  - {item}")
    print("\nCannot be read (not in the receipt):")
    for item in CANNOT_READ:
        print(f"  - {item}")
    return verdict(report, anchor, trust_caveat(approvers, anchor))


# ------------------------------------------------------------------ steps 6a and 6b: the eval


def published_expectations(folder: Path) -> tuple[str, list[str]]:
    """This demo's mode: the published dataset sha256 and every entry's REPO@REVISION."""
    digest = (folder / PUBLISHED_DATASET_SHA256).read_text().split()[0].lower()
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError(f"{PUBLISHED_DATASET_SHA256} does not start with a sha256")
    models = []
    for path in sorted((folder / PUBLISHED_ENTRIES).glob("*.json")):
        config = json.loads(path.read_text())
        if config.get("schema") != JOB_CONFIG_SCHEMA or config["benchmark"]["sha256"] != digest:
            raise ValueError(f"{path.name} is not a {JOB_CONFIG_SCHEMA} config pinning that dataset sha256")
        models.append(f"{config['model']['repo']}@{config['model']['revision']}")
    if not models:
        raise ValueError(f"no entries in {PUBLISHED_ENTRIES}")
    return digest, sorted(set(models))


def sentinel_report(binding) -> str | None:
    """The registry's stand-in for a hardware report, if the key binding carries one."""
    evidence = binding.get("cpu_evidence") if isinstance(binding, dict) else None
    report = evidence.get("report_base64") if isinstance(evidence, dict) else None
    return report if isinstance(report, str) and report.startswith(SENTINEL_PREFIXES) else None


def has_hardware_report(binding) -> bool:
    """The key binding carries a hardware report, not none and not a registry sentinel."""
    evidence = binding.get("cpu_evidence") if isinstance(binding, dict) else None
    if evidence is None:
        return False
    report = evidence.get("report_base64") if isinstance(evidence, dict) else None
    return not (isinstance(report, str) and report.startswith(SENTINEL_PREFIXES))


def job_config(predicate: dict) -> dict | None:
    """This demo's config.json from job.code, if the receipt's code carries it (None for anything unreadable:
    5a and 5b report malformed code)."""
    try:
        entries = [e for e in predicate["job"]["code"] if e.get("path") == "config.json"]
        config = json.loads(entry_bytes(entries[0])) if len(entries) == 1 else None
    except Exception:
        return None
    return config if isinstance(config, dict) and config.get("schema") == JOB_CONFIG_SCHEMA else None


def eval_checks(report: Report, predicate: dict, dataset_sha256: str | None, models: list[str] | None,
                published: bool = False) -> None:
    """6a and 6b. *models*: the allowed REPO@REVISION values (one with --model; every entry's when
    *published*, this demo's mode, where both always run)."""
    is_eval = "evalDataset" in predicate or "evalPipeline" in predicate
    source = " (published)" if published else ""
    config = job_config(predicate)

    # 6a. The eval dataset.
    if dataset_sha256 is None:
        if is_eval:
            report.skip("6a", NO_FLAG, "no --dataset-sha256 given; the eval dataset was not compared with a published hash")
    else:
        with step(report, "6a"):
            want = dataset_sha256.lower()
            ds = predicate.get("evalDataset") or {}
            problems = []
            if ds.get("scheme") != "file-sha256/1" or ds.get("digest") != want:
                problems.append(f"the job's evalDataset is {ds.get('scheme')} {str(ds.get('digest'))[:16]}..., "
                                f"not file-sha256/1 {want[:16]}...")
            recorded = [d for d in predicate.get("datasets") or []
                        if d.get("name") == ds.get("name") and d.get("owner") == ds.get("owner")]
            if len(recorded) != 1:
                problems.append(f"the enclave records {len(recorded)} datasets named {ds.get('name')!r} of "
                                f"{ds.get('owner')!r}, not one")
            else:
                hashes = [f.get("sha256") for f in recorded[0].get("files") or []]
                if hashes != [want]:
                    problems.append(f"the enclave records that dataset's files as {', '.join(h[:16] + '...' for h in hashes if h) or 'none'}"
                                    f", not exactly one file with sha256 {want[:16]}...")
            if config is not None and config.get("benchmark", {}).get("sha256") != want:
                problems.append("the job's config.json pins another dataset sha256")
            report.check("6a", not problems,
                         f"the enclave records one file of the eval dataset {ds.get('name')} ({ds.get('owner')}) with "
                         f"the published sha256 {want[:16]}...{source}; the job's evalDataset names the same"
                         f"{' and its config.json pins it' if config is not None else ''}",
                         "; ".join(problems))

    # 6b. The base model.
    if models is None:
        if is_eval:
            report.skip("6b", NO_FLAG, "no --model given; the base model was not compared with a published revision")
    else:
        with step(report, "6b"):
            bases = [m for m in (predicate.get("evalPipeline") or {}).get("models") or [] if m.get("role") == "base"]
            problems = []
            model = models[0] if len(models) == 1 else None
            if len(bases) != 1:
                problems.append(f"evalPipeline lists {len(bases)} base models, not one")
            else:
                base = bases[0]
                refs = [a.get("ref") for a in base.get("alsoKnownAs") or [] if a.get("scheme") == "hf-revision/1"]
                if len(refs) == 1 and refs[0] in models:
                    model = refs[0]  # the published entry this receipt claims; checked in full below
                if model is None:
                    problems.append(f"its hf-revision/1 alias is {', '.join(map(str, refs)) or 'missing'}, not one of "
                                    f"the {len(models)} published entries' revisions")
                else:
                    repo = model.partition("@")[0]
                    if base.get("name") != repo:
                        problems.append(f"the base model is {base.get('name')!r}, not {repo!r}")
                    if refs != [model]:
                        problems.append(f"its hf-revision/1 alias is {', '.join(map(str, refs)) or 'missing'}, not {model}")
            repo, _, revision = (model or "?@?").partition("@")
            if model is not None and config is not None and \
                    (config.get("model", {}).get("repo"), config.get("model", {}).get("revision")) != (repo, revision):
                problems.append("the job's config.json pins another model or revision")
            report.check("6b", not problems,
                         f"the base model is {repo} at revision {revision[:12]}...{source}, as the job reports it"
                         f"{' and its config.json pins it' if config is not None else ''} (5a ties the job to the "
                         f"published code)",
                         "; ".join(problems))


# ------------------------------------------------------------------ step 8: Rekor, offline


def rekor_keys() -> dict:
    """Rekor's public keys (DER), by log id (hex), from the pinned copy of Sigstore's trusted root."""
    tlogs = json.loads(REKOR_KEYS.read_text())["tlogs"]
    return {base64.b64decode(t["logId"]["keyId"]).hex(): base64.b64decode(t["publicKey"]["rawBytes"])
            for t in tlogs if t["publicKey"]["keyDetails"] == "PKIX_ECDSA_P256_SHA_256"}


def load_rekor_entry(path: Path) -> dict:
    """A saved entry as this demo publishes it (Rekor's answer in our wrapper), or Rekor's own answer ({uuid: entry})."""
    saved = json.loads(path.read_text())
    if saved.get("schema") in REKOR_ENTRY_SCHEMAS:
        return saved
    if len(saved) == 1:
        uuid, entry = next(iter(saved.items()))
        if isinstance(entry, dict) and "body" in entry:
            return {"schema": REKOR_ENTRY_SCHEMA, "uuid": uuid, "logIndex": entry.get("logIndex"),
                    "integratedTime": entry.get("integratedTime"), "entry": entry,
                    "url": f"https://search.sigstore.dev/?logIndex={entry.get('logIndex')}"}
    raise ValueError(f"{path.name} is neither a {REKOR_ENTRY_SCHEMA} file nor Rekor's answer for one entry")


def inclusion_root(index: int, size: int, leaf: bytes, path: list[bytes]) -> bytes | None:
    """The root an RFC 6962 inclusion proof leads to (RFC 9162, 2.1.3.2), or None if it is malformed."""
    if index >= size:
        return None
    fn, sn, r = index, size - 1, leaf
    for p in path:
        if sn == 0:
            return None
        if fn & 1 or fn == sn:
            r = hashlib.sha256(b"\x01" + p + r).digest()
            while not fn & 1 and fn != 0:
                fn, sn = fn >> 1, sn >> 1
        else:
            r = hashlib.sha256(b"\x01" + r + p).digest()
        fn, sn = fn >> 1, sn >> 1
    return r if sn == 0 else None


def checkpoint_problems(checkpoint: str, key, log_id: str, size: int, root: bytes) -> list[str]:
    """A Rekor checkpoint is a signed note: origin, tree size, base64 root, a blank line, then
    "— <name> " and base64(4-byte key hint + ECDSA signature) over the text before the blank line."""
    text, _, signatures = checkpoint.partition("\n\n")
    lines = text.split("\n")
    problems = []
    if len(lines) < 3 or lines[1] != str(size) or base64.b64decode(lines[2]) != root:
        problems.append("the checkpoint does not name the inclusion proof's tree size and root")
    for line in signatures.splitlines():
        name, _, sig = line.removeprefix("— ").rpartition(" ")
        raw = base64.b64decode(sig)
        if name == lines[0].split(" - ")[0] and raw[:4] == bytes.fromhex(log_id)[:4]:
            try:
                key.verify(raw[4:], (text + "\n").encode(), ec.ECDSA(hashes.SHA256()))
                return problems
            except InvalidSignature:
                break
    return problems + ["the checkpoint is not signed by Rekor's pinned key"]


def rekor_problems(saved: dict, envelope: dict, signer: bytes) -> list[str]:
    """What is wrong with a saved Rekor entry for this envelope, offline. Empty if nothing.

    The body must be a dsse entry for this envelope: the hash of the envelope as PySyft's
    upload_to_rekor sends it (json.dumps), the hash of its payload, its signature, and its
    verifier key (the key that signed the receipt). The uuid must end with the body's leaf
    hash. Rekor's signed entry timestamp, over the body, integratedTime, logID and logIndex,
    must verify against Rekor's pinned key for that logID: that makes integratedTime Rekor's
    word rather than the file's. The inclusion proof must lead to a checkpoint that key signed.
    """
    problems = []
    entry = saved.get("entry") or {}
    body_bytes = base64.b64decode(entry.get("body", ""), validate=True)
    body = json.loads(body_bytes)
    spec = body.get("spec") or {}
    if (body.get("kind"), body.get("apiVersion")) != ("dsse", "0.0.1"):
        problems.append(f"the entry is {body.get('kind')} {body.get('apiVersion')}, not dsse 0.0.1")
    if spec.get("envelopeHash") != {"algorithm": "sha256", "value": sha256(json.dumps(envelope).encode())}:
        problems.append("the entry's envelope hash is not this receipt's")
    if spec.get("payloadHash") != {"algorithm": "sha256", "value": sha256(base64.b64decode(envelope["payload"]))}:
        problems.append("the entry's payload hash is not this receipt's")
    sigs = spec.get("signatures") or []
    if len(sigs) != 1 or sigs[0].get("signature") not in [s.get("sig") for s in envelope.get("signatures") or []]:
        problems.append("the entry's signature is not this receipt's")
    elif serialization.load_pem_public_key(base64.b64decode(sigs[0]["verifier"])).public_bytes_raw() != signer:
        problems.append("the entry's verifier key is not the key that signed this receipt")
    leaf = hashlib.sha256(b"\x00" + body_bytes).digest()
    if not str(saved.get("uuid", "")).endswith(leaf.hex()):
        problems.append("the uuid does not end with the entry body's leaf hash")
    for field in ("logIndex", "integratedTime"):
        if saved.get(field) != entry.get(field):
            problems.append(f"the saved {field} differs from the entry's")
    key = rekor_keys().get(str(entry.get("logID")))
    if key is None:
        return problems + [f"no pinned Rekor key for logID {str(entry.get('logID'))[:16]}..."]
    signed = json.dumps({k: entry.get(k) for k in ("body", "integratedTime", "logID", "logIndex")},
                        sort_keys=True, separators=(",", ":")).encode()
    public = serialization.load_der_public_key(key)
    try:
        public.verify(base64.b64decode((entry.get("verification") or {}).get("signedEntryTimestamp", "")),
                      signed, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        problems.append("Rekor's signed entry timestamp does not verify against Rekor's pinned key")
    proof = (entry.get("verification") or {}).get("inclusionProof") or {}
    root = bytes.fromhex(proof.get("rootHash", ""))
    if not root or inclusion_root(int(proof.get("logIndex", -1)), int(proof.get("treeSize", 0)), leaf,
                                  [bytes.fromhex(h) for h in proof.get("hashes") or []]) != root:
        problems.append("the inclusion proof does not lead from this entry to its root")
    else:
        problems += checkpoint_problems(proof.get("checkpoint", ""), public, str(entry.get("logID")),
                                        int(proof["treeSize"]), root)
    return problems


def rekor_check(path: Path | None, envelope: dict, binding: dict, execution: dict) -> dict | None:
    """Step 8's result, before it is printed: the entry's problems and its time. None without --rekor-entry."""
    if path is None:
        return None
    try:
        saved = load_rekor_entry(path)
        signer = bound_key(binding)
        problems = rekor_problems(saved, envelope, signer)
        logged = datetime.fromtimestamp(int(saved["entry"]["integratedTime"]), timezone.utc)
        finished = execution.get("finishedAt")
        if finished and logged < datetime.fromisoformat(finished.replace("Z", "+00:00")):
            problems.append(f"integratedTime {logged:%Y-%m-%dT%H:%M:%SZ} is before the job finished ({finished})")
        return {"problems": problems, "time": logged, "saved": saved}
    except Exception as e:
        return {"problems": [f"could not check: {type(e).__name__}: {e}"], "time": None, "saved": {}}


def print_rekor(report: Report, rekor: dict | None, hardware_report: bool) -> None:
    if rekor is None:
        if hardware_report:
            report.skip("8", NO_REKOR, "no --rekor-entry given (Rekor's entry for this receipt); verify.py does no "
                                       "online lookup, and 2a was judged at the current time")
        else:
            report.skip("8", NEEDS_ENCLAVE, "Rekor (a local mock receipt; only an enclave receipt is worth logging)")
        return
    saved = rekor["saved"]
    report.check("8", not rekor["problems"],
                 f"logged on Rekor, logIndex {saved.get('logIndex')}, integratedTime "
                 f"{rekor['time']:%Y-%m-%dT%H:%M:%SZ}: the entry's envelope hash, payload hash, signature and key are "
                 f"this receipt's; Rekor's signed entry timestamp verifies against Rekor's pinned key, and the "
                 f"inclusion proof leads to a checkpoint it signed; so this receipt existed by then "
                 f"({saved.get('url', '')})" if rekor["time"] else "",
                 "; ".join(rekor["problems"]))


# ------------------------------------------------------------------ the verdict


def trust_caveat(approvers: list[str], anchor: str | None) -> str | None:
    """What the verdict must say next to every VERIFIED, whatever anchored the signer."""
    if anchor is None:
        return None
    review = "this receipt is only as good as the review of every job approved on that boot"
    if approvers and set(approvers) <= OPENMINED_ACCOUNTS:
        return f"both approvers and the operator are OpenMined; {review}"
    return review


def verdict(report: Report, anchor: str | None, caveat: str | None = None) -> int:
    print("\nForgery:")
    for item in FORGERY:
        print(f"  - {item}")
    print("\nWhat this receipt does NOT prove:")
    for item in NOT_PROVEN:
        print(f"  - {item}")
    skips = "SKIPPED: " + ", ".join(f"{report.skipped[k]} {k}" for k in SKIP_KINDS
                                    if report.skipped[k] or k in (NEEDS_ENCLAVE, NO_FLAG))
    missing = sorted({STEP_FLAG[s] for s in report.skipped_for_flag if s in REQUIRED_STEPS})
    if report.failed:
        print(f"\nVERDICT: FAIL ({report.failed} step(s) failed; {skips})")
        return 1
    if anchor is None:
        also = f"; also not given: {', '.join(missing)}" if missing else ""
        print(f"\nVERDICT: NOT VERIFIED: signer not tied to hardware{also} ({skips})")
        return 2
    if missing:
        print(f"\nVERDICT: NOT VERIFIED: not given: {', '.join(missing)}, so steps "
              f"{', '.join(s for s in REQUIRED_STEPS if s in report.skipped_for_flag)} did not run ({skips})")
        return 2
    # Without step 8, 2a was judged at the current time and nothing ties the receipt to Rekor: the verdict
    # says so, so that it never reads like the Rekor-anchored one. The exit codes are the same either way.
    rekor = "" if "8" in report.passed else "; NOT checked against Rekor (step 8 skipped: no Rekor entry)"
    if anchor == "hardware":
        when = "" if "8" in report.passed else " at the current time"
        print(f"\nVERDICT: VERIFIED{when}{rekor}, signer tied to hardware; caveat: {caveat} ({skips})")
        return 0
    print(f"\nVERDICT: VERIFIED against a key you supplied, not checked against hardware{rekor}; caveat: {caveat} "
          f"({skips})")
    return 3


if __name__ == "__main__":
    sys.exit(main())
