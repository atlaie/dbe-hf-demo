"""The licence rule, by type: one text, rendered into the code repo's README and each Hub repo's card.

Code is Apache-2.0 and text is CC-BY-4.0, wherever the file appears. Each place then says only what it
holds that the rule does not settle (a file we did not write, the model repo's licence field).
"""

RULE = (
    "**Licences go by type, not by place.** Code is Apache-2.0: the scripts, the tests and the job's code "
    "(`score.py`, `run.sh`, the lockfiles and each entry's `config.json`). Text and records are CC-BY-4.0: the "
    "cards, the README, `TASK.md`, the public examples, `LIMITS.md`, `RUN-LOG.md`, the leaderboard, the Every "
    "Eval Ever records, the eval summaries and the Rekor-entry wrappers. This holds wherever a file appears, "
    "in the code repo or on the Hub. Both licences cover only what we wrote; material by others keeps its own "
    "terms."
)

THIRD_PARTY = (
    "The receipts and Rekor entries also carry third parties' material under its own terms, which our "
    "licences do not cover: AMD's certificates, revocation list and signed hardware report; Sigstore's "
    "certificates, bundles and transparency-log entries; and Tinfoil's attestation data and witness statements."
)
