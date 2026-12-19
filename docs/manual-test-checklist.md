# Manual test checklist

Run in DaVinci Resolve Studio 21.x on Windows and on macOS. Mark each item `[x]` when it
passes and add a short note (date, OS, Resolve version) for anything that fails. Watch Resolve
throughout: it must never freeze (playback, scrubbing and menus stay responsive) during any item.

Results — Windows: _not yet run_ · macOS: _not yet run_

## Setup

- [ ] Install for development: `python scripts/dev_install.py` (or the installer), restart
      Resolve, open Workspace › Scripts › YT-DLP Downloader. The window opens with Resolve's own
      look (no custom colours or fonts) and the defaults: preset Video (Resolve-ready), quality
      1080p, Audio as WAV (disabled), Time range off and collapsed, bin = Media Pool's current
      bin, Add to timeline off.
- [ ] Running the script a second time while the window is open brings the existing window to
      the front instead of opening another.

## Window and downloads

- [ ] **Fresh install, no tools:** delete the app-data `bin` folder (`%LOCALAPPDATA%\YtdlpForResolve\bin`
      / `~/Library/Application Support/YtdlpForResolve/bin`) and open the window. The status line
      shows "Setting up · downloading … (n of 4)" with a moving text progress bar, then "Ready";
      no `.tmp` folder is left in `bin`. With the network unplugged the set-up fails with a
      plain message pointing to Settings › Repair tools.
- [ ] **Single YouTube link, each preset:** paste a link, press Fetch: thumbnail, title and
      "Channel · mm:ss · up to NNNNp" appear; Quality lists only heights the video offers.
      Download with Video (Resolve-ready) → `.mp4` H.264/AAC; Best quality → `.mov`; Audio WAV
      → `.wav`; Audio MP3 → `.mp3`. Each imports into the chosen bin and plays.
- [ ] **4K Best quality:** a 2160p video at 2160p → ProRes 422 `.mov` on Mac / DNxHR HQ `.mov` on
      Windows; the size estimate shows before download; it imports and plays smoothly.
- [ ] Choosing above 1080p with Video (Resolve-ready) switches the Preset box to Best quality at
      once and says why.
- [ ] **Time range:** tick Time range, set In `0:30` and Out `1:00` → the clip is 30 s long
      (check in the Media Pool). Out past the end, Out before In and `abc` show plain messages.
- [ ] **Two links:** paste two links (space or newline separated), Fetch → a queue list shows
      both titles; Time range is disabled with the tooltip "Time range works with one link at a
      time."; Download runs them one after another ("Downloading 1 of 2 · NN%").
- [ ] **Playlist link** (`watch?v=…&list=…`): only the linked video downloads and the status line
      says so. A playlist page (`/playlist?list=…`) or a channel page is refused with a plain
      message.
- [ ] **Bin picker:** the tree shows the Media Pool bins; select a bin → the clip lands there
      and your own current bin in the Media Pool does not change. "+ New Bin" creates a sub-bin
      under the selected one (no duplicate when the name exists) and selects it. Refresh and
      switching back to the window pick up bins added in Resolve.
- [ ] **Saved-bin fallback:** pick a bin, switch to another project that lacks it, go back to the
      window → "Your saved bin wasn't found in this project — using the current bin." and the
      clip goes to the current bin; returning to the first project uses the saved bin again.
- [ ] **Add to timeline at playhead:** with a timeline open, the clip lands at the playhead on
      the first free video/audio track (new tracks added when busy); Audio preset uses audio
      tracks only; with no timeline open it imports only and says so.
- [ ] **Metadata:** the imported clip shows Description = title, Comments = "Source: <url> ·
      <uploader> · uploaded <date> · downloaded <date>", Keywords = uploader.
- [ ] **Cancel mid-download:** the status shows "Cancelling…", the download stops, queued links
      are cancelled, and no partial files remain in the download folder (`.partial`).
- [ ] **Close the window mid-download:** the window closes within a few seconds; Task Manager
      / Activity Monitor shows no leftover yt-dlp, ffmpeg or deno processes; no partial files.
      Exception: a yt-dlp self-update (`yt-dlp --update-to …`, from launch or Update yt-dlp)
      that is already running is allowed to finish in the background; it is intentionally not
      killed, so the yt-dlp binary is never left half-replaced.
- [ ] **Update yt-dlp:** the button shows "Updating yt-dlp…" then yt-dlp's result line; it is
      refused with a message while a download runs. On launch the check runs at most once per
      day (Settings › Check for yt-dlp updates on launch); Settings › Uninstall… is refused with
      a message while set-up or a yt-dlp update runs; "Update available" appears only when
      a newer add-on release exists and opens the release page.
- [ ] **Repair:** Settings › Repair tools during a download cancels it, reinstalls all four tools
      with progress, and returns to "Ready".
- [ ] **Copy diagnostics:** Help › Copy diagnostics → paste into a text editor: add-on, Resolve,
      yt-dlp, ffmpeg, ffprobe, Deno, OS versions and the last 200 log lines. The same text is in
      `logs/diagnostics.txt`. Help › Open log folder opens the folder with `ytdlp-for-resolve.log`.
- [ ] **Settings:** every field (download folder + Browse…, file name pattern, update check,
      yt-dlp channel, Best quality format) is remembered after closing and reopening the window.
      The folder and file-name fields save when you leave the field or close Settings (not per
      keystroke); an invalid pattern such as `{title} {foo}` shows an inline message and the
      previous pattern stays in use.
      About shows version, licence, credits and the disclaimer.
- [ ] **Uninstall:** Settings › Uninstall… → confirm (without, then on a second install with
      "Also remove downloaded tools and settings") → the menu entry and app folder are gone after
      restarting Resolve; with the box ticked the whole `YtdlpForResolve` app-data folder is gone;
      downloaded media is kept.
- [ ] **Non-YouTube link** (e.g. a public Vimeo video): best-effort download and import works,
      or a plain error is shown.
- [ ] **Live link** (a live stream or upcoming premiere): "Live streams and premieres aren't
      supported yet." and nothing hangs.
- [ ] **Resolve never freezes** during any item above.

## UIManager calls to confirm (used without a live run)

These follow Resolve's UIManager conventions but could not be exercised automatically:

- [ ] Timer ticks arrive (`ui.Timer` + `Timeout`, registered on both dispatcher and window):
      the progress bar and status update while downloading.
- [ ] Tree items: `NewItem`, `Text[0]`, `AddChild`, `Expanded`, `Selected`, `Parent()` and the
      `ItemClicked` event (bin picker selection is saved).
- [ ] `ui.Icon({"File": …})` shows the PNG/JPEG thumbnail and the placeholder.
- [ ] `fusion.SetClipboard(text)` puts plain text on the system clipboard (if not, the status
      line names `diagnostics.txt` instead).
- [ ] `fusion.RequestDir` opens a folder picker from Settings › Browse….
- [ ] `Label.Repaint()` shows "Cancelling…" before the window waits for processes to stop.
- [ ] `IsActiveWindow()` refreshes the bin tree when switching back to the window.
- [ ] LineEdit `EditingFinished` fires when leaving the Settings folder / file-name fields.
- [ ] An unexpected error in the window shows "YT-DLP Downloader hit an unexpected error. See the
      log folder for details." and the traceback is in `ytdlp-for-resolve.log`.

## Pending owner verification

### Task 10: Resolve adapter against real Resolve Studio (plan Step 5, deferred)

Run in a throwaway project with a test timeline open, using a short local media file:

- [ ] Create bin `RF Test` under Master via `create_bin`; calling it again returns the same bin (no duplicate).
- [ ] `import_file` imports the clip into `RF Test` and the previously selected bin is current again afterwards.
- [ ] `apply_metadata` returns True; in the clip's Metadata panel `Description`, `Comments` and `Keywords` show the expected values (confirms these are valid field names; fix names in `metadata.py` if not).
- [ ] `place_at_playhead` puts the clip at the playhead on the lowest free track (video + audio), at the expected record frame.
- [ ] With V1/A1 occupied at the playhead, the clip lands on V2/A2; with every track busy, new tracks are added and used.
- [ ] Audio-only clip (`mediaType` 2) lands on an audio track only.
- [ ] `timelineFrameRate` (e.g. "23.976", "29.97 DF" projects) and `timelineDropFrameTimecode` read as assumed; drop-frame playhead maps to the right frame.
- [ ] With no timeline open, the "No timeline is open" message is returned and the clip stays in the bin.
- [ ] Delete the test bin, clips and timeline afterwards.

### Task 12: window in real Resolve Studio (plan Steps 3–4, deferred)

- [ ] Run `python scripts/dev_install.py` (it overwrites `<Scripts>/Utility/YT-DLP Downloader.py` and
      `<app data>/app`), open Workspace › Scripts › YT-DLP Downloader, then work through the
      Setup, Window and downloads, and UIManager sections above on Windows; record results.

### Task 13: Windows installer (plan Steps 2–3, deferred: ISCC is not installed here)

Build in release CI or on a machine with Inno Setup 6.3+: `python scripts/build_windows_installer.py`
→ `dist/<AppId>-Setup-<version>.exe` with no ISCC errors or warnings (also check
`iscc installer\windows\YtdlpForResolve.iss` compiles standalone with the default defines).

- [ ] Run the installer: SmartScreen shows "More info › Run anyway" (unsigned); no admin (UAC)
      prompt; no directory page; the licence page shows `LICENSE`; the final page reads
      "Open DaVinci Resolve Studio and choose Workspace › Scripts › <product name>."
- [ ] `%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\Fusion\Scripts\Utility\<product name>.py`
      exists; `%LOCALAPPDATA%\<AppId>\app\` holds `rf_engine`, `rf_resolve`, `rf_ui`, `assets`,
      `LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md` (no `__pycache__`).
- [ ] After restarting Resolve the menu item appears and the first-run set-up downloads the tools.
- [ ] Re-running the installer (same version) upgrades in place; "Apps › Installed apps" lists one
      entry with the product icon.
- [ ] Uninstall, answering No to "Also remove downloaded tools and settings?": the entry script and
      `app` folder are gone; `bin`, `settings.json`, `logs` remain.
- [ ] Reinstall, uninstall answering Yes: the whole `%LOCALAPPDATA%\<AppId>` folder is gone;
      downloaded media is untouched.

### Task 14: macOS package, CI and release (plan Steps 1-4, deferred: needs a Mac, a GitHub remote, secrets)

Owner setup (once): in GitHub › Settings › Secrets and variables › Actions add
`MACOS_INSTALLER_CERT_P12_BASE64` (Developer ID Installer cert + key exported as .p12, base64),
`MACOS_INSTALLER_CERT_PASSWORD`, `APPLE_API_KEY_P8_BASE64` (App Store Connect API key, base64),
`APPLE_API_KEY_ID`, `APPLE_API_ISSUER_ID`, `APPLE_TEAM_ID`. Replace the `GITHUB_REPO` and `AUTHOR`
placeholders in `config.py` first (the pkg identifiers use the GitHub owner).
The `macos` job uses `environment: release`: create that environment (Settings › Environments),
store the secrets there, add required reviewers and limit it to `v*` tags so only approved tag
builds can read the signing secrets. The workflow imports Apple's Developer ID G2 intermediate
itself, so the .p12 need not include it. Tags must be `v<config.VERSION>` or
`v<config.VERSION>-<suffix>`; the `check` job fails otherwise (and runs ruff + pytest).

- [ ] On a Mac, unsigned: `bash installer/macos/build_pkg.sh` → `dist/<AppId>-<version>.pkg`;
      `pkgutil --payload-files` on each component (`pkgutil --expand dist/*.pkg /tmp/x`) lists the
      entry script and the rf files; `xmllint --noout` accepts the distribution.
- [ ] **Home-domain paths:** install that unsigned pkg and confirm files land in
      `~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/<product name>.py`
      and `~/Library/Application Support/<AppId>/app/` (not in `/Library/...` and not an error
      when the `Blackmagic Design` folders do not exist yet). If not, adjust
      `SCRIPTS_UTILITY_LOCATION` / `install_locations` in `scripts/mac_pkg_info.py` (try the path
      without the leading slash) and update its test.
- [ ] Push the branch: both CI matrix jobs (windows-latest, macos-latest) are green.
- [ ] Push a test tag `v0.1.0-rc1` (with `config.VERSION` = 0.1.0): the release is marked
      pre-release and has the `.exe`, the notarised `.pkg` and the manual zip. Asset names come
      from `config.VERSION`, not the tag (`<AppId>-Setup-0.1.0.exe`, `<AppId>-0.1.0.pkg`,
      `<AppId>-manual-0.1.0.zip`); the macOS job's `spctl` step passes. A tag such as `v0.2.0`
      fails the `check` job.
- [ ] `spctl -a -vv -t install <AppId>-0.1.0.pkg` → `accepted, source=Notarized Developer ID`;
      `xcrun stapler validate` succeeds on the pkg.
- [ ] Clean Mac (Apple Silicon; Intel if available): double-click installs with no Gatekeeper prompt
      and no admin password; menu item appears after restarting Resolve; run the install, set-up,
      Best quality (ProRes) and uninstall checks above; downloaded tools run without prompts.
- [ ] A rejected notarisation (e.g. temporarily unsigned binary) makes `build_pkg.sh` print the
      `notarytool log` and exit 1.
- [ ] Manual zip: `INSTALL.txt` paths are correct on Windows and macOS (copy by hand and run).

### Final review fixes (deferred: need real Resolve, the built installers, a Mac or the network)

- [ ] **Channel link refused:** paste a channel link (`https://www.youtube.com/@<handle>/videos`,
      `https://www.youtube.com/@<handle>` or `https://www.youtube.com/channel/UC…`) and press Fetch,
      then Download → both stop within a few seconds with "This link is a channel or playlist —
      paste a link to a single video."; nothing is downloaded and no `.partial` folder remains.
- [ ] **One video only:** a normal single-video download still succeeds with `--max-downloads 1`
      (yt-dlp exits with code 101 after the download; the clip must import, not show an error).
- [ ] **Video above 1080p:** after Fetch on a 4K video with preset Video, pick 2160p → the Preset
      box switches to Best quality at once, the status line says why and the size estimate
      appears. Picking Video again lowers Quality to 1080p.
- [ ] **Retry failed re-runs only failed links:** download 3 links where one fails (e.g. a private
      video, or unplug the network during the second) → "Retry failed" appears; press it (or
      Download again with the same links) → only the failed link runs again; the bin has exactly
      one clip per link (no duplicates).
- [ ] **Cancel during Fetch:** paste 3 links, press Fetch, press Cancel while "Fetching 1 of 3…"
      shows → the rows say Cancelled, the status returns to Ready, no yt-dlp process remains.
- [ ] **Quit Resolve mid-conversion:** start a Best-quality download of a long video and quit
      Resolve while it is converting → Task Manager / Activity Monitor shows no ffmpeg, ffprobe,
      yt-dlp or deno left; the `.partial` folder in the download folder is gone (on macOS, if
      Resolve was force-quit, it is removed by a later launch once more than a day old). On
      Windows this relies on the Job Object; check `ytdlp-for-resolve.log` for errors.
- [ ] **Settings › Uninstall on Windows (installer install):** run it (once without, once with
      "Also remove downloaded tools and settings") → the window closes, Inno's uninstaller runs
      with a progress window and no questions, and afterwards **Settings › Apps › Installed apps**
      no longer lists the add-on; the Utility entry script and `%LOCALAPPDATA%\<AppId>\app` are
      gone; with the box ticked `%LOCALAPPDATA%\<AppId>` is gone entirely. Downloaded media kept.
      With a manual-zip install (no `unins000.exe`) the window still removes the files itself.
- [ ] **Relative download folder:** Settings › Download folder `Media` → inline "Use a full folder
      path…" message and the previous folder stays; `~/Media` is saved as the full path.
- [ ] **Outdated tools reinstalled:** edit `bin/versions.json`, set `"ffmpeg": "0"` → on the next
      launch ffmpeg is downloaded again and the window becomes Ready; delete `versions.json` →
      every pinned tool (not yt-dlp) is reinstalled once.
- [ ] **Windows upgrade leaves no stale code:** create `%LOCALAPPDATA%\<AppId>\app\rf_engine\stale.py`,
      run the installer again → `stale.py` is gone, `unins000.exe` is still there and uninstalling
      afterwards still works.
- [ ] **macOS upgrade leaves no stale code (unverified assumption):** create
      `~/Library/Application Support/<AppId>/app/rf_engine/stale.py`, install the pkg again →
      `stale.py` is gone and `bin`, `settings.json`, `logs` are kept. The preinstall script
      assumes that for a home-domain install it runs with `HOME` set to the installing user's home
      (it does nothing otherwise). If `stale.py` survives, check `/var/log/install.log` for the
      preinstall output and switch `installer/macos/app-preinstall.sh` to the target path the
      Installer passes in `$2` (or `$DSTROOT`), then update `test_preinstall_*`.
