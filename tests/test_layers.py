"""The scrub reads what a file holds inside it (tools/layers.py)."""

import base64
import gzip
import json

from tools.layers import layers, unbase64

HIDDEN = "a note under some/folder/marker-7f3a"  # a marker, not a scrub pattern: this file is exported


def texts(data: bytes) -> list[str]:
    return [text for _, text in layers(data)]


def test_base64_inside_json_is_decoded():
    data = json.dumps({"a": {"b": base64.b64encode(HIDDEN.encode()).decode()}}).encode()
    found = layers(data)
    assert any(HIDDEN in text and where == "$.a.b [base64]" for where, text in found)


def test_json_inside_a_json_string_is_read_with_its_escapes_undone():
    inner = json.dumps({"path": HIDDEN}).replace("/", "\\u002f")  # the slash written as a JSON escape
    assert "some/folder" not in inner and "some/folder" not in json.dumps({"doc": inner})
    assert any(HIDDEN in t for t in texts(json.dumps({"doc": inner}).encode()))
    assert any(HIDDEN in t for t in texts(inner.encode()))  # a JSON file whose own strings hide it the same way


def test_gzip_pem_and_nesting_are_decoded():
    gz = base64.b64encode(gzip.compress(HIDDEN.encode())).decode()
    pem = "-----BEGIN CERTIFICATE-----\n" + base64.encodebytes(HIDDEN.encode()).decode() + "-----END CERTIFICATE-----"
    twice = base64.b64encode(json.dumps({"config": base64.b64encode(HIDDEN.encode()).decode()}).encode()).decode()
    for value in (gz, pem, twice):
        assert any(HIDDEN in t for t in texts(json.dumps({"x": value}).encode())), value[:20]


def test_json_lines_are_read_line_by_line():
    data = (json.dumps({"q": "plain"}) + "\n" + json.dumps({"q": base64.b64encode(HIDDEN.encode()).decode()})).encode()
    assert any(HIDDEN in t for t in texts(data))


def test_hex_hashes_and_short_or_plain_words_are_not_base64():
    assert unbase64("ab" * 32) is None
    assert unbase64("abc=") is None
    assert unbase64("a sentence of words, not base64") is None
