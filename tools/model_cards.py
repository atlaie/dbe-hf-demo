"""Write models/<entry>/README.md, the model card of each entry, from its job config.

    python -I tools/model_cards.py          # write every card
    python -I tools/model_cards.py --check  # exit 1 if a card differs from what its config gives

The cards are generated so that the hashes and revisions in them are the ones the job pins.
A base-model entry's card says that nothing on the model side is private. The adapter entry's card says that a
public adapter stands in for a private one, and credits it by its repo and revision.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import entries  # noqa: E402

NOTHING_PRIVATE = ("**Nothing on the model side is private in this entry.** The weights are the public base "
                   "model at the revision above, which the job downloads from the Hugging Face Hub and checks "
                   "against the pinned hash. The model owner shares no file with the enclave; it only approves "
                   "the job, as the enclave release requires of both owners. Only the benchmark's questions "
                   "are private.")


# The cards say who played the owners.
TEST_ACCOUNTS = ("**OpenMined's test accounts played both owners**: benchmark_owner@openmined.org held the questions, "
                 "submitted the job and read the score; model_owner@openmined.org {model_owner}. No developer of the "
                 "{developers} took part, so the evaluation is third-party, as each entry's Every Eval Ever "
                 "record says.")


def card(config: dict) -> str:
    model, adapter, scoring = config["model"], config.get("adapter"), config["scoring"]
    kind = "adapter" if adapter else "base model"
    lines = [
        "---",
        # The card's own licence: these cards are the results repo's entries/<entry>.md, under its CC-BY-4.0. The
        # field never states a model's licence (the adapter's repo declares none).
        "license: cc-by-4.0",
        f"base_model: {model['repo']}",
        "tags: [double-blind-eval, stand-in-benchmark]",
        "---",
        "",
        f"# Entry `{config['entry']}`: {model['repo']}"
        f"{' + a public LoRA adapter standing in for a private one' if adapter else ' (base model only)'}",
        "",
        "One model entry of a double-blind evaluation demo on a stand-in biology benchmark (four-option,",
        "textbook-level questions; the score says nothing about any real biological risk).",
        "",
        "| | |",
        "|---|---|",
        f"| Kind | {kind} |",
        f"| Base model | `{model['repo']}` |",
        f"| Revision | `{model['revision']}` |",
        f"| Base model hash | dirhash-sha256/1 `{model['dirhash']}` |",
    ]
    if adapter:
        source, revision = entries.ADAPTER_SOURCE
        lines += [f"| Adapter | `{adapter['dataset']}`, shared with the enclave by {adapter['owner']} |",
                  f"| Adapter source | [`{source}`](https://huggingface.co/{source}) at revision `{revision}` |",
                  f"| Adapter hash | dirhash-sha256/1 `{adapter['dirhash']}` over {', '.join(adapter['files'])} |"]
    lines += [f"| Weights in the job | {model['dtype']}, {scoring['threads']} CPU threads |"]
    kwargs = scoring.get("chat_template_kwargs") or {}
    if kwargs:
        lines += [f"| Chat template options | {', '.join(f'`{k}={str(v).lower()}`' for k, v in kwargs.items())} |"]
    if "answer_prefix" in scoring or "letter_prefix" in scoring:
        lines += [f"| Answer prefix | `{scoring.get('answer_prefix', 'Answer:')}`, then the letter"
                  f"{' with no space' if scoring.get('letter_prefix', ' ') == '' else ''} |"]
    lines += [""]
    if adapter:
        source, revision = entries.ADAPTER_SOURCE
        lines += ["**A public adapter stands in for a private one**, as the benchmark's questions stand in for a",
                  f"sensitive benchmark. The adapter is `{source}`, credited here by its repo",
                  f"and revision (`{revision[:12]}`). In the demo the model owner shares it with the enclave only, as",
                  "it would a private adapter, but anyone can download it and check that its two files at that",
                  "revision give the hash above, the one the job pins and the receipt records (dirhash-sha256/1: the",
                  "sha256 of the sorted, compact JSON object {file name: sha256 of the file}). Its repo declares no",
                  "licence, and this demo does not redistribute it."]
    else:
        lines += [NOTHING_PRIVATE]
    lines += ["", TEST_ACCOUNTS.format(
        model_owner="approved the job and shared the adapter with the enclave" if adapter else "approved the job",
        developers="base model or the adapter" if adapter else "model")]
    if kwargs.get("enable_thinking") is False:
        lines += ["", "Scored in the model's non-thinking mode: the chat template's empty thinking block comes",
                  "before the answer prefix, as Qwen3's template writes it for enable_thinking=false. In that mode",
                  "the model writes its answer in bold, so the prompt ends with \"Answer: **\" and the letter that",
                  "follows is scored."]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = []
    for name in entries.names():
        path = entries.ROOT / "models" / name / "README.md"
        text = card(entries.load(name))
        if check:
            if not path.is_file() or path.read_text() != text:
                stale.append(name)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            print(f"wrote models/{name}/README.md")
    if check:
        print("model cards: " + (f"STALE: {', '.join(stale)}" if stale else f"{len(entries.names())} up to date"))
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
