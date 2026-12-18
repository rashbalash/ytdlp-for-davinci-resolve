from __future__ import annotations

from pathlib import Path

import pytest

from fakes import FakeFolder, FakeMediaPool
from rf_resolve.bins import BinNode, bin_tree, create_bin, find_bin, import_file, resolve_target_bin

NOTICE = "Your saved bin wasn't found in this project — using the current bin."


def make_pool():
    sub = FakeFolder("Raw")
    footage = FakeFolder("Footage", [sub])
    downloads = FakeFolder("Downloads")
    root = FakeFolder("Master", [footage, downloads])
    pool = FakeMediaPool(root, current=footage)
    return pool, root, footage, downloads, sub


def test_bin_tree_paths():
    pool, *_ = make_pool()
    tree = bin_tree(pool)
    assert tree.name == "Master" and tree.path == ("Master",)
    assert [c.path for c in tree.children] == [("Master", "Footage"), ("Master", "Downloads")]
    assert tree.children[0].children[0].path == ("Master", "Footage", "Raw")


def test_find_bin():
    pool, _, _, downloads, sub = make_pool()
    tree = bin_tree(pool)
    assert find_bin(tree, ["Master", "Downloads"]).folder is downloads
    assert find_bin(tree, ("Master", "Footage", "Raw")).folder is sub
    assert find_bin(tree, ["Master"]) is tree
    assert find_bin(tree, ["Master", "Gone"]) is None
    assert find_bin(tree, ["Other"]) is None


def test_resolve_saved_bin_found():
    pool, _, _, downloads, _ = make_pool()
    node, notice = resolve_target_bin(pool, ["Master", "Downloads"])
    assert node.folder is downloads and notice is None


@pytest.mark.parametrize("saved", [None, []])
def test_resolve_no_saved_uses_current(saved):
    pool, _, footage, *_ = make_pool()
    node, notice = resolve_target_bin(pool, saved)
    assert node.folder is footage and node.path == ("Master", "Footage") and notice is None


def test_missing_saved_bin_falls_back_to_current():
    pool, *_ = make_pool()
    node, notice = resolve_target_bin(pool, ["Master", "Gone"])
    assert node.folder is pool.GetCurrentFolder() and notice == NOTICE


def test_current_folder_not_in_tree():
    pool, *_ = make_pool()
    pool.current = FakeFolder("Stray")
    node, notice = resolve_target_bin(pool, None)
    assert node == BinNode("Stray", ("Stray",), pool.current, []) and notice is None


def test_current_folder_matched_by_unique_id():
    a = FakeFolder("A", uid="same")
    root = FakeFolder("Master", [a])
    pool = FakeMediaPool(root, current=FakeFolder("A", uid="same"))  # other object, same id
    node, _ = resolve_target_bin(pool, None)
    assert node.folder is a


def test_create_bin_reuses_existing_name():
    pool, root, footage, *_ = make_pool()
    node = create_bin(pool, bin_tree(pool), "Footage")
    assert node.folder is footage and pool.add_calls == 0


def test_create_bin_adds_new():
    pool, root, *_ = make_pool()
    parent = bin_tree(pool)
    node = create_bin(pool, parent, "New")
    assert pool.add_calls == 1
    assert node.name == "New" and node.path == ("Master", "New") and node.folder.GetName() == "New"


def test_create_bin_failure_raises():
    pool, *_ = make_pool()
    pool.add_returns_none = True
    with pytest.raises(RuntimeError, match="Couldn't create bin New"):
        create_bin(pool, bin_tree(pool), "New")


def test_import_restores_current_folder():
    pool, _, footage, downloads, _ = make_pool()
    p = Path("a.mp4")
    item = import_file(pool, downloads, p)
    assert pool.GetCurrentFolder() is footage and pool.imported == [(downloads, [str(p)])]
    assert item is pool.import_result[0]


@pytest.mark.parametrize("result", [[], None])
def test_import_empty_returns_none(result):
    pool, _, _, downloads, _ = make_pool()
    pool.import_result = result
    assert import_file(pool, downloads, Path("a.mp4")) is None


def test_import_restores_folder_even_on_error():
    pool, _, footage, downloads, _ = make_pool()
    pool.import_error = RuntimeError("x")
    with pytest.raises(RuntimeError):
        import_file(pool, downloads, Path("a.mp4"))
    assert pool.GetCurrentFolder() is footage


def test_import_raises_when_folder_cannot_be_opened():
    pool, _, footage, downloads, _ = make_pool()
    pool.set_current_ok = False
    with pytest.raises(RuntimeError, match="Couldn't open bin Downloads"):
        import_file(pool, downloads, Path("a.mp4"))
    assert pool.imported == [] and pool.GetCurrentFolder() is footage
