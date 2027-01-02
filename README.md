# Matt Joy Karaoke Builder

**A modern, dark-mode karaoke lyric tap-syncing, syllable wiping, display-window, and video-finishing studio for Karaoke Builder Studio (`.kbp`) projects.**

> **Status:** `v1.5.6` — Created by **Matt Joy** ([GitHub](https://github.com/MattJoyKaraoke))
>
> **Tutorials:** Watch video walkthroughs in the **[Tutorials](#tutorials)** section at the bottom.

---

## Screenshots & Tour

### 1. Tap Sync — KBS-Style Pre-Sync Syllable Coloration
![Tap Sync Pre-Sync Syllable Coloration](docs/screenshots/tap_sync_presync.jpg)

Before syncing begins, the rolling teleprompter uses classic **KBS-style alternating white & green syllable coloration** so every syllable split is immediately readable at a glance—even inside multi-syllable words (for example, `sum`/`mer`, `sub`/`ur`/`ban`, and `gui`/`tar`). The **orange** highlight marks the next syllable ready to be tapped, while vertical and horizontal **16:9 safe-area borders**, per-typeface vertical fit checks, and the live width percentage (`%`) let you spot overflowing lines before you even hit record.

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

Fine-tune syllable starts, ends, and borders on a smooth 120 fps waveform with 3-way audio source switching (**Main Audio**, **Instrumental**, and **Vocal Stem** — load via the transport bar or **File** menu), `50% / 75% / 100% / 125% / 150% / 175% / 200%` playback speeds with low-latency `1.0x` PCM audio, quick `100%` reset, and optional **Scrub Audio**. Drag syllables directly with **Sticky Borders** (`S` tap-to-toggle or hold-to-invert), enter **Word Adjust Mode (`Enter`)**, insert one-click blank spacers (`+ Blank`), split/join syllables, append lead-in glyphs (`>>>`, `••`), move lines up or down across pages (`Alt+Up` / `Alt+Down`), multi-select lines in the sidebar (`Ctrl+Click` / `Shift+Click`) to batch-assign styles or Fixed Text, organize overlapping singers onto `[A]`–`[T]` tracks, and click **`⚙` Settings** to customize margins, fonts, colors, and saved themes. External `.kbp`/`.mjkp` edits made while a project is open are automatically detected with a **Reload** prompt that preserves your loaded audio tracks.

### 6. Project Settings — Margins, Style Names, Fonts, Colors & Saved Themes
![Project Settings](docs/screenshots/project_settings.png)

Click the **`⚙` Settings** button in **Lyrics Wiping** to customize project-wide layout and visual styling with live **16:9 Preview** updates and atomic **Cancel** rollback:
- **Top Margin & Line Spacing:** Adjust vertical Top margin and Line Spacing (CDG units) with a live per-typeface **16:9 Vertical Fit** line-count readout and **Reset Defaults**.
- **Style Names, Fonts & Creation/Removal (`[A]`–`[T]`):** Rename any style inline, add new styles up to `[T]` (`+ Add Style`), or remove styles (`✕`) with automatic in-use reassignment up to the next available style. Click any `[Letter]`, dual **`Base|Hi`** color swatch, or typeface button to edit font family, size, Bold/Italic, **ALL CAPS**, **`Apply Font to All Styles`**, and all four karaoke colors (**Base Text**, **Base Outline**, **Highlight / Wipe**, **Highlight Outline**).
- **KBS 12-Bit Compatibility Mode vs. Extended Palette (24-Bit):** Keep strict 12-bit RGB (`0–15`) colors so `.kbp`, the 16:9 preview, and `.ass` match identically in Karaoke Builder Studio—or toggle **Extended Palette (24-bit)** to pick full 24-bit colors and background color while keeping `.kbp` 100% standard KBS format (closest 12-bit in `.kbp`) and automatically saving a companion `.mjkp` file alongside it for verbatim `.ass` export to ChromaLyric.
- **Saved Themes & Default Theme:** Pick from six built-in KBS-compatible themes (`Standard Default`, `Duet Default`, `Midnight Neon`, `Sunset Stage`, `Emerald Lounge`, and `Classic Stage Blue`) or save your own custom style names, fonts, colors, background color, and Extended Palette state as reusable **Themes**, and mark any theme with **Default ★** to apply it automatically to new projects.

### 7. Display / Remove Window & Split-Screen Duet Zones
![Display / Remove Window](docs/screenshots/display_remove.png)

Inspect and adjust exactly when each page and line appears and clears on screen. Enable **Snap Gapless** for magnetic zero-gap transitions while dragging handles, run one-click **Optimized Windows** (with lead-in glyph awareness, gapless `< 10 s` page transitions, and auto-reset mode), or enable **Duet Zones** (`↑` Top Half for `[A]` Singer 1, `↓` Bottom Half for `[B]` Singer 2) so call-and-response lines stay anchored in their own halves of the screen without jumping.

### 8. Floating 16:9 Live Preview (`F9`)
![Floating 16:9 Live Preview](docs/screenshots/live_preview.png)

Press `F9` (or toggle **16:9 Preview**) for a frameless, draggable, resizable karaoke preview window that updates live as you scrub, play, or edit—reflecting your custom fonts, Base/Highlight colors, Background color, top-anchored KBS row alignment, fixed-text (no-wipe) support, split-screen Duet Zones, toggleable horizontal & vertical 16:9 safe-area guides (`OVERFLOW` HUD), and a hover **`Outline`** toggle (right after `Safe` and `BG`) that controls whether **Outline Wipe** is previewed and baked into your exported `.ass` / video.

### 9. Finishing — `.kbp` → `.ass` Conversion & ChromaLyric Styling
![Finishing — KBP to ASS and ChromaLyric](docs/screenshots/finishing_chromalyric.png)

Convert your synced `.kbp` (or standalone synced `.mjkp`) project directly to an Advanced SubStation Alpha (`.ass`) subtitle file using the built-in native converter—automatically auto-saving first and preserving your 24-bit Extended Palette colors plus `; kbputils_background_1.0 color: #RRGGBB`—then hand it straight to [ChromaLyric](https://github.com/mattjoykaraoke/ChromaLyric). Any styling changes you subsequently save in ChromaLyric (colors, transparency, background hex, fonts, sizes, outlines, Pseudo-3D/angled shadows, and outline wipes) are automatically recalled into the project's `.mjkp` sidecar and 16:9 Live Preview—both live while MJKB is open and on reopen—so if you later fix a word, glyph, or timing and re-export with **Preserve ChromaLyric styling (colors, background, shadows)** enabled, your final styling is kept intact (saving an automatic `<name>.ass.bak` backup first). You can also click **Import Styling from .ass…** to pull styling from any `.ass` file on disk. Check **`Include Outline Wipe in .ass / Video`** (synced with the 16:9 Preview **`Outline`** toggle, defaulting to **OFF**) to bake a smooth left-to-right `\iclip`/`\clip` outline wipe directly into the `.ass` and rendered video using each style's **Highlight Outline** color (tip: in MJKB, the toggle is project-wide—match a style's **Highlight Outline** to its **Base Outline** in Project Settings to keep that style's outline static, or open the `.ass` in **ChromaLyric** for granular per-style Outline Wipe toggling and color/shadow editing). Expand **Advanced Options** to apply ChromaLyric CLI styling—such as a saved color **Preset**, **Extract Theme** from album art, **Randomize Colors**, **Auto Safe Size**, **Pseudo-3D**, and **Shadow Layers**—automatically before ChromaLyric opens.

### 10. Finishing — Make Video (FFmpeg) & Prepend Title Card
![Finishing — Make Video and Prepend Title Card](docs/screenshots/finishing_video.png)

Render `1920×1080` 60 fps karaoke videos directly inside the app using FFmpeg (with automatic **NVIDIA NVENC** hardware acceleration or CPU `libx264` fallback):
- **Make Video:** Combine your `.ass` subtitles with an instrumental audio track and either a solid color, a **custom background image** (`.png`/`.jpg`/`.webp`), or **Transparent BG (`.mov`)** ProRes output, with a live `0–100%` progress bar and one-click **▶ Play Video**.
- **Prepend Title Card:** Attach a title card image before your rendered video using fast stream-copy concatenation—no re-encoding of the song required.
- **⚙ Tool Paths…:** Inspect, override, or auto-detect `ChromaLyric.exe` and `ffmpeg.exe` paths from the Finishing header.

### 11. Project Organizer — Saved Projects, Autosaves & Portable `.zip` Bundles
![Project Organizer](docs/screenshots/project_organizer.png)

Manage explicitly saved `.kbp` projects, Tap Sync drafts, and companion **`Synced .mjkp`** projects (which retain all sync timings, custom display windows, 24-bit colors, and audio/vocal links even if the `.kbp` is moved or unlinked) separately from background recovery **Autosaves**, with **Ctrl+Click / Shift+Click** multi-select removal and portable **`.zip` project bundle** export/import (optionally bundling both main audio and vocal stem).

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
  4. When you save changes in ChromaLyric, the **Finishing** tab automatically detects the updated `.ass` file—updating background/transparency settings for **Make Video** and natively recalling the full ChromaLyric style snapshot (colors, alpha, background hex, fonts, and shadow metadata) into `.mjkp` and the 16:9 Live Preview so future lyric/timing re-exports preserve your styling (with an automatic `.ass.bak` backup). You can also pull styling from any `.ass` file with **Import Styling from .ass…**.

---

## Key Features Summary

- **Tap Sync (`Tap Sync` Tab):**
  - Preview with `Space`, start/pause syncing with `Shift+Space` (or red **Start Sync**), tap syllables with `Space` / `Ctrl` / `↓` / Right-Click, with configurable **Latency Nudge** and **Pre-roll**.
  - **Rolling Cross-Page Teleprompter** with **16:9 horizontal & vertical safe-area borders**, per-typeface overflow warnings, and double-click **Edit Page Lyrics** (with Undo/Redo).
  - **2-Pass Duet Mode** (`[A]` Singer 1, `[B]` Singer 2, `[C]` Together) with split-lane lookahead waveform.
  - **Freeze / Unfreeze Protection** for synced `.kbp` files, direct unsynced `LYRICSV2` `.kbp` saving, and `.kbp` style template extraction.
- **Lyrics Wiping & Project Settings (`Lyrics Wiping` Tab):**
  - Instant low-latency `1.0x` PCM audio engine + `50% / 75%` slow-down & `125%–200%` speed-up playback (with quick `100%` reset), 3-way audio source switching (**Main Audio**, **Instrumental**, and **Vocal Stem**), dual-layer waveform, optional **Scrub Audio**, and external `.kbp`/`.mjkp` change detection with **Reload** prompting.
  - **Word Adjust Mode (`Enter`)**, sticky/non-sticky border dragging (tap or hold `S` as a deadman's switch), split/join syllables, one-click blank spacer lines (`+ Blank`), **Move Line Up / Down (`Alt+Up` / `Alt+Down`)**, sidebar multi-select batch styling (`Ctrl+Click` / `Shift+Click`), `[A]`–`[T]` style tracks, Fixed Text (no-wipe) support, universal lead-in glyph detection, and unlimited Undo/Redo (`Ctrl+Z` / `Ctrl+Y`).
  - **Project Settings (`⚙`)** for live Top Margin & Line Spacing, renaming/adding/removing styles `[A]`–`[T]`, per-style Font & Color editing (**KBS 12-bit Compatibility Mode** or **Extended 24-bit Palette** backed by an auto-synced sibling `.mjkp` file), Background color, and saved **Themes** with Default Theme support.
- **Display / Remove Window (`Display / Remove Window` Tab):**
  - Visual page/line display and removal timeline with **Snap Gapless** handle dragging, one-click **Optimized Windows** (with `< 10 s` gapless transitions), **Split-Screen Duet Zones**, and **Floating 16:9 Live Preview (`F9`)**.
- **Finishing (`Finishing` Tab):**
  - One-click **`.kbp` → `.ass`** conversion (built-in native converter) preserving 24-bit extended colors, `; kbputils_background_1.0`, optional project-wide **Outline Wipe** (`\iclip`/`\clip` baking synced with the 16:9 Preview **`Outline`** toggle, with per-style toggling available in ChromaLyric), native **ChromaLyric style recall & preservation** (auto-saved to `.mjkp` with **Import Styling from .ass…**, `.ass.bak` safety backups, and automatic CLI re-baking), direct **[ChromaLyric](https://github.com/mattjoykaraoke/ChromaLyric)** integration with CLI styling options, **FFmpeg MP4 / Transparent MOV** video rendering (with custom background images & NVENC detection), and stream-copy **Prepend Title Card**.
- **Multi-Window, Project Organizer & Auto-Updater:**
  - Native multi-instance windows (`Ctrl+Shift+N`), unified **Project Organizer** (`.kbp`, Tap Sync drafts, standalone **`Synced .mjkp`** files, and portable `.zip` bundles), unsaved-change protection, and built-in GitHub Releases update checker (**Help → Check for Updates…**).

---

## Getting Started

### Windows Installer (Recommended)
Download and run the latest `MattJoyKaraokeBuilder_Setup_vX.Y.Z.exe` installer from the [GitHub Releases](https://github.com/MattJoyKaraoke/MattJoyKaraokeBuilder/releases) page.

### Requirements
- **Python 3.12+** (tested on Python 3.13 / 3.14, Windows) — only needed when running from source
- Runtime dependencies listed in [`requirements.txt`](requirements.txt): `PySide6-Addons` (`>=6.12.0,!=6.12.1`, includes `PySide6-Essentials` and `QtMultimedia`; `6.12.1` is excluded due to a `QPlainTextEdit.document()` hang on Windows), `numpy`, `soundfile`
- Development/testing dependencies listed in [`requirements-dev.txt`](requirements-dev.txt): `pytest`, `pyinstaller`
- **Optional Companion Tools:**
  - [Local Lyric Splitter](https://github.com/mattjoykaraoke/LocalLyricSplitter) — for automatic lyric fetching and syllable splitting in Tap Sync
  - [ChromaLyric](https://github.com/mattjoykaraoke/ChromaLyric) — for visual `.ass` karaoke styling from the Finishing tab
  - [FFmpeg](https://ffmpeg.org/) — for rendering 1080p 60 fps `.mp4` / transparent `.mov` karaoke videos and prepending title cards

### Running from Source (Advanced Users)
```powershell
git clone https://github.com/MattJoyKaraoke/MattJoyKaraokeBuilder.git
cd MattJoyKaraokeBuilder
python -m venv venv
.\venv\Scripts\python -m pip install -r requirements.txt
.\venv\Scripts\python main.py
```

You can also pass a `.kbp`, `.mjkp`, or `.txt` file path directly to `main.py` (or drag and drop it onto the app window).

### Running Tests
```powershell
.\venv\Scripts\python -m pip install -r requirements-dev.txt
.\venv\Scripts\python -m pytest -v
```

---

## Licensing & Attribution

- **Matt Joy Karaoke Builder** is **Proprietary — All Rights Reserved** (`Copyright © 2026 Matt Joy`). You may not copy, reuse, modify, redistribute, or sell the source code without prior written permission — see [`LICENSE`](LICENSE).
- All runtime dependencies (`PySide6` / Qt 6, Qt Multimedia's LGPL FFmpeg libraries, `soundfile` / `libsndfile`, `NumPy`, `cffi`) are **MIT / BSD / LGPL** (dynamically linked), allowing proprietary distribution with attribution. No GPL-only libraries are bundled or required.
- **Acknowledgements:** Special thanks to [ItMightBeKaraoke](https://github.com/ItMightBeKaraoke/kbputils) for creating `kbputils`, pioneering the original `.kbp` → `.ass` workflow and `kbputils_audio_1.0` metadata convention, and collaborating on the `kbputils_background_1.0` standard for ChromaLyric—all of which helped shape this app and remain supported by the built-in ASS exporter.
- Full third-party attribution and license texts are in [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md) (also viewable in-app via **Help → About → View Licenses & Attribution…**).
- **Binary packaging note (LGPL compliance):** When building standalone releases (e.g., PyInstaller `--onedir`), distribute using dynamic linking so end users can replace LGPL shared libraries (`Qt6*.dll`, `avcodec*.dll`, `avformat*.dll`, `avutil*.dll`, `libsndfile*.dll`), include both `LICENSE` and `THIRD_PARTY_LICENSES.md` in the release folder, and keep external `ffmpeg.exe` user-supplied rather than bundled. Development/build dependencies (`pytest`, `PyInstaller`) are not distributed in builds.

---

## Tutorials

<table>
  <tr>
    <td align="center" width="320">
      <a href="https://youtu.be/fu5GNRa4GQo">
        <img src="https://img.youtube.com/vi/fu5GNRa4GQo/maxresdefault.jpg" width="280" alt="MJKB - KBP to ASS to MP4 Pipeline" /><br />
        <sub><b>MJKB - KBP to ASS to MP4 Pipeline</b></sub>
      </a>
    </td>
  </tr>
</table>

<!-- To add more tutorials, append additional <td> cells (3 per <tr> row):
    <td align="center" width="320">
      <a href="https://youtu.be/VIDEO_ID">
        <img src="https://img.youtube.com/vi/VIDEO_ID/maxresdefault.jpg" width="280" alt="Video Title" /><br />
        <sub><b>Video Title</b></sub>
      </a>
    </td>
-->
