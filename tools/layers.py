"""What a file holds inside it, decoded, for the scrub. Standard library only.

layers(data) gives the file's own text, then, recursively, each JSON string that is itself JSON, each base64
string (standard or URL-safe, with gzip inside it decompressed) and each PEM block, decoded. Binary content is
read as text with replacement characters, so the ASCII strings in it (certificate names, URLs) are scanned too.
"""

from __future__ import annotations

import base64
import binascii
import gzip
import json
import re

GZIP_MAGIC = b"\x1f\x8b"
BASE64_STRING = re.compile(r"[A-Za-z0-9+/]+={0,2}|[A-Za-z0-9_-]+={0,2}")
PEM_BLOCK = re.compile(r"-----BEGIN [A-Z0-9 ]+-----(.*?)-----END [A-Z0-9 ]+-----", re.S)


def unbase64(text: str) -> bytes | None:
    """*text* decoded, if it is base64 (standard or URL-safe; line breaks allowed) of at least 12 bytes and not a hex
    string; gzip inside it is decompressed. None if it is not base64."""
    compact = text.replace("\r", "").replace("\n", "")
    if len(compact) < 16 or len(compact) % 4 or re.fullmatch(r"[0-9a-f]+", compact) \
            or not BASE64_STRING.fullmatch(compact):
        return None
    try:
        raw = base64.b64decode(compact, altchars=b"-_" if re.search(r"[-_]", compact) else None, validate=True)
    except (binascii.Error, ValueError):
        return None
    if raw[:2] == GZIP_MAGIC:
        try:
            raw = gzip.decompress(raw)
        except (OSError, EOFError):
            pass
    return raw


def json_strings(value, path: str = "$"):
    """Every string in a JSON value, keys included, with its path."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield f"{path} (key)", k
            yield from json_strings(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from json_strings(v, f"{path}[{i}]")
    elif isinstance(value, str):
        yield path, value


def layers(data: bytes, where: str = "", depth: int = 0) -> list[tuple[str, str]]:
    """Every text a file holds: the file itself (where ""), then, recursively, each JSON string that is itself JSON,
    each base64 string (with gzip inside it) and each PEM block, decoded. Binary content is read
    as text with replacement characters, so the ASCII strings in it (certificate names, URLs) are scanned too."""
    text = data.decode("utf-8", errors="replace")
    found = [(where, text)]
    if depth >= 8:
        return found
    docs = []
    try:
        docs.append(("", json.loads(text)))
    except ValueError:
        for i, line in enumerate(text.splitlines()):  # JSON Lines
            try:
                docs.append((f"line {i + 1} ", json.loads(line)))
            except ValueError:
                pass
    plain = []
    for prefix, doc in docs:
        for path, value in json_strings(doc):
            label = f"{where} > {prefix}{path}" if where else f"{prefix}{path}"
            if value.lstrip()[:1] in ("{", "["):
                try:
                    json.loads(value)
                    found += layers(value.encode(), f"{label} [JSON]", depth + 1)
                    continue
                except ValueError:
                    pass
            raw = unbase64(value)
            if raw is not None:
                found += layers(raw, f"{label} [base64]", depth + 1)
            else:
                plain.append(value)
    if plain:
        # The string values with their JSON escapes undone (\u002f, \n, ...): what the file says, as a reader of it
        # would get it. PEM blocks inside strings are found here, with real line breaks.
        found.append((f"{where} > JSON strings, unescaped" if where else "JSON strings, unescaped", "\n".join(plain)))
    for i, m in enumerate(PEM_BLOCK.finditer(text + ("\n" + "\n".join(plain) if plain else ""))):
        raw = unbase64(m.group(1).strip())
        if raw is not None:
            found += layers(raw, f"{where} > PEM block {i + 1}" if where else f"PEM block {i + 1}", depth + 1)
    return found
