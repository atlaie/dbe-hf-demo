"""The licence rule, by type (tools/licences.py): one text, in the README and on each Hub repo's card."""

from conftest import ROOT
from tools import licences


def test_the_readme_states_the_rule_and_the_third_party_material():
    text = (ROOT / "README.md").read_text()
    assert licences.RULE in text and licences.THIRD_PARTY in text


def test_the_rule_is_in_each_card_template():
    for name in ("benchmark.md", "results.md", "model.md"):
        assert "$licence_rule" in (ROOT / "hub" / "templates" / name).read_text(), name


def test_the_rule_goes_by_type():
    assert "Code is Apache-2.0" in licences.RULE and "Text and records are CC-BY-4.0" in licences.RULE
    assert "wherever a file appears" in licences.RULE


def test_the_licence_texts_are_here_and_the_readme_names_them():
    apache = (ROOT / "LICENSE").read_text()
    cc = (ROOT / "LICENSE-CC-BY-4.0").read_text()
    assert apache.lstrip().startswith("Apache License") and "Version 2.0, January 2004" in apache
    assert "END OF TERMS AND CONDITIONS" in apache
    assert cc.startswith("Attribution 4.0 International")
    assert "Creative Commons Attribution 4.0 International Public License" in cc
    readme = (ROOT / "README.md").read_text()
    assert "[`LICENSE`](LICENSE) (Apache-2.0" in readme and "[`LICENSE-CC-BY-4.0`](LICENSE-CC-BY-4.0) (CC-BY-4.0" in readme
