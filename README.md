# YT-DLP Downloader for DaVinci Resolve

[![CI](https://github.com/rashbalash/ytdlp-for-davinci-resolve/actions/workflows/ci.yml/badge.svg)](https://github.com/rashbalash/ytdlp-for-davinci-resolve/actions/workflows/ci.yml)

**Download YouTube and other sites straight into DaVinci Resolve's Media Pool using yt-dlp.** A free, open-source add-on for DaVinci Resolve Studio on Windows and macOS: paste a link, pick a bin, and get an edit-ready clip, sound effect or music track in three clicks.

<!-- TODO(owner): add docs/screenshots/window-windows.png and window-macos.png (see docs/screenshots/README.md), then replace this comment with:
![YT-DLP Downloader window in DaVinci Resolve Studio](docs/screenshots/window-windows.png)
-->

## What it does

YT-DLP Downloader adds a native-looking window to **Workspace › Scripts**. It fetches a video's details with [yt-dlp](https://github.com/yt-dlp/yt-dlp), downloads it, converts it to something Resolve edits smoothly, and imports it into the Media Pool bin you choose, with the source recorded in the clip's metadata. Resolve never freezes while it works.

## Features

- **Presets:** Video (Resolve-ready, H.264/AAC `.mp4`), Best quality (ProRes 422 on macOS, DNxHR HQ on Windows, up to 4K), Audio as WAV (24-bit, 48 kHz) or MP3 (320 kbps).
- **Quality picker** that lists only the heights the video really offers.
- **Time range:** download just the part you need (`ss`, `mm:ss` or `hh:mm:ss`).
- **Bin picker** over your whole Media Pool tree, with New Bin.
- **Add to timeline at playhead** (optional).
- **Source metadata** written into the clip (title, URL, uploader, dates) as a credit trail.
- **Queue:** paste several links; they download one after another, with progress and Cancel.
- **Self-updating yt-dlp:** checked once a day, plus an "Update yt-dlp" button for when a site changes.
- **Plain-language errors** and one-click Help › Copy diagnostics for bug reports.

YouTube is the primary, tested target. Other sites supported by yt-dlp are best-effort.

## Why this one?

- Looks like part of Resolve: it uses Resolve's own UI widgets and theme.
- Resolve-safe output: constant frame rate, 48 kHz audio, no WebM/VP9/AV1/Opus surprises, and ProRes/DNxHR for 4K.
- Time-range clips, so you only download what you need.
- Import into any bin, not just the current one.
- Source and credit metadata on every clip.
- yt-dlp keeps itself up to date.
- One-click installers: no terminal, no administrator rights.

## Requirements

- **DaVinci Resolve Studio 21.1 or newer** (uses Resolve's built-in Python 3.14). Studio 19.1-21.0 is best-effort and needs 64-bit Python 3.10+ installed.
- **Windows 10/11 (x64)** or **macOS** (Apple Silicon or Intel).
- The free version of Resolve is not supported, because in-app script windows require Studio.
- Internet access on first run, when the tools are downloaded.

## Install

Download the latest installer from the [Releases page](https://github.com/rashbalash/ytdlp-for-davinci-resolve/releases). Close Resolve first.

**macOS:** double-click the `.pkg`. It is signed and notarised by Apple, so it opens normally.

**Windows:** run the `.exe`. It is not code-signed yet, so Windows SmartScreen may warn you:

1. Click **More info**.
2. Click **Run anyway**.

<!-- TODO(owner): add docs/screenshots/smartscreen.png (see docs/screenshots/README.md) and show it here. -->

**Manual install (fallback):** download the `-manual-` zip and follow its `INSTALL.txt`. In short, close Resolve, then copy two things (no administrator rights needed):

| | Windows | macOS |
|---|---|---|
| Entry script `YT-DLP Downloader.py` to | `%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\Fusion\Scripts\Utility\` | `~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/` |
| Contents of the `rf` folder to | `%LOCALAPPDATA%\YtdlpForResolve\app\` | `~/Library/Application Support/YtdlpForResolve/app/` |

## First run

1. Start Resolve Studio and open **Workspace › Scripts › YT-DLP Downloader**.
2. The first time, it downloads yt-dlp, FFmpeg and Deno (checksum-verified) and shows "Ready" when done.
3. Paste a link, press **Fetch**, choose a preset and bin, then press **Download**.

Defaults: Video (Resolve-ready), up to 1080p, WAV for audio, the current bin, no time range. Your last choices are remembered. Downloads go to `Videos\YT-DLP Downloader` (Windows) or `Movies/YT-DLP Downloader` (macOS); change it in Settings.

<!-- TODO(owner): add docs/screenshots/settings.png (see docs/screenshots/README.md). -->

## Troubleshooting

First try **Update yt-dlp** in the window, then Settings › Repair tools. For bug reports use **Help › Copy diagnostics**. Messages you may see:

| Message | What to do |
|---|---|
| YouTube changed something — press Update yt-dlp and try again. | Press Update yt-dlp, then retry. |
| The site asked to confirm you're not a bot. Press Update yt-dlp; if it keeps happening, browser sign-in support is coming in a later version. | Update yt-dlp; retry later. |
| This video is private, removed or unavailable. | Check the link in a browser. |
| Age-restricted (sign-in needed — coming in a later version). | Not supported yet. |
| This site needs you to be signed in — coming in a later version. | Not supported yet. |
| No internet connection, or the site didn't respond. | Check your connection and retry. |
| Not enough disk space in the download folder. | Free space or change the folder in Settings. |
| That link isn't supported. | Check the URL; yt-dlp may not support that site. |
| Live streams and premieres aren't supported yet. | Try again once it has ended. |
| Download tools are missing or broken — open Settings › Repair tools. | Settings › Repair tools. |
| Download failed. Use Help › Copy diagnostics and report it. | Copy diagnostics and open an issue. |

## Uninstall

Open **Settings › Uninstall…** in the window (optionally also removing tools and settings; your downloaded media is kept), then restart Resolve.

- **Windows, installed with the installer:** the window removes the tools and settings if you ticked the box, then starts the Windows uninstaller, which removes the add-on and its entry in **Settings › Apps › Installed apps**. You can also uninstall from that list directly; it asks whether to remove the tools and settings.
- **macOS, or installed by hand from the zip:** the window removes the files itself.

## Building from source / releasing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Credits

- [yt-dlp](https://github.com/yt-dlp/yt-dlp): Unlicense (source); its standalone executables are GPLv3+.
- [FFmpeg](https://ffmpeg.org): LGPL or GPL, depending on the build.
- [Deno](https://deno.com): MIT.

These tools are downloaded on your machine, not bundled. Details: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Licence

[Apache-2.0](LICENSE). Anyone who redistributes this project must keep the [NOTICE](NOTICE) file, which is how the author is credited.

## Disclaimer

Not affiliated with Blackmagic Design or YouTube. Only download content you own or have permission to use; respect copyright and the platform's terms.
