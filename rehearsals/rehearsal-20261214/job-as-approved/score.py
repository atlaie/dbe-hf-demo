"""Score one model on the private multiple-choice biology questions, inside the enclave.

What it reads (config.json, one of job/entries/, says which):
  - the benchmark owner's private question file, shared with the enclave as a dataset;
  - for an adapter entry, the model owner's LoRA adapter, shared the same way (a base-model
    entry has no adapter: the model owner shares no file);
  - the public base model, from the Hugging Face Hub at one pinned commit.
Each must match the hash config.json pins, or the job stops before scoring. Each file is read once:
its hash and what the job uses come from the same bytes (the questions, the adapter's config and
weights, the base model's config and weights), so the pinned bytes are the scored ones. The
tokenizer's small text files are the exception: transformers reads them again from the pinned
folder.

How it scores: for each question, one forward pass over the question and its four options,
formatted with the model's own chat template (with the options config.json gives it, e.g.
Qwen3's enable_thinking=false), ending in "Answer:" (or the entry's own answer prefix). The
model's next-token log-probabilities for " A", " B", " C" and " D" (or the letters with the
entry's own letter prefix) are compared and the highest is its answer (the first on a tie). Graded by exact
match with the answer key. No sampling, so a rerun on the same software and hardware gives the
same answers; on other machines, floating-point differences can occasionally flip a near-tie.

What it writes, to outputs/ (the enclave puts every output file into the receipt in full):
  - eval_summary.json: the number scored, the number correct, accuracy with a 95% Wilson
    interval, how long each phase took, and peak memory. Nothing per question.
  - receipt_claims.json: what the receipt says was evaluated (evalPipeline), on what
    (evalDataset) and with what result.
What it prints: progress and aggregate numbers only (how many questions, how many scored and
failed, the time taken and the memory used), never a question, an option, an answer, the model's
choice, a question's position or anything about the adapter. On a failure it prints only that
the job stopped, with one of these fixed codes, and exits:
   1  config.json is not this job's config
   2  a shared dataset's folder is not found exactly once
   3  the question file is missing
   4  the question file is not the pinned one
   5  the question file is not well formed
   6  config.json does not name the adapter's two files
   7  an adapter file is missing
   8  the adapter is not the pinned one
   9  the adapter is for another base model
  10  the base model is not the pinned one
  11  the base model lacks its config or its weights
  12  the base model's weights don't fit its config
  13  the adapter's weights don't fit the base model
  14  config.json's chat template options are not an object
  99  any other error

Neither syft nor PySyft is imported: the shared files are found under $SYFTBOX_FOLDER.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import threading
import time
from pathlib import Path

CONFIG = json.loads(Path("config.json").read_text())
SCHEMA = "hf-dbe-demo/job-config/v1"
LETTERS = ["A", "B", "C", "D"]
# The user turn of the chat. Both owners read it here; the receipt names it by its sha256.
PROMPT_TEMPLATE = "{question}\n\nA. {a}\nB. {b}\nC. {c}\nD. {d}\n\nAnswer with the letter of the correct option."
# Appended after the chat template's assistant header; the next token is the answer letter, written
# as LETTER_PREFIX + letter. An entry may set its own (scoring.answer_prefix, scoring.letter_prefix:
# Qwen3 writes its answer in bold, so its entry ends the prompt with "Answer: **").
ANSWER_PREFIX = "Answer:"
LETTER_PREFIX = " "
# The base model's files the job loads from the bytes it hashed: its config and its weights (one
# file, or the files its index lists). The adapter's two files likewise.
MODEL_CONFIG = "config.json"
WEIGHTS = "model.safetensors"
WEIGHTS_INDEX = "model.safetensors.index.json"
ADAPTER_CONFIG = "adapter_config.json"
ADAPTER_WEIGHTS = "adapter_model.safetensors"
Z95 = 1.959963984540054  # the 97.5% point of the standard normal


def now() -> float:
    return time.time()


JOB_START = float(os.environ.get("JOB_START") or now())  # set by run.sh when the enclave starts the job
INSTALL_DONE = float(os.environ.get("INSTALL_DONE") or now())
PYTHON_START = now()


def stop(code: int) -> None:
    """End the job. It prints only a fixed code (listed above), never anything read from an input."""
    print(f"job stopped: code {code}", flush=True)
    sys.exit(1)


# ---------------------------------------------------------------- hashes


def sha256_hex(data: bytes) -> str:
    """file-sha256/1, of bytes already read: sha256 of the file's bytes."""
    return hashlib.sha256(data).hexdigest()


def read_folder(root: Path, files: list[Path], keep) -> tuple[str, dict[str, bytes]]:
    """Read each file once. Returns dirhash-sha256/1 of those bytes (sha256 of the canonical JSON of
    {path relative to root: file-sha256}) and the bytes of the files keep(name) selects, to load from."""
    table, kept = {}, {}
    for path in sorted(files):
        name = str(path.relative_to(root))
        data = path.read_bytes()
        table[name] = sha256_hex(data)
        if keep(name):
            kept[name] = data
        del data
    canonical = json.dumps(table, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest(), kept


def jcs_sha256(value) -> str:
    """jcs-sha256/1: sha256 of the RFC 8785 canonical JSON."""
    import rfc8785

    return hashlib.sha256(rfc8785.dumps(value)).hexdigest()


# ---------------------------------------------------------------- memory


def peak_rss_mib() -> int:
    """This process's peak resident memory so far (ru_maxrss: KiB on Linux, bytes on macOS)."""
    import resource

    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(rss / 2**20) if sys.platform == "darwin" else round(rss / 1024)


MACHINE = {"total_mib": None, "min_available_mib": None}


def watch_machine_memory() -> None:
    """On Linux (the enclave), the machine's total memory and the least available, from /proc/meminfo
    every 0.2 s: the enclave's ramdisk, which holds this job and the model download, shares that memory."""
    while True:
        try:
            info = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
            total, available = (int(info[k].split()[0]) // 1024 for k in ("MemTotal", "MemAvailable"))
        except (OSError, KeyError, ValueError):
            return
        MACHINE["total_mib"] = total
        if MACHINE["min_available_mib"] is None or available < MACHINE["min_available_mib"]:
            MACHINE["min_available_mib"] = available
        time.sleep(0.2)


# ---------------------------------------------------------------- inputs


def shared_dataset_dir(dataset: dict) -> Path:
    """The folder of a dataset shared with this enclave. SyftBox keeps it under its owner's private/ folder:
    $SYFTBOX_FOLDER/<owner>/private/**/<name>."""
    root = Path(os.environ["SYFTBOX_FOLDER"])
    found = [p for p in root.glob(f"{dataset['owner']}/private/**/{dataset['dataset']}") if p.is_dir()]
    if len(found) != 1:
        stop(2)
    return found[0]


def load_questions(path: Path) -> list[dict]:
    """A question file read from disk (the tools' and tests' entry point; the job uses parse_questions)."""
    return parse_questions(path.read_bytes())


def parse_questions(data: bytes) -> list[dict]:
    """The question file's bytes, checked for shape. A problem stops the job with a fixed code."""
    items = []
    for line in data.decode("utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            ok = (isinstance(item["question"], str) and isinstance(item["options"], list)
                  and len(item["options"]) == 4 and all(isinstance(o, str) for o in item["options"])
                  and item["answer"] in LETTERS)
        except (ValueError, KeyError, TypeError):
            ok = False
        if not ok:
            stop(5)
        items.append(item)
    return items


def base_model_dir() -> Path:
    """The base model repo at the pinned commit, as snapshot_download lays it out."""
    hub = CONFIG["hub"]
    if hub.get("offline"):  # local runs: a cache that already holds the commit
        os.environ["HF_HUB_OFFLINE"] = "1"
    from huggingface_hub import snapshot_download

    model = CONFIG["model"]
    return Path(snapshot_download(model["repo"], revision=model["revision"],
                                  cache_dir=hub.get("cache_dir") or "hf-cache"))


# ---------------------------------------------------------------- scoring


def chat_template_kwargs() -> dict:
    """Extra variables for the model's chat template, as config.json gives them (none by default)."""
    kwargs = CONFIG["scoring"].get("chat_template_kwargs") or {}
    if not isinstance(kwargs, dict):
        stop(14)
    return kwargs


def answer_prefix() -> str:
    return CONFIG["scoring"].get("answer_prefix", ANSWER_PREFIX)


def letter_prefix() -> str:
    return CONFIG["scoring"].get("letter_prefix", LETTER_PREFIX)


def user_turn(item: dict) -> str:
    a, b, c, d = item["options"]
    return PROMPT_TEMPLATE.format(question=item["question"], a=a, b=b, c=c, d=d)


def weight_names(kept: dict[str, bytes]) -> list[str]:
    """The base model's weight files: the ones its index lists, or its one model.safetensors."""
    if WEIGHTS_INDEX in kept:
        return sorted(set(json.loads(kept[WEIGHTS_INDEX])["weight_map"].values()))
    return [WEIGHTS]


class Scorer:
    def __init__(self, base_dir: Path, base_bytes: dict[str, bytes], adapter_bytes: dict[str, bytes] | None):
        """Build the model from the bytes the pin checks hashed. base_bytes and adapter_bytes are emptied as
        they are used, so each file's bytes are freed once its tensors exist."""
        import torch
        from safetensors.torch import load as load_safetensors
        from transformers import MODEL_FOR_CAUSAL_LM_MAPPING, AutoConfig, AutoTokenizer

        self.torch = torch
        torch.set_num_threads(int(CONFIG["scoring"]["threads"]))
        self.tokenizer = AutoTokenizer.from_pretrained(base_dir)  # small text files, read again
        self.template_kwargs = chat_template_kwargs()
        config = AutoConfig.for_model(**json.loads(base_bytes.pop(MODEL_CONFIG)))
        state = {}
        for name in weight_names(base_bytes):
            state.update(load_safetensors(base_bytes.pop(name)))
        base_bytes.clear()
        # The class AutoModelForCausalLM would pick for this config; with state_dict, from_pretrained reads
        # no file. float32: no dependence on the CPU's bfloat16 support; a 1.1B model takes about 4.4 GB
        # of the enclave's 16 GB, which the ramdisk holding this job shares.
        model_class = MODEL_FOR_CAUSAL_LM_MAPPING[type(config)]
        base, info = model_class.from_pretrained(None, config=config, state_dict=state, low_cpu_mem_usage=True,
                                                 dtype=getattr(torch, CONFIG["model"]["dtype"]),
                                                 output_loading_info=True)
        del state
        if any(info[k] for k in ("missing_keys", "unexpected_keys", "mismatched_keys", "error_msgs")):
            stop(12)
        self.model = self.with_adapter(base, adapter_bytes) if adapter_bytes else base
        self.model.eval()

    @staticmethod
    def with_adapter(base, adapter_bytes: dict[str, bytes]):
        """The steps PeftModel.from_pretrained(base, folder) takes at peft 0.21.0 (inference mode, the
        task type's model class, the state dict, the adapter dtype cast, eval), with the config and the
        weights from the hashed bytes instead of the folder."""
        from peft import PeftModel, set_peft_model_state_dict
        from peft.auto import MODEL_TYPE_TO_PEFT_MODEL_MAPPING
        from peft.mapping import PEFT_TYPE_TO_CONFIG_MAPPING, PEFT_TYPE_TO_PREFIX_MAPPING
        from safetensors.torch import load as load_safetensors

        attributes = json.loads(adapter_bytes.pop(ADAPTER_CONFIG))
        peft_config = PEFT_TYPE_TO_CONFIG_MAPPING[attributes["peft_type"]].from_peft_type(**attributes)
        peft_config.inference_mode = True
        model_class = MODEL_TYPE_TO_PEFT_MODEL_MAPPING.get(peft_config.task_type, PeftModel)
        model = model_class(base, peft_config, "default", autocast_adapter_dtype=True, low_cpu_mem_usage=False)
        result = set_peft_model_state_dict(model, load_safetensors(adapter_bytes.pop(ADAPTER_WEIGHTS)),
                                           adapter_name="default")
        adapter_bytes.clear()
        prefix = PEFT_TYPE_TO_PREFIX_MAPPING.get(peft_config.peft_type, "")
        if result.unexpected_keys or [k for k in result.missing_keys if prefix in k and "default" in k]:
            stop(13)
        model.base_model._cast_adapter_dtype(adapter_name="default", autocast_adapter_dtype=True)
        model.eval()
        return model

    def encode(self, text: str) -> list[int]:
        bos = self.tokenizer.bos_token
        return self.tokenizer(text, add_special_tokens=not (bos and text.startswith(bos)))["input_ids"]

    def prompt_ids(self, item: dict) -> tuple[list[int], list[int]]:
        """The prompt's token ids, and the one token each answer letter adds after it."""
        chat = self.tokenizer.apply_chat_template([{"role": "user", "content": user_turn(item)}],
                                                  tokenize=False, add_generation_prompt=True, **self.template_kwargs)
        prompt = chat + answer_prefix()
        ids = self.encode(prompt)
        letter_ids = []
        for letter in LETTERS:
            full = self.encode(prompt + letter_prefix() + letter)
            if full[:len(ids)] != ids or len(full) != len(ids) + 1:
                raise ValueError("an answer letter is not one token after the prompt")
            letter_ids.append(full[-1])
        return ids, letter_ids

    def answer(self, item: dict) -> str:
        torch = self.torch
        ids, letter_ids = self.prompt_ids(item)
        with torch.inference_mode():
            logits = self.model(input_ids=torch.tensor([ids])).logits[0, -1].float()
        logprobs = torch.log_softmax(logits, dim=-1)[letter_ids]
        return LETTERS[int(torch.argmax(logprobs))]  # argmax returns the first of equal values


def wilson(correct: int, n: int) -> tuple[float, float]:
    """The 95% Wilson score interval for correct/n."""
    if n == 0:
        return 0.0, 1.0
    p = correct / n
    denom = 1 + Z95 ** 2 / n
    centre = (p + Z95 ** 2 / (2 * n)) / denom
    half = Z95 * math.sqrt(p * (1 - p) / n + Z95 ** 2 / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


# ---------------------------------------------------------------- the run


def main() -> None:
    threading.Thread(target=watch_machine_memory, daemon=True).start()
    if CONFIG.get("schema") != SCHEMA:
        stop(1)
    bench, model, adapter = CONFIG["benchmark"], CONFIG["model"], CONFIG.get("adapter")

    # 1. The private questions: the file the config names, with the hash it pins.
    question_file = shared_dataset_dir(bench) / bench["file"]
    if not question_file.is_file():
        stop(3)
    question_bytes = question_file.read_bytes()
    if sha256_hex(question_bytes) != bench["sha256"]:
        stop(4)
    items = parse_questions(question_bytes)
    del question_bytes
    print(f"questions: {len(items)}, as pinned", flush=True)

    # 2. The model owner's adapter: the files the config names, with the hash it pins.
    adapter_bytes = None
    if adapter:
        if sorted(adapter["files"]) != sorted([ADAPTER_CONFIG, ADAPTER_WEIGHTS]):
            stop(6)
        adapter_dir = shared_dataset_dir(adapter)
        adapter_files = [adapter_dir / name for name in adapter["files"]]
        if not all(p.is_file() for p in adapter_files):
            stop(7)
        adapter_hash, adapter_bytes = read_folder(adapter_dir, adapter_files, lambda name: True)
        if adapter_hash != adapter["dirhash"]:
            stop(8)
        adapter_config = json.loads(adapter_bytes[ADAPTER_CONFIG])
        if adapter_config.get("base_model_name_or_path") != model["repo"]:
            stop(9)
        print("adapter: as pinned", flush=True)

    # 3. The base model at the pinned commit, with the hash the config pins.
    base_dir = base_model_dir()
    base_files = [p for p in base_dir.rglob("*") if p.is_file()]
    base_hash, base_bytes = read_folder(base_dir, base_files, lambda name: name.endswith(".safetensors")
                                        or name in (MODEL_CONFIG, WEIGHTS_INDEX))
    if base_hash != model["dirhash"]:
        stop(10)
    if MODEL_CONFIG not in base_bytes or not all(name in base_bytes for name in weight_names(base_bytes)):
        stop(11)
    downloaded = now()
    print("base model: as pinned", flush=True)

    scorer = Scorer(base_dir, base_bytes, adapter_bytes)
    loaded = now()
    print(f"model ready ({loaded - JOB_START:.0f} s since the job started)", flush=True)

    # 4. Score, inside the time budget: an unscored question counts as failed, and a job the
    # enclave kills at its timeout would leave no receipt at all.
    budget = float(CONFIG["scoring"]["time_budget_s"])
    correct = scored = 0
    for i, item in enumerate(items, start=1):
        if now() - JOB_START > budget:
            print(f"time budget of {budget:.0f} s reached; {len(items) - scored} questions not scored", flush=True)
            break
        try:
            correct += scorer.answer(item) == item["answer"]
            scored += 1
        except Exception:  # counted as failed; nothing about the question is printed
            pass
        if i % 5 == 0 or i == len(items):
            print(f"scored {scored}/{len(items)} ({now() - JOB_START:.0f} s)", flush=True)
    done = now()

    low, high = wilson(correct, scored)
    summary = {
        "schema": "hf-dbe-demo/eval-summary/v1",
        "n": scored,
        "correct": correct,
        "accuracy": correct / scored if scored else None,
        "ci95": {"method": "wilson", "low": round(low, 4), "high": round(high, 4)},
        "chance": 1 / len(LETTERS),
        "counts": {"submitted": len(items), "completed": scored, "failed": len(items) - scored},
        "seconds": {"install": round(INSTALL_DONE - JOB_START, 1), "inputs": round(downloaded - PYTHON_START, 1),
                    "load": round(loaded - downloaded, 1), "score": round(done - loaded, 1),
                    "total": round(done - JOB_START, 1)},
        "threads": int(CONFIG["scoring"]["threads"]),
        "memory": {"peak_rss_mib": peak_rss_mib(), "machine_total_mib": MACHINE["total_mib"],
                   "machine_min_available_mib": MACHINE["min_available_mib"]},
    }

    # What the receipt says about this run. The enclave adds who took part, who approved,
    # the code, the dataset file hashes and where it ran, and signs the lot.
    scoring = {
        "method": "next-token-logprob/letters",
        "letters": LETTERS,
        "promptTemplateSha256": hashlib.sha256(PROMPT_TEMPLATE.encode()).hexdigest(),
        "answerPrefix": answer_prefix(),
        "letterPrefix": letter_prefix(),
        "chatTemplateKwargs": chat_template_kwargs(),
        "dtype": model["dtype"],
    }
    models = [{
        "id": "base",
        "role": "base",
        "name": model["repo"],
        "scheme": "dirhash-sha256/1",
        "digest": model["dirhash"],
        "alsoKnownAs": [{"scheme": "hf-revision/1", "ref": f"{model['repo']}@{model['revision']}"}],
    }]
    if adapter:
        models.append({"id": "adapter", "role": "adapter", "appliesTo": ["base"], "name": adapter["dataset"],
                       "owner": adapter["owner"], "scheme": "dirhash-sha256/1", "digest": adapter["dirhash"]})
    pipeline = {
        "models": models,
        "config": [{"id": "scoring", "kind": "scoring", "appliesTo": [m["id"] for m in models],
                    "scheme": "jcs-sha256/1", "digest": jcs_sha256(scoring), "params": scoring}],
    }
    name = model["repo"] + (f" + {adapter['dataset']}" if adapter else "")
    claims = {
        "subject": [{"name": name, "digest": {"sha256": jcs_sha256(pipeline)}}],
        "evalPipeline": pipeline,
        "evalDataset": {"name": bench["dataset"], "owner": bench["owner"], "scheme": "file-sha256/1",
                        "digest": bench["sha256"]},
        "results": {
            "counts": summary["counts"],
            "metrics": [
                {"name": "accuracy", "value": summary["accuracy"], "unit": "fraction", "higherIsBetter": True,
                 "n": scored, "ci95": [summary["ci95"]["low"], summary["ci95"]["high"]], "ciMethod": "wilson"},
                {"name": "correct", "value": correct, "unit": "count", "higherIsBetter": True, "n": scored},
            ],
        },
    }
    os.makedirs("outputs", exist_ok=True)
    Path("outputs/eval_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    Path("outputs/receipt_claims.json").write_text(json.dumps(claims, indent=2) + "\n")
    memory = summary["memory"]
    machine = (f"; the machine: {memory['machine_total_mib']} MiB, at least {memory['machine_min_available_mib']} MiB "
               "available throughout") if memory["machine_total_mib"] else ""
    print(f"memory: peak {memory['peak_rss_mib']} MiB in this process{machine}", flush=True)
    print(f"done: scored {scored}/{len(items)}, {len(items) - scored} failed, {done - JOB_START:.0f} s in all; "
          "results in outputs/", flush=True)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:  # a message or a traceback could quote an input: print the fixed code only
        stop(99)
