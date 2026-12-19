"""A recording stand-in for Fusion's UIManager / UIDispatcher, for smoke-testing window glue.

Only mimics what the rf_ui windows use; it does not check layout or styling.
"""

from __future__ import annotations

import os

CHOSEN_DIR = os.path.abspath(os.sep + "Chosen")  # absolute on Windows and POSIX

_DEFAULTS = {"Text": "", "Checked": False, "CurrentIndex": 0, "Hidden": False,
             "Enabled": True, "ToolTip": "", "PlaceholderText": ""}


class Handlers:
    """win.On[id]: event name -> handler (set by assignment)."""


class EventTable:
    def __init__(self) -> None:
        self.by_id: dict[str, Handlers] = {}

    def __getitem__(self, element_id: str) -> Handlers:
        return self.by_id.setdefault(element_id, Handlers())

    def fire(self, element_id: str, event: str, ev: dict | None = None) -> None:
        getattr(self.by_id[element_id], event)(ev or {})


class TreeItem:
    def __init__(self) -> None:
        self.Text: dict[int, str] = {}
        self.children: list[TreeItem] = []
        self.parent: TreeItem | None = None
        self.Expanded = False
        self.Selected = False

    def AddChild(self, child: TreeItem) -> None:
        child.parent = self
        self.children.append(child)

    def Parent(self) -> TreeItem | None:
        return self.parent


class Widget:
    def __init__(self, kind: str, props: dict | None = None, children: list | None = None):
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "props", dict(props or {}))
        object.__setattr__(self, "children", list(children or []))
        object.__setattr__(self, "calls", [])
        object.__setattr__(self, "combo_items", [])
        object.__setattr__(self, "top_items", [])

    def __getattr__(self, name: str):
        if name in self.props:
            return self.props[name]
        if name in _DEFAULTS:
            return _DEFAULTS[name]
        if name[:1].isupper():
            def method(*args):
                self.calls.append((name, args))
                return None
            return method
        raise AttributeError(name)

    def __setattr__(self, name: str, value) -> None:
        self.props[name] = value

    # ComboBox
    def AddItem(self, text: str) -> None:
        self.combo_items.append(text)

    def Clear(self) -> None:
        self.combo_items.clear()
        self.top_items.clear()

    # Tree
    def NewItem(self) -> TreeItem:
        return TreeItem()

    def AddTopLevelItem(self, item: TreeItem) -> None:
        self.top_items.append(item)

    # Window
    def IsActiveWindow(self) -> bool:
        return True

    def walk(self):
        yield self
        for child in self.children:
            if isinstance(child, Widget):
                yield from child.walk()


class FakeWindow(Widget):
    def __init__(self, props: dict, layout: Widget):
        super().__init__("Window", props, [layout])
        object.__setattr__(self, "On", EventTable())

    def GetItems(self) -> dict:
        return {w.props["ID"]: w for w in self.walk() if "ID" in w.props and w is not self}


class FakeUI:
    def __getattr__(self, kind: str):
        def make(*args):
            props = next((a for a in args if isinstance(a, dict)), {})
            children = next((a for a in args if isinstance(a, list)), [])
            return Widget(kind, props, children)
        return make

    def FindWindows(self, element_id: str) -> dict:
        return {}

    def FindWindow(self, element_id: str):
        return None


class FakeDispatcher:
    def __init__(self, ui: FakeUI, script=None):
        self.ui = ui
        self.On = EventTable()
        self.windows: list[FakeWindow] = []
        self.script = script
        self.exited = False

    def AddWindow(self, props: dict, layout: Widget) -> FakeWindow:
        win = FakeWindow(props, layout)
        self.windows.append(win)
        return win

    def RunLoop(self) -> None:
        if self.script is not None:
            self.script(self)

    def ExitLoop(self) -> None:
        self.exited = True


class FakeBmd:
    def __init__(self, script=None):
        self.script = script
        self.dispatchers: list[FakeDispatcher] = []

    def UIDispatcher(self, ui: FakeUI) -> FakeDispatcher:
        disp = FakeDispatcher(ui, self.script)
        self.dispatchers.append(disp)
        return disp


class FakeFusion:
    def __init__(self) -> None:
        self.UIManager = FakeUI()
        self.clipboard: list[str] = []
        self.dirs: list[str] = []

    def SetClipboard(self, text: str):
        self.clipboard.append(text)
        return True

    def RequestDir(self, path: str) -> str:
        self.dirs.append(path)
        return CHOSEN_DIR
