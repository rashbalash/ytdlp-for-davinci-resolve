"""Fakes mirroring only the Resolve scripting API methods rf_resolve uses."""

from __future__ import annotations


class FakeFolder:
    def __init__(
        self, name: str, subfolders: list[FakeFolder] | None = None, uid: str | None = None
    ):
        self._name = name
        self.subfolders = list(subfolders or [])
        self._uid = uid or f"uid-{id(self)}"

    def GetUniqueId(self) -> str:
        return self._uid

    def GetName(self) -> str:
        return self._name

    def GetSubFolderList(self) -> list[FakeFolder]:
        return list(self.subfolders)


class FakeMediaPoolItem:
    def __init__(self, name: str = "clip", metadata_ok: bool = True, raises: bool = False):
        self.name = name
        self.metadata_ok = metadata_ok
        self.raises = raises
        self.metadata: dict[str, str] | None = None

    def SetMetadata(self, md: dict[str, str]) -> bool:
        if self.raises:
            raise RuntimeError("boom")
        self.metadata = dict(md)
        return self.metadata_ok


class FakeMediaPool:
    def __init__(self, root: FakeFolder, current: FakeFolder | None = None):
        self.root = root
        self.current = current or root
        self.add_calls = 0
        self.imported: list[tuple[FakeFolder, list[str]]] = []
        self.import_result: list[FakeMediaPoolItem] | None = [FakeMediaPoolItem()]
        self.import_error: Exception | None = None
        self.add_returns_none = False
        self.appended: list[list[dict]] = []
        self.append_result: list | None = None
        self.timeline: FakeTimeline | None = None  # lets AppendToTimeline validate tracks
        self.set_current_ok = True

    def GetRootFolder(self) -> FakeFolder:
        return self.root

    def GetCurrentFolder(self) -> FakeFolder:
        return self.current

    def SetCurrentFolder(self, folder: FakeFolder) -> bool:
        if not self.set_current_ok:
            return False
        self.current = folder
        return True

    def AddSubFolder(self, parent: FakeFolder, name: str) -> FakeFolder | None:
        self.add_calls += 1
        if self.add_returns_none:
            return None
        folder = FakeFolder(name)
        parent.subfolders.append(folder)
        return folder

    def ImportMedia(self, paths: list[str]):
        self.imported.append((self.current, list(paths)))
        if self.import_error is not None:
            raise self.import_error
        return self.import_result

    def AppendToTimeline(self, infos: list[dict]):
        self.appended.append(infos)
        if self.timeline is not None:
            for info in infos:
                kinds = ["audio"] if info.get("mediaType") == 2 else ["video", "audio"]
                if any(info["trackIndex"] > self.timeline.GetTrackCount(k) for k in kinds):
                    return []
        if self.append_result is not None:
            return self.append_result
        return [FakeTimelineItem(0, 0)]


class FakeTimelineItem:
    def __init__(self, start: int, end: int):
        self._start = start
        self._end = end

    def GetStart(self) -> int:
        return self._start

    def GetEnd(self) -> int:
        return self._end


class FakeTimeline:
    def __init__(
        self,
        timecode: str = "01:00:10:00",
        fps: str = "24",
        drop: str = "0",
        video: list[list[FakeTimelineItem]] | None = None,
        audio: list[list[FakeTimelineItem]] | None = None,
    ):
        self.timecode = timecode
        self.settings = {"timelineFrameRate": fps, "timelineDropFrameTimecode": drop}
        self.tracks = {
            "video": video if video is not None else [[]],
            "audio": audio if audio is not None else [[]],
        }
        self.add_track_calls: list[str] = []
        self.raise_on_timecode = False
        self.add_track_ok = True

    def GetCurrentTimecode(self) -> str:
        if self.raise_on_timecode:
            raise RuntimeError("boom")
        return self.timecode

    def GetSetting(self, name: str):
        return self.settings[name]

    def GetTrackCount(self, kind: str) -> int:
        return len(self.tracks[kind])

    def GetItemListInTrack(self, kind: str, index: int) -> list[FakeTimelineItem]:
        return list(self.tracks[kind][index - 1])

    def AddTrack(self, kind: str) -> bool:
        self.add_track_calls.append(kind)
        if not self.add_track_ok:
            return False
        self.tracks[kind].append([])
        return True


class FakeProject:
    def __init__(self, timeline: FakeTimeline | None, media_pool: FakeMediaPool | None = None):
        self.timeline = timeline
        self.media_pool = media_pool

    def GetCurrentTimeline(self) -> FakeTimeline | None:
        return self.timeline

    def GetMediaPool(self) -> FakeMediaPool | None:
        return self.media_pool


class FakeProjectManager:
    def __init__(self, project: FakeProject | None):
        self.project = project

    def GetCurrentProject(self) -> FakeProject | None:
        return self.project


class FakeResolve:
    def __init__(self, project: FakeProject | None, version: str = "21.2.1.0"):
        self.manager = FakeProjectManager(project)
        self.version = version

    def GetProjectManager(self) -> FakeProjectManager:
        return self.manager

    def GetProductName(self) -> str:
        return "DaVinci Resolve Studio"

    def GetVersionString(self) -> str:
        return self.version
