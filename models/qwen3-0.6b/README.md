---
license: cc-by-4.0
base_model: Qwen/Qwen3-0.6B
tags: [double-blind-eval, stand-in-benchmark]
---

# Entry `qwen3-0.6b`: Qwen/Qwen3-0.6B (base model only)

One model entry of a double-blind evaluation demo on a stand-in biology benchmark (four-option,
textbook-level questions; the score says nothing about any real biological risk).

| | |
|---|---|
| Kind | base model |
| Base model | `Qwen/Qwen3-0.6B` |
| Revision | `c1899de289a04d12100db370d81485cdf75e47ca` |
| Base model hash | dirhash-sha256/1 `83b219f3770500a1c934947299c4b53491e3921be4e281c30f083147d9143fa5` |
| Weights in the job | float32, 2 CPU threads |
| Chat template options | `enable_thinking=false` |
| Answer prefix | `Answer: **`, then the letter with no space |

**Nothing on the model side is private in this entry.** The weights are the public base model at the revision above, which the job downloads from the Hugging Face Hub and checks against the pinned hash. The model owner shares no file with the enclave; it only approves the job, as the enclave release requires of both owners. Only the benchmark's questions are private.

**OpenMined's test accounts played both owners**: benchmark_owner@openmined.org held the questions, submitted the job and read the score; model_owner@openmined.org approved the job. No developer of the model took part, so the evaluation is third-party, as each entry's Every Eval Ever record says.

Scored in the model's non-thinking mode: the chat template's empty thinking block comes
before the answer prefix, as Qwen3's template writes it for enable_thinking=false. In that mode
the model writes its answer in bold, so the prompt ends with "Answer: **" and the letter that
follows is scored.
