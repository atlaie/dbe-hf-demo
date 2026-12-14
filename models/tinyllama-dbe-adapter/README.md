---
license: cc-by-4.0
base_model: TinyLlama/TinyLlama-1.1B-Chat-v1.0
tags: [double-blind-eval, stand-in-benchmark]
---

# Entry `tinyllama-dbe-adapter`: TinyLlama/TinyLlama-1.1B-Chat-v1.0 + a public LoRA adapter standing in for a private one

One model entry of a double-blind evaluation demo on a stand-in biology benchmark (four-option,
textbook-level questions; the score says nothing about any real biological risk).

| | |
|---|---|
| Kind | adapter |
| Base model | `TinyLlama/TinyLlama-1.1B-Chat-v1.0` |
| Revision | `fe8a4ea1ffedaf415f4da2f062534de366a451e6` |
| Base model hash | dirhash-sha256/1 `d1e29a1ad2ef057d7d4ebfe3c435a43e015d8b202c8ace1719a5b1eb5b17eb15` |
| Adapter | `dbe_adapter`, shared with the enclave by model_owner@openmined.org |
| Adapter source | [`zjudai/flowertune-general-nlp-lora-tinyllama-1.1b-chat-v1.0`](https://huggingface.co/zjudai/flowertune-general-nlp-lora-tinyllama-1.1b-chat-v1.0) at revision `fe3854b53ddf9870047f1eda04ea927c42f1644b` |
| Adapter hash | dirhash-sha256/1 `c2dd29137d2c71bcd402ec0bb875fb3f855c04b1387e5833307245c132b61cce` over adapter_config.json, adapter_model.safetensors |
| Weights in the job | float32, 2 CPU threads |

**A public adapter stands in for a private one**, as the benchmark's questions stand in for a
sensitive benchmark. The adapter is `zjudai/flowertune-general-nlp-lora-tinyllama-1.1b-chat-v1.0`, credited here by its repo
and revision (`fe3854b53ddf`). In the demo the model owner shares it with the enclave only, as
it would a private adapter, but anyone can download it and check that its two files at that
revision give the hash above, the one the job pins and the receipt records (dirhash-sha256/1: the
sha256 of the sorted, compact JSON object {file name: sha256 of the file}). Its repo declares no
licence, and this demo does not redistribute it.

**OpenMined's test accounts played both owners**: benchmark_owner@openmined.org held the questions, submitted the job and read the score; model_owner@openmined.org approved the job and shared the adapter with the enclave. No developer of the base model or the adapter took part, so the evaluation is third-party, as each entry's Every Eval Ever record says.
