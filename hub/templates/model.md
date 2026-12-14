---
license: other
license_name: card-text-cc-by-4.0
license_link: https://creativecommons.org/licenses/by/4.0/
base_model: $base_model
base_model_relation: adapter
tags:
- double-blind-eval
- stand-in-benchmark
---
$card_body
## Its run

| | |
|---|---|
| Benchmark | [$benchmark_repo_id]($benchmark_repo_url) |
| Results | [$results_repo_id]($results_repo_url) (entry `$entry`) |
| Receipt sha256 | `$receipt_sha256` |
| Rekor | [logIndex $log_index]($rekor_url) |
| Registry record | [$registry_label]($registry_url) |

## Limits, and how to check

$limits_section

## Licence

$licence_rule

This repo's licence field says `other`, because the adapter is not ours. Its own repo,
[`$adapter_source`](https://huggingface.co/$adapter_source), declares no licence. We do not redistribute
it: this repo holds no weights and no adapter files, only this card, whose text is CC-BY-4.0. The base
model is public and Apache-2.0 upstream; the job downloads it at the revision above and checks it against
the hash.
