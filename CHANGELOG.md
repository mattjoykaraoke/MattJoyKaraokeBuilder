# Changelog

All notable changes to **Matt Joy Karaoke Builder** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.5.6] - 2027-01-01

### Added
- **ChromaLyric `.ass` Kerning / Letter Spacing Recall & Preservation (`Finishing`, `16:9 Live Preview`, `Lyrics Wiping`, `Tap Sync` & `Project Settings`):**
  - Added extraction, preservation, and live watcher recall of ChromaLyric `.ass` `Spacing` (positive and negative kerning, including `; chromalyric_style_meta:` `spacing` fallback when the `[V4+ Styles]` `Spacing` column is `0`), surfacing active kerning values (e.g., `kerning -4px`) in the `Finishing` recalled-style summary.
  - Updated `.ass` style transplant on re-export to preserve `Spacing` and inject `{\fsp<value>}` override tags on `[Events]` `Dialogue:` lines for negative kerning (stripping prior `\fsp` tags first) so negative kerning survives round-trip exports cleanly.
  - Applied resolution-scaled (`1920x1080`) recalled letter spacing across **16:9 Live Preview** (including pixmap cache invalidation and bounding-box horizontal overflow checks for negative spacing), **Lyrics Wiping** / `16:9` line-width measurement (`measure_line_16_9`), the **Tap Sync** rolling teleprompter, and the **Project Settings** style sample banner.

## [1.5.5] - 2026-12-27

### Fixed
- **ChromaLyric `.ass` Style Reflection & Import (`Finishing`, `16:9 Live Preview` & `Project Settings`):**
  - Fixed automatic `.ass` style recall and **Import Styling from .ass…** so ChromaLyric typography (`Fontname`, `Fontsize`, `Bold`/`Italic`), outline thickness, shadows (2D & Pseudo-3D), 8-digit `#AARRGGBB` transparent backgrounds, non-`StyleNN_` style names, and KBS palette/`raw_lines` all sync back into MJKB (`Project Settings`, `16:9 Live Preview`, `Lyrics Wiping` border overflow checks, `Tap Sync` header cache, and Undo history without dirtying `.kbp`).
  - Enhanced **16:9 Live Preview** to render recalled ChromaLyric 2D/3D shadows, exact ASS font sizes/outlines, color alpha/transparency, per-style outline wipe, and checkerboard transparency for `#AARRGGBB` backgrounds, while keeping **Project Settings** and **Outline Wipe** edits synced back into `ass_style_snapshot`.
  - Fixed `.ass` re-export and auto-recall so explicitly imported styling (e.g. from ChromaLyric's `*_edited.ass`) is no longer overwritten by an older `.ass` on disk, and triggered immediate watched-`.ass` checks on tab switches, window focus (`WindowActivate`), `Finishing` tab show, and ChromaLyric CLI completion (as well as restoring recalled typography when reopening `.kbp` files with a sibling `.mjkp`).

## [1.5.4] - 2026-12-27

> **Note on `.kbp` vs. `.mjkp`:** Full `.kbp` support isn't going anywhere—you can keep opening, editing, syncing, and saving native `.kbp` files for Karaoke Builder Studio compatibility anytime. That said, development is shifting toward **`.mjkp`** as the primary project format to unlock richer features that pure `.kbp` can't store (24-bit color palettes, outline wipe settings, linked vocal stems, ChromaLyric `.ass` style recall, and lossless project state).

### Added
- **`.mjkp`-First Tap Sync Finish Controls (`Tap Sync`):**
  - Updated the **Finish Sync** section with a primary **`Continue in MJKB →`** button (saving synced `.mjkp` projects in place when opened from a `.mjkp` draft, or prompting for `*.mjkp`) alongside a secondary **`Build .kbp (Legacy) →`** button for classic `.kbp` output (switching to **`Apply to .mjkp →`** and **`Apply to .kbp (Legacy) →`** when re-tapping an already-synced project).
  - Updated the end-of-sync completion prompt to default to continuing in `.mjkp`.
- **Automatic 24-Bit Extended Palette for `.mjkp` Projects:**
  - Automatically enables **24-bit Extended Palette** mode when creating or saving new `.mjkp` projects (and when loading `.mjkp` files created by **Matt Joy Karaoke Creation Suite** with `extended_palette.enabled: true`), populating 24-bit background and style colors from the project header automatically.
  - Legacy `.kbp` builds remain in **12-bit KBS Compatibility Mode** by default, and explicitly toggling 24-bit off in **Project Settings** continues to persist.

### Changed
- **First-Class `.mjkp` Anchoring & Sibling `.kbp` Sync:**
  - Opening a `.mjkp` (unsynced draft or synced project) now keeps the window, title bar, saved-project registry, and external file watcher anchored directly on the `.mjkp` file—even when a sibling `.kbp` exists.
  - Saving a `.mjkp` automatically updates any **existing** sibling `.kbp` atomically (unsynced `LYRICSV2` drafts update unsynced `LYRICSV2` siblings; synced `.mjkp` saves update sibling `.kbp` files), while never creating a `.kbp` file when none exists.
- **Project-Neutral Finishing UI (`Finishing`):**
  - Updated **`Convert .kbp to .ass`** headings, button text, tooltips, unsaved banners, and save dialog titles to **`Convert Project to .ass`**, with full `.mjkp` auto-save banner display, `.ass` output path resolution, and ChromaLyric style recall via `kbputils` without requiring a `.kbp` file on disk.

### Fixed
- **In-Place External File Reload:**
  - Clicking **Reload** on the external file-change prompt now reloads the modified `.mjkp` / `.kbp` **in place** inside the active window (including transitioning an externally synced `.mjkp` draft directly into **Lyrics Wiping**) instead of spawning a duplicate window.

## [1.5.3] - 2026-12-25

### Added
- **Standard-View Keyboard Syllable Nudging (`Lyrics Wiping`):**
  - Enabled `Q`/`W` (start border `-1`/`+1` cs) and `←`/`→` (end border `-1`/`+1` cs), plus `Shift+` for `±5` cs steps, directly in standard **Lyrics Wiping** view whenever a single syllable is highlighted (leaving **Word Adjust Mode** unchanged and ignoring multi-selections, text inputs, combos, and sliders).
  - Respects **Sticky Borders (`S`)** (including hold-to-invert), smoothly closing gaps to adjacent syllables within the same line before pushing neighbors like a sticky border without pulling them backward across the 2 cs tolerance window.
- **Undo Coalescing for Nudge Repeats (`Lyrics Wiping`):**
  - Coalesces consecutive taps or key-repeats on the same syllable and border edge into a single Undo entry with cumulative delta labeling, while separating different edges (e.g., holding `Q` then holding `→` = 2 undos), different syllables, saves, and Undo/Redo boundaries.

## [1.5.2] - 2026-12-21

### Added
- **Multi-Select Display / Remove Editing (`Display / Remove Window`):**
  - Added `Ctrl+Click`, `Shift+Click`, `Page` header clicking, left-column drag-sweeping, `Ctrl+A`, and `Escape` multi-selection across lines and pages with clear high-contrast dark-mode timeline row highlighting and a live `(N selected)` count readout.
  - Dragging any selected line's blue **Display Start** or yellow **Display End** handle shifts all selected lines by the same delta (preserving relative stagger while clamping each line to its own bounds, skipping blank spacers, supporting **Snap Gapless**, and keeping syllable wipe timings untouched).
  - Extended **Snap Start → Playhead**, **Snap End → Playhead**, **Fixed Text (No Wipe)**, **Reset Page to Default**, and **Optimize Page** to operate across all selected lines/pages, preserving multi-selection across undo/redo and edits.
- **Opt-In Whole-Window Bar Dragging (`Drag Whole Window`):**
  - Added a **Drag Whole Window** checkbox (always OFF by default on launch to prevent accidental edits) that allows dragging the body of single or multi-selected display bars to move both `display_start` and `display_end` rigidly around stationary orange syllable wipe bars, with **Snap Gapless** support on either edge and `Escape` revert.

## [1.5.1] - 2026-12-20

### Fixed
- **Scrub Audio & Direct 1.0x PCM Playback (`PySide6 6.7+ / 6.12`):**
  - Fixed `QAudio` vs `QtAudio` enum comparison mismatch in `kbp_editor/audio.py` that caused `QAudioSink.error() != NoError` to always evaluate `True`, restoring both Scrub Audio and low-latency direct `1.0x` PCM playback (and allowing scrub sink reuse after benign push-mode underruns).
- **Smooth Scrubbing During Playback (`Lyrics Wiping`, `Display / Remove`, `Tap Sync` & `Song Minimap`):**
  - Dragging the playhead (`>= 4 px`) while playing now temporarily pauses playback so **Scrub Audio** plays cleanly without WASAPI buffer-reset garble, then automatically resumes playback from the dropped position on release (while single clicks jump seamlessly and keep playing).

## [1.5.0] - 2026-12-20

### Added
- **Native ChromaLyric `.ass` Style Recall & Preservation (`Finishing` & `.mjkp`):**
  - Automatically detects and recalls ChromaLyric edits saved to the project's `.ass` file (all `[V4+ Styles]` colors, alpha/transparency, fonts, sizes, outlines/shadows, `; chromalyric_style_meta:`, and `; kbputils_background_1.0 color:`)—both live while MJKB is open and when reopening a project in a later session—mirroring background/24-bit colors and outline wipe into the 16:9 Live Preview and persisting the full style snapshot in `.mjkp` without dirtying `.kbp`.
  - Added **Preserve ChromaLyric styling (colors, background, shadows)** on `.kbp` → `.ass` re-export so fixing a missing word, glyph, or timing keeps your final ChromaLyric styling intact, saves an automatic `<name>.ass.bak` safety backup before overwriting, and silently re-bakes Pseudo-3D shadows, angled 2D shadows, and outline wipes via ChromaLyric CLI when needed.
  - Added **Import Styling from .ass…** in Finishing to pull styling from any existing `.ass` file directly into the active project (`.mjkp`), plus style-rename slot fallback matching (`StyleNN_*`).
- **3-Way Sync Audio Source Switching (`Main Audio`, `Instrumental`, `Vocal Stem`):**
  - Expanded the Audio engine and transport bar source selector to support **Main Audio**, **Instrumental**, and **Vocal Stem** tracks simultaneously, with **Load Instrumental…** in the transport bar and **File → Load Instrumental Audio…** (also auto-filling Finishing's render audio field when empty).
- **External `.kbp` / `.mjkp` File-Change Detection:**
  - Added a file watcher on the active `.kbp` / `.mjkp` project (ignoring MJKB's own saves) that prompts to **Reload** (preserving loaded audio tracks) whenever an external tool modifies the file on disk.
- **Headless CLI Export & Companion Launcher Flags:**
  - Added `python -m kbp_editor.cli` (`export-ass` with `--preserve-styling`/`--preserve-from`/`--backup`/`--chromalyric` and `render-video`) and optional hidden launcher flags (`--instrumental`, `--ass-out`, `--video-out`, `--cover`, `--tab`, `--audio-source`).

## [1.4.2] - 2026-12-19

### Fixed
- **`.ass` Export Timing & Outline Wipe Accuracy:**
  - Passed `offset=False` to `kbputils.AssConverter` so local Karaoke Builder Studio global offset settings can no longer silently shift exported `.ass` timestamps.
  - Fixed zero-duration `\t(0,0,...)` clips, explicit fill/outline alpha tags, shadow-only layer hiding, style-name comma sanitization, fixed-text `{`/`}` escaping, and palette index-0 alpha preservation.
- **Atomic Saves & Undo/Redo Reliability:**
  - Switched `.kbp`, `.mjkp`, `.ass`, and saved-project registry writes to atomic temp-file replacement with proper error handling.
  - Stripped transient `source_path` metadata from Undo/Redo snapshots so Save As followed by Undo never rewinds the active file path.
- **Lyrics Wiping, Display/Remove, Tap Sync & Preview Edge Cases:**
  - Fixed blank-spacer line preservation across shifts, page duplication, and snapping; preserved Fixed Text (lowercase style) when dragging lines between style tracks.
  - Hardened drag cancellation (`Escape` / focus loss / multi-button safety) across all timeline canvases; fixed Sticky Borders `S` release when popups/modals open.
  - Guarded shortcuts against `Ctrl`/`Alt`/`Meta` modifiers and Spacebar inside text fields; added idle confirmation before Back Line (`←`) wipes synced lines; made Clear Line / Clear All duet-pass aware.
  - Fixed `FinishingView` state preservation on Undo/Redo, background worker cancellation/shutdown, and `format_time_cs` minute-rollover rounding; fixed 16:9 Live Preview kerning-accurate wipes, `{~}` decoding, `outline == 0`, and half-open page intervals.
- **Audio Engine Stability:**
  - Added thread-safe PCM stream locking, frame alignment, WASAPI seek buffer resets, audio device hot-swap recovery, `NaN`/`Inf` and multi-channel waveform guards, and clean shutdown teardown.

### Security
- **Zip Bundle & Auto-Updater Hardening:**
  - Fixed ZipSlip path traversal checks (including prefix-collision paths and bundled audio paths) in `TapSyncDraft.import_bundle_zip`.
  - Validated every redirect hop against trusted GitHub hosts, checked download completeness against `Content-Length`, added optional SHA-256 digest verification, and fixed pre-release version sorting in the updater.

### Changed
- **Performance & Rendering Polish:**
  - Switched 16:9 Live Preview to tight bounding-box LRU pixmap caching; added HiDPI (`devicePixelRatioF`) and `weakref` caching to waveforms and the song minimap.
  - Cached resolved `KbpHeader` and retained teleprompter caches on timestamp-only taps; paused Finishing `.ass` polling while hidden; stored bundled audio uncompressed (`ZIP_STORED`) in `.zip` exports; enabled `-movflags +faststart` on MP4 renders.
- **Dependencies, Packaging & Cleanup:**
  - Updated Python requirement to 3.12+ (tested on 3.13 / 3.14), switched runtime dependencies to `PySide6-Addons>=6.12.0,!=6.12.1` (avoiding an upstream `6.12.1` `QPlainTextEdit.document()` hang on Windows), split `requirements.txt` and `requirements-dev.txt`, and added unused Qt6 module excludes to `packaging/MattJoyKaraokeBuilder.spec`.
  - Updated `README.md` for the `.exe` installer, fixed the clone URL, and removed dead code and duplicated helpers across the codebase.

## [1.4.1] - 2026-12-19

### Changed
- **Updated Application & File Icons:**
  - Refreshed the application icon (`app_icon.ico`) and `.mjkp` project file icon (`mjkp_icon.ico`), and added a dedicated `.kbp` project file icon (`kbp_icon.ico`).
  - Updated Windows installer file-type and Default Apps registrations so `.mjkp` and `.kbp` files consistently display their dedicated icons in Windows Explorer.

## [1.4.0] - 2026-12-17

### Added
- **Optional Outline Wipe (`16:9 Live Preview`, `Finishing` & `.ass` / Video Export):**
  - Added a synchronized **`Outline`** toggle in the **16:9 Live Preview** hover bar (right after `Safe` and `BG`) and an **`Include Outline Wipe in .ass / Video`** checkbox in **Finishing**, defaulting to **OFF** per project so standard single-layer `.ass` output remains unchanged unless enabled.
  - Persists per project in companion `.mjkp` files and `QSettings` (keeping `.kbp` files pure native KBS format).
  - When enabled, exports smooth left-to-right `\iclip`/`\clip` ASS layers (`Effect=ChromaOutlineWipe`) rendered natively by FFmpeg/`libass` with zero changes to the FFmpeg render command, while keeping original `\k`/`\kf` timings intact for lossless editing.
  - Always writes each style's **Highlight Outline** color into `; chromalyric_style_meta:` so [ChromaLyric](https://github.com/mattjoykaraoke/ChromaLyric) receives MJKB's wipe-outline color even if Outline Wipe is initially toggled off.
  - **Project-Wide vs. Per-Style Control:** In MJKB, the Outline Wipe toggle applies project-wide across all non-fixed styles (each style uses its own **Highlight Outline** color from **Project Settings**; to make a specific style look like Outline Wipe is off while keeping it on for others, set that style's **Highlight Outline** color equal to its **Base Outline**). For granular per-style Outline Wipe toggling and color/shadow editing, open the exported `.ass` in **ChromaLyric**.

## [1.3.0] - 2026-12-15

### Added
- **Project Settings Dialog (`⚙` in `Lyrics Wiping`) — Top Margin & Line Spacing:**
  - Added a modular **Project Settings** dialog with live **Top Margin** and **Line Spacing** controls, live **16:9 Preview** updates, atomic **Cancel** rollback, **Reset Defaults**, and a per-typeface **16:9 Vertical Fit** readout.
- **16:9 Vertical Border Overflow Detection (`Tap Sync`, `Lyrics Wiping` & `16:9 Live Preview`):**
  - Added vertical safe-area bounds and overflow detection matching `kbputils` 1080p coordinates across **Tap Sync** (sidebar page tree & **Edit Page Lyrics** dialog), **Lyrics Wiping** (sidebar tree & tooltips), and **16:9 Live Preview** (top/bottom safe-area guides, red overflow edge shading, and `OVERFLOW` HUD), dynamically recalculating whenever a style's typeface or font size changes.
- **Style Renaming, Dynamic Style Creation (`[A]`–`[T]`) & Style Removal (`Project Settings`):**
  - Rename any KBP style inline (reflected immediately across style dropdowns, context menus, timeline tracks, and exported `.ass` style names).
  - Add new styles dynamically beyond `[D]` up to `[T]` (`Style19`) via **`+ Add Style`**, or remove unused/unwanted styles via per-row **`✕`** with in-use confirmation warnings that automatically reassign affected lines up to the next available style (preserving lowercase fixed-text flags).
- **Style Font & Color Editor, KBS 12-Bit Compatibility Mode & 24-Bit Extended Palette:**
  - Click any style badge (`[A]`–`[T]`), dual **`Base|Hi`** swatch, or typeface button in **Project Settings** to edit font family, size, Bold/Italic, **ALL CAPS**, **`Apply Font to All Styles`**, and all four karaoke colors (**Base Text**, **Base Outline**, **Highlight / Wipe**, and **Highlight Outline**) with a live karaoke sample banner.
  - Added a **Background** color picker, **KBS Compatibility Mode** (strict 12-bit RGB `0–15` picker with automatic 16-slot palette packing), **Extended Palette (24-bit)** toggle (saving closest 12-bit colors in `.kbp` while exporting exact 24-bit RGB colors and `; kbputils_background_1.0 color: #RRGGBB` verbatim to `.ass` for ChromaLyric), and **Revert Colors**.
- **Saved Project Themes & Default Theme (`Project Settings` & New Projects):**
  - Added a **Theme** selector with six built-in KBS-compatible themes (`Standard Default`, `Duet Default`, `Midnight Neon`, `Sunset Stage`, `Emerald Lounge`, and `Classic Stage Blue`) plus user-saved custom themes, **`Save Theme…`**, **`Set Default`** (applied automatically to new non-duet projects), and **`Delete`**, persisting style names, fonts, colors, background color, and Extended Palette mode together.
- **Auto-Synced Companion `.mjkp` Sidecar & Standalone Synced `.mjkp` Projects:**
  - Keeps `.kbp` files 100% pure native KBS format (`HEADERV2` with zero custom comment lines) while automatically creating/updating a sibling `<Song>.mjkp` alongside `<Song>.kbp` whenever **Extended Palette (24-bit)** is enabled (or when a sibling `.mjkp` already exists).
  - Synced `.mjkp` files retain a lossless project snapshot (display/remove windows, blank spacers, offsets, 24-bit colors, and main/vocal audio paths), can be opened directly into **Lyrics Wiping** even if the `.kbp` is moved or deleted, saved in place with `Ctrl+S`, exported verbatim to `.ass`, and are labeled **`Synced .mjkp`** in **Project Organizer** (including `.zip` bundle export).

## [1.2.1] - 2026-12-15

### Added
- **Multi-Select Line Styling in Lyrics Wiping Sidebar (`Lyrics Wiping`):**
  - Enabled `Ctrl+Click`, `Shift+Click`, and drag multi-selection in the **Lyrics Wiping** left-hand lyrics panel so you can batch-assign track styles (`[A]`–`[F]`) or toggle **Fixed Text (No Wipe)** across multiple lines at once (including across pages, automatically skipping blank spacer lines).
  - Synced sidebar multi-selection with the timeline canvas and ribbon **Style** dropdown (displaying `Mixed` when selected lines have differing styles, applying any picked style to all selected lines, and preserving multi-selection across edits and Undo/Redo).
  - Preserved multi-selection when right-clicking a selected line in the sidebar to show **`Set Line Style (N Lines)`** and **`Fixed Text (No Wipe) (N Lines)`**, while right-clicking an unselected line collapses to that single line's menu.
- **KBS Underscore Joiner (`_`) Support (`Tap Sync`, `Lyrics Wiping` & `.ass` Export):**
  - Added support for single mid-syllable underscore joiners (e.g. `he/llo_there`) to combine adjacent words/syllables into a single tap/wipe chunk across Tap Sync lyric input/page editing and Lyrics Wiping add/edit dialogs, while preserving decorative underscore runs like `____` and `f___ing`.
  - Automatically normalizes mid-syllable underscores when opening `.kbp` files (with automatic `.bak` backup and status bar reporting), building from Tap Sync, and exporting to `.ass`, and encodes internal spaces back to `_` when editing page lyrics in Tap Sync.

## [1.2.0] - 2026-12-12

### Added
- **One-Click Blank Spacer Line Before Current Line (`Lyrics Wiping`):**
  - Added a **`+ Blank`** button in the **Lines** ribbon section and **`Add Blank Line Before`** in the line right-click menu (both sidebar navigator and timeline line header) to insert a blank `0/0` spacer line immediately before the selected line.
  - Preserved the horizontal timeline scroll position when selecting `(blank spacer)` rows in the sidebar navigator instead of jumping to `0:00`.
- **Spring-Loaded `S` Shortcut for Sticky Borders (`Lyrics Wiping`):**
  - Added an `S` keyboard shortcut for **`Sticky Borders (S)`** supporting both **quick tap** (`< 250 ms` with no drag/nudge, toggling and saving the default) and **hold** (deadman's switch that temporarily inverts Sticky Borders while held and reverts on release whenever held `≥ 250 ms` or whenever a syllable drag or Word Adjust Mode border nudge occurs).
  - Supports live mid-drag neighbor attach/detach and ignores `Ctrl+S` / `Alt+S` / `Meta+S`, text-input widgets, open dialogs/menus, and window focus loss.

### Changed
- **Exact `0 cs` Abutment for Appended Lead-In Glyphs:**
  - Updated `Line.prepend_glyph` so appended lead-in glyphs (`➣➣➣` 135 cs, `••` 68 cs) end at `word.start` (`0 cs` gap) instead of leaving a `1 cs` gap (`word.start - 1`).

### Fixed
- **Open Synced `.kbp` Projects at Start of Track (`00:00.00`):**
  - Reset horizontal scroll to `0` (`00:00.00`) and playhead to `0.0` (with `Page 1` visible at the top of the sidebar tree) when opening a synced `.kbp` file or building from Tap Sync, instead of centering on the midpoint of line 1 before initial window layout completed, while keeping `preserve_view=True` intact on edits and Undo/Redo.

## [1.1.11] - 2026-12-05

### Fixed
- **16:9 Live Preview Row Grid Alignment (Progress Bars & Oversized Styles):**
  - Updated `PreviewCanvas` to use the exact fixed KBP / `kbputils` row pitch (`(line_spacing + 19.0) * VIDEO_CDG_SCALE_Y`) instead of clamping `row_pitch` to each line's own font height (`fm.height() * 1.25`), fixing oversized styles such as large-font `____` progress bars being pushed off the bottom of the 1080p preview frame and aligning vertical line spacing across all pages with the rendered `.ass` video output.

## [1.1.10] - 2026-12-03

### Fixed
- **Exact Sample-Aligned Waveform Rendering (No Late-Song Drift):**
  - Fixed progressive rightward waveform drift on 44.1 kHz (and other non-200-divisible sample rate) audio tracks—where flooring `samples_per_bucket` (`44100 / 200 = 220.5 → 220`) shifted waveforms up to `~0.65 s` late by 4:47 and caused 44.1 kHz / 48 kHz main and vocal stems to drift apart—by computing exact integer sample bucket boundaries with `np.maximum.reduceat`, preserving the tail of the song, and guarding scrub PCM decimation to even sample rates.
- **Waveform End-of-Track Cutoff & Tile Resize Alignment:**
  - Prevented the final waveform bar from repeating past the end of the audio, used exact floor/ceil bucket slicing in `draw_waveform_layer`, and rebuilt cached waveform tiles when a timeline widens past the cached tile width.

## [1.1.9] - 2026-12-01

### Added
- **Snap Gapless Checkbox for Manual Window Dragging (`Display / Remove Window`):**
  - Added a **Snap Gapless** toggle (enabled by default, persisted across sessions) that magnetically snaps dragged Display Start / Display End handles to 1 cs after the previous page finishes (or 1 cs before the next page starts) with a live dashed **`Gapless`** visual guide for zero-overlap, zero-blank transitions.

### Changed
- **Gapless `< 10s` Page Transitions in Optimized Windows:**
  - Raised the default **Optimized Windows** audio gap threshold (`Gap ≥`) from `300 cs` (`3.0 s`) to `1000 cs` (`10.0 s`) and pulled subsequent pages with `< 10 s` gaps (including pages starting with lead-in glyphs) to start immediately after the previous page finishes (`prev_page.display_end + 1`) so there is no blank background between pages, while keeping the shorter glyph lead-in and standard lead-in behavior for `≥ 10 s` instrumental breaks.
- **Consistent Green Lead-In Highlights for Glyph Pages:**
  - Preserved green lead-in highlights across **Display / Remove Window** (page header and first-line lead-in bar), **Lyrics Wiping**, and the **Song Minimap** for all pages starting with a lead-in glyph, including `< 10 s` gapless-transition pages.

### Fixed
- **Prevent `Ctrl+Z` from Erasing Partial Tap Sync Progress:**
  - Cleared stale pre-sync lyric-edit undo/redo snapshots as soon as tap-sync timings or duet line styles change, and disabled `Ctrl+Z` (with a status bar hint pointing to `Z` / `Backspace` without `Ctrl` for per-syllable undo, since `Ctrl` ends the current phrase) while syncing or when partial sync timestamps exist.

## [1.1.8] - 2026-11-30

### Added
- **Toggleable 16:9 Safety Lines & `OVERFLOW` HUD in Live Preview:**
  - Added dashed 16:9 safe-area border guides (with red edge shading and a red `OVERFLOW` HUD status pill when any displayed line exceeds the border), toggleable on or off directly from the preview HUD (by clicking the top-left HUD pill or the hover **`Safe`** button, remembered across sessions).
- **Color-Coded Border Overflow Indicators & Per-Page Ignore in Lyrics Wiping:**
  - Highlighted near-border (`≥95%`, amber with `⚠` prefix) and overflowing (`>100%`, crimson with `✕` prefix) lines directly in the **Lyrics Wiping** left panel with per-line 16:9 width tooltips while preserving Duet `[B]`–`[F]` style text colors.
  - Added a clickable **`N over border`** tag on page headers to choose **Ignore Warning for Page X** (restorable via the page header's right-click menu; non-serialized so `.kbp` output stays unchanged).

### Changed
- **True 1:1 ASS Font Scaling & No Auto-Shrinking in 16:9 Preview & Width Meters:**
  - Unified 16:9 line measurement and **16:9 Live Preview** rendering to match `kbputils` 1080p `.ass` font height and outline scaling (`Fontsize: 84`, `Outline: 10` for default `Arial 12pt Bold`) and removed automatic font shrinking in the Live Preview so overflowing lines visibly cross and clip at the edges.
- **95% Near-Border Threshold & Consistent `(N lines)` Synced Preview HUD:**
  - Raised the near-border warning prefix threshold from `90%` to `95%` across **Tap Sync** and **Lyrics Wiping**, and added `({n} lines)` to the synced **16:9 Live Preview** HUD to match the unsynced **Tap Sync** preview.

## [1.1.7] - 2026-11-28

### Changed
- **Faster Word Double-Click Threshold in Lyrics Wiping:**
  - Lowered the double-click interval required to open the **Edit Syllable** dialog on the **Lyrics Wiping** timeline to `250 ms` (and ignored clicks immediately following a drag), forwarding slower second clicks as normal single clicks/drags so rapid timeline adjustments no longer accidentally open the editor.

### Fixed
- **Shared Drag Handle Priority for Highlighted Words in Lyrics Wiping:**
  - Fixed timeline handle hit-testing so the currently highlighted/selected word always takes priority on a shared border with an adjacent word (including across line boundaries), letting you pull a highlighted word's edge away without first moving the neighboring word.
  - Improved tie-breaking for unselected shared borders (preferring the side the cursor is on) and narrow syllables (preferring the closer edge).
- **Open Output / Video Folder on Windows Paths with Spaces:**
  - Fixed **Open Video Folder** and **Open Output Folder** buttons in **Finishing** opening Windows **Documents** instead of the output folder when the file path contained spaces (by passing `/select,` and the normalized path as separate arguments to `explorer.exe`).

## [1.1.6] - 2026-11-28

### Added
- **Playback Speed-Up Options & Quick `100%` Reset:**
  - Expanded the bottom transport bar **Speed** selector with `125%`, `150%`, `175%`, and `200%` playback speeds (alongside `50%`, `75%`, and `100%`), plus a **`100%`** reset button right next to it.
- **Total Duration in Transport Time Readout:**
  - Updated the bottom-right playhead readout to show both current time and total song end time while preserving the centiseconds display (e.g. `01:46.67 / 06:00.00 (10667 cs)`).
- **Full-Page 16:9 Live Preview in Tap Sync:**
  - Opening the **16:9 Preview** (`F9` or the bottom bar button) while on the **Tap Sync** tab now displays the entire page currently being worked on using the draft's KBP header, font, margins, styles, and duet zone layout—without splitting overflow lines so pages with more than 6 lines visibly show clipping—updating live as you navigate or edit pages.

### Fixed
- **Top Song Overview Minimap & Zoomed-Out Playhead Tracking:**
  - Fixed a sub-pixel repaint threshold bug in the top song overview seek bar (and zoomed-out **Display/Remove** and **Lyrics Wiping** timelines) that prevented the red playhead line from advancing during continuous playback.

## [1.1.5] - 2026-11-28

### Added
- **Custom Background Image for MP4 Video Export:**
  - Added an optional **Background Image** picker (with Browse, Clear, and drag-and-drop onto the **Make Video** panel) in **Finishing → Make Video** to render `.png`/`.jpg`/`.bmp`/`.webp` backgrounds scaled and cropped to `1920×1080` at `60 fps` instead of a solid color (disabled automatically in Transparent MOV mode).
- **Live Video Render Progress & Quick Playback:**
  - Added a live `0–100%` progress bar in **Finishing → Make Video** driven by FFmpeg's encoded timestamp, plus **`▶ Play Video`** buttons in both **Make Video** and **Add Title Card** to open rendered videos directly in your default media player.
- **External Tool Paths Dialog (`⚙ Tool Paths…`):**
  - Added a **Tool Paths…** configuration dialog in the **Finishing** header to inspect, override, or auto-detect `ChromaLyric.exe` and `ffmpeg.exe` paths (including NVIDIA NVENC vs. CPU `libx264` detection status).
- **Direct Unsynced `.kbp` Saving from Tap Sync:**
  - Opening an unsynced `LYRICSV2` `.kbp` file in **Tap Sync** now tracks its source path in the window title and lets **Save (`Ctrl+S`)** / **Save As** write lyric edits directly back to `.kbp` (preserving `HEADERV2` styles and metadata) until sync timestamps or Duet Mode are added, and pre-fills the source `.kbp` path when building the final synced project.

### Changed
- **Preview Playback vs. Record-Armed Tap Sync (`Space` vs. `Shift+Space`):**
  - Changed `Space` in idle **Tap Sync** to toggle preview **Play / Pause** (auto-rewinding from end-of-track), and moved starting/pausing active syncing to **`Shift+Space`** or the red **`● Start Sync (Shift+Space)`** button (`Space` continues to tap syllables while syncing).
  - Added `↑` / `↓` arrow-key line stepping in idle and locked **Tap Sync**, and prevented transport, page-bar, audio, zoom, and sidebar controls from stealing `Space` focus.
- **Require Main Audio Before Tap Syncing:**
  - Disabled **Start Sync**, **Back Line**, **Re-tap Line**, and **Undo Tap** until Main Audio is loaded, with a clear teleprompter prompt (`⚠ LOAD MAIN AUDIO`) to prevent accidental silent syncing.
- **Auto-Save `.kbp` Before `.ass` Conversion:**
  - Clicking **Convert KBP → ASS** in **Finishing** now automatically saves the active `.kbp` project first (or prompts to save if unsaved) so the generated `.ass` always matches your latest edits.
- **16:9 Overflow Note in Edit Page Lyrics:**
  - Added a hint when a line exceeds the 16:9 border in **Edit Page Lyrics** noting that font size can also be adjusted later in ChromaLyric if you prefer not to split the line.

### Fixed
- **MP4 Audio Compatibility for `.wav` / `.ogg` Sources:**
  - Automatically encodes `.wav` and `.ogg` audio tracks to `256 kbps` AAC when rendering `.mp4` videos instead of attempting an incompatible stream copy.

## [1.1.4] - 2026-11-27

### Added
- **16:9 Safe-Area Page Borders & Width Warnings in Tap Sync:**
  - Added vertical 16:9 safe-area guide borders to the **Tap Sync** rolling teleprompter, scaled 1:1 from the active `.kbp` style template font and margins (`1920×1080` logical width matching the Live Preview).
  - Renders the active teleprompter line in the active KBP style font (including uppercase mode) with crisp border ticks and a live width percentage readout that flags lines approaching (`≥90%`, amber) or exceeding (`>100%`, red) the 16:9 border.
  - Highlights near-border and overflowing unsynced lines in the sidebar tree with per-line 16:9 width tooltips (`%` and active font/size), updating automatically when switching `.kbp` style templates.
- **Double-Click Single-Page Lyrics Editor in Tap Sync:**
  - Double-clicking any line in the **Tap Sync** teleprompter or any page/line in the sidebar opens a focused **Edit Page Lyrics** dialog (`Ctrl+Enter` to apply) with live 16:9 border-fit feedback for the widest line on the page.
  - Supports inserting blank lines to split a page into multiple pages (or clearing all text to remove an empty page) while preserving styles, alignment, and existing syllable timestamps on unchanged lines, keeping focus on the edited page.
- **Undo / Redo for Tap Sync Lyric Edits (`Ctrl+Z` / `Ctrl+Y` / `Ctrl+Shift+Z`):**
  - Added Undo/Redo history for Tap Sync lyric edits (both full **Edit Lyrics** and single-page **Edit Page Lyrics**), wired into the **Edit** menu with descriptive action labels.
  - Scoped main-window Undo/Redo shortcuts to `WindowShortcut` so modal text editors retain native `Ctrl+Z` / `Ctrl+Y` text editing.

## [1.1.3] - 2026-11-27

### Added
- **Move Line Up / Down (Within & Across Pages):**
  - Added **Move Line Up (`Alt+Up`)** and **Move Line Down (`Alt+Down`)** in the **Lyrics Wiping** ribbon (**Lines** → `↑` / `↓`), the line right-click menu (sidebar & timeline canvas), and the **Edit** menu so duplicated or existing lines can be shuffled to any slot within a page or across page boundaries (automatically removing any source page left empty).
  - Keeps syllable timestamps unchanged and preserves whole-line selection after each move so you can duplicate a repeating line, shuffle it into its target row or page, and immediately drag it to its singing position.
  - *Note on Auto-Reset Display:* Because shuffling preserves the line's original timestamps, if **Auto-Reset Display** is enabled, the page's display windows may look temporarily out of order until you drag the moved line forward to where it is actually sung — once dragged into place, the display windows recalculate cleanly.

## [1.1.2] - 2026-11-27

### Added
- **GitHub Release Update Checker & In-App Installer:**
  - Automatically checks GitHub Releases in the background on startup (at most once every 24 hours, failing silently when offline) and displays a dismissible top banner when a newer release is available.
  - Supports **Download & Install** directly from the banner (downloading the Windows `.exe` installer with a cancellable progress dialog, prompting to save unsaved work, and launching the installer cleanly), with automatic fallback to opening the GitHub Release page.
  - Includes a **What's New** release notes viewer, **Skip Version** option, and a new **Help** menu (**Check for Updates…**, **Check for Updates Automatically on Startup**, and **About** with a **Check for Updates…** button).

### Changed
- **Instant Low-Latency `1.0x` Audio Playback:**
  - Replaced `QMediaPlayer` for `1.0x` playback with a persistent, pre-warmed `QAudioSink` streaming full-quality in-memory int16 PCM (`25 ms` hardware buffer), enabling sub-millisecond play/pause, instant range previews, seamless main/vocal audio switching, and zero-debounce seeking without WASAPI reopen delays.
  - Upgraded playhead clock tracking to ~120 fps (`8 ms` polling) using hardware-interpolated `processedUSecs()`, and tightened `QMediaPlayer` warm-up and phase-lock slew when playing at slower speeds (`50%` / `75%`).
- **Optimized 120 fps Timeline & Minimap Rendering:**
  - Switched playhead updates on **Lyrics Wiping**, **Display / Remove Window**, and the **Song Minimap** from full-widget repaints to targeted dirty-strip redraws around the old and new playhead positions, skipping sub-pixel no-ops.
  - Clipped **Lyrics Wiping** grid and time-ruler painting to the active repaint region and deduplicated transport time-label text updates.

## [1.1.1] - 2026-11-24

### Added
- **Split-Screen Duet Zones (`🎭 Duet Zones`):**
  - Reserves the **Top Half (Rows 1–3)** for **`[A]` Singer 1** and **Bottom Half (Rows 4–6)** for **`[B]` Singer 2** via native KBP `down` (`offset_y`) coordinates, keeping Singer 2 anchored at Row 4 even on solo pages without inserting blank spacer lines.
  - Places **`[C]` Together** in whichever 3-row zone is free when sharing a page, or across the full 6-row screen when alone.
  - Auto-splits overflowing $>3$-line singer blocks across pages (paired by singing timestamp) while letting overlapping lines sustain uninterrupted across the other zone's page transitions.
  - Added a **`🎭 Duet Zones`** toggle (with `↑` / `↓` zone indicators) and **`Re-Split & Align Zones`** button on the **Display / Remove Window** tab, auto-enabled when building from Tap Sync Duet Mode and auto-detected when reopening saved Duet `.kbp` files.
- **Call-and-Response Duet Window Optimization:**
  - Pulls upcoming response `display_start` times back into unused screen zones so Call & Response lines appear together at the start of an exchange instead of popping in mid-line.
  - Checks row clearing across all prior pages independently per zone and restricts the `25 cs` pre-glyph shrink to true full-song instrumental breaks.

## [1.1.0] - 2026-11-23

### Added
- **Tap Sync Duet Mode (`🎭 Duet Mode`):** Full two-pass duet syncing workflow for concurrent/overlapping singers:
  - **Interactive Duet Setup:** Assign lines to **`[A]` Singer 1** (default, Red/White), **`[B]` Singer 2** (Blue/White), and **`[C]` Sung Together** (Purple/White) by clicking lines directly on the teleprompter, multi-selecting in the sidebar, or pressing `1` / `2` / `3`, then click **`✓ Ready to Sync`**.
  - **Two-Round Rolling Sync:** **Round 1** highlights `[A]` and `[C]` in color while greying out `[B]`; **Round 2** rewinds and highlights `[B]` while greying out `[A]` and `[C]` without overwriting Round 1 timings (including pass-isolated `Back Line`, `Undo Tap`, and pre-roll).
  - **Scrollable Teleprompter & Split-Lane Waveform:** Scroll through greyed-out lines anytime with the mouse wheel (snapping back on the next tap), and view `[A]` (top, red) and `[B]` (bottom, blue) side-by-side on the live lookahead waveform.
  - **Duet `.kbp` / `.ass` Export Palette:** Automatically builds Duet styles with light-tinted unwiped base colors (`#FFCCCC` / `#CCEEFF` / `#EECCFF`) so singers can see upcoming parts before the wipe, paired with vivid Red / Blue / Purple wipes (`#FF3333` / `#3388FF` / `#BB44FF`), while inheriting font, outline, margin, and background settings from any selected `.kbp` template.

## [1.0.1] - 2026-11-23

### Added
- **KBP Fixed Text (No Wipe) support:** Lowercase style letters (`a`–`z`) are now recognized and rendered without wiping in the Live Preview, with **Fixed** toggles in the Lyrics Wiping ribbon, Add Line dialog, Display / Remove Window tab, and both sidebar & canvas right-click menus.
- **Blank Spacer Line option in Add Line:** Added a **Blank Spacer Line (vertical gap)** checkbox and **Before / After Selected Line** position selector to the **Add Line** dialog.
- **Universal lead-in glyph detection:** Any leading non-alphanumeric symbol or countdown bar (e.g., `▅▅▅▅▅▅▅`, `➤`, `▶`, `➣➣➣`, `••`) is automatically flagged as a glyph, highlighted in Lyrics Wiping, and supported by **Optimized Windows**.

### Changed
- **Cleaner right-click menus in Lyrics Wiping:** Unified sidebar and main-screen context menus so Line, Word/Syllable, and Page right-click menus each show only relevant actions (including **Delete Line** and **Split Page Here** on Line menus, and **Split Line at This Syllable** on Word menus).
- **Duplicate Line & Duplicate Page:** Now preserve the original line/page style(s) instead of auto-advancing to the next style.

### Fixed
- **Spacebar play/pause:** Fixed pausing during silent playback (when no audio file is loaded) and prevented playback / Fixed toolbar controls from stealing Spacebar focus.
- **Blank spacer lines (`0/0`):** Empty layout-spacer lines (top, middle, or bottom of a page) stay pinned at `0–0` and no longer corrupt page lead-in timings or row-clear checks during **Reset / Optimized Windows**.
- **Fixed-text page handoffs:** Fixed header lines now clear right before the next page's lead-in starts, preventing duplicate overlapping headers and zero-lead-in page pop-ins.
- **Live Preview row alignment:** Switched the 16:9 Live Preview to KBS / `.ass` top-anchored row positioning (honoring per-line `right`/`down` offsets) so cross-page transitions with different line counts no longer shift vertically or overlap.

## [1.0.0] - 2026-11-22

### Added
- Initial release of **Matt Joy Karaoke Builder**.
