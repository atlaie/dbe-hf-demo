"""The demo's three Hugging Face repos: build their files, upload them (private), and check them.

    .venv-hub/bin/python -I hub/hub.py build   # render hub/build/ from the sources and receipts; scrub; validate
    .venv-hub/bin/python -I hub/hub.py push    # create the three repos private, check private, upload hub/build/
    .venv-hub/bin/python -I hub/hub.py update  # upload a changed build to those repos (private checked first)
    .venv-hub/bin/python -I hub/hub.py check   # download each repo at its pushed commit; check only those files
    python -I hub/hub.py check-folder DIR OUT  # verify_all.py's check: DIR holds what it downloaded; no network

Run with HF_TOKEN_PATH set to the token file: huggingface_hub reads it; nothing here opens it.
Settings: hub/hub.json. Repo ids hold the account name, so they stay in git-ignored folders (hub/build,
hub/download, hub/state); what goes under results/step5/ has the account masked.
"""

from __future__ import annotations

import ast
import base64
import csv
import hashlib
import io
import json
import os
import re
import shutil
import string
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import rfc8785

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import licences  # noqa: E402  (the licence rule, by type: the README and every repo card)
from tools import limits as limits_list  # noqa: E402  (the one list of limits: LIMITS.md and the README)
from tools.layers import layers  # noqa: E402  (what a file holds inside it, decoded: the scrub reads it all)
from tools import rekor_entry  # noqa: E402  (the Rekor entry files as published: Rekor's answer kept byte for byte)
from tools import run_log  # noqa: E402  (RUN-LOG.md lists every deploy; the cards take their counts from it)
from tools.entries import ADAPTER_SOURCE  # noqa: E402  (the public adapter that stands in for a private one)
from tools.card_numbers import accuracy_cell  # noqa: E402  (a receipt's score and interval, rounded once, half up)
HUB = ROOT / "hub"
BUILD = HUB / "build"
DOWNLOAD = HUB / "download"
STATE = HUB / "state"
OUT = ROOT / "results" / "step5"
TEMPLATES = HUB / "templates"
PYTHON = sys.executable

HEX = re.compile(r"(?<![0-9a-f])[0-9a-f]{40,}(?![0-9a-f])")
HASH_VALUE = re.compile(r"^(sha256:)?[0-9a-f]{40,}$")
REF_VALUE = re.compile(r"^[^@\s]+@([0-9a-f]{40})$")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@(?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24}(?![A-Za-z0-9-])")
SCRUB_PATTERNS = ROOT / "tools" / "scrub_patterns.json"  # the one file that writes the patterns out
FORBIDDEN = json.loads(SCRUB_PATTERNS.read_text())["forbidden"]
EMAIL_DOMAINS = tuple(json.loads(SCRUB_PATTERNS.read_text())["email_domains_allowed"])
TRANSFORMERS_VERSION = "4.57.6"  # the version job/requirements.in and the job's lockfile pin


# ---------------------------------------------------------------- settings, ids, receipts

def settings() -> dict:
    return json.loads((HUB / "hub.json").read_text())


_ACCOUNT: list[str] = []


def account() -> str:
    """The token's account (the library reads the token from HF_TOKEN_PATH)."""
    if not _ACCOUNT:
        from huggingface_hub import HfApi
        _ACCOUNT.append(HfApi().whoami()["name"])
    return _ACCOUNT[0]


def namespaces(s: dict) -> dict:
    return {k: (account() if v == "@token-account" else v) for k, v in s["namespace"].items()}


def repo_ids(s: dict) -> dict:
    ns = namespaces(s)
    return {key: f"{ns[r['namespace']]}/{r['name']}" for key, r in s["repos"].items()}


def code_repo_id(s: dict) -> str | None:
    """OWNER/NAME of the code repo, from hub.json's code_repo_url (https://github.com/OWNER/NAME), once set."""
    url = s.get("code_repo_url")
    if not url:
        return None
    m = re.fullmatch(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)", url)
    if not m:
        raise SystemExit("hub/hub.json's code_repo_url must be https://github.com/OWNER/NAME")
    return m.group(1)


def repo_url(s: dict, key: str) -> str:
    kind = s["repos"][key]["type"]
    return "https://huggingface.co/" + ("datasets/" if kind == "dataset" else "") + repo_ids(s)[key]


def mask(text: str) -> str:
    """The account name out of anything written under results/ or printed."""
    return text.replace(account(), "<account>") if _ACCOUNT else text


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def jcs_sha256(value) -> str:
    return sha256(rfc8785.dumps(value))


def canonical_json(value) -> bytes:
    """PySyft 2374773's canonical form for consent.manifestDigest (verify.py's)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def dirhash_of(table: dict) -> str:
    """dirhash-sha256/1 from {relative path: sha256} (tools/model_digest.py's)."""
    return sha256(json.dumps(table, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode())


class Run:
    def __init__(self, entry: str, receipt: Path | bytes, rekor: Path | bytes | None):
        """*entry*: the entry's name, or a rehearsal's. *rekor*: None for a receipt never logged on Rekor."""
        self.entry = entry
        self.raw = receipt if isinstance(receipt, bytes) else receipt.read_bytes()
        self.sha256 = sha256(self.raw)
        self.statement = json.loads(base64.b64decode(json.loads(self.raw)["payload"]))
        self.p = self.statement["predicate"]
        self.rekor = None if rekor is None else json.loads(rekor if isinstance(rekor, bytes) else rekor.read_bytes())
        self.log_index = None if self.rekor is None else int(self.rekor["logIndex"])

    def model(self, role: str) -> dict | None:
        return next((m for m in self.p["evalPipeline"]["models"] if m["role"] == role), None)

    def metric(self, name: str) -> dict:
        return next(m for m in self.p["results"]["metrics"] if m["name"] == name)

    def code(self) -> dict:
        return {c["path"]: c for c in self.p["job"]["code"]}

    def scoring(self) -> dict:
        return next(c for c in self.p["evalPipeline"]["config"] if c["id"] == "scoring")

    def base_ref(self) -> tuple[str, str]:
        ref = self.model("base")["alsoKnownAs"][0]["ref"]
        repo, rev = ref.rsplit("@", 1)
        return repo, rev


def published_rekor(path: Path) -> bytes:
    """A rekor-entry.json kept here, as published (tools/rekor_entry.py): without the local receipt path and the
    logging script's name; everything Rekor returned byte for byte."""
    return rekor_entry.published(path.read_bytes())


# The published receipts, kept here (receipts/ is git-ignored): the runs of the published job code (plan step 8).
LOCAL_RECEIPTS = "step8"


def local_runs(s: dict) -> dict:
    return {e: Run(e, ROOT / f"receipts/{LOCAL_RECEIPTS}-{e}/receipt.dsse.json",
                   published_rekor(ROOT / f"receipts/{LOCAL_RECEIPTS}-{e}/rekor-entry.json"))
            for e in s["entries"]}


def local_rehearsals(s: dict) -> dict:
    """The rehearsal receipts kept in receipts/step8-NAME/, each with its rekor-entry.json: every job that ran the
    published job code has its receipt published."""
    return {name: Run(name, ROOT / "receipts" / f"{LOCAL_RECEIPTS}-{name}" / "receipt.dsse.json",
                      published_rekor(ROOT / "receipts" / f"{LOCAL_RECEIPTS}-{name}" / "rekor-entry.json"))
            for name in s["rehearsals"]}


def counts(s: dict, runs: dict, rehearsals: dict) -> dict:
    """RUN-LOG.md's totals, after checking them and its published receipts against the local receipts."""
    text = (ROOT / "RUN-LOG.md").read_text()
    t = run_log.check(text)
    listed = {sha: r["log_index"] for sha, r in run_log.published(text).items()}
    here = {r.sha256: r.log_index for r in [*runs.values(), *rehearsals.values()]}
    if t["published_runs"] != len(runs) or t["published_rehearsals"] != len(rehearsals) or listed != here:
        raise SystemExit("RUN-LOG.md does not match the published receipts (counts, sha256 or Rekor logIndex)")
    return t


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def jobs_paragraph(t: dict) -> str:
    return (f"{t['jobs']} jobs ran on the private questions. Receipts are published here for the {t['published']} "
            f"that ran the published job code: the {t['published_runs']} result runs above, one per entry, and "
            f"{plural(t['published_rehearsals'], 'rehearsal')} of the adapter entry that came before them (see "
            f"Rehearsals below). The other {t['unpublished']} jobs ran an earlier version of the job code: "
            f"`RUN-LOG.md` lists them with their receipt sha256 and, where logged, their Rekor index, but their "
            f"receipts are not published. The enclave was deployed {t['deploys']} times; the other "
            f"{t['deploys'] - t['jobs']} deploys ran no job ({t['failed']} attempts failed before a job was submitted, "
            f"and {t['triggers']} deploy only made Tinfoil log a new code witness). `RUN-LOG.md` lists every deploy.")


def runs_intro(t: dict) -> str:
    return (f"These are the {t['published_runs']} result runs, one job per model entry; each has a signed receipt, "
            f"logged on Rekor. {t['jobs']} jobs ran on the private questions in all: receipts are published for the "
            f"{t['published']} that ran the published job code, these {t['published_runs']} and "
            f"{plural(t['published_rehearsals'], 'rehearsal')} (in the results repo, under `rehearsals/`). "
            f"`RUN-LOG.md` there lists every job.")


def rehearsal_rows(s: dict, rehearsals: dict) -> str:
    rows = []
    for name, run in rehearsals.items():
        if run.log_index is None:
            raise SystemExit(f"{name}: a published receipt with no Rekor entry")
        rekor = f"[{run.log_index}]({rekor_url(s, run)})"
        rows.append(f"| [`{name}`]({repo_url(s, 'results')}/tree/main/rehearsals/{name}) "
                    f"| {run.p['execution']['finishedAt'][:16].replace('T', ' ')} UTC | `{run.sha256}` | {rekor} |")
    return "\n".join(rows)


def prompt_template(score_py: bytes) -> str:
    """score.py's PROMPT_TEMPLATE, read from its source without running it."""
    for node in ast.parse(score_py).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "PROMPT_TEMPLATE" for t in node.targets):
            return node.value.value
    raise ValueError("no PROMPT_TEMPLATE in score.py")


def epoch(iso: str) -> str:
    return str(int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()))


def record_uuid(receipt_sha256: str) -> str:
    return str(uuid.UUID(bytes=bytes.fromhex(receipt_sha256[:32]), version=4))


def registry_url(s: dict, run: Run) -> str:
    return s["registry_record_url"].format(sha256=run.sha256)


def rekor_url(s: dict, run: Run) -> str:
    return s["rekor_search_url"].format(log_index=run.log_index)


def registry_label(s: dict) -> str:
    return "record" if s["registry_live"] else "record (not submitted yet)"


def registry_note(s: dict) -> str:
    if s["registry_live"]:
        return ""
    return ("\nThe registry record links open once the receipts are submitted to openclaims.global; "
            "they have not been yet.")


def limits_url(s: dict) -> str:
    return f"{repo_url(s, 'results')}/blob/main/LIMITS.md"


def code_readme_link(s: dict) -> str:
    """The code repo's README, once hub.json names the code repo (code_repo_url); a placeholder until then."""
    url = s.get("code_repo_url")
    return f"[its README]({url}#run-it)" if url else "its README (linked here once the code repo is published)"


def limits_section(s: dict) -> str:
    """The paragraph every card carries: the link to LIMITS.md and to the code repo's README."""
    return (f"[`LIMITS.md`]({limits_url(s)}) in the results repo lists the {limits_list.count()} limits of this demo, "
            f"which apply to every receipt and every score here. To check the receipts and these repos "
            f"yourself, run `verify_all.py` from the code repo; {code_readme_link(s)} says how, what VERIFIED means "
            f"and what the check trusts.")


def rekor_body_names(run: Run) -> bool:
    """Rekor's own entry (its body, under `entry`) holds this receipt's envelope hash, of the envelope as PySyft
    uploads it (json.dumps), and its payload hash. The receipt file's own sha256 is not in it."""
    try:
        spec = json.loads(base64.b64decode(run.rekor["entry"]["body"])).get("spec") or {}
        envelope = json.loads(run.raw)
        return (spec.get("envelopeHash") == {"algorithm": "sha256", "value": sha256(json.dumps(envelope).encode())}
                and spec.get("payloadHash") == {"algorithm": "sha256",
                                                "value": sha256(base64.b64decode(envelope["payload"]))})
    except (KeyError, TypeError, ValueError):
        return False


ENTRY_CARD_LIMITS = "\n## Limits, and how to check\n\n{section}\n"


# ---------------------------------------------------------------- build

def eee_record(s: dict, run: Run, config: dict, score_py: bytes) -> tuple[str, dict]:
    p, e = run.p, run.entry
    base, adapter = run.model("base"), run.model("adapter")
    base_repo, base_rev = run.base_ref()
    acc, correct, counts = run.metric("accuracy"), run.metric("correct"), p["results"]["counts"]
    scoring = run.scoring()
    params = scoring["params"]
    code = run.code()
    ids = repo_ids(s)
    collection = s["eee"]["collection"]
    retrieved = s["eee"]["retrieved_timestamp"]
    if adapter:
        # A public adapter stands in for a private one; the record names it as the model evaluated.
        model_id, name, developer = ADAPTER_SOURCE[0], f"{base_repo} + {ADAPTER_SOURCE[0]} (LoRA adapter)", None
    else:
        model_id, name, developer = base_repo, base_repo.split("/", 1)[1], base_repo.split("/", 1)[0]
    ref = p["execution"]["attestation"]["referenceValue"]
    release = ref["repo"].removeprefix("github.com/") + "@" + ref["tag"]
    if release != s["enclave_release"]:
        raise SystemExit(f"{e}: the receipt names {release}, hub.json {s['enclave_release']}")
    model_details = {
        "deployment_type": "self_deployed",
        "model_availability": "open_weights",
        "entry": e,
        "entry_card_url": f"{repo_url(s, 'results')}/blob/main/entries/{e}.md",
        "base_model": base_repo,
        "base_model_revision": base_rev,
        "base_model_dirhash_sha256": base["digest"],
        "dtype": params["dtype"],
    }
    if adapter:
        model_details.update({
            "adapter_name": adapter["name"],
            "adapter_owner": adapter["owner"],
            "adapter_dirhash_sha256": adapter["digest"],
            "adapter_source": ADAPTER_SOURCE[0],
            "adapter_source_revision": ADAPTER_SOURCE[1],
            "adapter_stand_in": "a public adapter stands in for a private one, as the questions stand in for a "
                                "sensitive benchmark",
            "adapter_hash_check": "anyone can check that adapter_config.json and adapter_model.safetensors at "
                                  "adapter_source_revision give adapter_dirhash_sha256 (dirhash-sha256/1: sha256 of "
                                  "the sorted, compact JSON object {file name: sha256 of the file})",
            "adapter_licence": "its repo declares no licence; not redistributed by this demo",
            "model_card_url": repo_url(s, "model"),
        })
    model_info = {"name": name, "id": model_id}
    if developer:
        model_info["developer"] = developer
    model_info.update({
        "inference_platform": f"Tinfoil enclave (AMD SEV-SNP), {s['enclave_release']}",
        "inference_engine": {"name": "transformers", "version": TRANSFORMERS_VERSION},
        "additional_details": model_details,
    })
    finished = epoch(p["execution"]["finishedAt"])
    record = {
        "schema_version": "0.3.0",
        "evaluation_id": f"{collection}/{model_id}/{retrieved}",
        "evaluation_timestamp": finished,
        "retrieved_timestamp": retrieved,
        "source_metadata": {
            "source_name": "Double-blind evaluation demo: enclave receipts",
            "source_type": "documentation",
            "source_organization_name": "OpenMined",
            "source_organization_url": "https://openmined.org",
            "evaluator_relationship": "third_party",
            "additional_details": {
                "receipt_sha256": run.sha256,
                "receipt_url": f"{repo_url(s, 'results')}/blob/main/receipts/{e}/receipt.dsse.json",
                "receipt_predicate_type": run.statement["predicateType"],
                "receipt_subject_sha256": run.statement["subject"][0]["digest"]["sha256"],
                "rekor_log_index": str(run.log_index),
                "rekor_url": rekor_url(s, run),
                "rekor_integrated_time": run.rekor["integratedTimeUTC"],
                "registry_record_url": registry_url(s, run),
                "registry_record_status": "submitted" if s["registry_live"] else "not submitted yet",
                "enclave_release": s["enclave_release"],
                "enclave_runtime_image_digest": p["execution"]["runtimeImage"]["digest"],
                "enclave_config_digest": p["execution"]["configDigest"],
                "attestation": "AMD SEV-SNP report bound to the receipt's signing key (Tinfoil)",
                "evaluator": "benchmark_owner@openmined.org, an OpenMined test account",
                "model_party": "model_owner@openmined.org, an OpenMined test account",
            },
        },
        "eval_library": {
            "name": "hf-dbe-demo score.py",
            "version": "sha256:" + code["score.py"]["sha256"],
            "additional_details": {
                "job_name": p["job"]["name"],
                "entrypoint": p["job"]["entrypoint"],
                "job_files_url": f"{repo_url(s, 'benchmark')}/tree/main/job-as-approved/{e}",
                "config_json_sha256": code["config.json"]["sha256"],
                "run_sh_sha256": code["run.sh"]["sha256"],
                "lockfile_sha256": code["requirements-linux-x86_64-cpu.lock"]["sha256"],
                "consent_manifest_digest": p["consent"]["manifestDigest"],
            },
        },
        "model_info": model_info,
        "evaluation_results": [{
            "evaluation_result_id": "accuracy",
            "evaluation_name": collection,
            "source_data": {
                "dataset_name": f"{collection} (private set, {acc['n']} questions)",
                "source_type": "other",
                "additional_details": {
                    "sha256": p["evalDataset"]["digest"],
                    "digest_scheme": p["evalDataset"]["scheme"],
                    "benchmark_repo_url": repo_url(s, "benchmark"),
                    "private": "the questions are never published; the benchmark repo holds their sha256, the task "
                               "and 5 public examples",
                    "stand_in": "harmless textbook biology standing in for a sensitive biology benchmark",
                },
            },
            "evaluation_timestamp": finished,
            "metric_config": {
                "evaluation_description": "Four-option multiple choice: the option letter with the highest "
                                          "next-token log-probability is the answer, graded by exact match.",
                "metric_id": "accuracy",
                "metric_name": "Accuracy",
                "metric_kind": "accuracy",
                "metric_unit": "proportion",
                "lower_is_better": False,
                "score_type": "continuous",
                "min_score": 0,
                "max_score": 1,
                "additional_details": {"chance": "0.25"},
            },
            "score_details": {
                "score": acc["value"],
                "details": {"correct": str(correct["value"]), "scored": str(acc["n"]),
                            "submitted": str(counts["submitted"]), "completed": str(counts["completed"]),
                            "failed": str(counts["failed"])},
                "uncertainty": {
                    "confidence_interval": {"lower": acc["ci95"][0], "upper": acc["ci95"][1],
                                            "confidence_level": 0.95, "method": acc["ciMethod"]},
                    "num_samples": acc["n"],
                },
            },
            "generation_config": {
                "generation_args": {
                    "prompt_template": prompt_template(score_py),
                    "reasoning": False,
                    "eval_limits": {"time_limit": int(config["scoring"]["time_budget_s"])},
                },
                "additional_details": {
                    "scoring_method": params["method"],
                    "letters": ",".join(params["letters"]),
                    "answer_prefix": params["answerPrefix"],
                    "letter_prefix": json.dumps(params["letterPrefix"]),
                    "chat_template_kwargs": json.dumps(params["chatTemplateKwargs"], sort_keys=True),
                    "dtype": params["dtype"],
                    "threads": str(config["scoring"]["threads"]),
                    "scoring_config_digest": scoring["digest"],
                    "prompt_template_sha256": params["promptTemplateSha256"],
                },
            },
        }],
    }
    from every_eval_ever.helpers.io import datastore_path_components
    _, dev, model = datastore_path_components(collection, model_id, developer)
    path = f"eee/data/{collection}/{dev}/{model}/{record_uuid(run.sha256)}.json"
    return path, record


def leaderboard_rows(s: dict, runs: dict) -> list[dict]:
    rows = []
    for e, run in runs.items():
        acc, adapter = run.metric("accuracy"), run.model("adapter")
        base_repo, base_rev = run.base_ref()
        rows.append({
            "entry": e, "base_model": base_repo, "adapter": adapter["name"] if adapter else "",
            "correct": run.metric("correct")["value"], "n": acc["n"], "accuracy": acc["value"],
            "ci95_low": acc["ci95"][0], "ci95_high": acc["ci95"][1],
            "receipt_sha256": run.sha256, "rekor_log_index": run.log_index,
            "receipt_subject_sha256": run.statement["subject"][0]["digest"]["sha256"],
            "base_model_revision": base_rev, "base_model_dirhash": run.model("base")["digest"],
            "adapter_dirhash": adapter["digest"] if adapter else "",
            "adapter_source": f"{ADAPTER_SOURCE[0]}@{ADAPTER_SOURCE[1]}" if adapter else "",
            "adapter_note": "public adapter standing in for a private one" if adapter else "",
            "registry_record_url": registry_url(s, run),
        })
    return rows


def model_cell(s: dict, run: Run) -> str:
    base_repo, _ = run.base_ref()
    cell = f"[{base_repo}](https://huggingface.co/{base_repo})"
    if run.model("adapter"):
        cell += f" + [stand-in adapter]({repo_url(s, 'model')})"
    return cell


def render(template: str, **values) -> str:
    return string.Template((TEMPLATES / template).read_text()).substitute(**values)


def build_files(s: dict) -> dict:
    """{repo key: {path on the Hub: (bytes, source)}}."""
    runs = local_runs(s)
    rehearsals = local_rehearsals(s)
    t = counts(s, runs, rehearsals)
    ids = repo_ids(s)
    files: dict = {"benchmark": {}, "results": {}, "model": {}}
    common = dict(benchmark_repo_id=ids["benchmark"], benchmark_repo_url=repo_url(s, "benchmark"),
                  results_repo_id=ids["results"], results_repo_url=repo_url(s, "results"),
                  model_repo_id=ids["model"], model_repo_url=repo_url(s, "model"),
                  enclave_release=s["enclave_release"], registry_note=registry_note(s),
                  adapter_source=ADAPTER_SOURCE[0], adapter_revision_short=ADAPTER_SOURCE[1][:12],
                  limits_section=limits_section(s), limits_url=limits_url(s), licence_rule=licences.RULE,
                  licence_third_party=licences.THIRD_PARTY)

    # 1. The benchmark.
    dataset_sha = (ROOT / "bench/private_questions.sha256").read_text().split()[0]
    rows = []
    for e, run in runs.items():
        rows.append(f"| `{e}` | {model_cell(s, run)} | [job-as-approved/{e}/]({repo_url(s, 'benchmark')}/tree/main/job-as-approved/{e}) "
                    f"| [`{run.sha256[:12]}`]({repo_url(s, 'results')}/blob/main/receipts/{e}/receipt.dsse.json) "
                    f"| [{run.log_index}]({rekor_url(s, run)}) | [{registry_label(s)}]({registry_url(s, run)}) |")
    b = files["benchmark"]
    b["README.md"] = (render("benchmark.md", dataset_sha256=dataset_sha, runs_table="\n".join(rows), runs_intro=runs_intro(t),
                             **common).encode(), "hub/templates/benchmark.md")
    for name, src in (("TASK.md", "bench/TASK.md"), ("public_examples.jsonl", "bench/public_examples.jsonl"),
                      ("private_questions.sha256", "bench/private_questions.sha256")):
        b[name] = ((ROOT / src).read_bytes(), src)
    for e in s["entries"]:
        for f in sorted((ROOT / "job-as-approved" / e).iterdir()):
            b[f"job-as-approved/{e}/{f.name}"] = (f.read_bytes(), f"job-as-approved/{e}/{f.name}")

    # 2. The results.
    r = files["results"]
    lb = leaderboard_rows(s, runs)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(lb[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(lb)
    r["leaderboard.csv"] = (buf.getvalue().encode(), "the four receipts")
    table = []
    for e, run in runs.items():
        acc = run.metric("accuracy")
        table.append(f"| [`{e}`]({repo_url(s, 'results')}/blob/main/entries/{e}.md) | {model_cell(s, run)} "
                     f"| {run.metric('correct')['value']}/{acc['n']} "
                     f"| {accuracy_cell(acc['value'], *acc['ci95'])} "
                     f"| [`{run.sha256[:12]}`]({repo_url(s, 'results')}/blob/main/receipts/{e}/receipt.dsse.json) "
                     f"| [{run.log_index}]({rekor_url(s, run)}) | [{registry_label(s)}]({registry_url(s, run)}) |")
    r["README.md"] = (render("results.md", leaderboard_table="\n".join(table), jobs_paragraph=jobs_paragraph(t),
                             rehearsals_table=rehearsal_rows(s, rehearsals), **common).encode(),
                      "hub/templates/results.md")
    r["RUN-LOG.md"] = ((ROOT / "RUN-LOG.md").read_bytes(), "RUN-LOG.md")
    r["LIMITS.md"] = (limits_list.limits_md().encode(), "tools/limits.md")
    for name, run in rehearsals.items():
        base = f"rehearsals/{name}"
        r[f"{base}/receipt.dsse.json"] = (run.raw, f"receipts/{LOCAL_RECEIPTS}-{name}/receipt.dsse.json")
        r[f"{base}/rekor-entry.json"] = (published_rekor(ROOT / f"receipts/{LOCAL_RECEIPTS}-{name}/rekor-entry.json"),
                                         f"receipts/{LOCAL_RECEIPTS}-{name}/rekor-entry.json, as published")
        out = next(o for o in run.p["outputs"] if o["path"] == "eval_summary.json")
        if sha256(out["content"].encode()) != out["sha256"]:
            raise SystemExit(f"{name}: eval_summary.json in the receipt does not hash to its listed sha256")
        r[f"{base}/eval_summary.json"] = (out["content"].encode(), f"receipt {name}: outputs eval_summary.json")
        job = ROOT / base / "job-as-approved"
        code = run.code()
        if sorted(f.name for f in job.iterdir()) != sorted(code) or any(
                (job / n).read_bytes() != code[n]["content"].encode() for n in code):
            raise SystemExit(f"{name}: {base}/job-as-approved/ is not the code its receipt records (tools/job_as_approved.py)")
        for n in sorted(code):
            r[f"{base}/job-as-approved/{n}"] = ((job / n).read_bytes(), f"{base}/job-as-approved/{n}")
    for e, run in runs.items():
        r[f"receipts/{e}/receipt.dsse.json"] = (run.raw, f"receipts/{LOCAL_RECEIPTS}-{e}/receipt.dsse.json")
        r[f"receipts/{e}/rekor-entry.json"] = (published_rekor(ROOT / f"receipts/{LOCAL_RECEIPTS}-{e}/rekor-entry.json"),
                                               f"receipts/{LOCAL_RECEIPTS}-{e}/rekor-entry.json, as published")
        out = next(o for o in run.p["outputs"] if o["path"] == "eval_summary.json")
        summary = out["content"].encode()
        local = (ROOT / f"results/{LOCAL_RECEIPTS}/{e}/eval_summary.json").read_bytes()
        if sha256(summary) != out["sha256"] or summary != local:
            raise SystemExit(f"{e}: eval_summary.json in the receipt does not hash to its listed sha256, "
                             f"or differs from results/{LOCAL_RECEIPTS}/{e}/")
        r[f"results/{e}/eval_summary.json"] = (summary, f"receipt {e}: outputs eval_summary.json")
        card = (ROOT / f"models/{e}/README.md").read_text() + ENTRY_CARD_LIMITS.format(section=limits_section(s))
        r[f"entries/{e}.md"] = (card.encode(), f"models/{e}/README.md + the limits section")
        config = json.loads((ROOT / f"job-as-approved/{e}/config.json").read_text())
        path, record = eee_record(s, run, config, (ROOT / f"job-as-approved/{e}/score.py").read_bytes())
        r[path] = ((json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode(), f"rendered from receipt {e}")

    # 3. The adapter entry's model card.
    a = runs[s["adapter_entry"]]
    card = (ROOT / f"models/{s['adapter_entry']}/README.md").read_text()
    body = card.split("---\n", 2)[2] if card.startswith("---\n") else card
    files["model"]["README.md"] = (render(
        "model.md", base_model=a.base_ref()[0], card_body=body, entry=a.entry, receipt_sha256=a.sha256,
        log_index=str(a.log_index), rekor_url=rekor_url(s, a), registry_label=registry_label(s),
        registry_url=registry_url(s, a), **common).encode(), f"models/{s['adapter_entry']}/README.md + hub/templates/model.md")
    return files


def write_tree(files: dict, root: Path) -> None:
    if root.exists():
        shutil.rmtree(root)
    for key, tree in files.items():
        for path, (data, _) in tree.items():
            target = root / key / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)


def read_tree(root: Path) -> dict:
    return {key: {str(p.relative_to(root / key)): p.read_bytes()
                  for p in sorted((root / key).rglob("*")) if p.is_file() and ".cache" not in p.parts}
            for key in ("benchmark", "results", "model")}


# ---------------------------------------------------------------- scrub and private text

def identity_words() -> list[str]:
    words = []
    for key in ("user.name", "user.email"):
        value = subprocess.run(["git", "-C", str(ROOT), "config", key], capture_output=True, text=True).stdout.strip()
        if value:
            words.append(value.split("@")[0].lower())
    return [w for w in dict.fromkeys(words) if len(w) >= 4]


def private_strings() -> list[str]:
    strings = []
    for line in (ROOT / "private/questions_private.jsonl").read_text().splitlines():
        if line.strip():
            item = json.loads(line)
            strings += [t for t in [item["question"], *item["options"]] if len(t) >= 25]
    return strings


def scrub(tree: dict, s: dict) -> list[str]:
    """Problems in the files to be on the Hub (masked; no file content is printed). Every check runs on each file
    and on every layer decoded inside it (layers(): nested JSON, base64, gzip, PEM)."""
    ids = list(repo_ids(s).values()) + ([code_repo_id(s)] if code_repo_id(s) else [])  # the rendered repo links
    acct = account().lower()
    words = identity_words()
    secret = private_strings()
    problems, account_mentions, decoded = [], 0, 0
    patterns = SCRUB_PATTERNS.read_bytes()
    for key, files in tree.items():
        for path, data in files.items():
            if path == "hub/hub.json":  # in the code repo: its namespace values name the account by design (D87)
                doc = json.loads(data)
                doc["namespace"] = {k: "<namespace>" for k in doc["namespace"]}
                data = json.dumps(doc, indent=2).encode()
            for inside, text in layers(data):
                decoded += bool(inside)
                where = f"{key}:{path}" + (f" (decoded: {inside})" if inside else "")
                for f in ([] if data == patterns else FORBIDDEN):
                    if f in text:
                        problems.append(f"{where}: contains a forbidden pattern ({f[:6]}...)")
                for m in EMAIL.finditer(text):
                    if m.group().lower().split("@")[1] not in EMAIL_DOMAINS:
                        problems.append(f"{where}: an email outside {', '.join(EMAIL_DOMAINS)} "
                                        f"(domain {m.group().split('@')[1]})")
                rest = text
                for rid in ids:
                    rest = rest.replace(rid, "<repo>")
                if not inside:
                    account_mentions += text.lower().count(acct) - rest.lower().count(acct)
                for i, w in enumerate([acct, *words]):
                    if w in rest.lower():
                        problems.append(f"{where}: an identity word (#{i}) outside the rendered repo links")
                hits = sum(1 for t in secret if t in text)
                if hits:
                    problems.append(f"{where}: {hits} private question or option strings")
    print(f"scrub: {sum(len(f) for f in tree.values())} files and {decoded} layers decoded inside them (nested JSON, "
          f"base64, gzip, PEM); private strings checked: {len(secret)}; account name only in rendered repo links: "
          f"{account_mentions} mentions; problems: {len(problems)}")
    return problems


# ---------------------------------------------------------------- Every Eval Ever validation

def validate_records(root: Path, label: str, out_dir: Path = OUT, offline: bool = False) -> int:
    records = sorted(str(p) for p in (root / "results/eee/data").rglob("*.json"))
    guard = [str(ROOT / "tools" / "offline.py")] if offline else []
    proc = subprocess.run([PYTHON, "-I", *guard, "-m", "every_eval_ever.validate", "--format", "json", *records],
                          capture_output=True, text=True)
    out = mask(proc.stdout.replace(str(root), f"<{label}>"))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"eee-validate-{label}.json").write_text(out)
    print(f"Every Eval Ever validator on {len(records)} records ({label}): exit {proc.returncode} "
          f"(exit codes: 0 clean, 1 errors, 2 warnings only)")
    if proc.stderr.strip():
        print(mask(proc.stderr.strip())[:2000])
    return proc.returncode


# ---------------------------------------------------------------- commands

def cmd_build() -> int:
    s = settings()
    if s["eee"]["retrieved_timestamp"] is None:
        s["eee"]["retrieved_timestamp"] = str(int(datetime.now(timezone.utc).timestamp()))
        (HUB / "hub.json").write_text(json.dumps(s, indent=2) + "\n")
        print(f"eee.retrieved_timestamp fixed at {s['eee']['retrieved_timestamp']}")
    files = build_files(s)
    write_tree(files, BUILD)
    manifest = [{"repo": key, "path": path, "source": src, "sha256": sha256(data), "bytes": len(data)}
                for key, tree in files.items() for path, (data, src) in sorted(tree.items())]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "build-manifest.json").write_text(mask(json.dumps(manifest, indent=1)) + "\n")
    for key, tree in files.items():
        print(f"{key}: {len(tree)} files, {sum(len(d) for d, _ in tree.values())} bytes")
    problems = scrub(read_tree(BUILD), s)
    for p in problems:
        print("SCRUB", mask(p))
    code = validate_records(BUILD, "build")
    return 1 if problems or code != 0 else 0


def cmd_push() -> int:
    from huggingface_hub import HfApi
    s = settings()
    api = HfApi()
    ids = repo_ids(s)
    tree = read_tree(BUILD)
    if scrub(tree, s):
        print("the build does not scrub clean; run build first")
        return 1
    for key, rid in ids.items():
        if api.repo_exists(rid, repo_type=s["repos"][key]["type"]):
            print(mask(f"{rid} already exists; nothing pushed (this tool only creates new repos)"))
            return 1
    pushed = {}
    for key, rid in ids.items():
        kind = s["repos"][key]["type"]
        api.create_repo(rid, repo_type=kind, private=True, exist_ok=False)
        info = api.repo_info(rid, repo_type=kind)
        if info.private is not True:
            print(mask(f"{rid}: the Hub does not report it private; stopping before any upload"))
            return 1
        commit = api.upload_folder(repo_id=rid, repo_type=kind, folder_path=str(BUILD / key),
                                   commit_message="Create the repos (private)")
        pushed[key] = {"repo_id": rid, "type": kind, "commit": commit.oid, "private": True,
                       "files": len(tree[key])}
        print(mask(f"{key}: {rid} ({kind}) private, {len(tree[key])} files, commit {commit.oid}"))
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / "pushed.json").write_text(json.dumps(pushed, indent=2) + "\n")
    (OUT / "push.txt").write_text(mask(json.dumps(pushed, indent=2)) + "\n")
    return 0


# Hub commit messages never name an internal document or decision number: those notes aren't published, and the
# Hub's history is public once the repos are.
INTERNAL_REFERENCE = re.compile(r"\bD\d{1,3}\b|\b(DECISIONS|PLAN|HANDOFF|QUESTIONS|TASKS|REVIEW|STEP\d)(\.md)?\b|"
                                r"\bstep \d\b|\bS\d-\d\b|\bR\d\b|\bhis\b", re.I)


def git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def cmd_update() -> int:
    """Upload hub/build/ to the repos push created: per repo one commit on top of the commit recorded in
    hub/state/pushed.json (refused if the repo moved since), adding new or changed files and deleting files
    no longer in the build. Checks that the Hub reports each repo private first."""
    from huggingface_hub import CommitOperationAdd, CommitOperationDelete, HfApi
    s = settings()
    message = os.environ.get("HUB_COMMIT_MESSAGE", "Update the cards and files")
    if INTERNAL_REFERENCE.search(message):
        print("HUB_COMMIT_MESSAGE names an internal document or decision; the Hub's history is public once the "
              "repos are. Nothing uploaded.")
        return 1
    api = HfApi()
    state = json.loads((STATE / "pushed.json").read_text())
    tree = read_tree(BUILD)
    if scrub(tree, s):
        print("the build does not scrub clean; nothing uploaded")
        return 1
    log = []
    for key, info in state.items():
        rid, kind = info["repo_id"], info["type"]
        meta = api.repo_info(rid, repo_type=kind)
        if meta.private is not True or meta.sha != info["commit"]:
            print(mask(f"{rid}: private={meta.private}, head {meta.sha[:8]} (recorded {info['commit'][:8]}); "
                       f"nothing uploaded"))
            return 1
        remote = {f.path: f for f in api.list_repo_tree(rid, repo_type=kind, revision=info["commit"], recursive=True,
                                                        expand=True) if hasattr(f, "blob_id")}
        ops, changed = [], []
        for path, data in sorted(tree[key].items()):
            f = remote.get(path)
            same = f is not None and (f.lfs.sha256 == sha256(data) if f.lfs else f.blob_id == git_blob_sha1(data))
            if not same:
                ops.append(CommitOperationAdd(path_in_repo=path, path_or_fileobj=data))
                changed.append(("added" if f is None else "changed", path))
        for path in sorted(set(remote) - set(tree[key]) - {".gitattributes"}):
            ops.append(CommitOperationDelete(path_in_repo=path))
            changed.append(("deleted", path))
        if not ops:
            log.append(f"{key}: no change; commit {info['commit']}")
            continue
        commit = api.create_commit(rid, repo_type=kind, operations=ops, parent_commit=info["commit"],
                                   commit_message=message)
        log.append(f"{key}: {rid} ({kind}) private, commit {info['commit'][:8]} -> {commit.oid}: "
                   + "; ".join(f"{how} {path}" for how, path in changed))
        info["commit"] = commit.oid
        info["files"] = len(tree[key])
    (STATE / "pushed.json").write_text(json.dumps(state, indent=2) + "\n")
    text = mask("\n".join(log)) + "\n"
    (OUT / "update.txt").write_text(text)
    print(text)
    return 0


def cmd_check() -> int:
    from huggingface_hub import HfApi, snapshot_download
    s = settings()
    api = HfApi()
    pushed = json.loads((STATE / "pushed.json").read_text())
    if DOWNLOAD.exists():
        shutil.rmtree(DOWNLOAD)
    lines = [f"Consistency check, {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}: "
             f"only files downloaded from the Hub, at the pushed commits."]
    for key, info in pushed.items():
        meta = api.repo_info(info["repo_id"], repo_type=info["type"], revision=info["commit"])
        listed = sorted(f for f in api.list_repo_files(info["repo_id"], repo_type=info["type"], revision=info["commit"])
                        if f != ".gitattributes")
        snapshot_download(info["repo_id"], repo_type=info["type"], revision=info["commit"],
                          local_dir=str(DOWNLOAD / key))
        got = sorted(str(p.relative_to(DOWNLOAD / key)) for p in (DOWNLOAD / key).rglob("*")
                     if p.is_file() and ".cache" not in p.parts and p.name != ".gitattributes")
        lines.append(f"{key}: {info['repo_id']} ({info['type']}) private={meta.private} commit {info['commit']}: "
                     f"{len(listed)} files listed on the Hub, {len(got)} downloaded, same set: {listed == got}")
        if meta.private is not True or listed != got:
            lines.append("FAIL: not private, or the download is not the Hub's file list")
    hub = read_tree(DOWNLOAD)
    for key in hub:
        hub[key].pop(".gitattributes", None)
    report = Consistency(s, hub, local=local_runs(s), local_rehearsals=local_rehearsals(s))
    report.run()
    lines += report.lines
    problems = scrub(hub, s)
    lines += [f"SCRUB FAIL {p}" for p in problems] or ["scrub: OK (see the counts above)"]
    code = validate_records(DOWNLOAD, "downloaded")
    lines.append(f"Every Eval Ever validator on the downloaded records: exit {code} "
                 f"({'clean' if code == 0 else 'errors or warnings'})")
    files = [f"{key}/{path}  {sha256(data)}" for key, tree in hub.items() for path, data in sorted(tree.items())]
    (OUT / "hub-files.txt").write_text(mask("\n".join(files)) + "\n")
    failed = report.failures or problems or code != 0 or any(l.startswith("FAIL") for l in lines)
    lines.append(f"RESULT: {'FAIL' if failed else 'PASS'}: {report.failures} failed checks, "
                 f"{report.unclassified} unclassified receipt hashes, {len(problems)} scrub problems, "
                 f"validator exit {code}")
    text = mask("\n".join(lines) + "\n")
    (OUT / "consistency.txt").write_text(text)
    print(text)
    return 1 if failed else 0


def adapter_public_hashes(files: list[str], cache: Path) -> dict:
    """The stand-in adapter's {file: sha256}: each file downloaded anonymously from its public repo at the pinned
    revision and hashed here (the weights are about 18 MB). Nothing is taken from the Hub's file metadata."""
    from huggingface_hub import hf_hub_download
    repo, rev = ADAPTER_SOURCE
    table = {}
    for name in files:
        digest = hashlib.sha256()
        with open(hf_hub_download(repo, name, revision=rev, token=False, cache_dir=str(cache)), "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                digest.update(block)
        table[name] = digest.hexdigest()
    return table


def cmd_check_folder(root: Path, out_dir: Path) -> int:
    """verify_all.py's consistency check, on what it downloaded into *root* (benchmark/, results/, model/ and
    adapter-public.json), with no local file of this repo's runs and no network: the stand-in adapter's hashes
    come from adapter-public.json, and the validator runs under tools/offline.py."""
    s = settings()
    hub = {key: {path: data for path, data in tree.items() if path != ".gitattributes"}
           for key, tree in read_tree(root).items()}
    adapter_public = json.loads((root / "adapter-public.json").read_text())["files"]
    # Offline, the token's account cannot be asked for. Until hub.json names the namespaces (at publication), take
    # it from the repo ids verify_all.py recorded when it downloaded the repos (hub-snapshot.json), if it did.
    snapshot = root / "hub-snapshot.json"
    if "@token-account" in s["namespace"].values() and not _ACCOUNT and snapshot.is_file():
        repo = json.loads(snapshot.read_text())["repos"].get("results", {}).get("repo")
        if repo:
            _ACCOUNT.append(repo.split("/")[0])
    report = Consistency(s, hub, local=None, adapter_public=adapter_public)
    try:
        report.run()
    except Exception as e:  # a file missing or unreadable on the Hub: a failure, not a crash
        report.ok(False, f"the check could not finish: {type(e).__name__}: {e}")
    code = validate_records(root, "downloaded", out_dir=out_dir, offline=True)
    lines = [f"Consistency check on the files downloaded into {root.name}/ (offline)"] + report.lines
    lines.append(f"Every Eval Ever validator on the downloaded records: exit {code} "
                 f"({'clean' if code == 0 else 'errors or warnings'})")
    failed = report.failures or code != 0
    lines.append(f"RESULT: {'FAIL' if failed else 'PASS'}: {report.failures} failed checks, "
                 f"{report.unclassified} unclassified receipt hashes, validator exit {code}")
    text = "\n".join(lines) + "\n"
    (out_dir / "consistency.txt").write_text(text)
    print(text)
    return 1 if failed else 0


# ---------------------------------------------------------------- the consistency check

def hashes_in(obj, path="") -> list[tuple[str, str]]:
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            found += hashes_in(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            found += hashes_in(v, f"{path}[{i}]")
    elif isinstance(obj, str) and (HASH_VALUE.match(obj) or REF_VALUE.match(obj)):
        found.append((path, obj))
    return found


def hex_set(run: Run) -> set[str]:
    values = {run.sha256}
    for _, v in hashes_in(run.statement):
        m = REF_VALUE.match(v)
        values.add(m.group(1) if m else v.removeprefix("sha256:"))
    return values


class Consistency:
    """*hub*: {repo key: {path: bytes}}, the files as downloaded. *local*: this repo's result runs, to compare the
    downloaded receipts with (None for an outsider: verify.py's step 8 ties each receipt to Rekor instead).
    *adapter_public*: the stand-in adapter's {file: sha256} as its public repo gives them (None: look them up)."""

    def __init__(self, s: dict, hub: dict, local: dict | None = None, adapter_public: dict | None = None,
                 local_rehearsals: dict | None = None):
        self.s, self.hub, self.local, self.adapter_public = s, hub, local, adapter_public
        self.local_rehearsals = local_rehearsals  # this repo's rehearsal receipts (None for an outsider)
        self.adapter_table: dict | None = None  # the stand-in adapter's public file hashes, once stand_in() has them
        self.lines: list[str] = []
        self.failures = 0
        self.unclassified = 0

    def ok(self, cond: bool, text: str) -> None:
        self.lines.append(f"{'OK  ' if cond else 'FAIL'}  {text}")
        self.failures += 0 if cond else 1

    def text(self, key: str, path: str) -> str:
        return self.hub[key][path].decode()

    def run(self) -> None:
        s, hub = self.s, self.hub
        runs = {}
        on_hub = sorted({p.split("/")[1] for p in hub["results"] if p.startswith("receipts/")})
        self.ok(on_hub == sorted(s["entries"]), f"the results repo holds a receipt folder for exactly the "
                                                f"{len(s['entries'])} entries: {', '.join(on_hub)}")
        for e in s["entries"]:
            runs[e] = Run(e, hub["results"][f"receipts/{e}/receipt.dsse.json"],
                          hub["results"][f"receipts/{e}/rekor-entry.json"])
        folders = sorted({p.split("/")[1] for p in hub["results"] if p.startswith("rehearsals/")})
        self.ok(folders == sorted(s["rehearsals"]), f"the results repo holds a folder for exactly the "
                                                     f"{len(s['rehearsals'])} rehearsals: {', '.join(folders)}")
        rehearsals = {n: Run(n, hub["results"][f"rehearsals/{n}/receipt.dsse.json"],
                             hub["results"].get(f"rehearsals/{n}/rekor-entry.json")) for n in s["rehearsals"]}
        local = self.local or {}
        records = {}
        for path, data in hub["results"].items():
            if path.startswith("eee/data/") and path.endswith(".json"):
                rec = json.loads(data)
                records[rec["source_metadata"]["additional_details"]["receipt_sha256"]] = (path, rec)
        board = {row["entry"]: row for row in csv.DictReader(io.StringIO(self.text("results", "leaderboard.csv")))}
        bench_readme, results_readme = self.text("benchmark", "README.md"), self.text("results", "README.md")
        self.lines.append(f"Every Eval Ever records on the Hub: {len(records)}; leaderboard rows: {len(board)}")
        self.ok(len(records) == len(runs) and set(board) == set(runs), "one record and one leaderboard row per run")
        for e, run in runs.items():
            self.entry(e, run, local.get(e), records.get(run.sha256), board.get(e), bench_readme, results_readme)
        self.reverse(runs, rehearsals)
        a = runs[s["adapter_entry"]]
        self.stand_in(a, records.get(a.sha256), board.get(a.entry), results_readme)
        self.owners(runs, records)
        self.every_job(runs, rehearsals, records, board, bench_readme, results_readme)
        self.limits(runs)

    def limits(self, runs: dict) -> None:
        """LIMITS.md is the one list of limits, as the code repo renders it, and every card
        links it and the code repo's README."""
        self.lines.append("")
        self.lines.append("== the limits")
        self.ok(self.hub["results"].get("LIMITS.md") == limits_list.limits_md().encode(),
                f"the results repo's LIMITS.md is tools/limits.md rendered ({limits_list.count()} limits), the list "
                f"the README carries")
        pages = [("benchmark", "README.md"), ("results", "README.md"), ("model", "README.md"),
                 *(("results", f"entries/{e}.md") for e in runs)]
        try:
            section = limits_section(self.s)
            found = lambda text: section in text  # noqa: E731
        except Exception:  # offline, before publication, and no record of the repo ids: any namespace
            sentinel = "\x00ns\x00"
            _ACCOUNT.append(sentinel)
            try:
                pattern = re.compile(re.escape(limits_section(self.s)).replace(re.escape(sentinel), r"[^/\s()]+"))
            finally:
                _ACCOUNT.clear()
            found = lambda text: bool(pattern.search(text))  # noqa: E731
        missing = [f"{k}:{p}" for k, p in pages if not found(self.hub[k].get(p, b"").decode("utf-8", "replace"))]
        self.ok(not missing, f"every card ({len(pages)}) links LIMITS.md and "
                             + ("the code repo's README" if self.s.get("code_repo_url") else
                                "says the code repo's README is linked once published")
                             + (f": missing in {', '.join(missing)}" if missing else ""))

    def owners(self, runs: dict, records: dict) -> None:
        """Every record says third_party, and every card says who played the owners (OpenMined's test accounts
        played both, so nothing may read as two independent parties)."""
        self.lines.append("")
        self.lines.append("== who played the owners")
        relations = {e: (records.get(r.sha256) or (None, {}))[1].get("source_metadata", {}).get("evaluator_relationship")
                     for e, r in runs.items()}
        self.ok(set(relations.values()) == {"third_party"},
                "all four Every Eval Ever records say evaluator_relationship third_party"
                + ("" if set(relations.values()) == {"third_party"} else f": {relations}"))
        line = "**OpenMined's test accounts played both owners**"
        pages = [("results", f"entries/{e}.md") for e in runs] + [("benchmark", "README.md"), ("results", "README.md"),
                                                                ("model", "README.md")]
        missing = [f"{k}:{p}" for k, p in pages if line not in self.hub[k].get(p, b"").decode("utf-8", errors="replace")]
        self.ok(not missing, f"all {len(pages)} cards say OpenMined's test accounts played both owners"
                             + (f": missing in {', '.join(missing)}" if missing else ""))

    def stand_in(self, run: Run, record, row, results_readme: str) -> None:
        """The adapter entry names the public adapter standing in for a private one, and that public repo gives the
        receipt's hash."""
        repo, rev = ADAPTER_SOURCE
        L = self.lines
        L.append("")
        L.append(f"== the stand-in adapter: {repo} at {rev}")
        card = self.text("results", f"entries/{run.entry}.md")
        model_card = self.text("model", "README.md")
        mi = record[1]["model_info"] if record else {}
        details = mi.get("additional_details", {})
        self.ok(mi.get("id") == repo and details.get("adapter_source") == repo
                and details.get("adapter_source_revision") == rev and details.get("model_availability") == "open_weights"
                and "stands in for a private one" in details.get("adapter_stand_in", ""),
                "the record names it as the model evaluated, with its revision, open weights, and the stand-in note")
        self.ok(row is not None and row["adapter_source"] == f"{repo}@{rev}" and row["adapter_note"]
                and repo in results_readme and rev[:12] in results_readme and "stands in for a private one" in results_readme,
                "the leaderboard (csv and card) names it and says it stands in for a private one")
        for name, text in (("the entry card", card), ("the model card", model_card)):
            # The published job code says "the model owner's LoRA adapter", never "private": no card may say it
            # does (REVIEW-3, R12).
            self.ok(repo in text and rev in text and "**A public adapter stands in for a private one**" in text
                    and "signed into the receipts, calls it" not in text and "private LoRA adapter" not in text,
                    f"{name} credits it by repo and revision, says it stands in for a private one, and does not "
                    f"say the job's code calls it private")
        flat = " ".join(model_card.split())  # the phrases may wrap across lines
        self.ok("license: other" in model_card and "license_name: card-text-cc-by-4.0" in model_card
                and "declares no licence" in flat and "We do not redistribute it" in flat
                and "whose text is CC-BY-4.0" in flat,
                "the model card: licence field other (the adapter isn't ours; its repo declares no licence; not "
                "redistributed); the card's text CC-BY-4.0")
        cards = {k: self.hub[k].get("README.md", b"").decode("utf-8", "replace") for k in self.hub}
        self.ok(all(licences.RULE in text for text in cards.values()),
                "each repo's card states the licence rule by type (code Apache-2.0, text CC-BY-4.0, wherever it "
                "appears), as the code repo's README does")
        stale = [f"{key}:{path}" for key, files in self.hub.items() for path, data in files.items()
                 if not re.match(r"^(receipts/|job-as-approved/|rehearsals/[^/]+/(receipt\.dsse\.json|job-as-approved/))", path)
                 and any(w in data.decode("utf-8", errors="replace") for w in
                         ("private LoRA adapter", "weights are private", "closed_weights", "keeps private",
                          "the private adapter"))]
        self.ok(not stale, "no page outside the receipts and the job code calls the adapter private"
                           + (f": {', '.join(stale)}" if stale else ""))
        # Anyone can check: the public repo's own file hashes give the receipt's adapter hash.
        adapter = run.model("adapter")
        recorded = {f["path"].rsplit("/", 1)[1]: f["sha256"]
                    for d in run.p["datasets"] if d["name"] == adapter["name"] for f in d["files"]}
        table = self.adapter_public if self.adapter_public is not None else \
            adapter_public_hashes(sorted(recorded), DOWNLOAD / ".adapter-public")
        self.adapter_table = table
        how = ("as verify_all.py's download step hashed them" if self.adapter_public is not None
               else "downloaded and hashed here")
        self.ok(table == recorded and dirhash_of(table) == adapter["digest"],
                f"the public repo at {rev[:12]}: its {len(table)} files' sha256 ({how}) are the ones the enclave "
                f"recorded, and their dirhash is the receipt's adapter hash {adapter['digest'][:16]}...")

    def rekor_wrapper(self, path: str, run: Run, local_run: Run | None) -> None:
        """The published wrapper: our fields without a local path or the logging script's name, and Rekor's answer
        as this repo recorded it when the receipt was logged."""
        data = self.hub["results"][path]
        same = local_run is None or (local_run.rekor is not None and all(
            run.rekor.get(k) == local_run.rekor.get(k) for k in rekor_entry.FROM_REKOR))
        self.ok(rekor_entry.is_published(data) and same,
                f"{path} is the published wrapper (fields {', '.join(rekor_entry.FIELDS)}: no local path, no script "
                f"name)" + ("" if local_run is None else ", and Rekor's answer in it is the one recorded when logged"))

    def entry(self, e, run, local_run, record, row, bench_readme, results_readme) -> None:
        s, hub = self.s, self.hub
        L = self.lines
        L.append("")
        L.append(f"== {e}: receipt sha256 {run.sha256}")
        # 3. The receipt is the one logged on Rekor.
        if local_run is not None:
            self.ok(run.sha256 == local_run.sha256 and run.raw == local_run.raw,
                    "the downloaded receipt is byte for byte the result run's receipt logged on Rekor")
        self.ok(run.rekor["receipt_sha256"] == run.sha256
                and (local_run is None or run.log_index == local_run.log_index),
                f"rekor-entry.json's wrapper (ours) names this receipt's sha256, logIndex {run.log_index}")
        self.ok(rekor_body_names(run),
                "Rekor's entry in it holds this receipt's envelope hash (of json.dumps of the envelope, as PySyft "
                "uploads it) and payload hash; verify.py step 8 checks the entry against Rekor's key")
        self.rekor_wrapper(f"receipts/{e}/rekor-entry.json", run, local_run)
        if record is None or row is None:
            self.ok(False, "no Every Eval Ever record or leaderboard row for this receipt")
            return
        rpath, rec = record
        sm = rec["source_metadata"]["additional_details"]
        mi = rec["model_info"]["additional_details"]
        res = rec["evaluation_results"][0]
        gen = res["generation_config"]["additional_details"]
        lib = rec["eval_library"]
        L.append(f"   record: {rpath}")
        self.ok(sm["rekor_log_index"] == str(run.log_index) and row["rekor_log_index"] == str(run.log_index)
                and row["receipt_sha256"] == run.sha256,
                "the record and the leaderboard give this receipt's sha256 and Rekor logIndex")
        self.ok(sm["registry_record_url"] == registry_url(s, run) == row["registry_record_url"]
                and registry_url(s, run) in bench_readme and registry_url(s, run) in results_readme,
                "the record, leaderboard and both cards link the registry record page for this receipt's sha256")
        self.ok(rekor_url(s, run) in bench_readme and rekor_url(s, run) in results_readme
                and sm["rekor_url"] == rekor_url(s, run), "the cards and the record link its Rekor entry")
        if e == s["adapter_entry"]:
            mc = self.text("model", "README.md") or ""
            links = set(re.findall(r"https://search\.sigstore\.dev/\?logIndex=\d+|https://openclaims\.global/#/record/"
                                   r"[0-9a-f]+", mc))
            self.ok(links == {rekor_url(s, run), registry_url(s, run)},
                    "the model card links this receipt's Rekor entry and registry record, and no other")
        for line_ in (bench_readme, results_readme):
            row_line = next((x for x in line_.splitlines() if f"`{e}`" in x), "")
            self.ok(f"`{run.sha256[:12]}`" in row_line, "the card's table row shows this receipt's sha256 prefix")
        # Results.
        acc, correct, counts = run.metric("accuracy"), run.metric("correct"), run.p["results"]["counts"]
        sd = res["score_details"]
        ci = sd["uncertainty"]["confidence_interval"]
        self.ok(sd["score"] == acc["value"] and [ci["lower"], ci["upper"]] == acc["ci95"]
                and sd["uncertainty"]["num_samples"] == acc["n"] and sd["details"]["correct"] == str(correct["value"])
                and sd["details"]["submitted"] == str(counts["submitted"]) and sd["details"]["failed"] == str(counts["failed"]),
                f"the record's score, interval and counts are the receipt's ({correct['value']}/{acc['n']}, {acc['value']:.4f})")
        self.ok(float(row["accuracy"]) == acc["value"] and int(row["correct"]) == correct["value"]
                and int(row["n"]) == acc["n"] and [float(row["ci95_low"]), float(row["ci95_high"])] == acc["ci95"],
                "the leaderboard row's results are the receipt's")
        res_line = next((x for x in results_readme.splitlines() if f"`{e}`" in x), "")
        self.ok(f"| {correct['value']}/{acc['n']} |" in res_line and f"| {accuracy_cell(acc['value'], *acc['ci95'])} |"
                in res_line, "the results card's row gives the receipt's numbers (rounded once, half up, from the "
                             "receipt's values)")
        self.ok(rec["evaluation_timestamp"] == epoch(run.p["execution"]["finishedAt"]),
                "the record's evaluation time is the receipt's finishedAt")
        # 1. Every hash in the receipt.
        cfg = json.loads(hub["benchmark"][f"job-as-approved/{e}/config.json"])
        job = {p.split("/", 2)[2]: d for p, d in hub["benchmark"].items() if p.startswith(f"job-as-approved/{e}/")}
        psha = self.text("benchmark", "private_questions.sha256").split()[0]
        card = self.text("results", f"entries/{e}.md")
        model_card = self.text("model", "README.md") if e == s["adapter_entry"] else None
        tally = {"Hub": 0, "recomputed": 0, "internal": 0}
        for path, value in hashes_in({"subject": run.statement["subject"], "predicate": run.p}):
            kind = self.classify(e, run, path, value, cfg, job, psha, card, model_card, rec, row, bench_readme)
            if kind is None:
                self.unclassified += 1
                self.ok(False, f"unclassified hash at {path} ({value[:16]}...)")
            else:
                tally[kind] += 1
        L.append(f"   hashes in the receipt: {sum(tally.values())}: {tally['Hub']} matched to the Hub, "
                 f"{tally['recomputed']} recomputed from it, {tally['internal']} attestation internals "
                 f"(not on the Hub; verify.py checks them)")

    def classify(self, e, run, path, value, cfg, job, psha, card, model_card, rec, row, bench_readme):
        p = run.p
        mi = rec["model_info"]["additional_details"]
        sm = rec["source_metadata"]["additional_details"]
        gen = rec["evaluation_results"][0]["generation_config"]["additional_details"]
        lib = rec["eval_library"]["additional_details"]
        short = f"{value[:16]}..."
        m = re.fullmatch(r"predicate\.evalPipeline\.models\[(\d+)\]\.(digest|alsoKnownAs\[0\]\.ref)", path)
        if path == "subject[0].digest.sha256":
            self.ok(jcs_sha256(p["evalPipeline"]) == value and sm["receipt_subject_sha256"] == value
                    and row["receipt_subject_sha256"] == value,
                    f"{path} {short}: sha256 of evalPipeline's JCS; the record and the leaderboard state it")
            return "recomputed"
        if m:
            model = p["evalPipeline"]["models"][int(m.group(1))]
            if m.group(2) != "digest":
                repo, rev = value.rsplit("@", 1)
                checks = [f"{cfg['model']['repo']}@{cfg['model']['revision']}" == value,
                          f"| Base model | `{repo}` |" in card, f"| Revision | `{rev}` |" in card,
                          mi["base_model"] == repo, mi["base_model_revision"] == rev, row["base_model_revision"] == rev]
                if model_card is not None:
                    checks.append(f"| Revision | `{rev}` |" in model_card)
                self.ok(all(checks), f"{path} {repo}@{rev[:12]}: config.json, the entry card, the record and the "
                                     f"leaderboard{', the model card' if model_card else ''}")
                return "Hub"
            if model["role"] == "base":
                checks = [cfg["model"]["dirhash"] == value, f"| Base model hash | dirhash-sha256/1 `{value}` |" in card,
                          mi["base_model_dirhash_sha256"] == value, row["base_model_dirhash"] == value]
                if model_card is not None:
                    checks.append(f"| Base model hash | dirhash-sha256/1 `{value}` |" in model_card)
                self.ok(all(checks), f"{path} (base) {short}: config.json, the entry card, the record, the leaderboard"
                                     f"{', the model card' if model_card else ''}")
                return "Hub"
            files = next(d for d in p["datasets"] if d["name"] == model["name"])["files"]
            recomputed = dirhash_of({f["path"].rsplit("/", 1)[1]: f["sha256"] for f in files})
            checks = [cfg["adapter"]["dirhash"] == value, f"| Adapter hash | dirhash-sha256/1 `{value}`" in card,
                      model_card is not None and f"| Adapter hash | dirhash-sha256/1 `{value}`" in model_card,
                      mi.get("adapter_dirhash_sha256") == value, row["adapter_dirhash"] == value, recomputed == value]
            self.ok(all(checks), f"{path} (adapter) {short}: config.json, the entry card, the model card, the record, "
                                 f"the leaderboard; and the dirhash of the {len(files)} adapter file hashes the "
                                 f"enclave recorded")
            return "Hub"
        if re.fullmatch(r"predicate\.evalPipeline\.config\[\d+\]\.digest", path):
            self.ok(jcs_sha256(run.scoring()["params"]) == value and gen["scoring_config_digest"] == value,
                    f"{path} {short}: sha256 of the scoring params' JCS; the record states it")
            return "recomputed"
        if path.endswith(".params.promptTemplateSha256"):
            template = prompt_template(job["score.py"])
            self.ok(sha256(template.encode()) == value and gen["prompt_template_sha256"] == value
                    and rec["evaluation_results"][0]["generation_config"]["generation_args"]["prompt_template"] == template,
                    f"{path} {short}: sha256 of PROMPT_TEMPLATE in the Hub's score.py; the record states it")
            return "Hub"
        if path == "predicate.evalDataset.digest":
            src = rec["evaluation_results"][0]["source_data"]["additional_details"]
            self.ok(psha == value and cfg["benchmark"]["sha256"] == value and f"`{value}`" in bench_readme
                    and src["sha256"] == value,
                    f"{path} {short}: private_questions.sha256, config.json, the benchmark card, the record")
            return "Hub"
        m = re.fullmatch(r"predicate\.datasets\[(\d+)\]\.files\[(\d+)\]\.sha256", path)
        if m:
            dataset = p["datasets"][int(m.group(1))]
            if dataset["name"] == p["evalDataset"]["name"]:
                self.ok(value == p["evalDataset"]["digest"] == psha,
                        f"{path} {short}: the enclave's record of the question file = evalDataset.digest = "
                        f"private_questions.sha256 on the Hub")
                return "Hub"
            adapter = run.model("adapter")
            self.ok(adapter is not None and dataset["name"] == adapter["name"],
                    f"{path} {short}: a file of the adapter {dataset['name']} (not on the Hub); it enters "
                    f"the adapter dirhash recomputed above")
            return "recomputed"
        m = re.fullmatch(r"predicate\.job\.code\[(\d+)\]\.sha256", path)
        if m:
            entry = p["job"]["code"][int(m.group(1))]
            data = job.get(entry["path"])
            code = run.code()
            self.ok(data is not None and sha256(data) == value and data == entry["content"].encode()
                    and set(job) == set(code),
                    f"{path} {entry['path']} {short}: job-as-approved/{e}/{entry['path']} on the Hub, byte for byte "
                    f"(the folder holds exactly the receipt's {len(code)} files)")
            names = {"score.py": rec["eval_library"]["version"].removeprefix("sha256:"),
                     "config.json": lib["config_json_sha256"], "run.sh": lib["run_sh_sha256"],
                     "requirements-linux-x86_64-cpu.lock": lib["lockfile_sha256"]}
            self.ok(names.get(entry["path"]) == value, f"   and the record states it for {entry['path']}")
            return "Hub"
        if path == "predicate.consent.manifestDigest":
            # The Hub's folder, listed in path order as the receipt lists its code.
            listed = [{"content": job[name].decode(), "path": name, "sha256": sha256(job[name])} for name in sorted(job)]
            self.ok([c["path"] for c in p["job"]["code"]] == sorted(job)
                    and sha256(canonical_json(listed)) == value and lib["consent_manifest_digest"] == value,
                    f"{path} {short}: recomputed from the Hub's job-as-approved/{e}/ files; the record states it")
            return "recomputed"
        m = re.fullmatch(r"predicate\.outputs\[(\d+)\]\.sha256", path)
        if m:
            out = p["outputs"][int(m.group(1))]
            data = self.hub["results"].get(f"results/{e}/{out['path']}")
            self.ok(data is not None and sha256(data) == value,
                    f"{path} {out['path']} {short}: results/{e}/{out['path']} on the Hub")
            return "Hub"
        if path == "predicate.execution.configDigest":
            self.ok(sm["enclave_config_digest"] == value, f"{path} {short}: the record states it")
            return "Hub"
        if path == "predicate.execution.runtimeImage.digest":
            self.ok(sm["enclave_runtime_image_digest"] == value, f"{path} {value[:23]}...: the record states it")
            return "Hub"
        if path.startswith("predicate.execution.attestation."):
            return "internal"
        return None

    def every_job(self, runs, rehearsals, records, board, bench_readme, results_readme) -> None:
        """RUN-LOG.md lists every job, and the receipt of every job that ran the published job code is published: the
        log marks exactly the receipts here as published, the cards count them, and each rehearsal's folder is its
        receipt, its Rekor entry, its output and its job as submitted and approved; none is a result (rehearsals
        stay off the leaderboard and out of the registry)."""
        s, L = self.s, self.lines
        L.append("")
        L.append("== every job: RUN-LOG.md and the rehearsals")
        failed = {}
        for name, run in {**runs, **rehearsals}.items():
            out = next((o for o in run.p["outputs"] if o["path"] == "eval_summary.json"), None)
            counts = json.loads(out["content"])["counts"] if out else {}
            whole = counts.get("submitted") is not None and counts.get("completed") == counts.get("submitted")
            failed[name] = (counts.get("failed"), whole)
        self.ok(all(n == 0 and whole for n, whole in failed.values()),
                f"every published receipt ({len(failed)}) records every question scored and 0 failed")
        log = self.hub["results"].get("RUN-LOG.md", b"")
        local_log = ROOT / "RUN-LOG.md"
        self.ok(local_log.is_file() and log == local_log.read_bytes(),
                "the results repo's RUN-LOG.md is this repo's, byte for byte")
        try:
            t = run_log.check(log.decode())
            listed = run_log.receipts(log.decode())
        except ValueError as e:
            self.ok(False, f"RUN-LOG.md: {e}")
            return
        here = {r.sha256: r.log_index for r in [*runs.values(), *rehearsals.values()]}
        shown = {sha: r for sha, r in listed.items() if r["published"]}
        self.ok(t["published_runs"] == len(runs) and t["published_rehearsals"] == len(rehearsals)
                and t["published"] == len(here),
                f"its totals ({t['deploys']} deploys; {t['jobs']} jobs: {t['rehearsals']} rehearsals, {t['runs']} result "
                f"runs; {t['failed']} failed attempts; {t['triggers']} witness trigger; receipts published for "
                f"{t['published']}, not for {t['unpublished']}) count the receipts here as the published ones")
        self.ok({sha: r["log_index"] for sha, r in shown.items()} == here
                and all(shown[r.sha256]["purpose"] == "result run" for r in runs.values() if r.sha256 in shown)
                and all(shown[r.sha256]["purpose"].startswith("rehearsal") for r in rehearsals.values()
                        if r.sha256 in shown),
                "it marks every receipt here as published and no other, each as a result run or a rehearsal, with "
                "the Rekor logIndex of its entry here")
        self.ok(all(r["deploy"] < min(x["deploy"] for x in shown.values()) for r in listed.values() if not r["published"]),
                f"the {t['unpublished']} receipts it lists as not published all come from jobs run before the first "
                f"published one (an earlier version of the job code)")
        paragraph = jobs_paragraph(t)
        intro = runs_intro(t)
        self.ok(paragraph in results_readme and intro in bench_readme,
                f"the results card and the benchmark card count {t['jobs']} jobs and {t['published']} published "
                f"receipts, as RUN-LOG.md does")
        results_shas = {row["receipt_sha256"] for row in board.values()} | set(records)
        pages = {f"{k}:{p}": d.decode("utf-8", errors="replace") for k, files in self.hub.items()
                 for p, d in files.items() if p.endswith((".md", ".csv", ".json"))}
        for name, run in rehearsals.items():
            self.rehearsal(name, run, runs[s["adapter_entry"]], results_shas, pages, results_readme)

    def rehearsal(self, name, run, ref, results_shas, pages, results_readme) -> None:
        s, L = self.s, self.lines
        base = f"rehearsals/{name}/"
        L.append("")
        L.append(f"== {name} (rehearsal): receipt sha256 {run.sha256}")
        held = sorted(p[len(base):] for p in self.hub["results"] if p.startswith(base))
        code = run.code()
        expected = sorted(["receipt.dsse.json", "eval_summary.json", *(f"job-as-approved/{n}" for n in code)]
                          + (["rekor-entry.json"] if run.rekor is not None else []))
        self.ok(held == expected, f"its folder holds the receipt, {'its Rekor entry, ' if run.rekor else ''}its "
                                  f"output and the {len(code)} files of its job as submitted and approved, and nothing else")
        local = (self.local_rehearsals or {}).get(name)
        if local is not None:
            self.ok(run.raw == local.raw and (run.rekor == local.rekor),
                    f"the downloaded receipt and Rekor entry are this repo's, byte for byte (receipts/{LOCAL_RECEIPTS}-*)")
        if run.rekor is not None:
            self.rekor_wrapper(f"rehearsals/{name}/rekor-entry.json", run, local)
            self.ok(run.rekor["receipt_sha256"] == run.sha256 and rekor_body_names(run),
                    f"rekor-entry.json's wrapper (ours) names this receipt's sha256, logIndex {run.log_index}, and "
                    f"Rekor's entry in it holds this receipt's envelope and payload hashes (verify.py step 8 checks "
                    f"the entry against Rekor's key)")
        self.ok(run.sha256 not in results_shas, "it is not on the leaderboard and has no Every Eval Ever record")
        link = registry_url(s, run)
        self.ok(not [k for k, text in pages.items() if link in text],
                "no page links a registry record for it (only the result runs go to openclaims.global)")
        row = next((x for x in results_readme.splitlines() if f"[`{name}`]" in x), "")
        rekor = f"[{run.log_index}]({rekor_url(s, run)})" if run.log_index is not None else "not logged"
        self.ok(f"`{run.sha256}`" in row and rekor in row,
                "the results card's Rehearsals row gives its sha256 and its Rekor entry (or says it was not logged)")
        job = {p[len(base) + len("job-as-approved/"):]: d for p, d in self.hub["results"].items()
               if p.startswith(base + "job-as-approved/")}
        cfg = json.loads(job["config.json"]) if "config.json" in job else {}
        psha = self.text("benchmark", "private_questions.sha256").split()[0]
        tally = {"Hub": 0, "recomputed": 0, "internal": 0}
        for path, value in hashes_in({"subject": run.statement["subject"], "predicate": run.p}):
            try:
                kind = self.classify_rehearsal(name, run, ref, path, value, cfg, job, psha)
            except (KeyError, TypeError, StopIteration) as e:
                self.ok(False, f"{path}: could not be checked ({type(e).__name__}: {e})")
                kind = "checked"
            if kind is None:
                self.unclassified += 1
                self.ok(False, f"unclassified hash at {path} ({value[:16]}...)")
            elif kind in tally:
                tally[kind] += 1
        L.append(f"   hashes in the receipt: {sum(tally.values())}: {tally['Hub']} matched to the Hub, "
                 f"{tally['recomputed']} recomputed from it, {tally['internal']} attestation internals "
                 f"(not on the Hub; verify.py checks them)")

    def classify_rehearsal(self, name, run, ref, path, value, cfg, job, psha):
        """Like classify(), for a rehearsal: against its own folder (no record, row or entry card), and against
        the adapter entry's result receipt for the enclave's configuration."""
        p, base, short = run.p, f"rehearsals/{name}/", f"{value[:16]}..."
        m = re.fullmatch(r"predicate\.evalPipeline\.models\[(\d+)\]\.(digest|alsoKnownAs\[0\]\.ref)", path)
        if path == "subject[0].digest.sha256":
            self.ok(jcs_sha256(p["evalPipeline"]) == value, f"{path} {short}: sha256 of evalPipeline's JCS")
            return "recomputed"
        if m:
            model = p["evalPipeline"]["models"][int(m.group(1))]
            if m.group(2) != "digest":
                self.ok(f"{cfg['model']['repo']}@{cfg['model']['revision']}" == value,
                        f"{path} {value.rsplit('@', 1)[0]}: its job's config.json")
                return "Hub"
            if model["role"] == "base":
                self.ok(cfg["model"]["dirhash"] == value, f"{path} (base) {short}: its job's config.json")
                return "Hub"
            files = next(d for d in p["datasets"] if d["name"] == model["name"])["files"]
            recorded = {f["path"].rsplit("/", 1)[1]: f["sha256"] for f in files}
            self.ok(cfg["adapter"]["dirhash"] == value and dirhash_of(recorded) == value
                    and (self.adapter_table is None or recorded == self.adapter_table),
                    f"{path} (adapter) {short}: its job's config.json, the dirhash of the {len(files)} adapter file "
                    f"hashes the enclave recorded, which are the stand-in adapter's public file hashes")
            return "Hub"
        if re.fullmatch(r"predicate\.evalPipeline\.config\[\d+\]\.digest", path):
            self.ok(jcs_sha256(run.scoring()["params"]) == value, f"{path} {short}: sha256 of the scoring params' JCS")
            return "recomputed"
        if path.endswith(".params.promptTemplateSha256"):
            self.ok(sha256(prompt_template(job["score.py"]).encode()) == value,
                    f"{path} {short}: sha256 of PROMPT_TEMPLATE in its job's score.py")
            return "Hub"
        if path == "predicate.evalDataset.digest":
            self.ok(psha == value and cfg["benchmark"]["sha256"] == value,
                    f"{path} {short}: private_questions.sha256 in the benchmark repo, and its job's config.json")
            return "Hub"
        m = re.fullmatch(r"predicate\.datasets\[(\d+)\]\.files\[(\d+)\]\.sha256", path)
        if m:
            dataset = p["datasets"][int(m.group(1))]
            if dataset["name"] == p["evalDataset"]["name"]:
                self.ok(value == p["evalDataset"]["digest"] == psha,
                        f"{path} {short}: the enclave's record of the question file = private_questions.sha256")
                return "Hub"
            adapter = run.model("adapter")
            self.ok(adapter is not None and dataset["name"] == adapter["name"],
                    f"{path} {short}: a file of the adapter (enters the adapter dirhash above)")
            return "recomputed"
        m = re.fullmatch(r"predicate\.job\.code\[(\d+)\]\.sha256", path)
        if m:
            entry = p["job"]["code"][int(m.group(1))]
            data = job.get(entry["path"])
            self.ok(data is not None and sha256(data) == value and data == entry["content"].encode()
                    and set(job) == set(run.code()),
                    f"{path} {entry['path']} {short}: {base}job-as-approved/{entry['path']}, byte for byte")
            return "Hub"
        if path == "predicate.consent.manifestDigest":
            listed = [{"content": job[n].decode(), "path": n, "sha256": sha256(job[n])} for n in sorted(job)]
            self.ok([c["path"] for c in p["job"]["code"]] == sorted(job) and sha256(canonical_json(listed)) == value,
                    f"{path} {short}: recomputed from {base}job-as-approved/")
            return "recomputed"
        m = re.fullmatch(r"predicate\.outputs\[(\d+)\]\.sha256", path)
        if m:
            out = p["outputs"][int(m.group(1))]
            data = self.hub["results"].get(f"{base}{out['path']}")
            self.ok(data is not None and sha256(data) == value, f"{path} {out['path']} {short}: {base}{out['path']}")
            return "Hub"
        if path in ("predicate.execution.configDigest", "predicate.execution.runtimeImage.digest"):
            ref_value = (ref.p["execution"]["configDigest"] if path.endswith("configDigest")
                         else ref.p["execution"]["runtimeImage"]["digest"])
            self.ok(value == ref_value, f"{path} {short}: the same as the adapter entry's result receipt (one "
                                        f"enclave release and config)")
            return "Hub"
        if path.startswith("predicate.execution.attestation."):
            return "internal"
        return None

    def reverse(self, runs: dict, rehearsals: dict) -> None:
        """2. Every hash written on the Hub is a hash of the receipt it is about (a rehearsal's folder: its own)."""
        every = {**runs, **rehearsals}
        union = set().union(*(hex_set(r) for r in every.values()))
        by_entry = {e: hex_set(r) for e, r in every.items()}
        byte_compared = re.compile(r"^(receipts/|job-as-approved/[^/]+/(score\.py|run\.sh|requirements-.*\.lock)$"
                                   r"|rehearsals/[^/]+/(receipt\.dsse\.json|rekor-entry\.json"
                                   r"|job-as-approved/(score\.py|run\.sh|requirements-.*\.lock))$)")
        records = {json.loads(d)["source_metadata"]["additional_details"]["receipt_sha256"]: p
                   for p, d in self.hub["results"].items() if p.startswith("eee/data/")}
        try:  # RUN-LOG.md lists the receipts of the jobs that ran an earlier job code, which are not published
            unpublished = {sha for sha, r in run_log.receipts(self.hub["results"].get("RUN-LOG.md", b"").decode()).items()
                           if not r["published"]}
        except ValueError:
            unpublished = set()
        listed_only = 0
        record_entry = {path: next(e for e, r in runs.items() if r.sha256 == sha) for sha, path in records.items()}
        checked, bad, stand_in = 0, [], 0
        for key, files in self.hub.items():
            for path, data in files.items():
                if byte_compared.match(path):
                    continue
                entry = record_entry.get(path) or next(
                    (e for e in by_entry if path.startswith((f"job-as-approved/{e}/", f"results/{e}/", f"rehearsals/{e}/"))
                     or path == f"entries/{e}.md"), None)
                if key == "model":
                    entry = self.s["adapter_entry"]
                allowed = union if entry is None else by_entry[entry]
                for h in HEX.findall(data.decode("utf-8", errors="replace")):
                    checked += 1
                    if key == "results" and path == "RUN-LOG.md" and h in unpublished:
                        listed_only += 1  # a receipt RUN-LOG.md lists as not published: nothing here to check it against
                        continue
                    if h == ADAPTER_SOURCE[1] and entry in (None, self.s["adapter_entry"]):
                        stand_in += 1  # the stand-in adapter's public revision: checked in stand_in()
                        continue
                    if h not in allowed:
                        bad.append(f"{key}:{path}: {h[:16]}... is in no receipt{'' if entry is None else ' of ' + entry}")
        self.lines.append("")
        self.ok(not bad, f"every hash written on the Hub outside the receipts and the byte-compared job files "
                         f"({checked} occurrences) is a hash of the receipt its page is about, the stand-in "
                         f"adapter's public revision on the adapter entry's pages ({stand_in}, checked below), or, in "
                         f"RUN-LOG.md only, the sha256 of a receipt it lists as not published ({listed_only})")
        self.lines += [f"FAIL  {b}" for b in bad]


def main() -> int:
    commands = {"build": cmd_build, "push": cmd_push, "update": cmd_update, "check": cmd_check}
    if len(sys.argv) == 4 and sys.argv[1] == "check-folder":
        return cmd_check_folder(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        print(__doc__)
        return 2
    return commands[sys.argv[1]]()


if __name__ == "__main__":
    sys.exit(main())
