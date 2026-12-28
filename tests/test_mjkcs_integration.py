from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication

import main as mjkb_main
from kbp_editor.cli import main as cli_main
from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES
from kbp_editor.ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def _make_sample_kbp(tmp_path: Path, name: str = "Artist - Song.kbp") -> Path:
    raw = []
    for ln in DEFAULT_KBP_HEADER_LINES:
        if ln.startswith("Title"):
            raw.append("Title     Song")
        elif ln.startswith("Artist"):
            raw.append("Artist    Artist")
        else:
            raw.append(ln)
    proj = KbpProject(
        header=KbpHeader.parse(raw),
        pages=[
            Page(
                lines=[
                    Line(
                        "C",
                        "A",
                        100,
                        350,
                        syllables=[
                            Syllable("Hel", 120, 180),
                            Syllable("lo ", 180, 240),
                            Syllable("world", 240, 300),
                        ],
                    )
                ]
            )
        ],
    )
    p = tmp_path / name
    proj.save(p)
    return p


def test_parse_cli_args_hidden_integration_flags() -> None:
    args = mjkb_main.parse_cli_args(
        [
            "song.kbp",
            "--audio",
            "main.flac",
            "--vocal",
            "vocals.flac",
            "--instrumental",
            "inst.flac",
            "--ass-out",
            "video/song.ass",
            "--video-out",
            "video/song.mp4",
            "--cover",
            "cover.jpg",
            "--tab",
            "finishing",
        ]
    )
    assert args.file == "song.kbp"
    assert args.audio == "main.flac"
    assert args.vocal == "vocals.flac"
    assert args.instrumental == "inst.flac"
    assert args.ass_out == "video/song.ass"
    assert args.video_out == "video/song.mp4"
    assert args.cover == "cover.jpg"
    assert args.tab == "finishing"


def test_cli_export_ass_from_kbp_and_synced_mjkp(tmp_path: Path) -> None:
    kbp_path = _make_sample_kbp(tmp_path)
    ass_out = tmp_path / "Video" / "Artist - Song.ass"

    rc = cli_main(["export-ass", str(kbp_path), "--out", str(ass_out), "--json"])
    assert rc == 0
    assert ass_out.is_file()
    text = ass_out.read_text(encoding="utf-8-sig")
    assert "[Script Info]" in text

    # Also verify synced .mjkp input directly
    mjkp_path = tmp_path / "Artist - Song.mjkp"
    mjkp_path.write_text(
        json.dumps(
            {
                "version": 1,
                "synced_kbp_text": kbp_path.read_text(encoding="utf-8"),
                "outline_wipe_enabled": True,
            }
        ),
        encoding="utf-8",
    )
    ass_out_2 = tmp_path / "Video" / "FromMjkp.ass"
    rc2 = cli_main(["export-ass", str(mjkp_path), "--out", str(ass_out_2)])
    assert rc2 == 0
    assert ass_out_2.is_file()
    assert "chromalyric_style_meta:" in ass_out_2.read_text(encoding="utf-8-sig")


def test_finishing_view_launch_context_and_tab(tmp_path: Path) -> None:
    _ensure_qapp()
    kbp_path = _make_sample_kbp(tmp_path)
    inst_path = tmp_path / "Artist - Song (Instrumental).flac"
    inst_path.write_bytes(b"fake")
    cover_path = tmp_path / "cover.jpg"
    cover_path.write_bytes(b"fake")
    ass_out = tmp_path / "Video" / "Artist - Song.ass"
    vid_out = tmp_path / "Video" / "Artist - Song.mp4"

    win = MainWindow(
        initial_file=str(kbp_path),
        initial_instrumental=str(inst_path),
        initial_ass_out=str(ass_out),
        initial_video_out=str(vid_out),
        initial_cover=str(cover_path),
        initial_tab="finishing",
    )
    try:
        assert win._tabs.currentWidget() is win.finishing_view
        assert win.finishing_view._vid_audio_edit.text() == str(inst_path)
        assert win.finishing_view._vid_out_edit.text() == str(vid_out)
        assert win.finishing_view._extract_edit.text() == str(cover_path)
        assert str(ass_out) in win.finishing_view._source_lbl.text()
    finally:
        win.finishing_view.shutdown()
        win.close()


def test_external_file_watcher_ignores_self_save_and_detects_external_edit(
    tmp_path: Path, monkeypatch
) -> None:
    _ensure_qapp()
    kbp_path = _make_sample_kbp(tmp_path)
    win = MainWindow(initial_file=str(kbp_path))
    try:
        assert win._watched_project_path == kbp_path
        initial_stat = win._watched_project_stat
        assert initial_stat is not None

        # Self-save must update _watched_project_stat and NOT trigger external reload prompt
        prompted = []
        monkeypatch.setattr(
            "kbp_editor.ui.main_window.QMessageBox.exec",
            lambda self: prompted.append(self.windowTitle()) or 0,
        )
        assert win.save_kbp() is True
        win._check_watched_project_file()
        assert prompted == []

        # External modification must trigger the prompt
        time.sleep(0.02)
        kbp_path.write_text(kbp_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        st = kbp_path.stat()
        os.utime(kbp_path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        win._check_watched_project_file()
        assert prompted == ["File Modified Externally"]
    finally:
        win.finishing_view.shutdown()
        win.close()


def _write_tiny_wav(path: Path, freq_hz: float = 440.0, duration_s: float = 0.2) -> Path:
    import math
    import struct
    import wave

    sr = 8000
    n_samples = int(sr * duration_s)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n_samples):
            val = int(8000 * math.sin(2.0 * math.pi * freq_hz * i / sr))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return path


def test_three_way_audio_sources_and_cli_audio_source_flag(tmp_path: Path) -> None:
    _ensure_qapp()
    kbp_path = _make_sample_kbp(tmp_path)
    main_wav = _write_tiny_wav(tmp_path / "main.wav", 440.0)
    inst_wav = _write_tiny_wav(tmp_path / "inst.wav", 330.0)
    vocal_wav = _write_tiny_wav(tmp_path / "vocal.wav", 660.0)

    args = mjkb_main.parse_cli_args(
        [
            str(kbp_path),
            "--audio",
            str(main_wav),
            "--instrumental",
            str(inst_wav),
            "--vocal",
            str(vocal_wav),
            "--audio-source",
            "vocal",
        ]
    )
    assert args.audio_source == "vocal"

    win = MainWindow(
        initial_file=args.file,
        initial_audio=args.audio,
        initial_vocal=args.vocal,
        initial_instrumental=args.instrumental,
        initial_audio_source=args.audio_source,
    )
    try:
        assert win.audio.has_main_audio
        assert win.audio.has_instrumental_audio
        assert win.audio.has_vocal_audio
        assert win.audio.active_source == "vocal"
        assert win.audio.use_vocal_audio is True
        assert win._audio_src_combo.currentData() == "vocal"

        # Switch to instrumental via combo box
        inst_idx = win._audio_src_combo.findData("instrumental")
        assert inst_idx >= 0
        win._audio_src_combo.setCurrentIndex(inst_idx)
        assert win.audio.active_source == "instrumental"
        assert win.audio.active_waveform is win.audio.instrumental_waveform

        # Switch back to main via combo box
        main_idx = win._audio_src_combo.findData("main")
        win._audio_src_combo.setCurrentIndex(main_idx)
        assert win.audio.active_source == "main"
        assert win.audio.active_waveform is win.audio.main_waveform
    finally:
        win.finishing_view.shutdown()
        win.close()


def test_unsynced_mjkp_watched_and_reloads_in_place_when_externally_synced(
    tmp_path: Path, monkeypatch
) -> None:
    from kbp_editor.tap_sync import TapSyncDraft

    _ensure_qapp()
    kbp_sample = _make_sample_kbp(tmp_path)
    synced_kbp_text = kbp_sample.read_text(encoding="utf-8")
    kbp_sample.unlink()

    mjkp_path = tmp_path / "Artist - Song.mjkp"
    draft = TapSyncDraft.from_lyrics_text("Hel/lo world")
    draft.artist = "Artist"
    draft.title = "Song"
    draft.save_json(mjkp_path)

    win = MainWindow(initial_file=str(mjkp_path))
    win._skip_close_confirm = True
    try:
        assert win._tabs.currentWidget() is win.tap_sync_view
        assert win._watched_project_path == mjkp_path
        assert win.project is None

        # Externally sync the .mjkp (like Matt Joy Lyric Sync does)
        raw = json.loads(mjkp_path.read_text(encoding="utf-8"))
        raw["synced_kbp_text"] = synced_kbp_text
        mjkp_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")
        st = mjkp_path.stat()
        os.utime(mjkp_path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))

        launched_new = []
        monkeypatch.setattr(win, "_launch_new_window", lambda p: launched_new.append(p) or True)

        def _click_reload(self):
            for btn in self.buttons():
                if btn.text() == "&Reload":
                    self._clicked = btn
                    return 0
            return 0

        monkeypatch.setattr("kbp_editor.ui.main_window.QMessageBox.exec", _click_reload)
        monkeypatch.setattr(
            "kbp_editor.ui.main_window.QMessageBox.clickedButton",
            lambda self: getattr(self, "_clicked", None),
        )

        win._check_watched_project_file()
        assert launched_new == []
        assert win._tabs.currentWidget() is win.wiping_view
        assert win.project is not None
        assert win.project.source_path is None
        assert win._source_mjkp_path == mjkp_path
        assert win._watched_project_path == mjkp_path
    finally:
        win.tap_sync_view.mark_clean()
        win.finishing_view.shutdown()
        win.close()


def test_synced_mjkp_with_existing_sibling_kbp_updates_both_and_stays_mjkp_anchored(
    tmp_path: Path,
) -> None:
    from kbp_editor.tap_sync import TapSyncDraft

    _ensure_qapp()
    kbp_path = _make_sample_kbp(tmp_path)
    mjkp_path = tmp_path / "Artist - Song.mjkp"
    orig_proj = KbpProject.load(kbp_path)
    draft = TapSyncDraft.from_kbp_project(orig_proj)
    draft.save_json(mjkp_path)

    win = MainWindow(initial_file=str(mjkp_path))
    win._skip_close_confirm = True
    try:
        assert win._source_mjkp_path == mjkp_path
        assert win.project is not None
        assert win.project.source_path is None
        assert win._watched_project_path == mjkp_path
        assert mjkp_path.name in win.windowTitle()

        # Modify title and save -> must update BOTH .mjkp and existing sibling .kbp
        win.project.header.set_title("Updated Title")
        assert win.save_kbp() is True
        assert win.project.source_path is None
        assert win._source_mjkp_path == mjkp_path
        assert mjkp_path.name in win.windowTitle()

        reloaded_kbp = KbpProject.load(kbp_path)
        reloaded_mjkp = TapSyncDraft.load_json(mjkp_path).to_synced_kbp_project()
        assert reloaded_kbp.header.title == "Updated Title"
        assert reloaded_mjkp is not None and reloaded_mjkp.header.title == "Updated Title"
    finally:
        win.finishing_view.shutdown()
        win.close()


def test_unsynced_mjkp_draft_save_syncs_existing_lyricsv2_sibling_kbp_only(tmp_path: Path) -> None:
    from kbp_editor.tap_sync import TapSyncDraft

    _ensure_qapp()
    # Case A: Existing unsynced LYRICSV2 sibling .kbp gets updated
    mjkp_a = tmp_path / "WithKbp.mjkp"
    kbp_a = tmp_path / "WithKbp.kbp"
    draft_a = TapSyncDraft.from_lyrics_text("Old line")
    draft_a.save_unsynced_kbp(kbp_a)
    draft_a.save_json(mjkp_a)

    # Case B: Standalone .mjkp (no sibling .kbp) must NOT create a .kbp
    mjkp_b = tmp_path / "Standalone.mjkp"
    kbp_b = tmp_path / "Standalone.kbp"
    draft_b = TapSyncDraft.from_lyrics_text("Solo line")
    draft_b.save_json(mjkp_b)

    win = MainWindow()
    win._skip_close_confirm = True
    try:
        assert win.open_mjkp(mjkp_a) is True
        win.tap_sync_view.draft.pages[0].lines[0].syllables[0].text = "New "
        assert win.save_kbp() is True
        assert "New line" in kbp_a.read_text(encoding="utf-8")
        assert "LYRICSV2" in kbp_a.read_text(encoding="utf-8")
        assert win._watched_project_path == mjkp_a
    finally:
        win.tap_sync_view.mark_clean()
        win.finishing_view.shutdown()
        win.close()

    win2 = MainWindow()
    win2._skip_close_confirm = True
    try:
        assert win2.open_mjkp(mjkp_b) is True
        win2.tap_sync_view.draft.pages[0].lines[0].syllables[0].text = "Solo edited"
        assert win2.save_kbp() is True
        assert not kbp_b.exists()
        assert win2._watched_project_path == mjkp_b
    finally:
        win2.tap_sync_view.mark_clean()
        win2.finishing_view.shutdown()
        win2.close()


def test_finishing_view_shows_mjkp_banner_and_ass_output(tmp_path: Path) -> None:
    from kbp_editor.tap_sync import TapSyncDraft

    _ensure_qapp()
    kbp_sample = _make_sample_kbp(tmp_path)
    proj = KbpProject.load(kbp_sample)
    kbp_sample.unlink()
    mjkp_path = tmp_path / "Artist - Song.mjkp"
    TapSyncDraft.from_kbp_project(proj).save_json(mjkp_path)

    win = MainWindow(initial_file=str(mjkp_path), initial_tab="finishing")
    win._skip_close_confirm = True
    try:
        assert win._tabs.currentWidget() is win.finishing_view
        assert win.finishing_view._effective_project_path() == mjkp_path
        expected_ass = mjkp_path.with_suffix(".ass")
        assert f"Auto-saves {mjkp_path.name}" in win.finishing_view._source_lbl.text()
        assert str(expected_ass) in win.finishing_view._source_lbl.text()
        assert win.finishing_view._target_ass_path_for_recall() == expected_ass
    finally:
        win.finishing_view.shutdown()
        win.close()


def _make_synced_draft(text: str = "Hel/lo world", artist: str = "Artist", title: str = "Song"):
    from kbp_editor.tap_sync import TapSyncDraft

    draft = TapSyncDraft.from_lyrics_text(text)
    draft.artist = artist
    draft.title = title
    t = 100
    for page in draft.pages:
        for line in page.lines:
            for syl in line.syllables:
                syl.start_cs = t
                syl.end_cs = t + 40
                t += 45
    return draft


def test_tap_sync_dual_buttons_continue_in_mjkb_and_legacy_kbp(tmp_path: Path, monkeypatch) -> None:
    from kbp_editor.ass_export import convert_kbp_file_to_ass
    from kbp_editor.tap_sync import TapSyncDraft
    from kbp_editor.ui import main_window as mw_mod

    _ensure_qapp()

    # 1) Standalone unsynced .mjkp -> Continue in MJKB saves in place, no .kbp created, .ass exports cleanly
    mjkp_a = tmp_path / "Solo.mjkp"
    kbp_a = tmp_path / "Solo.kbp"
    _make_synced_draft().save_json(mjkp_a)

    dialog_calls = []
    monkeypatch.setattr(
        mw_mod.QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *a, **kw: (dialog_calls.append(a), ("", ""))[1]),
    )

    win = MainWindow(initial_file=str(mjkp_a))
    win._skip_close_confirm = True
    try:
        tsv = win.tap_sync_view
        assert tsv._build_mjkp_btn.text() == "Continue in MJKB →"
        assert tsv._build_btn.text() == "Build .kbp (Legacy) →"

        tsv._build_mjkp()
        assert dialog_calls == []
        assert win._tabs.currentWidget() is win.wiping_view
        assert win._source_mjkp_path == mjkp_a
        assert win.project is not None and win.project.source_path is None
        assert win.project.header.extended_palette.enabled is True
        assert not kbp_a.exists()

        saved_draft = TapSyncDraft.load_json(mjkp_a)
        assert saved_draft.synced_kbp_text and "PAGEV2" in saved_draft.synced_kbp_text
        assert saved_draft.extended_palette is not None
        assert saved_draft.extended_palette["enabled"] is True

        ass_out = tmp_path / "Solo.ass"
        convert_kbp_file_to_ass(mjkp_a, ass_out)
        assert ass_out.is_file()
        assert "[Script Info]" in ass_out.read_text(encoding="utf-8-sig")
    finally:
        win.tap_sync_view.mark_clean()
        win.finishing_view.shutdown()
        win.close()

    # 2) Existing sibling .kbp -> Continue in MJKB updates BOTH .mjkp and sibling .kbp
    mjkp_b = tmp_path / "Both.mjkp"
    kbp_b = tmp_path / "Both.kbp"
    draft_b = _make_synced_draft("Sin/ging a/long")
    draft_b.save_unsynced_kbp(kbp_b)
    draft_b.save_json(mjkp_b)

    win2 = MainWindow(initial_file=str(mjkp_b))
    win2._skip_close_confirm = True
    try:
        win2.tap_sync_view._build_mjkp()
        assert "PAGEV2" in TapSyncDraft.load_json(mjkp_b).synced_kbp_text
        assert "PAGEV2" in kbp_b.read_text(encoding="utf-8")
    finally:
        win2.tap_sync_view.mark_clean()
        win2.finishing_view.shutdown()
        win2.close()

    # 3) Build .kbp (Legacy) still prompts for *.kbp and saves a legacy .kbp in 12-bit KBS mode
    mjkp_c = tmp_path / "Legacy.mjkp"
    kbp_c = tmp_path / "LegacyOut.kbp"
    _make_synced_draft().save_json(mjkp_c)
    legacy_calls = []

    def _fake_save(_parent, _title, default_target, flt):
        legacy_calls.append((default_target, flt))
        return (str(kbp_c), flt)

    monkeypatch.setattr(mw_mod.QFileDialog, "getSaveFileName", staticmethod(_fake_save))

    win3 = MainWindow(initial_file=str(mjkp_c))
    win3._skip_close_confirm = True
    try:
        win3.tap_sync_view._build_kbp()
        assert len(legacy_calls) == 1
        assert "*.kbp" in legacy_calls[0][1]
        assert win3.project is not None and win3.project.header.extended_palette.enabled is False
        assert kbp_c.is_file()
        assert "PAGEV2" in kbp_c.read_text(encoding="utf-8")
    finally:
        win3.tap_sync_view.mark_clean()
        win3.finishing_view.shutdown()
        win3.close()


def test_mjkp_auto_24bit_populates_from_mjkcs_and_respects_explicit_disable(tmp_path: Path) -> None:
    from kbp_editor.tap_sync import TapSyncDraft

    _ensure_qapp()
    kbp_sample = _make_sample_kbp(tmp_path)
    synced_kbp_text = kbp_sample.read_text(encoding="utf-8")
    kbp_sample.unlink()

    # MJKCS-style placeholder extended_palette: {"enabled": True, "background": "", "styles": {}}
    mjkp_path = tmp_path / "Auto24.mjkp"
    draft = TapSyncDraft.from_lyrics_text("Hel/lo world")
    draft.extended_palette = {"enabled": True, "background": "", "styles": {}}
    draft.save_json(mjkp_path)

    # 1) Unsynced draft resolve_header() auto-populates 24-bit colors
    loaded_unsynced = TapSyncDraft.load_json(mjkp_path)
    hdr = loaded_unsynced.resolve_header()
    assert hdr.extended_palette.enabled is True
    assert hdr.extended_palette.background_rgb is not None
    assert "A" in hdr.extended_palette.styles

    # 2) Synced project to_synced_kbp_project() auto-populates 24-bit colors
    loaded_unsynced.synced_kbp_text = synced_kbp_text
    proj = loaded_unsynced.to_synced_kbp_project()
    assert proj is not None
    assert proj.header.extended_palette.enabled is True
    assert proj.header.extended_palette.background_rgb is not None
    assert "A" in proj.header.extended_palette.styles

    # 3) Explicitly turning off 24-bit and saving stays off on reopen
    loaded_unsynced.save_json(mjkp_path)
    win = MainWindow(initial_file=str(mjkp_path))
    win._skip_close_confirm = True
    try:
        assert win.project is not None
        assert win.project.header.extended_palette.enabled is True
        win.project.header.set_extended_palette_enabled(False)
        assert win.save_kbp() is True
    finally:
        win.finishing_view.shutdown()
        win.close()

    win2 = MainWindow(initial_file=str(mjkp_path))
    win2._skip_close_confirm = True
    try:
        assert win2.project is not None
        assert win2.project.header.extended_palette.enabled is False
    finally:
        win2.finishing_view.shutdown()
        win2.close()
