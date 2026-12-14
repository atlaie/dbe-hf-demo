#!/bin/bash
# Install the locked packages into a fresh venv, then run score.py.
#
# Every wheel must match a sha256 in the lockfile (--require-hashes), nothing is built from
# source (--no-build), and no package cache is read or written (UV_NO_CACHE), so what runs is
# what the lockfile names, wherever the wheels came from. uv and Python 3.12 are the enclave
# image's own (no interpreter is downloaded).
set -euo pipefail
cd "$(dirname "$0")"

# The job clock. The enclave's timeout starts when it starts this script; score.py stops
# scoring inside the budget config.json sets.
JOB_START=$(date +%s)
export JOB_START

# The job inherits the enclave's environment. Drop the uv settings that could change what gets
# installed or skip the hash check, and any Hugging Face settings: score.py takes the model
# and its cache from config.json, and needs no token (the base model is public).
unset UV_CONSTRAINT UV_OVERRIDE UV_BUILD_CONSTRAINT UV_NO_VERIFY_HASHES UV_CONFIG_FILE \
  UV_INDEX_URL UV_EXTRA_INDEX_URL UV_FIND_LINKS UV_INDEX UV_DEFAULT_INDEX
unset HF_TOKEN HUGGING_FACE_HUB_TOKEN HF_ENDPOINT HF_HOME HF_HUB_CACHE HF_HUB_OFFLINE
export UV_NO_CACHE=1 UV_NO_CONFIG=1 UV_PYTHON_DOWNLOADS=never

uv venv --quiet --python 3.12 .job-venv
source .job-venv/bin/activate

setting() { python -c "import json; print(json.load(open('config.json'))['$1'].get('$2') or '')"; }
lockfile=$(setting install lockfile)
wheelhouse=$(setting install wheelhouse)
if [ -n "$wheelhouse" ]; then
  # Local runs, no network: wheels from a local folder. The hashes still decide.
  UV_OFFLINE=1 uv pip install --quiet --require-hashes --no-build --no-index --find-links "$wheelhouse" -r "$lockfile"
else
  uv pip install --quiet --require-hashes --no-build -r "$lockfile"
fi
INSTALL_DONE=$(date +%s)
export INSTALL_DONE

# TLS for the model download: verify against the CA bundle the lockfile pins (certifi).
SSL_CERT_FILE=$(python -c "import certifi; print(certifi.where())")
export SSL_CERT_FILE

threads=$(setting scoring threads)
export OMP_NUM_THREADS="$threads" MKL_NUM_THREADS="$threads"
export TOKENIZERS_PARALLELISM=false HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_PROGRESS_BARS=1
exec python -u score.py
