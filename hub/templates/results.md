---
license:
- cc-by-4.0
- apache-2.0
pretty_name: Results of a double-blind evaluation demo (enclave receipts)
tags:
- double-blind-eval
- stand-in-benchmark
- enclave-receipts
- every-eval-ever
configs:
- config_name: leaderboard
  data_files: leaderboard.csv
---

# Results of a double-blind evaluation demo

Scores of four model entries (three small open models, and TinyLlama with a public LoRA adapter
standing in for a private one) on a stand-in biology benchmark
([$benchmark_repo_id]($benchmark_repo_url): 55 private four-option questions, harmless
textbook biology; the score says nothing about any real biological risk). Each score is the
number an enclave receipt carries: the job ran in an AMD SEV-SNP enclave on Tinfoil
(`$enclave_release`), after both the benchmark owner and the model owner approved it, and the
enclave signed the receipt. In this demo, **OpenMined's test accounts played both owners**, and
OpenMined operated the enclave.

## Leaderboard

| Entry | Model | Correct | Accuracy (95% Wilson interval) | Receipt | Rekor | Registry record |
|---|---|---|---|---|---|---|
$leaderboard_table

Chance is 0.25. The prompt's ending differs for Qwen3 (`Answer: **`, see the benchmark's
`TASK.md`), so this is not a controlled comparison across models. In the adapter entry a public
adapter ([`$adapter_source`](https://huggingface.co/$adapter_source) at revision
`$adapter_revision_short`) stands in for a private one, as the questions stand in for a sensitive
benchmark; anyone can check that its files at that revision give the adapter hash its receipt
records. `leaderboard.csv` holds the same rows with the full hashes.
$registry_note

$jobs_paragraph

## Rehearsals

Before the result runs, one rehearsal job ran the adapter entry with the published job code, on the
same private questions and the same enclave release, to check the setup. Its receipt is here so that
every job that ran the published job code can be seen, but it is not a result: it is kept off the
leaderboard and out of the Every Eval Ever records. It is not submitted to openclaims.global either: it
isn't a claim we're making, and the registry has no way to mark a receipt as a rehearsal.

| Rehearsal | Job finished | Receipt sha256 | Rekor |
|---|---|---|---|
$rehearsals_table

It was logged on Rekor right after it ran, and verifies at its Rekor time.

## What is here

| Path | What it is |
|---|---|
| `receipts/<entry>/receipt.dsse.json` | The signed receipt (DSSE, `https://openmined.org/syft-enclave/receipt/v3`), byte for byte as the enclave wrote it. Its sha256 (the file's) is the id of its openclaims.global registry record. Rekor does not hold that hash: its entry holds the sha256 of the envelope as PySyft uploaded it (Python's `json.dumps` of this file's JSON), the sha256 of the payload, the signature and the public key. `verify.py` step 8 recomputes both hashes from this file and checks the signature and key against it, which ties the file to its entry. |
| `receipts/<entry>/rekor-entry.json` | Rekor's answer for the entry (under `entry`: its body, logIndex, integratedTime, signed entry timestamp and inclusion proof), in a small wrapper of ours that adds the receipt's sha256 and links. Rekor signed the entry, not the wrapper. |
| `results/<entry>/eval_summary.json` | The job's aggregate output, as the receipt carries it. |
| `entries/<entry>.md` | The entry's card: base model, revision, hashes, and what each party shares. |
| `rehearsals/<name>/` | The rehearsal: `receipt.dsse.json`, `rekor-entry.json`, `eval_summary.json` (the job's output, as the receipt carries it) and `job-as-approved/` (the job as submitted and approved, byte for byte the code its receipt records). |
| `RUN-LOG.md` | Every deploy of the enclave for this demo and every job, with each job's receipt sha256 and, where it was logged, its Rekor index, and whether its receipt is published. |
| `LIMITS.md` | The demo's limits, the same list as in the code repo's README. |
| `eee/data/...` | One [Every Eval Ever](https://github.com/evaleval/every_eval_ever) record per run (schema 0.3.0). The receipt reference is in `source_metadata.additional_details`. |

The job code for each result run, as submitted and approved, is in the benchmark repo, under
`job-as-approved/<entry>/`.

## Limits, and how to check

$limits_section

A receipt is only as good as the review of the job it names. Each result run's job is in the benchmark
repo, under `job-as-approved/<entry>/`.

## Licence

$licence_rule

Here, that makes the cards (this one and `entries/`), `LIMITS.md`, `RUN-LOG.md`, the leaderboard, the
Every Eval Ever records, the eval summaries and the Rekor-entry wrappers CC-BY-4.0. The job's code inside
each receipt (its `score.py`, `run.sh`, lockfile and `config.json`), and the rehearsal's job folder, are
Apache-2.0.

$licence_third_party
