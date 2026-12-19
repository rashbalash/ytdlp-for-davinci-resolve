# GitHub repository setup (for discoverability)

## About description

> Download YouTube and other sites straight into DaVinci Resolve's Media Pool using yt-dlp. Free Resolve Studio add-on for Windows and macOS.

## Topics

`davinci-resolve`, `yt-dlp`, `youtube-downloader`, `davinci-resolve-plugin`, `resolve-script`,
`video-downloader`, `video-editing`, `ffmpeg`, `python`, `prores`, `dnxhr`

## Social preview

Upload a 1280x640 image (Settings › General › Social preview): the app window on a dark Resolve-like
background with the repo name and the tagline. Do not use the Blackmagic or YouTube logos.

## Name options (undecided)

The name sets the menu item, app-data folder and installer IDs, so it must be final before v1.

1. **`ytdlp-for-resolve`** (recommended), menu name "yt-dlp Downloader".
2. `resolve-yt-dlp-downloader`
3. `resolve-yt-dlp-bridge`

Avoid `resolve-fetch` and `resolve-downloader` (crowded, noisy search results). Avoid leading with
"DaVinci" or "YouTube" (trademarks); "for Resolve" as a descriptive phrase is fine.

## Placeholders to swap at rename

`<author name>` and `<github-user>/resolve-fetch` appear in `src/rf/rf_engine/config.py`, `NOTICE`,
`README.md` and this file; product name and IDs also appear in `installer/`. Replace the config
values first, then search the repo for the old name.
