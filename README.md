# Matt Joy Karaoke Builder

**A modern, dark-mode karaoke lyric tap-syncing, syllable wiping, display-window, and video-finishing studio for Karaoke Builder Studio (`.kbp`) projects.**

> **Status:** `v1.2.1` — Created by **Matt Joy** ([GitHub](https://github.com/MattJoyKaraoke))

---

## Video Tutorial

> **YouTube Tutorial — Coming Soon!**
>
> A full walkthrough covering lyric splitting, Tap Sync (Solo & Duet), manual Lyrics Wiping, Display/Remove Windows, ChromaLyric styling, and MP4 video rendering will be embedded here soon.

<!--
When the YouTube tutorial is live, replace VIDEO_ID below with the actual YouTube video ID:

[![Matt Joy Karaoke Builder Tutorial](https://img.youtube.com/vi/VIDEO_ID/maxresdefault.jpg)](https://www.youtube.com/watch?v=VIDEO_ID)
-->

---

## Screenshots & Tour

### 1. Tap Sync — KBS-Style Pre-Sync Syllable Coloration
![Tap Sync Pre-Sync Syllable Coloration](docs/screenshots/tap_sync_presync.jpg)

Before syncing begins, the rolling teleprompter uses classic **KBS-style alternating white & green syllable coloration** so every syllable split is immediately readable at a glance—even inside multi-syllable words (for example, `sum`/`mer`, `sub`/`ur`/`ban`, and `gui`/`tar`). The **orange** highlight marks the next syllable ready to be tapped, while vertical **16:9 safe-area borders** and the live width percentage (`%`) let you spot overflowing lines before you even hit record.

### 2. Tap Sync — Synced View, Rolling Cross-Page Teleprompter & Lookahead Waveform
![Tap Sync](docs/screenshots/tap_sync.png)

Once syllables are synced, they dim to **grey** so you can track your progress against the overlaid **Main Audio + Vocal Stem** lookahead waveform and syllable blocks below. Press `Space` to preview the track, `Shift+Space` (or the red **Start Sync** button) to begin tapping, `R` to punch-in and re-tap a single line, or double-click any page/line to edit lyrics in place without losing existing timings.

### 3. Obtain / Enter Lyrics — Built-in Local Lyric Splitter Hook
![Obtain / Enter Lyrics with Local Lyric Splitter](docs/screenshots/lyrics_input_lls.png)

Click **Obtain / Enter Lyrics…** in Tap Sync to enter an **Artist** and **Title** and click **Use Local Lyric Splitter**—the app invokes [Local Lyric Splitter](https://github.com/mattjoykaraoke/LocalLyricSplitter) silently in the background to fetch, clean, and syllable-split the lyrics (`il/lu/mi/nate`, `ev/ery/thing`), loading them directly into your draft. You can also paste or hand-edit slash-delimited lyrics with `_` to join words into one tap (`he/llo_there`) and blank lines for page breaks.

### 4. Tap Sync — 2-Pass Duet Mode (`[A]` Singer 1, `[B]` Singer 2 & `[C]` Together)
![Tap Sync Duet Mode](docs/screenshots/tap_sync_duet.png)

Toggle **Duet Mode** for overlapping duets and call-and-response tracks. Assign lines to **`[A]` Singer 1** (Red), **`[B]` Singer 2** (Blue), and **`[C]` Sung Together** (Purple), then sync in two independent passes (**Round 1** syncs `[A]` & `[C]` while greying out `[B]`; **Round 2** rewinds and syncs `[B]` without touching Round 1). The lookahead waveform splits into parallel `[A]` and `[B]` lanes so overlapping harmonies stay easy to read.

### 5. Lyrics Wiping — Precision Manual Syllable & Word Alignment
![Lyrics Wiping](docs/screenshots/lyrics_wiping.png)

Fine-tune syllable starts, ends, and borders on a smooth 120 fps dual-layer waveform (`50% / 75% / 100%` playback speeds with low-latency `1.0x` PCM audio and optional **Scrub Audio**). Drag syllables directly, enter **Word Adjust Mode (`Enter`)**, split/join syllables, append lead-in glyphs (`>>>`, `••`), move lines up or down across pages (`Alt+Up` / `Alt+Down`), multi-select lines in the sidebar (`Ctrl+Click` / `Shift+Click`) to batch-assign styles or Fixed Text, and organize overlapping singers onto concurrent `[A]`–`[D]` tracks.

### 6. Display / Remove Window & Split-Screen Duet Zones
![Display / Remove Window](docs/screenshots/display_remove.png)

Inspect and adjust exactly when each page and line appears and clears on screen. Run one-click **Optimized Windows** (with lead-in glyph awareness and auto-reset mode) or enable **Duet Zones** (`↑` Top Half for `[A]` Singer 1, `↓` Bottom Half for `[B]` Singer 2) so call-and-response lines stay anchored in their own halves of the screen without jumping.

### 7. Floating 16:9 Live Preview (`F9`)
![Floating 16:9 Live Preview](docs/screenshots/live_preview.png)

Press `F9` (or toggle **16:9 Preview**) for a frameless, draggable, resizable karaoke preview window that updates live as you scrub, play, or edit—complete with top-anchored KBS row alignment, fixed-text (no-wipe) support, and split-screen Duet Zones.

### 8. Finishing — `.kbp` → `.ass` Conversion & ChromaLyric Styling
![Finishing — KBP to ASS and ChromaLyric](docs/screenshots/finishing_chromalyric.png)

Convert your synced `.kbp` project directly to an Advanced SubStation Alpha (`.ass`) subtitle file via `kbputils` (auto-saving your `.kbp` first so timings are always up to date), then hand it straight to [ChromaLyric](https://github.com/mattjoykaraoke/ChromaLyric). Expand **Advanced Options** to apply ChromaLyric CLI styling—such as a saved color **Preset**, **Extract Theme** from album art, **Randomize Colors**, **Auto Safe Size**, **Pseudo-3D**, and **Shadow Layers**—automatically before ChromaLyric opens.

### 9. Finishing — Make Video (FFmpeg) & Prepend Title Card
![Finishing — Make Video and Prepend Title Card](docs/screenshots/finishing_video.png)

Render `1920×1080` 60 fps karaoke videos directly inside the app using FFmpeg (with automatic **NVIDIA NVENC** hardware acceleration or CPU `libx264` fallback):
- **Make Video:** Combine your `.ass` subtitles with an instrumental audio track and either a solid color, a **custom background image** (`.png`/`.jpg`/`.webp`), or **Transparent BG (`.mov`)** ProRes output, with a live `0–100%` progress bar and one-click **▶ Play Video**.
- **Prepend Title Card:** Attach a title card image before your rendered video using fast stream-copy concatenation—no re-encoding of the song required.
- **⚙ Tool Paths…:** Inspect, override, or auto-detect `ChromaLyric.exe` and `ffmpeg.exe` paths from the Finishing header.

### 10. Project Organizer — Saved Projects, Autosaves & Portable `.zip` Bundles
![Project Organizer](docs/screenshots/project_organizer.png)

Manage all explicitly saved `.kbp` projects and Tap Sync drafts separately from background recovery **Autosaves**, with **Ctrl+Click / Shift+Click** multi-select removal and portable **`.zip` project bundle** export/import (optionally bundling both main audio and vocal stem).

---

## Companion Tool Integrations

**Matt Joy Karaoke Builder** integrates directly with two companion tools by Matt Joy to form a complete end-to-end karaoke creation pipeline—from raw lyrics to styled `.ass` subtitles and rendered video:

### [Local Lyric Splitter](https://github.com/mattjoykaraoke/LocalLyricSplitter)
- **Where it hooks in:** **Tap Sync → Obtain / Enter Lyrics… → Use Local Lyric Splitter**
- **How it works:**
  1. When you enter an **Artist** and **Title** and click **Use Local Lyric Splitter**, the app checks for `Local Lyric Splitter.exe` in standard Windows install folders (`C:\Program Files (x86)\Local Lyric Splitter\`, `C:\Program Files\Local Lyric Splitter\`, and `%LOCALAPPDATA%`), or prompts you to locate it once (saving the path automatically) or open the GitHub download page.
  2. It launches Local Lyric Splitter silently via its headless CLI (`--artist`, `--song`, `--audio`, `--out`, `--silent`) in a background worker thread so the UI stays responsive.
  3. The generated slash-delimited `.txt` lyrics file is automatically read back and loaded into the lyrics editor, ready for Tap Sync.

### [ChromaLyric](https://github.com/mattjoykaraoke/ChromaLyric)
- **Where it hooks in:** **Finishing → Open in ChromaLyric** (and **Finishing → ⚙ Tool Paths…**)
- **How it works:**
  1. After converting your `.kbp` project to `.ass`, clicking **Open in ChromaLyric** locates `ChromaLyric.exe` automatically from standard Windows install locations (`C:\Program Files\ChromaLyric\`, `C:\Program Files (x86)\ChromaLyric\`, and `%LOCALAPPDATA%`) or uses your custom path from **⚙ Tool Paths…**.
  2. **Direct Launch:** With default options (or by clicking **Just Open (Skip CLI)**), it opens the `.ass` file straight into the ChromaLyric GUI for interactive visual styling.
  3. **Automated CLI Pre-Styling:** Expanding **Advanced Options** lets you pre-apply ChromaLyric CLI flags (`--cli --out <file>`) before opening the GUI:
     - **Apply Preset** (`--apply-preset <name>`)
     - **Extract Theme** from a cover/background image (`--extract-theme <image> --gui`)
     - **Randomize Colors** (`--randomize`)
     - **Auto Safe Size** (`--auto-safe-size`), **Pseudo-3D** (`--pseudo-3d true`), and **Shadow Layers** (`--shadow-layers <1–15>`)
  4. When you save changes in ChromaLyric, the **Finishing** tab automatically detects the updated `.ass` file (including background color / transparency settings) for **Make Video**.

---

## Key Features Summary

- **Tap Sync (`Tap Sync` Tab):**
  - Preview with `Space`, start/pause syncing with `Shift+Space` (or red **Start Sync**), tap syllables with `Space` / `Ctrl` / `↓` / Right-Click, with configurable **Latency Nudge** and **Pre-roll**.
  - **Rolling Cross-Page Teleprompter** with **16:9 safe-area borders**, width overflow warnings, and double-click **Edit Page Lyrics** (with Undo/Redo).
  - **2-Pass Duet Mode** (`[A]` Singer 1, `[B]` Singer 2, `[C]` Together) with split-lane lookahead waveform.
  - **Freeze / Unfreeze Protection** for synced `.kbp` files, direct unsynced `LYRICSV2` `.kbp` saving, and `.kbp` style template extraction.
- **Lyrics Wiping (`Lyrics Wiping` Tab):**
  - Instant low-latency `1.0x` PCM audio engine + `50% / 75%` slow-down speeds, dual-layer Main + Vocal Stem waveform, and optional **Scrub Audio**.
  - **Word Adjust Mode (`Enter`)**, sticky/non-sticky border dragging (tap or hold `S` as a deadman's switch), split/join syllables, one-click blank spacer lines (`+ Blank`), **Move Line Up / Down (`Alt+Up` / `Alt+Down`)**, sidebar multi-select batch styling (`Ctrl+Click` / `Shift+Click`), Fixed Text (no-wipe) support, universal lead-in glyph detection, and unlimited Undo/Redo (`Ctrl+Z` / `Ctrl+Y`).
- **Display / Remove Window (`Display / Remove Window` Tab):**
  - Visual page/line display and removal timeline, one-click **Optimized Windows**, **Split-Screen Duet Zones**, and **Floating 16:9 Live Preview (`F9`)**.
- **Finishing (`Finishing` Tab):**
  - One-click **`.kbp` → `.ass`** conversion (`kbputils`), direct **[ChromaLyric](https://github.com/mattjoykaraoke/ChromaLyric)** integration with CLI styling options, **FFmpeg MP4 / Transparent MOV** video rendering (with custom background images & NVENC detection), and stream-copy **Prepend Title Card**.
- **Multi-Window, Project Organizer & Auto-Updater:**
  - Native multi-instance windows (`Ctrl+Shift+N`), unified **Project Organizer** with portable `.zip` bundles, unsaved-change protection, and built-in GitHub Releases update checker (**Help → Check for Updates…**).

---

## Getting Started

### Requirements
- **Python 3.11+** (tested on Python 3.13, Windows)
- Dependencies listed in [`requirements.txt`](requirements.txt): `PySide6`, `numpy`, `soundfile`, `kbputils`
- **Optional Companion Tools:**
  - [Local Lyric Splitter](https://github.com/mattjoykaraoke/LocalLyricSplitter) — for automatic lyric fetching and syllable splitting in Tap Sync
  - [ChromaLyric](https://github.com/mattjoykaraoke/ChromaLyric) — for visual `.ass` karaoke styling from the Finishing tab
  - [FFmpeg](https://ffmpeg.org/) — for rendering 1080p 60 fps `.mp4` / transparent `.mov` karaoke videos and prepending title cards

### Installation & Running from Source
```powershell
git clone https://github.com/MattJoyKaraoke/Advanced-KBP-Editor.git
cd Advanced-KBP-Editor
python -m venv venv
.\venv\Scripts\pip install -r requirements.txt
.\venv\Scripts\python main.py
```

On Windows, you can also launch directly using [`run.bat`](run.bat) (or drop a `.kbp` file onto `run.bat` / the app window).

### Running Tests
```powershell
.\venv\Scripts\pytest -v
```

---

## Licensing & Attribution

- **Matt Joy Karaoke Builder** is **Proprietary — All Rights Reserved** (`Copyright © 2026 Matt Joy`). You may not copy, reuse, modify, redistribute, or sell the source code without prior written permission — see [`LICENSE`](LICENSE).
- All runtime dependencies (`PySide6` / Qt 6, Qt Multimedia's LGPL FFmpeg libraries, `soundfile` / `libsndfile`, `NumPy`, `cffi`, `kbputils` by ItMightBeKaraoke, `ass_imbk`, `charset-normalizer`) are **MIT / BSD / LGPL** (dynamically linked), allowing proprietary distribution with attribution. No GPL-only libraries are bundled or required.
- Full third-party notices and LGPL binary packaging compliance notes are in [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md) (also viewable in-app via **Help → About → View Licenses & Attribution…**).
