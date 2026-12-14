# A double-blind evaluation, checked from the outside

<!-- Rendered from tools/readme_template.md by tools/readme.py, with the settings in hub/hub.json. Edit the
template, not README.md. -->

Two parties each hold something they will not hand over. The benchmark owner has a private test set
(here, 55 multiple-choice biology questions). The model owner has a model they won't share. In this
demo, one entry's model is a LoRA adapter on a public base model (a public adapter standing in for a
private one, see "The adapter" below), and the other three entries are public base models alone. A job
that both owners approved ran inside a hardware enclave (AMD SEV-SNP, hosted by Tinfoil and operated by
OpenMined). It scored the model on the questions and wrote a signed
**receipt**: the job's code as submitted and approved, the data and the model it used, the score, and
the enclave's hardware report.
Every published receipt was logged on Rekor, Sigstore's public transparency log.
OpenMined's test accounts played both owners, and OpenMined operated the enclave.

This repo holds the code. The results live on the Hugging Face Hub:

| Repo | What it holds |
|---|---|
| [atlaie/dbe-bio-standin](https://huggingface.co/datasets/atlaie/dbe-bio-standin) (dataset) | the task description, 5 public examples, the sha256 of the private question file, and each result run's job code as submitted and approved (byte for byte what its receipt records) |
| [atlaie/dbe-bio-standin-results](https://huggingface.co/datasets/atlaie/dbe-bio-standin-results) (dataset) | the receipts of the 5 jobs that ran the published job code, each with its Rekor entry: the 4 result runs, with Every Eval Ever records and a leaderboard, and 1 rehearsal, with its job code; `RUN-LOG.md` (every job, including the 7 that ran an earlier version of the job code, whose receipts are not published) and `LIMITS.md` |
| [atlaie/dbe-tinyllama-adapter](https://huggingface.co/atlaie/dbe-tinyllama-adapter) (model) | the adapter entry's card (no weights) |

The four files each receipt records as the job's code are in `job/` byte for byte (its `config.json` as
`job/entries/<entry>.json`), and in each job folder on the Hub.

You can check the receipts, and the Hub's files against them, yourself with one script. It needs no account. What it trusts is listed under
"Pins" below.

## Run it

You need git, Python 3.9 or later and [uv](https://docs.astral.sh/uv/). uv makes two environments from
this repo's hashed lockfiles. They use Python 3.12. If a Python 3.12 is already on your
machine, uv uses it. If not, uv downloads one (about 25 MB, about 70 MB on disk) into its own Python
folder, where it stays after the script ends. The environments take about 90 MB of disk, and uv keeps
its own cache of the packages (about 70 MB more, in uv's cache folder). The script downloads about
20 MB: the Hub repos (about 2 MB) and the stand-in adapter's two files (about 18 MB), which it hashes
and then deletes.

```
git clone https://github.com/atlaie/dbe-hf-demo
cd dbe-hf-demo
python3 verify_all.py
```

It prints one line per receipt (its verdict up to the caveat) and one for the consistency check, and
ends with `ALL PASSED` (exit 0) or `NOT ALL PASSED` (exit 1). If a download fails, it stops before any
check with `NOT CHECKED` (exit 2). Everything it writes is under `verify-all/`: the two environments
(`venv-verify/`, `venv-hub/`), `downloads/` (the files as downloaded), `published/` (the dataset hash and
the entries' configs, as the verifier reads them) and `report/`. The report folder holds
`verify-<entry or rehearsal>.txt` (the verifier's full output for each receipt, caveat included),
`consistency.txt`, `eee-validate-downloaded.json` (the Every Eval Ever validator's output),
`setup.log` (uv's log), `summary.txt`, and `fetched.json` (the sha256 of every file it downloaded).

The rehearsal's receipt is checked the same way: it must be VERIFIED at its Rekor time.

### If the Hub is out of reach: `--hub-folder`

```
python3 verify_all.py --hub-folder FOLDER
```

It's for checking a copy of the three repos downloaded earlier (for example after the repos have
changed or gone), or for running the checks on a machine without network access to the Hub. That
machine still needs PyPI, for the packages, and GitHub, for the enclave release's files. FOLDER holds:

- `benchmark/`, `results/` and `model/`: each repo's files, as `hf download --local-dir` saves them.
- `adapter-public.json`: the stand-in adapter's repo, its revision, and the sha256 of its two files as
  a run of the script computed them from the downloaded files
  (`{"repo": ..., "revision": ..., "files": {"adapter_config.json": ..., "adapter_model.safetensors": ...}}`;
  see "The adapter" below).

A run of the script on a machine that can reach the Hub leaves exactly this layout in
`verify-all/downloads/`, so you can copy that folder across. It also leaves `hub-snapshot.json` there,
with each repo's commit and the sha256 of every file. If FOLDER has that file, the script first checks
the copy against it, which catches a file damaged or changed on the way.

Nothing else changes: uv still installs from PyPI, and the release files still come from GitHub.
What changes is what a pass covers. It shows that the receipts verify and that the folder's files
agree with them. It cannot show that the folder is what the Hub serves today.

## What the script does

1. **Setup.** It makes two environments with uv from the hashed lockfiles: `verify-requirements.lock`
   for the verifier, and `hub/requirements.lock` plus `hub/eee.lock` for the Hub tools and the Every
   Eval Ever validator. A package whose hash doesn't match is refused.
2. **Downloads (online).**
   - The three Hub repos, at their current commits (or, with `--hub-folder`, from a local folder).
     The file list on the Hub must match what was downloaded.
   - From GitHub: the enclave release's `tinfoil-deployment.json` (a release asset of
     `OpenMined/syft-enclave-tinfoil@v0.1.28`) and its `tinfoil-config.yml` (the file at that tag).
   - The two files of the public adapter the adapter entry uses, at its pinned revision (about 18 MB).
     The script hashes them itself, then deletes them (see "The adapter" below).
3. **Checks (offline).** `tools/offline.py` refuses every network connection while these run.
   - `verify.py` on each receipt, judged at its Rekor time, with the job's code and the published files
     as downloaded from the Hub.
   - The consistency check (`hub/hub.py check-folder`), and the Every Eval Ever validator on the
     records.

To check one result receipt by hand, after a run of the script, with `<entry>` one of `tinyllama-dbe-adapter`, `tinyllama-base`, `qwen2.5-0.5b-instruct`, `qwen3-0.6b`:

```
verify-all/venv-verify/bin/python -I verify.py verify-all/downloads/results/receipts/<entry>/receipt.dsse.json \
    --tinfoil-release OpenMined/syft-enclave-tinfoil@v0.1.28 \
    --rekor-entry verify-all/downloads/results/receipts/<entry>/rekor-entry.json \
    --job-dir verify-all/downloads/benchmark/job-as-approved/<entry> \
    --published verify-all/published \
    --tinfoil-deployment verify-all/downloads/tinfoil/tinfoil-deployment.json
```

The rehearsal's folder holds its receipt, its Rekor entry and its job (`<name>` is `rehearsal-20261214`):

```
verify-all/venv-verify/bin/python -I verify.py verify-all/downloads/results/rehearsals/<name>/receipt.dsse.json \
    --tinfoil-release OpenMined/syft-enclave-tinfoil@v0.1.28 \
    --rekor-entry verify-all/downloads/results/rehearsals/<name>/rekor-entry.json \
    --job-dir verify-all/downloads/results/rehearsals/<name>/job-as-approved \
    --published verify-all/published \
    --tinfoil-deployment verify-all/downloads/tinfoil/tinfoil-deployment.json
```

## What VERIFIED means

In this README, VERIFIED is the Rekor-anchored result: `verify.py` run with the receipt's Rekor entry
(`--rekor-entry`), as `verify_all.py` runs it for every logged receipt and as the commands above do. For
one receipt, `VERDICT: VERIFIED` (exit 0) then means each of these checks passed:

- **The signature** (step 1). The receipt is signed by the key that its key binding lists.
- **The hardware** (2a). That key was made inside an AMD SEV-SNP enclave that was running
  `OpenMined/syft-enclave-tinfoil@v0.1.28`. AMD's signed hardware report shows it, judged at the time Rekor logged the
  receipt.
- **The enclave's settings** (3a, 3b). The enclave's config is the release's own. It pins the two
  owners and the runtime image the receipt names.
- **The approvals** (4). The enclave reports that both owners approved this exact job code.
- **The code** (5a, 5b). The code in the receipt is the job folder published on the Hub, byte for byte,
  and every file in the receipt matches its hash. (The receipt records the job as submitted and
  approved.)
- **The data and the model** (6a, 6b). The job scored the question file whose sha256 is published, and
  the base model at the published revision. The job hashes the question file, the adapter's two files
  and every file of the base model at its pinned revision before using them. The tokenizer files (and,
  for the Qwen entries, `config.json`) are hashed with the base model but read again from the same
  pinned folder after the check.
- **The time** (8). The receipt existed by the time Rekor logged it. Rekor's entry holds the sha256 of
  the envelope as PySyft uploaded it (Python's `json.dumps` of the receipt's JSON) and the sha256 of its
  payload; step 8 recomputes both from the receipt file, checks the entry's signature and key against
  it, and checks Rekor's signed entry timestamp and inclusion proof against Rekor's key. (The receipt
  file's own sha256 is not in Rekor's entry: it is the id of the receipt's openclaims.global record.)

At the PySyft version these runs used, PySyft's own `verify_receipt` checks the signature against the
key the receipt lists, but not that the key came from the enclave, so check receipts with `verify.py` or
the registry.

Without `--rekor-entry`, `verify.py` judges 2a at the current time and skips step 8. Its verdict then
reads `VERIFIED at the current time; NOT checked against Rekor`, and says nothing about when the
receipt existed. That is not the VERIFIED this README means.

A pass of the consistency check means that every score, interval, question count, hash and revision
on the Hub, and every link to a Rekor entry or a registry record, agrees with the receipts, and that
the cards' counts of jobs and published receipts agree with `RUN-LOG.md`. Every hash in each receipt is found on the Hub,
recomputed from it, or checked by `verify.py` instead: six per receipt sit inside the enclave's
attestation (the challenge's nonce and report data, two collateral digests, and the hardware report's
key-material and device-evidence hashes). Every hash written on the Hub belongs to a receipt the page is
about, apart from the stand-in adapter's revision.

## Limits

These are the demo's limits, 4 in all. The results repo carries the same list, rendered from the
same file (`tools/limits.md`), as `LIMITS.md`.

- **Only as good as the job review.** A receipt records the job code both owners approved, the data and
  model it used, and the score. It doesn't show that the code behaved, so read the job's code in
  `job-as-approved/`. No deploy ran more than one job.
- **Stand-ins.** Textbook-level biology questions stand in for a sensitive benchmark, and a public adapter
  stands in for a private model. The scores say nothing about biology risk.
- **Every job is listed.** Nothing in a receipt shows how many runs happened, so `RUN-LOG.md` lists every
  deploy and every job, and receipts are published for every job that ran the published job code.
  OpenMined held both approvals and ran the enclave, so that count rests on OpenMined's word. With
  independent owners, each would see every job, because the enclave runs none without both owners'
  approval.
- **Checkable while its trust roots hold.** Checking a receipt trusts AMD's keys, Sigstore, Rekor and
  tinfoil 0.16.0 as pinned. A receipt stays checkable only while Tinfoil's verifier keeps trusting the
  source of its platform endorsements.

## The adapter

The adapter entry uses a public adapter standing in for a private one, as the questions stand in for a
sensitive benchmark: [`zjudai/flowertune-general-nlp-lora-tinyllama-1.1b-chat-v1.0`](https://huggingface.co/zjudai/flowertune-general-nlp-lora-tinyllama-1.1b-chat-v1.0) at revision
`fe3854b53ddf9870047f1eda04ea927c42f1644b`. In the demo, the model owner shared it with the enclave only, as it would a private
adapter. Anyone can check that its two files at that revision give the adapter hash in the receipt; the
script downloads both files (about 18 MB) and hashes them itself. Its repo declares no licence, and this
demo does not redistribute it.

## Pins, and how long a receipt stays checkable

- `verify.py` pins tinfoil 0.16.0 and cryptography 51.0.1 (hashed lockfile).
- Step 3a uses only tinfoil's public results. The release's `tinfoil-deployment.json` must hash to
  the code digest that the hardware check verified (`verified_facts.code_digest`). Its
  `snp_measurement` must be the verified code measurement. That file carries the measured kernel
  command line, and the config whose hash that command line names. The script downloads that file
  from the release on GitHub, and the hash check decides whether it is the release's.
- A receipt stays checkable only while Tinfoil's verifier keeps trusting the source of its platform
  endorsements. Receipts whose endorsements came from Tinfoil's previous repository, including
  OpenMined's of 7 October 2026, already fail today's verifier.
- Give the Rekor entry. Without it, 2a is judged at the current time and step 8 is skipped, and the
  verdict says so. A receipt more than a few days old is then NOT VERIFIED (exit 2), and so is a forgery.
- What you trust when you run this: AMD's root keys and Sigstore's trusted root as tinfoil 0.16.0
  ships them, Rekor's keys as pinned in `tools/rekor/rekor-keys.json`, and the code in this repo. The
  Hugging Face Hub and GitHub only serve files: the receipts, the release file and the adapter's files
  are checked against hashes, and the numbers, hashes, revisions and links on the cards are checked
  against the receipts.

## Licence

**Licences go by type, not by place.** Code is Apache-2.0: the scripts, the tests and the job's code (`score.py`, `run.sh`, the lockfiles and each entry's `config.json`). Text and records are CC-BY-4.0: the cards, the README, `TASK.md`, the public examples, `LIMITS.md`, `RUN-LOG.md`, the leaderboard, the Every Eval Ever records, the eval summaries and the Rekor-entry wrappers. This holds wherever a file appears, in the code repo or on the Hub. Both licences cover only what we wrote; material by others keeps its own terms.

- The licence texts are in this repo: [`LICENSE`](LICENSE) (Apache-2.0, for the code) and
  [`LICENSE-CC-BY-4.0`](LICENSE-CC-BY-4.0) (CC-BY-4.0, for the text and records).
- In this repo, the one file we did not write, `tools/rekor/rekor-keys.json`, holds Sigstore's public
  Rekor keys as tinfoil-go v0.16.3 embeds them, under their own terms. The entry cards in `models/` are
  text, so CC-BY-4.0, as their front matter says.
- A receipt holds the job's code (Apache-2.0) and its eval summary (CC-BY-4.0).
- The model repo's licence field says `other`, because the adapter is not ours: its repo declares no
  licence, and this demo does not redistribute it. The card's text is CC-BY-4.0.

The receipts and Rekor entries also carry third parties' material under its own terms, which our licences do not cover: AMD's certificates, revocation list and signed hardware report; Sigstore's certificates, bundles and transparency-log entries; and Tinfoil's attestation data and witness statements.
