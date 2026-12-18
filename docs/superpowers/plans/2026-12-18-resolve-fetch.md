# Resolve Fetch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A native-looking DaVinci Resolve Studio add-on (Workspace › Scripts) that downloads video/audio with yt-dlp, converts it to Resolve-friendly formats, and imports it into a chosen bin, with signed macOS and unsigned Windows installers.

**Architecture:** Three layers inside one package: `rf_engine` (pure stdlib: yt-dlp/ffmpeg/Deno orchestration, presets, conversion, tools management — no Resolve or UI imports), `rf_resolve` (the only code that touches the Resolve API: bins, import, metadata, timeline), and `rf_ui` (Fusion UIManager window + a pure, testable view-model). Long work runs in child processes / worker threads; a `UITimer` calls `JobRunner.tick()` so Resolve never blocks.

**Tech Stack:** Python 3.14 stdlib only at runtime (Resolve's built-in `ResolvePython`); pytest + ruff for development; yt-dlp, ffmpeg/ffprobe, Deno executables fetched at first run; Inno Setup (Windows); `pkgbuild`/`productbuild`/`productsign`/`notarytool` (macOS); GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-18-resolve-ytdlp-downloader-design.md`

## Global Constraints

- Runtime code imports **only the Python standard library** (`pip` is unavailable in ResolvePython). Dev-only: pytest, ruff.
- Target: DaVinci Resolve **Studio 21.1+**, Windows x64 and macOS (Apple Silicon + Intel). Studio 19.1–21.0 best-effort with user Python ≥3.10. No Linux in v1.
- `rf_engine` must not import `rf_resolve`, `rf_ui`, `DaVinciResolveScript`, or reference `resolve`/`fusion`/`bmd`.
- All Resolve API calls happen on the UI thread (inside UIManager event/timer callbacks).
- Child processes are always started with an argument **list** (never `shell=True`); on Windows with `CREATE_NO_WINDOW`.
- Placeholders live only in `rf_engine/config.py`: `APP_NAME = "Resolve Fetch"`, `APP_ID = "ResolveFetch"`, `AUTHOR = "<author name>"`, `GITHUB_REPO = "<github-user>/resolve-fetch"`, `VERSION = "0.1.0"`.
- All outputs: constant frame rate, audio 48 kHz. Video preset → `.mp4` H.264/AAC (CRF 18). Best → `.mov` ProRes 422 (macOS) / DNxHR HQ (Windows), PCM 24-bit. Audio → `.wav` PCM 24-bit 48 kHz or `.mp3` 320 kbps.
- Defaults: preset Video, quality "best up to 1080p", audio WAV, bin = Media Pool current bin, time range off, add-to-timeline off, file name `{title} [{id}]`, check yt-dlp updates on launch on (max once/day), yt-dlp channel stable.
- UI uses default UIManager widget styling only — no custom colours or fonts.
- Never commit yt-dlp/ffmpeg/Deno binaries. Tools are checksum-verified before use.
- Disclaimer copy (README + About), verbatim: "Not affiliated with Blackmagic Design or YouTube. Only download content you own or have permission to use; respect copyright and the platform's terms."
- Licence Apache-2.0 with NOTICE; credits to yt-dlp (Unlicense; executables GPLv3+), FFmpeg (LGPL/GPL by build), Deno (MIT).

**Plan decisions not spelled out in the spec:**
- *Install layout:* Resolve scans `Scripts/` subfolders for menu entries, so library modules must not sit under `Scripts/Utility`. Only the entry script `Resolve Fetch.py` goes in `Scripts/Utility`; the package goes to `<app data>/app/` and the entry script adds it to `sys.path`.
- *Default download folder:* `~/Videos/Resolve Fetch` (Windows) and `~/Movies/Resolve Fetch` (macOS) instead of the app-data folder in spec 5.7, because `~/Library` / `%LOCALAPPDATA%` are hidden and users need to find their media. Changeable in Settings.
- *macOS uninstall:* Settings › Uninstall (shared code on both OSes); Windows also has the Inno uninstaller.

## Review Focus

1. **Project or Media Pool changes while the window is open** (user switches project, deletes the chosen bin) → bin tree refreshes on focus; a missing chosen bin falls back to the current bin with a notice, never a crash. Test: Task 10 `test_missing_saved_bin_falls_back_to_current`.
2. **Paths with spaces and non-ASCII characters** (e.g. Windows user `C:\Users\José Ñ\…`) → downloads and imports still work. Test: Task 4 `test_args_keep_unicode_paths_as_single_items`, Task 7 `test_unicode_and_space_args_roundtrip`.
3. **Window closed or Resolve quit mid-download** → child processes are killed and partial files removed; no orphaned ffmpeg eating CPU. Test: Task 9 `test_shutdown_kills_running_process_and_cleans_partials`.
4. **Live streams / premieres pasted** → clear "Live streams and premieres aren't supported yet." message, not a hang. Test: Task 2 `test_live_and_upcoming_rejected`.
5. **Long video at Best quality on a nearly full disk** → size estimate shown and a disk-space check before download starts. Test: Task 9 `test_insufficient_space_fails_before_download`.

---

## File Structure

```
LICENSE, NOTICE, THIRD_PARTY_NOTICES.md, README.md, pyproject.toml, .gitignore
src/Resolve Fetch.py                     entry script (copied to Scripts/Utility)
src/rf/rf_engine/__init__.py
src/rf/rf_engine/config.py               constants, platform key, paths, ToolPaths
src/rf/rf_engine/settings.py             Settings dataclass load/save
src/rf/rf_engine/media.py                VideoInfo / MediaProbe parsing
src/rf/rf_engine/timecode.py             time parsing, timecode→frame
src/rf/rf_engine/filenames.py            name rendering, sanitising, unique paths
src/rf/rf_engine/presets.py              Preset, JobSpec, yt-dlp args
src/rf/rf_engine/convert.py              conversion plan, ffmpeg args, size estimate
src/rf/rf_engine/progress.py             progress line parsing
src/rf/rf_engine/errors.py               error mapping + user-facing copy
src/rf/rf_engine/process.py              ManagedProcess (non-blocking child process)
src/rf/rf_engine/tools.py                manifest, install/verify/self-check, yt-dlp update
src/rf/rf_engine/tools_manifest.json     pinned tool URLs + SHA-256
src/rf/rf_engine/updates.py              add-on update check
src/rf/rf_engine/jobs.py                 Job, DownloadIndex, JobRunner
src/rf/rf_engine/uninstall.py            remove installed files
src/rf/rf_resolve/bins.py                bin tree, create bin, import
src/rf/rf_resolve/metadata.py            source metadata
src/rf/rf_resolve/timeline.py            place at playhead
src/rf/rf_ui/view_model.py               pure UI logic
src/rf/rf_ui/main_window.py              UIManager window
src/rf/rf_ui/settings_dialog.py          UIManager settings dialog
src/rf/assets/                           icons, placeholder thumbnail
tests/fakes.py                           fake Resolve objects
tests/test_*.py
installer/windows/ResolveFetch.iss
installer/macos/build_pkg.sh, distribution.xml
.github/workflows/ci.yml, release.yml
docs/manual-test-checklist.md
```

Installed layout: `src/Resolve Fetch.py` → `<Scripts>/Utility/Resolve Fetch.py`; `src/rf/` → `<app data>/app/`.

---

### Task 1: Repository, licence and config

**Files:**
- Create: `LICENSE` (Apache-2.0 full text), `NOTICE`, `THIRD_PARTY_NOTICES.md`, `README.md` (skeleton: title, one-line description, disclaimer), `pyproject.toml` (pytest `pythonpath = ["src/rf"]`, ruff), `.gitignore`
- Create: `src/rf/rf_engine/__init__.py`, `src/rf/rf_engine/config.py`, `src/rf/rf_engine/settings.py`
- Test: `tests/test_config.py`, `tests/test_settings.py`

**Interfaces:**
- Produces (`config.py`): constants from Global Constraints; `platform_key() -> str` (`"win-x64" | "mac-arm64" | "mac-x64"`, raises `UnsupportedPlatform`); `app_data_dir() -> Path` (`%LOCALAPPDATA%\ResolveFetch` / `~/Library/Application Support/ResolveFetch`); `tools_dir()`, `logs_dir()`, `app_lib_dir()` (= app_data/`bin`, `logs`, `app`); `settings_path()` (= app_data/`settings.json`); `index_path()` (= app_data/`downloads.json`); `default_download_dir() -> Path`; `scripts_utility_dir() -> Path`; `@dataclass(frozen=True) ToolPaths(ytdlp: Path, ffmpeg: Path, ffprobe: Path, deno: Path)`; `default_best_codec() -> str` (`"prores"` on mac, `"dnxhr"` on Windows).
- Produces (`settings.py`): `@dataclass Settings(preset="video", quality=1080, audio_format="wav", bin_path: list[str] | None = None, add_to_timeline=False, download_dir: str | None = None, filename_pattern="{title} [{id}]", check_updates_on_launch=True, ytdlp_channel="stable", best_codec: str | None = None, last_ytdlp_check: str | None = None)`; `load_settings(path: Path) -> Settings`; `save_settings(s: Settings, path: Path) -> None`.

- [ ] **Step 1: `git init`, add licence files.** NOTICE text: `Resolve Fetch\nCopyright 2026 <author name>\n\nThis product includes software developed by <author name> (https://github.com/<github-user>/resolve-fetch).\nIt uses yt-dlp (https://github.com/yt-dlp/yt-dlp), FFmpeg (https://ffmpeg.org) and Deno (https://deno.com), which are downloaded separately under their own licences.` THIRD_PARTY_NOTICES.md lists the three tools, their licences per Global Constraints, and links.
- [ ] **Step 2: Write failing tests**

```python
def test_platform_key_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32"); monkeypatch.setattr(platform, "machine", lambda: "AMD64")
    assert config.platform_key() == "win-x64"
def test_platform_key_mac_arm(monkeypatch):  # darwin + arm64 -> "mac-arm64"; darwin + x86_64 -> "mac-x64"
def test_platform_key_linux_raises(monkeypatch):  # pytest.raises(config.UnsupportedPlatform)
def test_app_data_dir_windows(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path)); ...
    assert config.app_data_dir() == tmp_path / "ResolveFetch"
def test_default_download_dir_mac(monkeypatch, tmp_path):  # == home / "Movies" / "Resolve Fetch"
def test_settings_defaults_when_missing(tmp_path):
    s = load_settings(tmp_path / "nope.json")
    assert (s.preset, s.quality, s.audio_format, s.add_to_timeline) == ("video", 1080, "wav", False)
def test_settings_roundtrip(tmp_path):  # save then load equals
def test_settings_corrupt_file_gives_defaults(tmp_path):  # file "{not json" -> Settings()
def test_settings_ignores_unknown_keys(tmp_path):  # {"preset":"audio","bogus":1} -> preset "audio"
```

- [ ] **Step 3: Run** `pytest tests/test_config.py tests/test_settings.py -v` → FAIL (import errors).
- [ ] **Step 4: Implement.** `save_settings` writes to `path.with_suffix(".tmp")` then `os.replace` (atomic); creates parent dirs.
- [ ] **Step 5: Run** same command → PASS. `ruff check .` → clean.
- [ ] **Step 6: Commit** `chore: scaffold repo, Apache-2.0 licence, config and settings`

---

### Task 2: Media info parsing

**Files:** Create `src/rf/rf_engine/media.py`; Test `tests/test_media.py`, fixtures `tests/fixtures/ytdlp_youtube.json`, `ytdlp_audio_only.json`, `ytdlp_live.json`, `ffprobe_vfr.json`, `ffprobe_cfr_h264.json` (trimmed real outputs).

**Interfaces:**
- Produces: `@dataclass(frozen=True) VideoInfo(id: str, extractor: str, title: str, uploader: str | None, upload_date: str | None, duration: float | None, webpage_url: str, thumbnail: str | None, heights: list[int], has_video: bool)`; `class LiveNotSupported(Exception)`; `parse_video_info(data: dict) -> VideoInfo`; `@dataclass(frozen=True) MediaProbe(vcodec: str | None, acodec: str | None, width: int | None, height: int | None, fps: float | None, is_cfr: bool, sample_rate: int | None, duration: float | None)`; `parse_ffprobe(data: dict) -> MediaProbe`; `STANDARD_RATES = (23.976, 24.0, 25.0, 29.97, 30.0, 50.0, 59.94, 60.0)`; `nearest_standard_rate(fps: float) -> float`.

- [ ] **Step 1: Write failing tests**

```python
def test_parse_youtube_info():
    i = parse_video_info(load("ytdlp_youtube.json"))
    assert i.extractor == "youtube" and i.heights == sorted(set(i.heights), reverse=True) and i.has_video
def test_audio_only_source_has_no_video():  # all formats vcodec "none" -> has_video False, heights []
def test_live_and_upcoming_rejected():
    for status in ("is_live", "is_upcoming"):
        with pytest.raises(LiveNotSupported): parse_video_info({**base, "live_status": status})
def test_ffprobe_vfr_detected():  # r_frame_rate "30/1", avg_frame_rate "2997/100" -> is_cfr False
def test_ffprobe_cfr_h264():  # vcodec "h264", acodec "aac", fps 29.97 (from "30000/1001"), is_cfr True, sample_rate 44100
def test_nearest_standard_rate():
    assert nearest_standard_rate(29.97002997) == 29.97 and nearest_standard_rate(24.5) == 24.0 and nearest_standard_rate(59.0) == 59.94
```

- [ ] **Step 2: Run** `pytest tests/test_media.py -v` → FAIL.
- [ ] **Step 3: Implement.** `extractor` = lowercased `extractor_key`. CFR rule: `abs(r_frame_rate - avg_frame_rate) <= 0.01`. `heights` from formats with `vcodec != "none"` and a numeric `height`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(engine): parse yt-dlp info and ffprobe output`

---

### Task 3: Time parsing and file names

**Files:** Create `src/rf/rf_engine/timecode.py`, `src/rf/rf_engine/filenames.py`; Test `tests/test_timecode.py`, `tests/test_filenames.py`

**Interfaces:**
- Consumes: `VideoInfo` (Task 2).
- Produces: `parse_time(text: str) -> float` (raises `ValueError`); `format_time(seconds: float) -> str` (`"hh:mm:ss"`); `validate_range(start: float, end: float, duration: float | None) -> str | None`; `timecode_to_frame(tc: str, fps: float, drop_frame: bool) -> int`; `render_name(pattern: str, info: VideoInfo, section: tuple[float, float] | None) -> str`; `sanitize(name: str, max_len: int = 120) -> str`; `unique_path(directory: Path, stem: str, ext: str) -> Path`.

- [ ] **Step 1: Write failing tests**

```python
def test_parse_time_forms():
    assert parse_time("90") == 90 and parse_time("1:30") == 90 and parse_time("01:02:03") == 3723 and parse_time("1:30.5") == 90.5
@pytest.mark.parametrize("bad", ["", "abc", "1:75", "-5", "1:2:3:4"])
def test_parse_time_rejects(bad): ...  # ValueError
def test_validate_range():
    assert validate_range(10, 5, 100) == "Out must be after In."
    assert validate_range(10, 200, 100) == "Out is past the end of the video (00:01:40)."
    assert validate_range(10, 20, 100) is None
def test_timecode_to_frame_ndf():  assert timecode_to_frame("01:00:00:00", 24, False) == 86400
def test_timecode_to_frame_df():   assert timecode_to_frame("00:01:00;02", 29.97, True) == 1800
def test_sanitize_strips_emoji_and_reserved():
    assert sanitize('My 🔥 video: "best" <1/2>?') == "My video best 1 2"
def test_sanitize_windows_reserved_name(): assert sanitize("CON") == "CON_"
def test_sanitize_trims_length_and_trailing_dots(): assert len(sanitize("a" * 300)) == 120 and not sanitize("x. ").endswith((".", " "))
def test_sanitize_keeps_accented_letters(): assert sanitize("Café Ñandú 東京") == "Café Ñandú 東京"
def test_render_name_with_section(info):
    assert render_name("{title} [{id}]", info, (90, 120)) == "Title [abc123] 00-01-30_00-02-00"
def test_unique_path(tmp_path):  # existing "x.mp4" -> "x (2).mp4", then "x (3).mp4"
```

- [ ] **Step 2: Run** `pytest tests/test_timecode.py tests/test_filenames.py -v` → FAIL.
- [ ] **Step 3: Implement.** `sanitize`: drop chars whose `unicodedata.category` is `So`, `Cs`, `Co`, `Cc`, `Cf`; replace chars in `<>:"/\|?*` with a space; collapse whitespace; strip trailing `.`/space; append `_` to Windows reserved names (`CON PRN AUX NUL COM1-9 LPT1-9`); empty result → `"download"`. Placeholders in `render_name`: `{title} {id} {uploader} {date}`; section appended as ` hh-mm-ss_hh-mm-ss`. Drop-frame uses the standard SMPTE 29.97/59.94 formula.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(engine): time parsing, timecode conversion, safe file names`

---

### Task 4: Presets and yt-dlp arguments

**Files:** Create `src/rf/rf_engine/presets.py`; Test `tests/test_presets.py`

**Interfaces:**
- Consumes: `VideoInfo` (Task 2), `ToolPaths` (Task 1).
- Produces: `class Preset(str, Enum): VIDEO="video"; BEST="best"; AUDIO="audio"`; `@dataclass(frozen=True) JobSpec(url: str, preset: Preset, quality: int, audio_format: str, section: tuple[float, float] | None, best_codec: str)`; `adjust_spec(spec: JobSpec, info: VideoInfo) -> tuple[JobSpec, list[str]]`; `format_selector(spec: JobSpec) -> str`; `ytdlp_info_args(url: str, tools: ToolPaths) -> list[str]`; `ytdlp_download_args(spec: JobSpec, out_template: str, tools: ToolPaths) -> list[str]`.

Notes copy (exact): `"YouTube has no H.264 above 1080p — switched to Best quality."`, `"This link has no video — downloading audio only."`

- [ ] **Step 1: Write failing tests**

```python
def test_video_above_1080_switches_to_best(info):
    spec, notes = adjust_spec(JobSpec(url, Preset.VIDEO, 2160, "wav", None, "dnxhr"), info)
    assert spec.preset is Preset.BEST and notes == ["YouTube has no H.264 above 1080p — switched to Best quality."]
def test_audio_only_source_falls_back_to_audio(audio_info):  # preset AUDIO + note "This link has no video — downloading audio only."
def test_format_selector_video():
    assert format_selector(spec(Preset.VIDEO, 720)) == "bv*[vcodec^=avc1][height<=720]+ba[acodec^=mp4a]/b[vcodec^=avc1][height<=720]/bv*[height<=720]+ba/b[height<=720]/b"
def test_format_selector_best_prefers_sdr():
    assert format_selector(spec(Preset.BEST, 2160)) == "bv*[height<=2160][dynamic_range=SDR]+ba/bv*[height<=2160]+ba/b"
def test_format_selector_audio(): assert format_selector(spec(Preset.AUDIO, 1080)) == "ba/b"
def test_download_args_core(tools):
    a = ytdlp_download_args(spec(Preset.VIDEO, 1080), "/out/x.%(ext)s", tools)
    assert a[0] == str(tools.ytdlp)
    for flag in ["--no-playlist", "--newline", "--no-mtime", "--windows-filenames"]: assert flag in a
    assert a[a.index("--ffmpeg-location") + 1] == str(tools.ffmpeg.parent)
    assert a[a.index("--js-runtimes") + 1] == f"deno:{tools.deno}"
    assert a[a.index("--merge-output-format") + 1] == "mp4" and a[-1] == spec.url
def test_section_args():
    a = ytdlp_download_args(spec_with_section((90, 120)), "x", tools)
    assert a[a.index("--download-sections") + 1] == "*90-120" and "--force-keyframes-at-cuts" in a
def test_progress_and_path_templates_present():  # "--progress-template" value starts "download:RFPROG "; "--print" "after_move:RFPATH %(filepath)s"
def test_args_keep_unicode_paths_as_single_items(tmp_path):
    out = str(tmp_path / "José Ñ" / "My clip.%(ext)s")
    assert out in ytdlp_download_args(spec(Preset.AUDIO, 1080), out, tools)
def test_info_args(): assert ytdlp_info_args(url, tools)[1:] == ["-J", "--no-playlist", "--js-runtimes", f"deno:{tools.deno}", url]
```

- [ ] **Step 2: Run** `pytest tests/test_presets.py -v` → FAIL.
- [ ] **Step 3: Implement.** Progress template value: `download:RFPROG %(progress.downloaded_bytes)s %(progress.total_bytes)s %(progress.total_bytes_estimate)s %(progress.eta)s`. `--merge-output-format`: `mp4` (VIDEO), `mkv` (BEST, converted later), omitted for AUDIO.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(engine): presets and yt-dlp argument building`

---

### Task 5: Conversion plan, ffmpeg arguments, size estimate

**Files:** Create `src/rf/rf_engine/convert.py`; Test `tests/test_convert.py`

**Interfaces:**
- Consumes: `JobSpec`, `Preset` (Task 4); `MediaProbe`, `nearest_standard_rate` (Task 2); `ToolPaths` (Task 1).
- Produces: `@dataclass(frozen=True) ConversionPlan(video: str | None, audio: str, fps: float | None, ext: str)` where `video ∈ {"copy","h264","prores","dnxhr",None}`, `audio ∈ {"copy","aac","pcm24","mp3"}`; `plan_conversion(spec: JobSpec, probe: MediaProbe) -> ConversionPlan | None` (None = file already final); `ffmpeg_args(plan: ConversionPlan, src: Path, dst: Path, tools: ToolPaths) -> list[str]`; `estimate_size_bytes(codec: str, width: int, height: int, fps: float, duration: float) -> int`; `ffprobe_args(path: Path, tools: ToolPaths) -> list[str]`.

- [ ] **Step 1: Write failing tests**

```python
def test_video_h264_aac48_cfr_needs_nothing(): assert plan_conversion(video_spec, probe(h264, aac, 30.0, cfr=True, sr=48000)) is None
def test_video_h264_cfr_aac44_resamples_audio_only():
    assert plan_conversion(video_spec, probe(h264, aac, 30.0, True, 44100)) == ConversionPlan("copy", "aac", None, "mp4")
def test_video_vfr_reencodes_to_standard_rate():
    assert plan_conversion(video_spec, probe(h264, aac, 29.96, False, 44100)) == ConversionPlan("h264", "aac", 29.97, "mp4")
def test_video_vp9_reencodes(): assert plan_conversion(video_spec, probe("vp9", "opus", 25.0, True, 48000)).video == "h264"
def test_best_mac_prores(): assert plan_conversion(best_spec("prores"), probe("av1", "opus", 60.0, True, 48000)) == ConversionPlan("prores", "pcm24", 60.0, "mov")
def test_best_win_dnxhr(): assert plan_conversion(best_spec("dnxhr"), p).video == "dnxhr"
def test_audio_wav(): assert plan_conversion(audio_spec("wav"), p) == ConversionPlan(None, "pcm24", None, "wav")
def test_audio_mp3(): assert plan_conversion(audio_spec("mp3"), p) == ConversionPlan(None, "mp3", None, "mp3")
def test_ffmpeg_args_h264():
    a = ffmpeg_args(ConversionPlan("h264", "aac", 29.97, "mp4"), src, dst, tools)
    assert_seq(a, ["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-r", "30000/1001", "-fps_mode", "cfr", "-c:a", "aac", "-b:a", "320k", "-ar", "48000"])
    assert a[-1] == str(dst) and "-progress" in a and "pipe:1" in a and "-y" in a
def test_ffmpeg_args_prores():  # "-c:v prores_ks -profile:v 2 -pix_fmt yuv422p10le" and "-c:a pcm_s24le"
def test_ffmpeg_args_dnxhr():   # "-c:v dnxhd -profile:v dnxhr_hq -pix_fmt yuv422p"
def test_ffmpeg_args_mp3():     # "-vn -c:a libmp3lame -b:a 320k -ar 48000"
def test_estimate_prores_1080p30_one_minute():
    assert estimate_size_bytes("prores", 1920, 1080, 30, 60) == 147_000_000 * 60 // 8
def test_estimate_scales_with_pixels_and_fps():
    assert estimate_size_bytes("dnxhr", 3840, 2160, 60, 60) == 145_000_000 * 4 * 2 * 60 // 8
```

- [ ] **Step 2: Run** `pytest tests/test_convert.py -v` → FAIL.
- [ ] **Step 3: Implement.** Rate strings: 23.976→`24000/1001`, 29.97→`30000/1001`, 59.94→`60000/1001`, others integer. Bitrate constants at 1080p30: ProRes 422 = 147 Mb/s, DNxHR HQ = 145 Mb/s; scale by `(w*h)/(1920*1080)` and `fps/30`. Best always converts (intermediate is the point). `ffprobe_args`: `-v error -print_format json -show_streams -show_format <path>`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(engine): Resolve-safe conversion planning and ffmpeg args`

---

### Task 6: Progress parsing and error mapping

**Files:** Create `src/rf/rf_engine/progress.py`, `src/rf/rf_engine/errors.py`; Test `tests/test_progress.py`, `tests/test_errors.py`

**Interfaces:**
- Produces: `@dataclass(frozen=True) Progress(phase: str, fraction: float | None, eta_s: int | None)`; `parse_ytdlp_line(line: str) -> Progress | None`; `parse_ytdlp_path(line: str) -> Path | None`; `parse_ffmpeg_line(line: str, duration: float | None) -> Progress | None`; `class ErrorKind(Enum)`: `UPDATE_NEEDED, BOT_CHECK, UNAVAILABLE, AGE_RESTRICTED, LOGIN_REQUIRED, NETWORK, DISK_FULL, UNSUPPORTED_URL, LIVE, TOOLS_MISSING, GENERIC`; `@dataclass(frozen=True) UserError(kind: ErrorKind, message: str)`; `map_error(output: str) -> UserError`; `MESSAGES: dict[ErrorKind, str]`.

`MESSAGES` (exact copy):
- UPDATE_NEEDED: "YouTube changed something — press Update yt-dlp and try again."
- BOT_CHECK: "The site asked to confirm you're not a bot. Press Update yt-dlp; if it keeps happening, browser sign-in support is coming in a later version."
- UNAVAILABLE: "This video is private, removed or unavailable."
- AGE_RESTRICTED: "Age-restricted (sign-in needed — coming in a later version)."
- LOGIN_REQUIRED: "This site needs you to be signed in — coming in a later version."
- NETWORK: "No internet connection, or the site didn't respond."
- DISK_FULL: "Not enough disk space in the download folder."
- UNSUPPORTED_URL: "That link isn't supported."
- LIVE: "Live streams and premieres aren't supported yet."
- TOOLS_MISSING: "Download tools are missing or broken — open Settings › Repair tools."
- GENERIC: "Download failed. Use Help › Copy diagnostics and report it."

- [ ] **Step 1: Write failing tests**

```python
def test_ytdlp_progress(): assert parse_ytdlp_line("RFPROG 500 1000 NA 12") == Progress("download", 0.5, 12)
def test_ytdlp_progress_uses_estimate(): assert parse_ytdlp_line("RFPROG 250 NA 1000 NA").fraction == 0.25
def test_ytdlp_other_line_ignored(): assert parse_ytdlp_line("[youtube] abc: Downloading") is None
def test_ytdlp_path(): assert parse_ytdlp_path("RFPATH C:\\x\\My clip.mp4") == Path("C:\\x\\My clip.mp4")
def test_ffmpeg_progress(): assert parse_ffmpeg_line("out_time_us=30000000", 60.0) == Progress("convert", 0.5, None)
def test_ffmpeg_progress_clamped(): assert parse_ffmpeg_line("out_time_us=90000000", 60.0).fraction == 1.0
@pytest.mark.parametrize("text,kind", [
  ("ERROR: [youtube] x: Sign in to confirm you’re not a bot", ErrorKind.BOT_CHECK),
  ("ERROR: [youtube] x: Sign in to confirm your age", ErrorKind.AGE_RESTRICTED),
  ("ERROR: [youtube] x: Private video", ErrorKind.UNAVAILABLE),
  ("ERROR: [youtube] x: Video unavailable", ErrorKind.UNAVAILABLE),
  ("ERROR: x: nsig extraction failed", ErrorKind.UPDATE_NEEDED),
  ("ERROR: unable to download video data: HTTP Error 403: Forbidden", ErrorKind.UPDATE_NEEDED),
  ("ERROR: [youtube] x: Requested format is not available", ErrorKind.UPDATE_NEEDED),
  ("ERROR: [instagram] x: login required", ErrorKind.LOGIN_REQUIRED),
  ("ERROR: Unable to download webpage: <urlopen error [Errno 11001] getaddrinfo failed>", ErrorKind.NETWORK),
  ("OSError: [Errno 28] No space left on device", ErrorKind.DISK_FULL),
  ("ERROR: Unsupported URL: https://example.com", ErrorKind.UNSUPPORTED_URL),
  ("something odd", ErrorKind.GENERIC)])
def test_map_error(text, kind): assert map_error(text) == UserError(kind, MESSAGES[kind])
```

- [ ] **Step 2: Run** `pytest tests/test_progress.py tests/test_errors.py -v` → FAIL.
- [ ] **Step 3: Implement.** Case-insensitive substring rules, checked in the parametrize order above (first match wins); also map `"cookies"` → LOGIN_REQUIRED, `"timed out"`/`"Name or service not known"` → NETWORK, `"Errno 28"`/`"No space left"` → DISK_FULL.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(engine): progress parsing and plain-language errors`

---

### Task 7: Non-blocking child processes

**Files:** Create `src/rf/rf_engine/process.py`; Test `tests/test_process.py`

**Interfaces:**
- Produces: `class ManagedProcess`: `__init__(self, args: list[str], cwd: Path | None = None)`, `start() -> None`, `read_lines() -> list[str]` (non-blocking; merged stdout+stderr, decoded UTF-8 with `errors="replace"`), `poll() -> int | None`, `cancel() -> None` (kills whole tree, waits ≤5 s), `output_tail(n: int = 200) -> str`. `ProcessFactory = Callable[[list[str], Path | None], ManagedProcess]`.

- [ ] **Step 1: Write failing tests** (use `sys.executable -c ...` as the child)

```python
def test_reads_lines_without_blocking():
    p = ManagedProcess([sys.executable, "-c", "import time;print('a',flush=True);time.sleep(0.3);print('b')"]); p.start()
    assert p.read_lines() in ([], ["a"])  # returns immediately
    wait_until(lambda: p.poll() is not None); lines = collect(p)
    assert lines == ["a", "b"] and p.poll() == 0
def test_cancel_kills_child_tree():
    # child spawns grandchild that writes its pid to a file and sleeps 60s; after cancel(), both pids are gone within 5s
def test_unicode_and_space_args_roundtrip(tmp_path):
    arg = str(tmp_path / "José Ñ 🔥" / "a b.txt")
    p = ManagedProcess([sys.executable, "-c", "import sys;print(sys.argv[1])", arg]); p.start(); ...
    assert collect(p) == [arg]
def test_output_tail_keeps_last_lines():  # child prints 500 lines -> output_tail(10) has the last 10
```

- [ ] **Step 2: Run** `pytest tests/test_process.py -v` → FAIL.
- [ ] **Step 3: Implement.** `subprocess.Popen(..., stdout=PIPE, stderr=STDOUT, stdin=DEVNULL, env with PYTHONIOENCODING=utf-8)`; reader thread → `queue.Queue`; `deque(maxlen=2000)` for tail. Windows: `creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP`, cancel via `taskkill /T /F /PID <pid>`. POSIX: `start_new_session=True`, cancel via `os.killpg(pid, SIGTERM)` then `SIGKILL` after 2 s.
- [ ] **Step 4: Run** → PASS (on the current OS; CI covers both).
- [ ] **Step 5: Commit** `feat(engine): non-blocking managed child processes`

---

### Task 8: Tools manager and update checks

**Files:** Create `src/rf/rf_engine/tools.py`, `src/rf/rf_engine/tools_manifest.json`, `src/rf/rf_engine/updates.py`; Test `tests/test_tools.py`, `tests/test_updates.py`

**Interfaces:**
- Consumes: `platform_key`, `tools_dir`, `ToolPaths` (Task 1); `ManagedProcess` (Task 7).
- Produces: `@dataclass(frozen=True) ToolSpec(name: str, version: str, url: str, sha256: str | None, sha256_url: str | None, archive: str, member: str, filename: str)` (`archive ∈ {"none","zip","tar.xz"}`); `load_manifest(platform_key: str) -> list[ToolSpec]`; `tool_paths(tools_dir: Path) -> ToolPaths`; `parse_sha256sums(text: str, filename: str) -> str | None`; `verify_sha256(path: Path, expected: str) -> bool`; `install_tool(spec: ToolSpec, tools_dir: Path, on_progress: Callable[[float], None], fetch: Callable = urlopen) -> None` (raises `ToolInstallError`); `check_tools(paths: ToolPaths, run: Callable[[list[str]], int] = run_quiet) -> dict[str, bool]`; `update_ytdlp_args(paths: ToolPaths, channel: str) -> list[str]`; (`updates.py`) `is_newer(latest_tag: str, current: str) -> bool`; `latest_release(repo: str, fetch=urlopen) -> tuple[str, str] | None` (tag, html_url); `should_check(last_iso: str | None, now: datetime) -> bool`.

- [ ] **Step 1: Fill `tools_manifest.json`.** For each of `win-x64`, `mac-arm64`, `mac-x64`: yt-dlp latest stable release asset (`yt-dlp.exe` / `yt-dlp_macos`) with `sha256_url` = that release's `SHA2-256SUMS`; Deno pinned release zip + SHA-256; ffmpeg+ffprobe from a pinned build (Windows: BtbN FFmpeg-Builds `win64-gpl` release; macOS: a pinned universal or per-arch static build that publishes checksums) + SHA-256. Record exact URLs and hashes looked up at implementation time. Every entry must have `sha256` or `sha256_url`.
- [ ] **Step 2: Write failing tests** (network faked with a `fetch` returning in-memory bytes)

```python
def test_manifest_has_all_tools_for_each_platform():
    for key in ("win-x64", "mac-arm64", "mac-x64"):
        assert {t.name for t in load_manifest(key)} == {"yt-dlp", "ffmpeg", "ffprobe", "deno"}
        assert all(t.sha256 or t.sha256_url for t in load_manifest(key))
def test_parse_sha256sums(): assert parse_sha256sums("abc123  yt-dlp.exe\ndef  yt-dlp_macos\n", "yt-dlp_macos") == "def"
def test_install_rejects_bad_checksum(tmp_path):
    with pytest.raises(ToolInstallError): install_tool(spec(sha256="0"*64), tmp_path, lambda f: None, fetch=fake(b"payload"))
    assert not any(tmp_path.iterdir())  # nothing left behind
def test_install_extracts_zip_member_and_marks_executable(tmp_path):  # member "deno" from zip -> tmp_path/"deno", os.access X_OK on POSIX
def test_install_reports_progress(tmp_path):  # on_progress called with increasing fractions ending at 1.0
def test_check_tools_flags_broken(): assert check_tools(paths, run=lambda a: 1 if "ffmpeg" in a[0] else 0)["ffmpeg"] is False
def test_update_args_channel(): assert update_ytdlp_args(paths, "nightly")[1:] == ["--update-to", "nightly"]
def test_is_newer(): assert is_newer("v0.2.0", "0.1.9") and not is_newer("v0.1.0", "0.1.0") and is_newer("0.10.0", "0.9.0")
def test_should_check_once_per_day(): assert should_check(None, now) and not should_check(now_minus(hours=3), now) and should_check(now_minus(hours=25), now)
def test_latest_release_handles_network_error(): assert latest_release("u/r", fetch=raising(URLError("x"))) is None
```

- [ ] **Step 3: Run** `pytest tests/test_tools.py tests/test_updates.py -v` → FAIL.
- [ ] **Step 4: Implement.** Download to `tools_dir/.tmp`, verify, extract, `os.replace` into place, `chmod 0o755`. On macOS, if `--version` fails after install, run `codesign --force -s - <file>` once and retry. `check_tools` uses `-version` for ffmpeg/ffprobe, `--version` for yt-dlp/deno, 15 s timeout. `latest_release` calls `https://api.github.com/repos/{repo}/releases/latest` with a 5 s timeout and a generic `User-Agent: ResolveFetch/<VERSION>`.
- [ ] **Step 5: Run** → PASS.
- [ ] **Step 6: Commit** `feat(engine): checksum-verified tools manager and update checks`

---

### Task 9: Job pipeline

**Files:** Create `src/rf/rf_engine/jobs.py`, `src/rf/rf_engine/uninstall.py`; Test `tests/test_jobs.py`, `tests/test_uninstall.py`

**Interfaces:**
- Consumes: everything from Tasks 1–8.
- Produces:
  - `class JobState(Enum)`: `QUEUED, FETCHING, DOWNLOADING, CONVERTING, IMPORT_READY, DONE, FAILED, CANCELLED`
  - `@dataclass Job(spec: JobSpec, info: VideoInfo | None = None, state: JobState = QUEUED, fraction: float = 0.0, message: str = "", output: Path | None = None, notes: list[str] = field(default_factory=list), error: UserError | None = None)`
  - `cache_key(spec: JobSpec, info: VideoInfo) -> str` = `f"{info.extractor}:{info.id}:{spec.preset.value}:{spec.quality}:{spec.audio_format}:{section or '-'}"`
  - `class DownloadIndex`: `load(path: Path) -> DownloadIndex` (classmethod), `lookup(key: str) -> Path | None` (None if file missing), `record(key: str, path: Path) -> None`, `save() -> None`
  - `has_free_space(directory: Path, required: int) -> bool` (requires `required * 1.1`)
  - `class JobRunner(tools: ToolPaths, download_dir: Path, index: DownloadIndex, filename_pattern: str, process_factory: ProcessFactory = ManagedProcess)`: `add(spec: JobSpec) -> Job`; `fetch_info(url: str) -> Job` (FETCHING-only job used by the Fetch button); `tick() -> list[Job]` (advances at most one running job; returns jobs whose state/fraction changed); `cancel_current() -> None`; `retry(job: Job) -> None`; `mark_imported(job: Job) -> None` (IMPORT_READY → DONE); `shutdown() -> None`; property `jobs: list[Job]`
  - (`uninstall.py`) `uninstall(remove_data: bool) -> list[Path]` (removes the Utility entry script and `app_lib_dir()`; with `remove_data` also `app_data_dir()`; returns removed paths)

State machine per job (one at a time): QUEUED → FETCHING (`yt-dlp -J`, skipped if `info` set) → `adjust_spec` (notes) → cache hit? IMPORT_READY : disk check (Best preset: `estimate_size_bytes`; others skip) → DOWNLOADING (into `download_dir/.partial/<uuid>/`) → ffprobe → `plan_conversion` → CONVERTING if plan → move to `unique_path(download_dir, render_name(...), ext)` → `index.record` → IMPORT_READY. Any non-zero exit → FAILED with `map_error(output_tail())`. `LiveNotSupported` → FAILED with `ErrorKind.LIVE`.

- [ ] **Step 1: Write failing tests** with a `FakeProcess` factory scripted per command (`-J` → info JSON; download → `RFPROG` lines + `RFPATH`, creates the file; ffprobe → probe JSON; ffmpeg → `out_time_us` lines, creates dst)

```python
def test_video_job_happy_path(tmp_path):
    r = runner(tmp_path); job = r.add(video_spec); run_until_settled(r)
    assert job.state is JobState.IMPORT_READY and job.output.parent == tmp_path and job.output.suffix == ".mp4"
    assert not (tmp_path / ".partial").exists() or not any((tmp_path / ".partial").iterdir())
def test_jobs_run_one_at_a_time(tmp_path):  # two jobs: second stays QUEUED while first DOWNLOADING
def test_progress_fraction_updates(tmp_path):  # fraction goes 0 -> 0.5 -> 1.0 during DOWNLOADING
def test_cache_hit_skips_download(tmp_path):  # index has key with existing file -> IMPORT_READY, no download process created
def test_cache_entry_with_missing_file_redownloads(tmp_path)
def test_failed_download_maps_error(tmp_path):  # fake exits 1 with "Private video" -> FAILED, error.kind UNAVAILABLE
def test_live_link_fails_cleanly(tmp_path):  # info live_status "is_live" -> FAILED, ErrorKind.LIVE
def test_cancel_marks_cancelled_and_cleans_partials(tmp_path)
def test_retry_requeues_failed_job(tmp_path)
def test_insufficient_space_fails_before_download(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "has_free_space", lambda d, n: False); job = r.add(best_spec); run_until_settled(r)
    assert job.state is JobState.FAILED and job.error.kind is ErrorKind.DISK_FULL and download_process_count() == 0
def test_shutdown_kills_running_process_and_cleans_partials(tmp_path):
    r.add(video_spec); advance_until(r, JobState.DOWNLOADING); r.shutdown()
    assert fake_process.cancelled and not any((tmp_path / ".partial").rglob("*"))
def test_notes_from_adjust_spec_are_kept(tmp_path):  # VIDEO 2160 -> job.notes contains the switch note
def test_mark_imported_sets_done(tmp_path)
def test_uninstall_removes_entry_and_app(tmp_path, monkeypatch):  # data kept unless remove_data=True
```

- [ ] **Step 2: Run** `pytest tests/test_jobs.py tests/test_uninstall.py -v` → FAIL.
- [ ] **Step 3: Implement** per the state machine above. `tick()` never blocks: it only drains `read_lines()` / `poll()` of the current process and starts the next step.
- [ ] **Step 4: Run** → PASS. Then `pytest -v` (whole suite) → PASS.
- [ ] **Step 5: Add opt-in live tests** `tests/live/test_live_downloads.py`, marked `@pytest.mark.live` and skipped unless `RF_LIVE=1` (excluded from CI): with real tools installed via `install_tool`, run `JobRunner` end-to-end on one stable public YouTube video for each preset (Video 720p, Best 1080p, Audio WAV, Audio MP3) and one 10-second time range; assert IMPORT_READY, expected extension, and `parse_ffprobe` of the output shows the planned codec, `is_cfr`, and 48000 Hz. Run `RF_LIVE=1 pytest tests/live -v` → PASS.
- [ ] **Step 6: Commit** `feat(engine): job pipeline with cache, disk check, cancel and shutdown`

---

### Task 10: Resolve adapter (bins, import, metadata, timeline)

**Files:** Create `src/rf/rf_resolve/__init__.py`, `bins.py`, `metadata.py`, `timeline.py`; `tests/fakes.py` (FakeFolder, FakeMediaPool, FakeMediaPoolItem, FakeTimeline, FakeTimelineItem, FakeProject mirroring only the API methods used); Test `tests/test_bins.py`, `tests/test_metadata.py`, `tests/test_timeline.py`

**Interfaces:**
- Consumes: `VideoInfo` (Task 2), `timecode_to_frame` (Task 3).
- Produces:
  - `@dataclass BinNode(name: str, path: tuple[str, ...], folder: object, children: list["BinNode"])`
  - `bin_tree(media_pool) -> BinNode` (via `GetRootFolder`, `GetSubFolderList`, `GetName`)
  - `find_bin(root: BinNode, path: Sequence[str]) -> BinNode | None`
  - `resolve_target_bin(media_pool, saved_path: Sequence[str] | None) -> tuple[BinNode, str | None]` (falls back to `GetCurrentFolder()` with notice `"Your saved bin wasn't found in this project — using the current bin."`)
  - `create_bin(media_pool, parent: BinNode, name: str) -> BinNode` (returns existing child of that name instead of duplicating)
  - `import_file(media_pool, folder, path: Path) -> object | None` (saves `GetCurrentFolder()`, `SetCurrentFolder(folder)`, `ImportMedia([str(path)])`, restores folder in `finally`)
  - `source_metadata(info: VideoInfo, downloaded: date) -> dict[str, str]`; `apply_metadata(item, md: dict[str, str]) -> bool`
  - `place_at_playhead(project, media_pool, item, duration_s: float, audio_only: bool) -> str | None` (None = placed; else user message)

Metadata (exact): `{"Description": info.title, "Comments": f"Source: {info.webpage_url} · {uploader} · uploaded {YYYY-MM-DD} · downloaded {YYYY-MM-DD}", "Keywords": uploader}`; missing uploader/date parts are omitted with their separators.

Placement: no current timeline → `"No timeline is open — the clip was imported to the bin only."`. `rec = timecode_to_frame(timeline.GetCurrentTimecode(), fps, drop)` from `timelineFrameRate` / `timelineDropFrameTimecode`; `length = ceil(duration_s * fps)`; choose lowest track index `i` where no item on video track `i` (skip when `audio_only`) and audio track `i` overlaps `[rec, rec+length)` using `GetStart()/GetEnd()`; if none, `AddTrack("video")`/`AddTrack("audio")` and use the new index; `AppendToTimeline([{"mediaPoolItem": item, "trackIndex": i, "recordFrame": rec, **({"mediaType": 2} if audio_only else {})}])`; empty result → `"Couldn't place the clip on the timeline — it's in the bin."`

- [ ] **Step 1: Write failing tests**

```python
def test_bin_tree_paths(): assert [c.path for c in bin_tree(pool).children] == [("Master", "Footage"), ("Master", "Downloads")]
def test_missing_saved_bin_falls_back_to_current():
    node, notice = resolve_target_bin(pool, ["Master", "Gone"])
    assert node.folder is pool.GetCurrentFolder() and notice == "Your saved bin wasn't found in this project — using the current bin."
def test_create_bin_reuses_existing_name(): assert create_bin(pool, root, "Footage").folder is footage_folder and pool.add_calls == 0
def test_import_restores_current_folder(): import_file(pool, downloads, p); assert pool.GetCurrentFolder() is footage and pool.imported == [(downloads, [str(p)])]
def test_import_restores_folder_even_on_error()
def test_source_metadata(): assert source_metadata(info, date(2026, 12, 18))["Comments"] == "Source: https://youtu.be/abc · Chan · uploaded 2026-01-02 · downloaded 2026-12-18"
def test_source_metadata_without_uploader(): assert "Source: https://x · downloaded 2026-12-18" == source_metadata(info_no_meta, d)["Comments"]
def test_place_at_playhead_first_free_track():
    # playhead 01:00:10:00 @24fps; V1/A1 occupied over that range, V2/A2 free -> append trackIndex 2, recordFrame 86640
def test_place_adds_track_when_all_busy()  # AddTrack called for video and audio; trackIndex == new count
def test_place_audio_only_ignores_video_tracks()  # mediaType 2, only audio tracks checked
def test_place_without_timeline_returns_message()
```

- [ ] **Step 2: Run** `pytest tests/test_bins.py tests/test_metadata.py tests/test_timeline.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Verify against real Resolve** (Resolve Studio running, via the Resolve MCP `run_script` or the Console): import a short local test file into a new bin `RF Test`, apply metadata, place at playhead on a test timeline; confirm in Resolve that `Description`/`Comments`/`Keywords` show in the clip's Metadata panel and the clip sits at the playhead on the expected track. Fix field names or `AppendToTimeline` usage if Resolve disagrees, update fakes and tests to match, then delete the test project items.
- [ ] **Step 6: Commit** `feat(resolve): bin picker, import, source metadata, place at playhead`

---

### Task 11: View-model (pure UI logic)

**Files:** Create `src/rf/rf_ui/__init__.py`, `src/rf/rf_ui/view_model.py`; Test `tests/test_view_model.py`

**Interfaces:**
- Consumes: `VideoInfo`, `Job`, `JobState`, `Preset`, `estimate_size_bytes`, `parse_time`, `validate_range`.
- Produces: `parse_urls(text: str) -> list[str]` (split on whitespace, keep `http(s)://` only, de-duplicate in order); `quality_options(infos: list[VideoInfo]) -> list[int]` (union of heights, descending; `[1080, 720, 480, 360]` when empty); `default_quality(options: list[int], saved: int) -> int` (largest ≤ saved, else smallest); `time_range_enabled(link_count: int) -> bool`; `TIME_RANGE_DISABLED_TOOLTIP = "Time range works with one link at a time."`; `status_line(jobs: list[Job]) -> str`; `size_hint(preset: Preset, codec: str, info: VideoInfo | None, quality: int) -> str | None`; `info_line(info: VideoInfo) -> str`.

- [ ] **Step 1: Write failing tests**

```python
def test_parse_urls(): assert parse_urls("https://a  https://b\nnot-a-url https://a") == ["https://a", "https://b"]
def test_quality_union(): assert quality_options([info(heights=[1080, 720]), info(heights=[2160, 720])]) == [2160, 1080, 720]
def test_default_quality(): assert default_quality([2160, 1440, 720], 1080) == 720 and default_quality([480, 360], 1080) == 480
def test_time_range_single_link_only(): assert time_range_enabled(1) and not time_range_enabled(2) and not time_range_enabled(0)
def test_status_line_downloading(): assert status_line([job(DOWNLOADING, 0.64), job(QUEUED)]) == "Downloading 1 of 2 · 64%"
def test_status_line_converting(): assert status_line([job(DONE), job(CONVERTING, 0.3)]) == "Converting 2 of 2 · 30%"
def test_status_line_idle(): assert status_line([]) == "Ready"
def test_status_line_all_done(): assert status_line([job(DONE), job(FAILED)]) == "Finished · 1 done, 1 failed"
def test_size_hint_best_only():
    assert size_hint(Preset.BEST, "prores", info(duration=600), 1080) == "About 11.0 GB after conversion"
    assert size_hint(Preset.VIDEO, "prores", info(duration=600), 1080) is None
def test_info_line(): assert info_line(info(uploader="Chan", duration=754, heights=[2160])) == "Chan · 12:34 · up to 2160p"
```

- [ ] **Step 2: Run** `pytest tests/test_view_model.py -v` → FAIL.
- [ ] **Step 3: Implement.** `size_hint` assumes 16:9 width from height and 30 fps; GB = bytes / 1e9, one decimal.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(ui): view-model for window logic`

---

### Task 12: UIManager window, settings dialog, entry script

**Files:** Create `src/Resolve Fetch.py`, `src/rf/rf_ui/main_window.py`, `src/rf/rf_ui/settings_dialog.py`, `src/rf/assets/placeholder.png`, `src/rf/assets/icon.png`, `docs/manual-test-checklist.md`; dev helper `scripts/dev_install.py` (copies entry script + `src/rf` to the installed layout)

**Interfaces:**
- Consumes: everything above.
- Produces: `main_window.run(resolve, fusion, bmd) -> None`; entry script inserts `app_lib_dir()` (fallback: a sibling `rf` folder for dev) into `sys.path`, imports `rf_ui.main_window`, calls `run(resolve, fusion, bmd)`; on import failure shows a UIManager message box: `"Resolve Fetch isn't installed correctly. Please run the installer again."`

Window (layout per spec 5.2, top to bottom): URL `LineEdit` + Fetch button; thumbnail (`Button` with `Icon`, flat) + title label + `info_line`; queue `Tree` (shown when >1 link); Preset `ComboBox` (Video (Resolve-ready) / Best quality / Audio); Quality `ComboBox`; Audio as `ComboBox` (WAV / MP3, enabled for Audio preset); collapsible Time range (`CheckBox` "Time range" + In/Out `LineEdit`s, disabled with `TIME_RANGE_DISABLED_TOOLTIP` when >1 link); size hint label; "Import to bin" `Tree` + refresh + "+ New Bin"; "Add to timeline at playhead" `CheckBox`; status label (`status_line`) + text progress bar + Cancel; footer: Settings, Update yt-dlp, Help (menu: Copy diagnostics, Open log folder, About) and Download (default button). Window title `APP_NAME`. Default widget styling only.

Behaviour:
- On open: load settings; `check_tools`; if any missing/broken, show a "Set up" state (one status line + progress) that runs `install_tool` for missing tools in a worker thread, then returns to the normal window. If `check_updates_on_launch` and `should_check`, run `yt-dlp` update in a worker thread and `latest_release`; show `"Update available"` link label only if newer.
- `UITimer` at 200 ms calls `runner.tick()`; for each job reaching IMPORT_READY: `import_file` → `apply_metadata` → optional `place_at_playhead` → `runner.mark_imported`. Errors and notes show in the status line and queue row.
- Bin tree refreshes on window activation and after import; selection saved to `settings.bin_path` (names path).
- Any setting change saves settings. Closing the window calls `runner.shutdown()` and exits the dispatcher loop.
- Settings dialog fields per spec 5.8 plus Uninstall… (confirm dialog with "Also remove downloaded tools and settings" checkbox → `uninstall(remove_data)`); About shows version, licence, credits and the disclaimer copy.
- Copy diagnostics: versions of add-on, Resolve (`resolve.GetVersionString()`), yt-dlp, ffmpeg, Deno, OS, plus last 200 log lines, to clipboard via `bmd.setclipboard` (or `fusion` equivalent).
- Logging: `logging` to `logs_dir()/resolve-fetch.log`, rotating 1 MB × 3.

- [ ] **Step 1: Write `docs/manual-test-checklist.md`** covering: fresh install with no tools (set-up flow), single YouTube link each preset, 4K Best quality (ProRes on Mac / DNxHR on Win, imports and plays), time range clip length correct, two links queue, playlist link downloads only the linked video with notice, bin picker + New Bin + saved-bin fallback after switching project, add to timeline at playhead, metadata visible, cancel mid-download (no leftover files), close window mid-download (no orphan processes in Task Manager / Activity Monitor), Update yt-dlp, Repair, Copy diagnostics, Uninstall, non-YouTube link (e.g. Vimeo) best-effort, live link message, Resolve never freezes during any of the above.
- [ ] **Step 2: Implement** window, dialog and entry script.
- [ ] **Step 3: Install with `python scripts/dev_install.py`**, open Resolve Studio, run Workspace › Scripts › Resolve Fetch. Expected: window opens with Resolve's native styling and default values from Global Constraints.
- [ ] **Step 4: Run the manual checklist** on this machine (Windows). Record results in the checklist file; fix failures; re-run `pytest -v` → PASS.
- [ ] **Step 5: Commit** `feat(ui): native UIManager window, settings, entry script`

---

### Task 13: Windows installer

**Files:** Create `installer/windows/ResolveFetch.iss`

**Interfaces:** Consumes the installed layout (entry script → Utility, `src/rf` → `{localappdata}\ResolveFetch\app`).

Installer settings: `AppId` fixed GUID (generate once, never change), `AppName=Resolve Fetch`, `AppVersion` from `VERSION`, `PrivilegesRequired=lowest`, `DefaultDirName={localappdata}\ResolveFetch\app`, `DisableDirPage=yes`, `UninstallDisplayIcon` = assets icon, license page shows `LICENSE`. `[Files]`: `src\Resolve Fetch.py` → `{userappdata}\Blackmagic Design\DaVinci Resolve\Support\Fusion\Scripts\Utility`; `src\rf\*` → `{app}` recursive; `LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md` → `{app}`. Final page text: `"Open DaVinci Resolve Studio and choose Workspace › Scripts › Resolve Fetch."` Uninstaller removes both locations and asks `"Also remove downloaded tools and settings?"` (deletes `{localappdata}\ResolveFetch` on yes).

- [ ] **Step 1: Write the `.iss`.**
- [ ] **Step 2: Build** `iscc installer\windows\ResolveFetch.iss` → `ResolveFetch-Setup-0.1.0.exe`, no errors.
- [ ] **Step 3: Verify** on this machine: run installer (expect SmartScreen "More info › Run anyway" since unsigned), no admin prompt, files in both locations, menu item appears after restarting Resolve, first-run set-up downloads tools; uninstall removes everything (and data on "yes").
- [ ] **Step 4: Commit** `build: Windows installer (unsigned)`

---

### Task 14: macOS signed package, CI and release workflows

**Files:** Create `installer/macos/build_pkg.sh`, `installer/macos/distribution.xml`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`

**Interfaces:** Consumes the installed layout (entry script → `~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility`, `src/rf` → `~/Library/Application Support/ResolveFetch/app`).

macOS package: two component packages via `pkgbuild` (`--install-location "Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility"` and `"Library/Application Support/ResolveFetch/app"`, identifiers `io.github.<github-user>.resolvefetch.script` / `.app`), combined with `productbuild --distribution distribution.xml` where `<domains enable_localSystem="false" enable_currentUserHome="true"/>` (installs into the user's home, no admin). Then `productsign --sign "Developer ID Installer: <author name> (<TEAMID>)"`, `xcrun notarytool submit --wait --key ... --key-id ... --issuer ...`, `xcrun stapler staple`. `build_pkg.sh` skips signing/notarisation when the signing env vars are absent (local unsigned builds).

CI (`ci.yml`, on push/PR): matrix `windows-latest`, `macos-latest`; Python 3.14; `pip install pytest ruff`; `ruff check .`; `pytest -v`.

Release (`release.yml`, on tag `v*`): job `windows` builds the Inno installer (install Inno Setup via `choco install innosetup`); job `macos` imports the Developer ID Installer cert into a temp keychain from secrets, runs `build_pkg.sh`, notarises and staples; job `zip` builds `ResolveFetch-manual-<ver>.zip` (entry script + `rf/` + licence files + a short `INSTALL.txt` for manual copy); all three attached to a GitHub Release. Secrets: `MACOS_INSTALLER_CERT_P12_BASE64`, `MACOS_INSTALLER_CERT_PASSWORD`, `APPLE_API_KEY_P8_BASE64`, `APPLE_API_KEY_ID`, `APPLE_API_ISSUER_ID`, `APPLE_TEAM_ID`. No Windows signing step (decided: unsigned v1); leave a commented placeholder step for later.

- [ ] **Step 1: Write `build_pkg.sh` + `distribution.xml`.** Run locally on a Mac without signing vars → unsigned `ResolveFetch-0.1.0.pkg` builds; `pkgutil --payload-files` lists both destinations.
- [ ] **Step 2: Write `ci.yml`;** push branch → both matrix jobs green.
- [ ] **Step 3: Write `release.yml`.** Author adds the six secrets in GitHub › Settings › Secrets. Push a test tag `v0.1.0-rc1` → release has the `.exe`, notarised `.pkg`, and manual zip. `spctl -a -vv -t install ResolveFetch-0.1.0-rc1.pkg` on a Mac → `accepted, source=Notarized Developer ID`.
- [ ] **Step 4: Verify on a clean Mac** (Apple Silicon; Intel if available): double-click installs with no Gatekeeper prompt and no admin password; run the manual checklist's install, set-up, Best quality (ProRes) and uninstall items; downloaded tools run without Gatekeeper prompts.
- [ ] **Step 5: Commit** `build: signed and notarised macOS pkg, CI and release workflows`

---

### Task 15: README and release readiness

**Files:** Modify `README.md`; Create `CONTRIBUTING.md` (short: run tests, engine/adapter/UI rule), `docs/screenshots/` (window on Windows and macOS)

README sections: what it does (one paragraph + screenshot); features list (presets, quality, time range, bin picker, add at playhead, source metadata, self-updating yt-dlp); requirements (Resolve **Studio** 21.1+, Windows 10/11 x64 or macOS; free Resolve not supported and why in one sentence); install (Mac: double-click `.pkg`; Windows: run `.exe`, SmartScreen "More info › Run anyway" with screenshot; manual zip fallback paths); first run; troubleshooting (Update yt-dlp, Repair tools, Copy diagnostics, the `MESSAGES` list); uninstall; credits (yt-dlp, FFmpeg, Deno with licences — link `THIRD_PARTY_NOTICES.md`); licence (Apache-2.0; NOTICE must be kept by redistributors); disclaimer copy verbatim.

- [ ] **Step 1: Write README + CONTRIBUTING; add screenshots** from Task 12/14 runs.
- [ ] **Step 2: Check** every placeholder is still only in `config.py`, `NOTICE`, installer IDs and README: `rg "<author name>|<github-user>"` lists only those files.
- [ ] **Step 3: Full verification:** `ruff check .` clean, `pytest -v` all PASS, manual checklist fully green on Windows and macOS.
- [ ] **Step 4: Commit** `docs: README, credits, install and troubleshooting`
