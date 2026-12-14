"""The Rekor entry files as published. Standard library only.

Each rekor-entry.json is this demo's wrapper around Rekor's answer for one entry. The copy published
drops two things that only mattered on the machine that logged the receipt: the receipt's path there,
and the name of the script that did the logging. Its format identifier becomes SCHEMA. Everything
Rekor returned stays byte for byte: its answer under "entry", and the uuid, logIndex and
integratedTime copied from it. The file is edited as text, one line removed and two rewritten, and
checked afterwards.
"""

from __future__ import annotations

import json

DROPPED = "receipt"  # the receipt's path on the machine that logged it
SCHEMA = "rekor-entry/v1"  # the format's identifier as published; verify.py also accepts the one it was saved with
LOGGED_WITH = "PySyft upload_to_rekor's dsse entry, after verify.py exit 0"
FIELDS = ["schema", "receipt_sha256", "rekor_url", "uuid", "logIndex", "integratedTime", "integratedTimeUTC",
          "url", "logged_with", "recorded_at", "entry"]
FROM_REKOR = ("uuid", "logIndex", "integratedTime", "entry")
ENTRY = '\n  "entry": '


def published(raw: bytes) -> bytes:
    """The wrapper as published. Idempotent: a published wrapper comes back unchanged."""
    text = raw.decode("utf-8")
    lines = []
    for line in text.split("\n"):
        if line.startswith(f'  "{DROPPED}": '):
            continue
        if line.startswith('  "schema": '):
            line = f'  "schema": {json.dumps(SCHEMA)}' + ("," if line.endswith(",") else "")
        if line.startswith('  "logged_with": '):
            line = f'  "logged_with": {json.dumps(LOGGED_WITH)}' + ("," if line.endswith(",") else "")
        lines.append(line)
    new = "\n".join(lines)
    old_fields, new_fields = json.loads(text), json.loads(new)
    expected = {k: v for k, v in old_fields.items() if k != DROPPED}
    expected["logged_with"] = LOGGED_WITH
    expected["schema"] = SCHEMA
    if new_fields != expected or list(new_fields) != FIELDS:
        raise ValueError(f"not a rekor-entry.json with the fields {', '.join(FIELDS)} (plus {DROPPED!r})")
    if ENTRY not in text or new[new.index(ENTRY):] != text[text.index(ENTRY):]:
        raise ValueError("Rekor's answer under \"entry\" would not stay byte for byte")
    if any(new_fields[k] != old_fields[k] for k in FROM_REKOR):
        raise ValueError("a field copied from Rekor's answer would change")
    return new.encode("utf-8")


def is_published(data: bytes) -> bool:
    """True if *data* is a wrapper in its published form: exactly FIELDS, in order, and logged_with as above."""
    try:
        fields = json.loads(data)
    except ValueError:
        return False
    return (isinstance(fields, dict) and list(fields) == FIELDS and fields["schema"] == SCHEMA
            and fields["logged_with"] == LOGGED_WITH)
