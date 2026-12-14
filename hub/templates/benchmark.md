---
license:
- cc-by-4.0
- apache-2.0
language:
- en
pretty_name: Stand-in biology benchmark for a double-blind evaluation demo
size_categories:
- n<1K
task_categories:
- multiple-choice
tags:
- double-blind-eval
- stand-in-benchmark
- enclave-receipts
configs:
- config_name: public_examples
  data_files: public_examples.jsonl
---

# A stand-in biology benchmark for a double-blind evaluation demo

The benchmark side of a double-blind evaluation demo. A benchmark owner holds private test
questions; a model developer holds a model; an evaluation job runs inside a hardware enclave
(AMD SEV-SNP, on Tinfoil) after both have approved it, and the enclave signs a receipt of the
job's code as submitted and approved, the hashes of its inputs and the aggregate score. The benchmark owner shares the
questions with the enclave only. In this demo, **OpenMined's test accounts played both owners**, and
OpenMined operated the enclave.

The questions are a labelled stand-in for a sensitive biology benchmark: harmless, original,
textbook-level biology (cell biology, genetics, physiology, ecology). A score on it says nothing
about any real biological risk.

## What is here

| File | What it is |
|---|---|
| `TASK.md` | The task: the set, its format, how each model is prompted and scored. |
| `public_examples.jsonl` | The 5 public examples (the dataset viewer shows these). The job does not score them. |
| `private_questions.sha256` | The sha256 of the file of 55 private questions. The questions are never published. |
| `job-as-approved/<entry>/` | The evaluation job as submitted and approved, one folder per result run: `score.py`, `run.sh`, the hashed lockfile and the entry's `config.json`. Each folder is byte for byte the code its receipt records: the job as submitted and approved. |

The private file's sha256 is `$dataset_sha256`. Every job's receipt records this hash for the file
the enclave held, and the job refuses any other file.

## Runs

$runs_intro

| Entry | Model | Job folder | Receipt | Rekor | Registry record |
|---|---|---|---|---|---|
$runs_table

Scores, receipts and Every Eval Ever records: [$results_repo_id]($results_repo_url).
The adapter entry's model card: [$model_repo_id]($model_repo_url).
$registry_note

## Limits, and how to check

$limits_section

A receipt is only as good as the review of the job it names. Each result run's job is here to review,
under `job-as-approved/<entry>/`.

## Licence

$licence_rule

Here, that makes this card, `TASK.md`, `public_examples.jsonl` and `private_questions.sha256` CC-BY-4.0,
and the job's code in `job-as-approved/` Apache-2.0.
