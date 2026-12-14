"""The demo's model entries: one job config per model, in job/entries/<entry>.json.

An adapter entry scores a public base model with a LoRA adapter the model owner shares with the
enclave only (in this demo a public adapter stands in for a private one); a base-model entry
scores a public base model alone, so nothing on the model side is private.
Every entry uses the same job code (job/score.py, job/run.sh) and the same private questions.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTRIES = ROOT / "job" / "entries"
DEFAULT = "tinyllama-dbe-adapter"  # the plan's default: TinyLlama with the demo adapter


def names() -> list[str]:
    return sorted(p.stem for p in ENTRIES.glob("*.json"))


def load(name: str = DEFAULT) -> dict:
    path = ENTRIES / f"{name}.json"
    if not path.is_file():
        raise SystemExit(f"no entry {name!r}; entries: {', '.join(names())}")
    config = json.loads(path.read_text())
    if config.get("entry") != name:
        raise SystemExit(f"{path.name} names entry {config.get('entry')!r}")
    return config


def model_ref(config: dict) -> str:
    """REPO@REVISION, as verify.py --model and the receipt's hf-revision/1 alias write it."""
    return f"{config['model']['repo']}@{config['model']['revision']}"


# The demo adapter's files, as the local runs and reports take them: a public LoRA adapter for
# TinyLlama standing in for a private one, from the local Hugging Face cache.
ADAPTER_SOURCE = ("zjudai/flowertune-general-nlp-lora-tinyllama-1.1b-chat-v1.0", "fe3854b53ddf9870047f1eda04ea927c42f1644b")


def local_adapter_dir(cache: Path | None = None) -> Path:
    import os

    cache = cache or Path(os.environ.get("HF_HUB_CACHE") or Path.home() / ".cache" / "huggingface" / "hub")
    repo, revision = ADAPTER_SOURCE
    return cache / f"models--{repo.replace('/', '--')}" / "snapshots" / revision
