---
license: cc-by-4.0
base_model: Qwen/Qwen2.5-0.5B-Instruct
tags: [double-blind-eval, stand-in-benchmark]
---

# Entry `qwen2.5-0.5b-instruct`: Qwen/Qwen2.5-0.5B-Instruct (base model only)

One model entry of a double-blind evaluation demo on a stand-in biology benchmark (four-option,
textbook-level questions; the score says nothing about any real biological risk).

| | |
|---|---|
| Kind | base model |
| Base model | `Qwen/Qwen2.5-0.5B-Instruct` |
| Revision | `7ae557604adf67be50417f59c2c2f167def9a775` |
| Base model hash | dirhash-sha256/1 `0f17778437167516458ab0bbf2047f6a44a389119712ea84d5fd0915d77d5f47` |
| Weights in the job | float32, 2 CPU threads |

**Nothing on the model side is private in this entry.** The weights are the public base model at the revision above, which the job downloads from the Hugging Face Hub and checks against the pinned hash. The model owner shares no file with the enclave; it only approves the job, as the enclave release requires of both owners. Only the benchmark's questions are private.

**OpenMined's test accounts played both owners**: benchmark_owner@openmined.org held the questions, submitted the job and read the score; model_owner@openmined.org approved the job. No developer of the model took part, so the evaluation is third-party, as each entry's Every Eval Ever record says.
