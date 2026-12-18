"""Media pool bin discovery, creation and import."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

MISSING_BIN_NOTICE = "Your saved bin wasn't found in this project — using the current bin."


@dataclass
class BinNode:
    name: str
    path: tuple[str, ...]
    folder: object
    children: list[BinNode]


def _build(folder, path: tuple[str, ...]) -> BinNode:
    node = BinNode(path[-1], path, folder, [])
    for sub in folder.GetSubFolderList() or []:
        node.children.append(_build(sub, path + (sub.GetName(),)))
    return node


def bin_tree(media_pool) -> BinNode:
    root = media_pool.GetRootFolder()
    return _build(root, (root.GetName(),))


def find_bin(root: BinNode, path: Sequence[str]) -> BinNode | None:
    parts = tuple(path)
    if not parts or parts[0] != root.name:
        return None
    node = root
    for name in parts[1:]:
        node = next((c for c in node.children if c.name == name), None)
        if node is None:
            return None
    return node


def _same_folder(a, b) -> bool:
    if a is b:
        return True
    try:
        return a.GetUniqueId() == b.GetUniqueId()
    except Exception:
        return False


def _locate(node: BinNode, folder) -> BinNode | None:
    # Identity first across the whole tree, then unique-id equality.
    stack = [node]
    while stack:
        n = stack.pop()
        if n.folder is folder:
            return n
        stack.extend(n.children)
    stack = [node]
    while stack:
        n = stack.pop()
        if _same_folder(n.folder, folder):
            return n
        stack.extend(n.children)
    return None


def _current_node(media_pool, tree: BinNode) -> BinNode:
    current = media_pool.GetCurrentFolder()
    found = _locate(tree, current)
    if found is not None:
        return found
    name = current.GetName()
    return BinNode(name, (name,), current, [])


def resolve_target_bin(media_pool, saved_path: Sequence[str] | None) -> tuple[BinNode, str | None]:
    tree = bin_tree(media_pool)
    if not saved_path:
        return _current_node(media_pool, tree), None
    found = find_bin(tree, saved_path)
    if found is not None:
        return found, None
    return _current_node(media_pool, tree), MISSING_BIN_NOTICE


def create_bin(media_pool, parent: BinNode, name: str) -> BinNode:
    for sub in parent.folder.GetSubFolderList() or []:
        if sub.GetName() == name:
            return _build(sub, parent.path + (name,))
    folder = media_pool.AddSubFolder(parent.folder, name)
    if not folder:
        raise RuntimeError(f"Couldn't create bin {name}")
    return BinNode(name, parent.path + (name,), folder, [])


def import_file(media_pool, folder, path: Path):
    previous = media_pool.GetCurrentFolder()
    try:
        if not media_pool.SetCurrentFolder(folder):
            raise RuntimeError(f"Couldn't open bin {folder.GetName()}")
        items = media_pool.ImportMedia([str(path)])
        return items[0] if items else None
    finally:
        media_pool.SetCurrentFolder(previous)
