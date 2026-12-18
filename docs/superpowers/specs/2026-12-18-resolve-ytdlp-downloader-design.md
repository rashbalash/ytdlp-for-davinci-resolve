# yt-dlp Downloader for DaVinci Resolve — Design

Date: 2026-12-18 · Status: draft for approval · Working name: **TBD** (placeholder "Resolve Fetch" below)

## 1. Intent

A free, public, open-source add-on for **DaVinci Resolve Studio** that downloads online video/audio
with [yt-dlp](https://github.com/yt-dlp/yt-dlp) and drops it straight into the Media Pool, already in
a format Resolve edits well. It should feel like a built-in Resolve panel, install without a
terminal, and keep working when YouTube changes.

It is not built around one person's workflow: defaults must be neutral and sensible for any Resolve
user, and the add-on remembers each user's last choices so it adapts to them over time.

The author wants credit when others reuse the code, and gives yt-dlp (and the other tools) credit in
turn.

### Who installs it

| User | What they need most |
|---|---|
| Commentary / essay / reaction YouTubers (largest group) | Fast short clips (time range), source + credit tracking for fair use |
| Podcast, music and SFX editors | Audio only; WAV by default, MP3 available |
| Editors re-pulling their own or a client's uploads | Highest quality (4K), smooth timeline playback |
| Educators, documentary makers | Organised bins, source metadata; playlists and captions later |
| Beginners following tutorials | One-click install, safe defaults, plain-language errors |

### What all of them need

1. It never silently breaks — yt-dlp stays updated and errors are explained.
2. Every file imports and plays cleanly (no WebM/VP9/AV1/Opus surprises, constant frame rate).
3. Resolve never freezes while downloading.
4. The Media Pool stays tidy — the clip lands in the bin they chose.

### Success looks like

- Install in under two minutes with no terminal and no manual dependency steps.
- Link → clip in the chosen bin in three clicks (paste, Fetch, Download) with defaults.
- When YouTube breaks yt-dlp, the in-app "Update yt-dlp" button fixes it.
- It visually passes as part of Resolve.

## 2. Goals, non-goals, anti-goals

**Goals (v1)**
- Native-looking window under Workspace › Scripts, Resolve Studio, Windows + macOS.
- Paste one or more links; preview title, channel, duration, thumbnail, max resolution.
- Presets: Video (Resolve-ready), Best quality, Audio (WAV / MP3); quality picker.
- Optional in/out time range.
- Bin picker over the full Media Pool tree, plus "New Bin".
- Optional "Add to timeline at playhead".
- Progress, cancel, retry; sequential queue for multiple links.
- Source metadata written into the clip.
- Managed dependencies (yt-dlp, ffmpeg/ffprobe, Deno) with update + repair.
- Apache-2.0 licence with NOTICE; clear third-party credits.

**Later (not v1)**: playlist/channel picker with checkboxes; captions imported as a Resolve
subtitle track; cookies-from-browser for age-restricted / bot-checked videos; download history
panel; Linux; a companion for free Resolve users (reusing the same engine).

**Non-goals**: free Resolve support in v1; searching YouTube or stock sites inside the panel;
transcription; DRM'd or paywalled content; Premiere/other NLEs.

**Anti-goals** (failure even if it "works")
- Swallowed errors or a frozen Resolve UI.
- Files that fail to import or drift out of sync.
- A custom neon/glass theme that looks foreign inside Resolve.
- Install steps that need a terminal, admin shell, or copying system files.
- Shipping GPL binaries inside the repo.

## 3. Constraints and facts the design rests on

- **In-app windows need Studio.** Since Resolve 19.1 script windows (UIManager) are Studio-only;
  21.1 states "Advanced scripting now requires DaVinci Resolve Studio".
- **Built-in Python.** Resolve 21.1+ ships Python 3.14 (`ResolvePython`); scripts launched from
  Workspace › Scripts get `resolve`, `fusion`, `bmd` as globals. `pip` is not available, so the add-on
  must be **pure standard library** (no third-party Python packages).
- **Script folders** (Utility = shown on every page):
  - Windows: `%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\Fusion\Scripts\Utility`
  - macOS: `~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility`
- **UI toolkit** is Fusion UIManager (Qt-backed): windows, layouts, combo boxes, tree, line edits,
  check boxes, buttons with icons, `UITimer`. Its widgets take on Resolve's own theme.
- **yt-dlp needs** a JavaScript runtime for full YouTube support (Deno is the default-enabled one)
  and ffmpeg/ffprobe for merging and conversion. YouTube changes often; frequent yt-dlp updates are
  essential.
- **Resolve import pitfalls**: WebM with VP9/AV1/Opus won't import; YouTube offers >1080p only as
  VP9/AV1; variable frame rate causes drift; emoji / unusual characters in file names fail on Windows.
- **Licences**: yt-dlp source is Unlicense, but its standalone executables are GPLv3+; ffmpeg builds
  with libx264 are GPL; Deno is MIT. Downloading these at install/first run (not committing them)
  avoids redistribution obligations in the repo.
- **Minimum Resolve version (my call):** Studio **21.1**, because the built-in Python removes the
  "install Python" step. Studio 19.1–21.0 is best-effort: works if the user has 64-bit Python ≥3.10
  installed; README says so.

## 4. Approaches considered

| | A. Python script with Resolve's UIManager **(chosen)** | B. Workflow Integration plugin (Electron/HTML) |
|---|---|---|
| Look | Native for free — same widgets and theme as Resolve | Must imitate Resolve in CSS; drifts when Resolve restyles |
| Install | Copy one folder into Scripts; runs on Resolve's Python | Needs manual copy of `WorkflowIntegration.node` from an admin shell (main complaint about competitors) |
| UI richness | Plain: combos, tree, small thumbnail, text progress bar | Anything a web page can do |
| Docking | Floating window | Floating window |

Chosen: **A**, because "looks like part of the app" and "easy to install" are the top
requirements. A considered-and-dropped option: an external desktop app (serves free users but
sticks out and needs a bridge script each session).

**Architecture rule:** the download/convert engine is a separate module with no Resolve or UI
imports, so a later free-Resolve companion or CLI can reuse it.

## 5. Design

### 5.1 Repository layout

```
/LICENSE                 Apache-2.0
/NOTICE                  Credit line that redistributors must keep
/THIRD_PARTY_NOTICES.md  yt-dlp, FFmpeg, Deno licences and links
/README.md               What it is, screenshots, install, credits, disclaimer
/src/ResolveFetch/       Goes into Scripts/Utility
    Resolve Fetch.py     Entry point (menu item name = file name)
    rf_engine/           Pure stdlib: yt-dlp wrapper, presets, ffmpeg, tools manager
    rf_resolve/          Media Pool / timeline adapter (only place that touches `resolve`)
    rf_ui/               UIManager window, settings dialog
    assets/              Icons, placeholder thumbnail
/installer/              Windows installer + macOS installer sources
/tests/                  Engine tests (run with normal Python, no Resolve)
/docs/
```

Exact module split inside `src/` is left to the builder; the engine/adapter/UI separation is not.

### 5.2 The window

```
┌ Resolve Fetch ──────────────────────────────────────┐
│ URL(s)  [ paste one or more links…        ] [Fetch] │
│ ┌─────┐ Title of video                              │
│ │thumb│ Channel · 12:34 · up to 2160p               │
│ └─────┘                                             │
│ Preset  [ Video (Resolve-ready) ▾ ]                 │
│ Quality [ 1080p ▾ ]   Audio as [ WAV ▾ ]            │
│ ▸ Time range   In [00:00:00]  Out [00:00:00]        │
│ Import to bin                                       │
│   ▾ Master                                          │
│     ▸ Footage                                       │
│     ● Downloads   ← selected           [+ New Bin]  │
│ ☐ Add to timeline at playhead                       │
│ ─────────────────────────────────────────────────── │
│ Downloading 1 of 2 · 64%  ███████▒▒▒▒   [Cancel]    │
│ ⚙ Settings · Update yt-dlp · Help    [ Download ]   │
└─────────────────────────────────────────────────────┘
```

- Uses only UIManager widgets with default styling — no custom colours or fonts — so it inherits
  Resolve's look. Spacing and label style should mirror Resolve's own Inspector panels.
- Multiple links: one per line or space-separated; each becomes a queue row showing its title and
  status. Downloads run one at a time.
- **Batch settings (my call):** preset, quality, bin and timeline option are shared by the whole
  batch. Quality is applied per video as "best up to X" (the combo lists the heights offered by any
  video in the batch). The preview area shows the single video's details when there is one link, and
  the queue list when there are several. Time range is only available with a single link; with
  several it is disabled with a tooltip explaining why.
- Fetch reads metadata only (`yt-dlp -J`), so the quality list shows what the video really offers.
- A playlist link in v1 downloads only the linked video (`--no-playlist`) and says so in the status
  line.
- Thumbnail: fetched to a temp file and shown as a button icon (small). If not displayable, a
  placeholder icon is shown — never an error.
- Time range is collapsed by default. Accepts `ss`, `mm:ss`, `hh:mm:ss`; validated against duration.

### 5.3 Defaults (neutral, all remembered per user after first change)

| Setting | Default |
|---|---|
| Preset | Video (Resolve-ready) |
| Quality | Best available up to 1080p |
| Audio format (Audio preset) | WAV |
| Bin | Media Pool's current bin |
| Time range | Off (collapsed) |
| Add to timeline | Off |
| Download folder | Per-user default folder (see 5.7), changeable in Settings |
| File name | `{title} [{id}]` sanitised (5.6) |
| Check yt-dlp updates on launch | On (at most once per day) |

### 5.4 Presets and conversion

All outputs: constant frame rate, audio 48 kHz, file types Resolve imports on both platforms.

| Preset | Selection | Output |
|---|---|---|
| **Video (Resolve-ready)** | Best H.264 (`avc1`) + AAC at or below chosen height | `.mp4` H.264/AAC. Remux only when the source is already H.264 + AAC at constant frame rate; otherwise re-encode H.264 (high quality CRF ~18) at the nearest standard constant rate |
| **Best quality** | `bestvideo+bestaudio` at or below chosen height (up to 2160p+) | Edit-friendly intermediate `.mov`: **ProRes 422** on macOS, **DNxHR HQ** on Windows; PCM 24-bit audio. UI shows an estimated size before download |
| **Audio — WAV** | `bestaudio` | `.wav` PCM 24-bit 48 kHz |
| **Audio — MP3** | `bestaudio` | `.mp3` 320 kbps |

- Quality list: heights the video actually offers (e.g. 2160/1440/1080/720/480/360). Choosing above
  1080p with the Video preset switches the preset to Best quality and says why (YouTube has no H.264
  above 1080p).
- **HDR (my call):** prefer the SDR stream when a video offers both, since the intermediates are
  not set up to carry HDR. Keeping HDR is a possible later option.
- **Other sites (my call):** YouTube is the primary, tested target. Any other site yt-dlp supports is
  best-effort and said so in the README. The engine never assumes YouTube: if a source has no
  H.264, Video preset re-encodes to H.264; a single combined file is used as-is then
  checked/converted; an audio-only source with a video preset falls back to the Audio preset and
  says so. Sites that need login show "This site needs you to be signed in — coming in a later
  version". The "already downloaded" key is site + video ID + preset + quality + range.
- Time range uses yt-dlp `--download-sections` with `--force-keyframes-at-cuts` so cuts land
  where asked.
- Frame-rate check uses ffprobe after download; conversion decisions are made by the engine, not
  the UI.

### 5.5 Getting media into Resolve

- **Bin picker**: built from `MediaPool.GetRootFolder()` and `GetSubFolderList()` recursively,
  refreshed each time the window gains focus or the user presses refresh. "New Bin" creates a
  sub-bin under the selected one via `AddSubFolder` (checking for an existing name first).
- **Import**: remember the user's current folder, `SetCurrentFolder(target)`, `ImportMedia([path])`,
  then restore the previous current folder so the user's Media Pool view doesn't jump.
- **Add to timeline at playhead** (optional): if a timeline is open, place the clip at the current
  playhead on the first video/audio track that is free for the clip's length; if none is free, add
  a new track. Audio preset places on audio tracks only. If no timeline is open, import only and say
  so.
- **Source metadata** on the imported clip (exact Resolve metadata field names verified by the
  builder): Description = video title; Comments = `Source: <url> · <uploader> · uploaded <date> ·
  downloaded <date>`; Keywords include the uploader. This is the credit trail for fair-use work.
- **Already downloaded**: if the same video + preset + quality + range exists in the download folder,
  reuse the file and just import it again.
- All Resolve calls happen on the UI thread inside timer callbacks; nothing long-running happens
  there.

### 5.6 Engine behaviour

- yt-dlp, ffmpeg and ffprobe run as **child processes**. The UI polls their output with a
  `UITimer` (yt-dlp `--newline` + `--progress-template`), so Resolve never blocks.
- Cancel kills the whole process tree and deletes partial files.
- File names: yt-dlp `--windows-filenames` plus our own pass that strips emoji/control characters
  and trims length; unique suffix on collision. Applied on macOS too, so projects move cleanly
  between machines.
- Errors are never swallowed. Common yt-dlp failures are mapped to plain language with a next step:
  "YouTube changed something — press Update yt-dlp", "Video is private / removed",
  "Age-restricted (sign-in needed — coming in a later version)", "No internet", "Not enough disk
  space". Full output goes to a log file; Help › Copy diagnostics copies versions + last log for bug
  reports.

### 5.7 Dependencies, install, updates

**Tool storage**: per-user app-data folder, not the Scripts folder:
Windows `%LOCALAPPDATA%\ResolveFetch\`, macOS `~/Library/Application Support/ResolveFetch/`
(`bin/`, `logs/`, `settings.json`, default `Downloads/`).

**Tools**: yt-dlp standalone executable (stable channel), ffmpeg + ffprobe, Deno — each for the
right OS/CPU (Windows x64, macOS Apple Silicon and Intel). Downloaded from official/reputable
release sources, **checksum-verified**, never committed to the repo. Exact download sources are the
builder's call, but each must publish checksums or be pinned with a SHA-256 in our manifest.

**First run / repair**: on launch, a quick self-check confirms each tool exists and runs
(`--version`). Missing or broken → a "Set up" panel inside the window downloads them with progress.
The same code powers Settings › Repair.

**Updates**:
- yt-dlp: on launch (once/day, in the background) check for a new release and update with
  `yt-dlp -U`; also a manual "Update yt-dlp" button. Option in Settings for the nightly channel.
- ffmpeg/Deno: updated only when our manifest pins a newer version (shipped with add-on updates).
- Add-on itself: on launch checks the GitHub Releases API; if newer, shows a quiet "Update
  available" link to the release page. No silent self-replacement in v1.

**Installer**: a small installer per OS that only copies `src/ResolveFetch` into the user's
Scripts/Utility folder (no admin rights needed) and tells the user to open Workspace › Scripts ›
Resolve Fetch. Tools are fetched by first run (above), so the installer stays tiny and install and
repair share one path.
- Windows: a single `.exe` installer (Inno Setup or similar) with uninstaller.
- macOS: a `.pkg` installing to the current user's folder.
- Manual install (copy the folder) documented in README as a fallback.
- Uninstall removes the script folder and optionally the app-data folder.

**Code signing (decided):**
- **macOS: signed and notarised** using the author's existing Apple Developer Program membership.
  The `.pkg` is signed with a Developer ID Installer certificate, notarised with `notarytool`, and
  stapled, so it installs with a normal double-click. Done in a release CI job on a macOS runner;
  certificate and App Store Connect API key are stored as GitHub Actions secrets, never in the repo.
  Tools downloaded at first run by the add-on itself do not need our signature; the builder confirms
  they run without Gatekeeper prompts on a clean Mac.
- **Windows: unsigned.** README has short illustrated steps for the SmartScreen "More info › Run
  anyway" prompt, plus the manual-copy fallback. Signing stays easy to add later (optional CI step).

### 5.8 Settings dialog

Download folder · file-name pattern · check yt-dlp updates on launch · yt-dlp channel (stable /
nightly) · Best-quality intermediate (ProRes / DNxHR, defaulting by OS) · Repair tools · Open log
folder · About (version, licence, credits to yt-dlp, FFmpeg, Deno).

### 5.9 Licence, credit and disclaimers

- `LICENSE`: Apache-2.0. `NOTICE`: "Resolve Fetch — Copyright 2026 <author name>. Uses yt-dlp
  (https://github.com/yt-dlp/yt-dlp)…". Apache-2.0 §4(d) requires redistributors to keep the NOTICE
  text — this is the "give me credit" mechanism.
- `THIRD_PARTY_NOTICES.md` and the About box credit yt-dlp (Unlicense; executables GPLv3+), FFmpeg
  (LGPL/GPL depending on build), Deno (MIT), with links.
- README + About: "Not affiliated with Blackmagic Design or YouTube. Only download content you own
  or have permission to use; respect copyright and the platform's terms."
- Product name avoids leading with trademarks ("DaVinci", "YouTube"); descriptive use like
  "for DaVinci Resolve" is fine.

### 5.10 Testing

- Engine: unit tests with standard Python + pytest (dev-only dependency), subprocess calls faked;
  covers preset → yt-dlp/ffmpeg argument building, progress parsing, file-name sanitising, error
  mapping, already-downloaded detection, tools manifest/checksum logic.
- A small set of live integration tests (opt-in, not in CI) against stable public test videos.
- Resolve adapter + UI: manual test checklist run in Resolve Studio 21.x on Windows and macOS (bin
  picker, new bin, import, add-at-playhead, metadata, cancel, first-run setup, repair, update).
- CI (GitHub Actions): lint + engine tests on Windows and macOS runners.

## 6. Decided by the author

- Studio-first; free Resolve not supported in v1.
- Native Python script using Resolve's UIManager (approach A).
- Apache-2.0 licence.
- Defaults are neutral, not tuned to the author's own workflow.
- Window layout and defaults as sketched in 5.2–5.3.
- macOS installer signed and notarised (author has Apple Developer Program); Windows installer
  unsigned in v1.

## 7. My calls (author may override)

- Minimum version Studio 21.1; 19.1–21.0 best-effort with user-installed Python.
- Windows + macOS in v1; Linux later.
- Best-quality intermediates ProRes (macOS) / DNxHR HQ (Windows); WAV 24-bit 48 kHz; MP3 320 kbps.
- Tools fetched at first run into per-user app data, not bundled in the installer.
- Add-on self-update is a notice + link, not automatic.
- Sequential queue; playlists only download the linked video in v1.
- Content-rights disclaimer in README and About.
- Batch settings shared across links; time range single-link only (5.2).
- Prefer SDR over HDR streams (5.4).
- YouTube primary; other yt-dlp sites best-effort with generic fallbacks (5.4).

## 8. Left to the builder

- Internal module structure within the engine / adapter / UI split.
- Exact ffmpeg encoder settings within the quality targets above.
- Exact tool download sources (subject to checksum rule).
- Exact Resolve metadata field names and timeline-placement API calls.
- Installer tooling.

## 9. Open before first public release (not before planning)

Plan and build with placeholders ("Resolve Fetch", `<author name>`, `<github-user>`), kept in one
config place so they are a one-line change:
- Product name (avoid leading with "DaVinci" / "YouTube"). It sets the menu item, app-data folder
  and installer IDs, so it must be final before v1 ships.
- Copyright holder name for NOTICE.
- GitHub owner/repo for the update check and release links.
