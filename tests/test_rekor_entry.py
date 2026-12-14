"""The Rekor entry files as published (tools/rekor_entry.py): our wrapper loses the local receipt path and
the logging script's name; everything Rekor returned stays byte for byte."""

import json

import pytest

from conftest import RECEIPTS
from tools import rekor_entry

ANSWER = '{\n    "body": "eyJzcGVjIjoge319",\n    "integratedTime": 1797014707,\n    "logIndex": 1,\n    "logID": "c0d2"\n  }'


def wrapper(logged_with="tools/some_script.py (PySyft upload_to_rekor's dsse entry), after verify.py exit 0",
            receipt='  "receipt": "some/local/folder/receipt.dsse.json",\n') -> bytes:
    return ('{\n  "schema": "verified-training/rekor-entry/v1",\n' + receipt +
            '  "receipt_sha256": "aa",\n  "rekor_url": "https://rekor.sigstore.dev",\n  "uuid": "u1",\n'
            '  "logIndex": 1,\n  "integratedTime": 1797014707,\n  "integratedTimeUTC": "2026-12-11T18:45:07Z",\n'
            '  "url": "https://search.sigstore.dev/?logIndex=1",\n'
            f'  "logged_with": {json.dumps(logged_with)},\n  "recorded_at": "2026-12-11T18:45:07Z",\n'
            f'  "entry": {ANSWER}\n}}\n').encode()


def test_drops_the_path_and_the_script_name_and_keeps_rekors_answer():
    raw = wrapper()
    out = rekor_entry.published(raw)
    assert b"some/local/folder" not in out and b"some_script" not in out
    assert list(json.loads(out)) == rekor_entry.FIELDS and json.loads(out)["schema"] == "rekor-entry/v1"
    assert b"verified-training" not in out
    assert out.decode().endswith('  "entry": ' + ANSWER + "\n}\n")
    assert rekor_entry.is_published(out) and not rekor_entry.is_published(raw)
    assert rekor_entry.published(out) == out


def test_refuses_a_file_it_does_not_know():
    with pytest.raises(ValueError):
        rekor_entry.published(wrapper().replace(b'"recorded_at"', b'"recorded_by"'))
    with pytest.raises(ValueError):
        rekor_entry.published(b'{"uuid": "u1", "entry": {}}')


@pytest.mark.skipif(not list(RECEIPTS.glob("step*/rekor-entry.json")),
                    reason="needs the logged Rekor entries in receipts/ (git-ignored, not in the repo)")
def test_the_logged_entries():
    for path in sorted(RECEIPTS.glob("step*/rekor-entry.json")):
        raw = path.read_bytes()
        out = rekor_entry.published(raw)
        before, after = json.loads(raw), json.loads(out)
        assert all(after[k] == before[k] for k in rekor_entry.FROM_REKOR), path
        assert raw[raw.index(b'\n  "entry": '):] == out[out.index(b'\n  "entry": '):], path
