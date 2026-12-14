"""The model entries (job/entries/) and their model cards (models/<entry>/README.md)."""

import re

import pytest

from conftest import ROOT
from tools import entries, model_cards

PUBLISHED_DATASET = (ROOT / "bench" / "private_questions.sha256").read_text().split()[0]


@pytest.mark.parametrize("name", entries.names())
def test_each_entry_pins_the_published_set_and_its_model(name):
    config = entries.load(name)
    assert config["benchmark"]["sha256"] == PUBLISHED_DATASET
    assert re.fullmatch(r"[0-9a-f]{40}", config["model"]["revision"])
    assert re.fullmatch(r"[0-9a-f]{64}", config["model"]["dirhash"])
    assert config["model"]["dtype"] == "float32"  # faster on CPU, and no reliance on the CPU's bfloat16 support
    assert config["install"]["lockfile"] == "requirements-linux-x86_64-cpu.lock"
    assert config["hub"] == {"cache_dir": None, "offline": False}
    assert config["scoring"]["threads"] == 2 and config["scoring"]["time_budget_s"] == 540


def test_the_entries_are_the_four_agreed():
    assert entries.names() == ["qwen2.5-0.5b-instruct", "qwen3-0.6b", "tinyllama-base", "tinyllama-dbe-adapter"]
    assert entries.load("tinyllama-dbe-adapter")["adapter"] is not None
    assert all(entries.load(n)["adapter"] is None for n in ("qwen2.5-0.5b-instruct", "qwen3-0.6b", "tinyllama-base"))


def test_the_model_cards_are_up_to_date(capsys):
    assert model_cards.main(["--check"]) == 0, capsys.readouterr().out


@pytest.mark.parametrize("name", entries.names())
def test_a_base_model_card_says_nothing_on_the_model_side_is_private(name):
    text = (ROOT / "models" / name / "README.md").read_text()
    config = entries.load(name)
    assert config["model"]["revision"] in text and config["model"]["dirhash"] in text
    if config["adapter"]:
        assert "Nothing on the model side is private" not in text and config["adapter"]["dirhash"] in text
        # A public adapter stands in for a private one; credited by repo and revision, "private" dropped.
        source, revision = entries.ADAPTER_SOURCE
        assert "**A public adapter stands in for a private one**" in text and source in text and revision in text
        # The published job code calls it "the model owner's LoRA adapter": no card says it calls it private (R12).
        assert "private LoRA adapter" not in text and "signed into the receipts, calls it" not in text
        assert "weights are private" not in text
    else:
        assert "**Nothing on the model side is private in this entry.**" in text
    # The card's licence field is the results repo's, never a model's: the adapter's repo declares none.
    assert text.startswith("---\nlicense: cc-by-4.0\n")
    # Every card says OpenMined's test accounts played both owners.
    assert "**OpenMined's test accounts played both owners**" in text and "third-party" in text
