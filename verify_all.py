"""Check this demo's receipts and Hub repos yourself. Needs Python 3.9 or later and uv; see README.md.

    python3 verify_all.py [--work DIR] [--hub-folder FOLDER]

1. Setup: two environments made by uv from this repo's hashed lockfiles (the verifier's, and the
   Hub tools' with the Every Eval Ever validator), in DIR/venv-verify and DIR/venv-hub.
2. Downloads, online: the three Hub repos (the names come from hub/hub.json), the enclave
   release's tinfoil-deployment.json and tinfoil-config.yml from GitHub, and the stand-in
   adapter's two files from its public Hub repo (about 18 MB), hashed here and then deleted.
   With --hub-folder FOLDER, the three repos and the adapter's hashes are read from FOLDER instead
   (benchmark/, results/, model/, adapter-public.json: the layout of DIR/downloads/ after a run), and
   nothing is fetched from the Hub; the release files still come from GitHub.
3. Checks, offline (tools/offline.py refuses every network connection): verify.py on each
   receipt at its Rekor time, with the downloaded job folder and published files; then the
   consistency check (hub/hub.py check-folder) and the Every Eval Ever validator. The rehearsal
   receipt (results repo, rehearsals/) is checked the same way: it must be VERIFIED at its Rekor time.

Writes DIR/report/ (one verify-NAME.txt per receipt, consistency.txt, summary.txt). Exit 0 only
if every receipt is VERIFIED at its Rekor time (verify.py exit 0, step 8 PASS) and the consistency
check passes; exit 1 if a check fails (a receipt without its Rekor entry included); exit 2 if step 2 stops (a download, or the --hub-folder copy, fails), before any check.

Settings (hub/hub.json): the Hub namespaces, the repo names and the code repo's URL. If the repos are
private, they are read with a Hugging Face token given by path: HF_TOKEN_PATH=FILE.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON_VERSION = "3.12"  # the lockfiles were resolved for it
MAX_RELEASE_FILE = 1 << 20  # a release file over 1 MiB is not the one we expect


def settings() -> dict:
    return json.loads((ROOT / "hub" / "hub.json").read_text())


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def say(text: str) -> None:
    print(text, flush=True)


# ---------------------------------------------------------------- 1. setup


def setup(work: Path, log: Path) -> tuple[Path, Path]:
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("uv is not on PATH: install it (https://docs.astral.sh/uv/) and run this again")
    envs = {"venv-verify": [["-r", "verify-requirements.lock"]],
            "venv-hub": [["-r", "hub/requirements.lock"], ["--no-deps", "-r", "hub/eee.lock"]]}
    with log.open("a") as out:
        for name, installs in envs.items():
            venv = work / name
            if not venv_python(venv).is_file():
                subprocess.run([uv, "venv", "--python", PYTHON_VERSION, str(venv)], cwd=ROOT, check=True,
                               stdout=out, stderr=subprocess.STDOUT)
            for args in installs:
                subprocess.run([uv, "pip", "install", "--python", str(venv_python(venv)), "--require-hashes", *args],
                               cwd=ROOT, check=True, stdout=out, stderr=subprocess.STDOUT)
    return venv_python(work / "venv-verify"), venv_python(work / "venv-hub")


# ---------------------------------------------------------------- 2. downloads (in venv-hub)


def get(url: str) -> bytes:
    """An HTTPS download with the default TLS checks."""
    request = urllib.request.Request(url, headers={"User-Agent": "hf-dbe-demo-verify-all"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read(MAX_RELEASE_FILE + 1)
    if len(data) > MAX_RELEASE_FILE:
        raise SystemExit(f"{url} is over 1 MiB; not the release file expected")
    return data


HUB_KEYS = ("benchmark", "results", "model")
SNAPSHOT = "hub-snapshot.json"  # in DIR/downloads/: each repo's id, commit and file hashes, as downloaded


def files_of(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): sha256(p.read_bytes()) for p in sorted(folder.rglob("*"))
            if p.is_file() and ".cache" not in p.relative_to(folder).parts}


def load_hub_tools():
    import importlib.util

    spec = importlib.util.spec_from_file_location("hub_tools", ROOT / "hub" / "hub.py")
    hub = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hub)
    return hub


def copy_hub_folder(folder: Path, downloads: Path, hub) -> dict:
    """--hub-folder: the three repos and the adapter's hashes from a local folder; no Hub access at all."""
    missing = [n for n in (*HUB_KEYS, "adapter-public.json") if not (folder / n).exists()]
    if missing:
        raise SystemExit(f"--hub-folder {folder}: missing {', '.join(missing)} (it must hold benchmark/, results/, "
                         f"model/ and adapter-public.json, as DIR/downloads/ does after a run)")
    snapshot = json.loads((folder / SNAPSHOT).read_text()) if (folder / SNAPSHOT).is_file() else None
    repos = {}
    for key in HUB_KEYS:
        shutil.copytree(folder / key, downloads / key, ignore=shutil.ignore_patterns(".cache"))
        got = files_of(downloads / key)
        if snapshot is not None and got != snapshot["repos"][key]["files"]:
            raise SystemExit(f"--hub-folder: {key}/ is not the copy its {SNAPSHOT} lists (a file differs, is missing "
                             f"or was added)")
        about = {k: v for k, v in (snapshot or {}).get("repos", {}).get(key, {}).items() if k != "files"}
        repos[key] = {"source": "--hub-folder", **about, "files": got}
        say(f"  {key}: from the folder, {len(got)} files"
            + (f", as its {SNAPSHOT} lists them ({about.get('repo')} at {about.get('commit', '')[:12]})"
               if snapshot is not None else f" (no {SNAPSHOT}: no record of where they came from)"))
    adapter = json.loads((folder / "adapter-public.json").read_text())
    if [adapter.get("repo"), adapter.get("revision")] != list(hub.ADAPTER_SOURCE):
        raise SystemExit("--hub-folder: adapter-public.json is not for the stand-in adapter at the pinned revision "
                         f"({hub.ADAPTER_SOURCE[0]} at {hub.ADAPTER_SOURCE[1]})")
    shutil.copyfile(folder / "adapter-public.json", downloads / "adapter-public.json")
    say(f"  {adapter['repo']} at {adapter['revision'][:12]}: the hashes of {len(adapter['files'])} files, "
        f"from the folder's adapter-public.json")
    return repos


def stage_fetch(work: Path, hub_folder: Path | None = None) -> int:
    hub = load_hub_tools()
    s = hub.settings()
    downloads = work / "downloads"
    if downloads.exists():
        shutil.rmtree(downloads)
    downloads.mkdir(parents=True)
    fetched = {"repos": {}, "release": {}, "files": {}}
    if hub_folder is not None:
        repos = copy_hub_folder(hub_folder, downloads, hub)
    else:
        repos = download_hub(s, hub, downloads)
    fetched["repos"] = {k: {n: v for n, v in r.items() if n != "files"} for k, r in repos.items()}
    fetched["files"] = {f"{k}/{path}": h for k, r in repos.items() for path, h in r["files"].items()}
    (downloads / SNAPSHOT).write_text(json.dumps({"repos": repos}, indent=2) + "\n")
    repo, _, tag = s["enclave_release"].partition("@")
    tinfoil = downloads / "tinfoil"
    tinfoil.mkdir()
    for name, url in (("tinfoil-deployment.json", f"https://github.com/{repo}/releases/download/{tag}/tinfoil-deployment.json"),
                      ("tinfoil-config.yml", f"https://raw.githubusercontent.com/{repo}/{tag}/tinfoil-config.yml")):
        data = get(url)
        (tinfoil / name).write_bytes(data)
        fetched["release"][name] = {"url": url, "sha256": sha256(data)}
        say(f"  {s['enclave_release']}: {name}, sha256 {sha256(data)[:16]}...")
    (work / "report" / "fetched.json").write_text(json.dumps(fetched, indent=2) + "\n")
    return 0


def download_hub(s: dict, hub, downloads: Path) -> dict:
    from huggingface_hub import HfApi, snapshot_download

    if "@token-account" in s["namespace"].values() and not os.environ.get("HF_TOKEN_PATH"):
        raise SystemExit("hub/hub.json names no Hub namespace yet (the repos are not published); set HF_TOKEN_PATH "
                         "to a token for the account that holds them, or use --hub-folder")
    api = HfApi()
    repos = {}
    for key, repo_id in hub.repo_ids(s).items():
        kind = s["repos"][key]["type"]
        commit = api.repo_info(repo_id, repo_type=kind).sha
        listed = sorted(f for f in api.list_repo_files(repo_id, repo_type=kind, revision=commit) if f != ".gitattributes")
        snapshot_download(repo_id, repo_type=kind, revision=commit, local_dir=str(downloads / key))
        got = sorted(str(p.relative_to(downloads / key)).replace(os.sep, "/") for p in (downloads / key).rglob("*")
                     if p.is_file() and ".cache" not in p.parts and p.name != ".gitattributes")
        if listed != got:
            raise SystemExit(f"{key}: the download is not the Hub's file list at {commit}")
        repos[key] = {"repo": repo_id, "type": kind, "commit": commit, "files": files_of(downloads / key)}
        say(f"  {key}: {kind} {repo_id} at {commit[:12]}, {len(got)} files")
    # The stand-in adapter's file hashes, from its public repo (the consistency check compares them).
    entry = s["adapter_entry"]
    run = hub.Run(entry, downloads / "results" / "receipts" / entry / "receipt.dsse.json",
                  downloads / "results" / "receipts" / entry / "rekor-entry.json")
    adapter = run.model("adapter")
    files = sorted(f["path"].rsplit("/", 1)[1] for d in run.p["datasets"] if d["name"] == adapter["name"]
                   for f in d["files"])
    table = hub.adapter_public_hashes(files, downloads / ".adapter-public")
    adapter_repo, adapter_rev = hub.ADAPTER_SOURCE
    (downloads / "adapter-public.json").write_text(json.dumps(
        {"repo": adapter_repo, "revision": adapter_rev, "files": table}, indent=2) + "\n")
    say(f"  {adapter_repo} at {adapter_rev[:12]}: its {len(table)} files downloaded, hashed here, then deleted")
    shutil.rmtree(downloads / ".adapter-public", ignore_errors=True)
    return repos


# ---------------------------------------------------------------- 3. checks (offline)


def published_folder(downloads: Path, out: Path, entries: list[str]) -> Path:
    """What verify.py's demo mode reads (--published): the dataset hash and each entry's config, from the Hub."""
    if out.exists():
        shutil.rmtree(out)
    (out / "bench").mkdir(parents=True)
    (out / "job" / "entries").mkdir(parents=True)
    shutil.copyfile(downloads / "benchmark" / "private_questions.sha256", out / "bench" / "private_questions.sha256")
    for e in entries:
        shutil.copyfile(downloads / "benchmark" / "job-as-approved" / e / "config.json", out / "job" / "entries" / f"{e}.json")
    return out


def offline(python: Path, *args) -> list[str]:
    return [str(python), "-I", str(ROOT / "tools" / "offline.py"), *map(str, args)]


def step_status(text: str, step: str) -> str | None:
    """verify.py's status for one step (PASS, FAIL or SKIPPED), from its output."""
    for line in text.splitlines():
        parts = line.split(maxsplit=2)
        if len(parts) >= 2 and parts[0] in ("PASS", "FAIL", "SKIPPED") and parts[1] == step:
            return parts[0]
    return None


def short(verdict: str, name: str) -> str:
    """The verdict up to its caveat; the whole line is in the report file."""
    head, _, _ = verdict.partition("; caveat:")
    return f"{head} (caveat and full output: report/verify-{name}.txt)"


def checks(work: Path, verify_py: Path, hub_py: Path) -> int:
    s = settings()
    downloads, report = work / "downloads", work / "report"
    published = published_folder(downloads, work / "published", s["entries"])
    tinfoil = downloads / "tinfoil"
    env = {**os.environ, "HF_HUB_OFFLINE": "1"}
    summary, failed = [], 0
    for e in s["entries"]:
        receipts = downloads / "results" / "receipts" / e
        argv = offline(verify_py, ROOT / "verify.py", receipts / "receipt.dsse.json",
                       "--tinfoil-release", s["enclave_release"], "--rekor-entry", receipts / "rekor-entry.json",
                       "--job-dir", downloads / "benchmark" / "job-as-approved" / e, "--published", published,
                       "--tinfoil-deployment", tinfoil / "tinfoil-deployment.json",
                       "--tinfoil-config", tinfoil / "tinfoil-config.yml")
        proc = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True)
        text = (proc.stdout + proc.stderr).replace(str(work), "<work>").replace(str(ROOT), "<repo>")
        (report / f"verify-{e}.txt").write_text(text)
        verdict = next((line for line in text.splitlines() if line.startswith("VERDICT")), "no verdict")
        # VERIFIED here means at the Rekor time: exit 0 with step 8 passed (README, "What VERIFIED means").
        failed += proc.returncode != 0 or step_status(text, "8") != "PASS"
        summary.append(f"{e}: verify.py exit {proc.returncode}, step 8 {step_status(text, '8')}: {short(verdict, e)}")
        say(f"  {summary[-1]}")
    for name in s.get("rehearsals", []):
        folder = downloads / "results" / "rehearsals" / name
        rekor = folder / "rekor-entry.json"
        if not rekor.is_file():
            failed += 1
            summary.append(f"{name} (rehearsal): no rekor-entry.json in its folder, so it cannot be judged at its Rekor time")
            say(f"  {summary[-1]}")
            continue
        argv = offline(verify_py, ROOT / "verify.py", folder / "receipt.dsse.json",
                       "--tinfoil-release", s["enclave_release"], "--rekor-entry", rekor,
                       "--job-dir", folder / "job-as-approved", "--published", published,
                       "--tinfoil-deployment", tinfoil / "tinfoil-deployment.json",
                       "--tinfoil-config", tinfoil / "tinfoil-config.yml")
        proc = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True)
        text = (proc.stdout + proc.stderr).replace(str(work), "<work>").replace(str(ROOT), "<repo>")
        (report / f"verify-{name}.txt").write_text(text)
        verdict = next((line for line in text.splitlines() if line.startswith("VERDICT")), "no verdict")
        failed += proc.returncode != 0 or step_status(text, "8") != "PASS"
        summary.append(f"{name} (rehearsal): verify.py exit {proc.returncode}, step 8 {step_status(text, '8')}: "
                       f"{short(verdict, name)}")
        say(f"  {summary[-1]}")
    proc = subprocess.run(offline(hub_py, ROOT / "hub" / "hub.py", "check-folder", downloads, report),
                          cwd=ROOT, env=env, capture_output=True, text=True)
    consistency = (report / "consistency.txt")
    result = next((line for line in (consistency.read_text() if consistency.is_file() else "").splitlines()
                   if line.startswith("RESULT")), f"no result (exit {proc.returncode}): {proc.stderr.strip()[-300:]}")
    failed += proc.returncode != 0
    summary.append(f"consistency check: exit {proc.returncode}: {result}")
    say(f"  {summary[-1]}")
    n = len(s.get("rehearsals", []))
    final = (f"ALL PASSED: the {len(s['entries'])} result receipts"
             + (f" and the {n} rehearsal receipt{'' if n == 1 else 's'}" if n else "")
             + " VERIFIED at their Rekor time, and the Hub's files are consistent with them"
             if not failed else
             f"NOT ALL PASSED: {failed} of {len(s['entries']) + len(s.get('rehearsals', [])) + 1} checks did not pass")
    summary += ["", "The checks ran offline: tools/offline.py refused every network connection.", final]
    (report / "summary.txt").write_text("\n".join(summary) + "\n")
    say(final)
    return 0 if not failed else 1


# ---------------------------------------------------------------- main


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--work", type=Path, default=ROOT / "verify-all",
                    help="where to put the environments, downloads and report (default: verify-all/ here)")
    ap.add_argument("--hub-folder", type=Path, metavar="FOLDER",
                    help="read the three Hub repos and the stand-in adapter's hashes from FOLDER (benchmark/, "
                         "results/, model/, adapter-public.json) instead of the Hub; see README.md")
    ap.add_argument("--stage", choices=["fetch"], help=argparse.SUPPRESS)  # run inside venv-hub by this script
    args = ap.parse_args()
    work = args.work.resolve()
    hub_folder = args.hub_folder.resolve() if args.hub_folder else None
    if hub_folder is not None and not hub_folder.is_dir():
        raise SystemExit(f"--hub-folder {args.hub_folder}: not a folder")
    if args.stage == "fetch":
        return stage_fetch(work, hub_folder)
    (work / "report").mkdir(parents=True, exist_ok=True)
    say(f"1. Setup: two environments from the hashed lockfiles (uv; log in {work.name}/report/setup.log)")
    verify_py, hub_py = setup(work, work / "report" / "setup.log")
    env = {**os.environ, "HF_HUB_DISABLE_PROGRESS_BARS": "1", "HF_HUB_VERBOSITY": "error"}
    stage = [str(hub_py), "-I", str(Path(__file__).resolve()), "--stage", "fetch", "--work", str(work)]
    if hub_folder is None:
        say("2. Downloads (online): the Hub repos, the enclave release's files, the stand-in adapter's two files")
    else:
        say(f"2. The Hub repos and the adapter's hashes from {hub_folder.name}/ (no Hub access); the enclave "
            f"release's files from GitHub (online)")
        stage += ["--hub-folder", str(hub_folder)]
        env["HF_HUB_OFFLINE"] = "1"
    if subprocess.run(stage, cwd=ROOT, env=env).returncode != 0:
        say("NOT CHECKED: step 2 stopped (its reason is above), so no check ran")
        return 2
    say("3. Checks (offline): verify.py on each receipt (at its Rekor time), then the "
        "consistency check")
    return checks(work, verify_py, hub_py)


if __name__ == "__main__":
    sys.exit(main())
