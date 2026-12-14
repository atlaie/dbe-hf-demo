"""verify_all.py --hub-folder: the Hub repos from a local folder, checked against its hub-snapshot.json."""

import json
from types import SimpleNamespace

import pytest

import verify_all

ADAPTER = ("someone/some-adapter", "0" * 40)
HUB = SimpleNamespace(ADAPTER_SOURCE=ADAPTER)


def make_folder(root, snapshot=True):
    for key in verify_all.HUB_KEYS:
        (root / key / "sub").mkdir(parents=True)
        (root / key / "README.md").write_text(f"{key} card\n")
        (root / key / "sub" / "file.json").write_text("{}\n")
        (root / key / ".cache").mkdir()
        (root / key / ".cache" / "ignored").write_text("download metadata\n")
    (root / "adapter-public.json").write_text(json.dumps(
        {"repo": ADAPTER[0], "revision": ADAPTER[1], "files": {"adapter_config.json": "a" * 64}}))
    if snapshot:
        repos = {k: {"repo": f"org/{k}", "commit": "1" * 40, "files": verify_all.files_of(root / k)}
                 for k in verify_all.HUB_KEYS}
        (root / verify_all.SNAPSHOT).write_text(json.dumps({"repos": repos}))
    return root


def test_a_folder_with_its_snapshot_is_copied(tmp_path):
    folder, downloads = make_folder(tmp_path / "in"), tmp_path / "downloads"
    downloads.mkdir()
    repos = verify_all.copy_hub_folder(folder, downloads, HUB)
    assert set(repos) == set(verify_all.HUB_KEYS)
    assert repos["results"]["commit"] == "1" * 40 and repos["results"]["source"] == "--hub-folder"
    assert sorted(repos["model"]["files"]) == ["README.md", "sub/file.json"]  # .cache is not part of a repo
    assert (downloads / "adapter-public.json").is_file() and not (downloads / "model" / ".cache").exists()


def test_a_folder_without_a_snapshot_is_copied_as_it_is(tmp_path):
    folder, downloads = make_folder(tmp_path / "in", snapshot=False), tmp_path / "downloads"
    downloads.mkdir()
    repos = verify_all.copy_hub_folder(folder, downloads, HUB)
    assert "commit" not in repos["benchmark"] and len(repos["benchmark"]["files"]) == 2


@pytest.mark.parametrize("damage, message", [
    (lambda f: (f / "results" / "README.md").write_text("changed\n"), "is not the copy"),
    (lambda f: (f / "results" / "extra.txt").write_text("added\n"), "is not the copy"),
    (lambda f: (f / "model" / "sub" / "file.json").unlink(), "is not the copy"),
    (lambda f: (f / "adapter-public.json").unlink(), "missing adapter-public.json"),
    (lambda f: (f / "adapter-public.json").write_text(json.dumps({"repo": "other/adapter", "revision": "0" * 40,
                                                                  "files": {}})), "not for the stand-in adapter"),
])
def test_a_damaged_or_wrong_folder_is_refused(tmp_path, damage, message):
    folder, downloads = make_folder(tmp_path / "in"), tmp_path / "downloads"
    downloads.mkdir()
    damage(folder)
    with pytest.raises(SystemExit, match=message):
        verify_all.copy_hub_folder(folder, downloads, HUB)
