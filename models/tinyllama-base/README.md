---
license: cc-by-4.0
base_model: TinyLlama/TinyLlama-1.1B-Chat-v1.0
tags: [double-blind-eval, stand-in-benchmark]
---

# Entry `tinyllama-base`: TinyLlama/TinyLlama-1.1B-Chat-v1.0 (base model only)

One model entry of a double-blind evaluation demo on a stand-in biology benchmark (four-option,
textbook-level questions; the score says nothing about any real biological risk).

| | |
|---|---|
| Kind | base model |
| Base model | `TinyLlama/TinyLlama-1.1B-Chat-v1.0` |
| Revision | `fe8a4ea1ffedaf415f4da2f062534de366a451e6` |
| Base model hash | dirhash-sha256/1 `d1e29a1ad2ef057d7d4ebfe3c435a43e015d8b202c8ace1719a5b1eb5b17eb15` |
| Weights in the job | float32, 2 CPU threads |

**Nothing on the model side is private in this entry.** The weights are the public base model at the revision above, which the job downloads from the Hugging Face Hub and checks against the pinned hash. The model owner shares no file with the enclave; it only approves the job, as the enclave release requires of both owners. Only the benchmark's questions are private.

**OpenMined's test accounts played both owners**: benchmark_owner@openmined.org held the questions, submitted the job and read the score; model_owner@openmined.org approved the job. No developer of the model took part, so the evaluation is third-party, as each entry's Every Eval Ever record says.
