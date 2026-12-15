from __future__ import annotations

from pathlib import Path
from kbp_editor.tap_sync import TapSyncDraft, parse_line_to_syllables
from kbp_editor.model import KbpProject


def test_parse_slash_lyrics_and_page_breaks():
    raw = (
        "➣➣➣/The snow has come down\n"
        "on top of ev/ery/thing\n"
        "\n"
        "➣➣➣/True love\n"
        "a/cross a dead-/end street\n"
    )
    draft = TapSyncDraft.from_lyrics_text(raw)
    assert len(draft.pages) == 2
    assert len(draft.pages[0].lines) == 2
    assert len(draft.pages[1].lines) == 2

    l0 = [s.text for s in draft.pages[0].lines[0].syllables]
    assert l0 == ["➣➣➣", "The ", "snow ", "has ", "come ", "down"]

    l1 = [s.text for s in draft.pages[0].lines[1].syllables]
    assert l1 == ["on ", "top ", "of ", "ev", "ery", "thing"]

    l3 = [s.text for s in draft.pages[1].lines[1].syllables]
    assert l3 == ["a", "cross ", "a ", "dead-", "end ", "street"]

    # Round-trip back to slash text
    assert "ev/ery/thing" in draft.to_lyrics_text()
    assert "dead-/end street" in draft.to_lyrics_text()


def test_parse_unsynced_kbp_lyricsv2(tmp_path):
    kbp = tmp_path / "unsynced.kbp"
    kbp.write_bytes(
        "\r\n".join([
            "-----------------------------",
            "KARAOKE BUILDER STUDIO",
            "HEADERV2",
            "'Palette Colours (0-15)",
            "  055,FFF,000,E70,940",
            "  Style00,CustomFont,1,2,3,4",
            "    Verdana,14,B,0",
            "    2,2,2,2,0,0,0,L",
            "  StyleEnd",
            "Title     Test Song",
            "Artist    Test Band",
            "Audio     C:\\music\\test.mp3",
            "-----------------------------",
            "LYRICSV2",
            "Hel/lo world",
            "sec/ond line",
            "",
            "page two line",
            "-----------------------------",
            "",
        ]).encode("utf-8")
    )
    draft = TapSyncDraft.from_kbp_file(kbp)
    assert draft.title == "Test Song"
    assert draft.artist == "Test Band"
    assert draft.audio_path == r"C:\music\test.mp3"
    assert len(draft.pages) == 2
    assert [s.text for s in draft.pages[0].lines[0].syllables] == ["Hel", "lo ", "world"]

    # Building KBP preserves the unsynced file's custom font/header
    proj = draft.build_kbp_project()
    assert proj.header.styles["A"].font_name == "Verdana"
    assert proj.header.styles["A"].font_size == 14


def test_draft_json_roundtrip_and_build_kbp_with_template(tmp_path):
    draft = TapSyncDraft.from_lyrics_text("➣➣➣/Hel/lo world\n\nNext page")
    draft.title = "My Song"
    draft.artist = "My Band"
    draft.audio_path = r"C:\songs\main.flac"
    draft.vocal_path = r"C:\songs\vocals.wav"
    draft.latency_enabled = True
    draft.latency_cs = 5

    # Partially tap Page 1 Line 1 flush
    syls = draft.pages[0].lines[0].syllables
    syls[0].start_cs, syls[0].end_cs = 1000, 1135
    syls[1].start_cs, syls[1].end_cs = 1135, 1180
    syls[2].start_cs, syls[2].end_cs = 1180, 1240
    syls[3].start_cs, syls[3].end_cs = 1240, 1320
    assert draft.pages[0].lines[0].sync_state == "full"
    assert draft.pages[1].lines[0].sync_state == "none"

    # Save & reload .mjkp draft
    jpath = tmp_path / "draft.mjkp"
    draft.save_json(jpath)
    loaded = TapSyncDraft.load_json(jpath)
    assert loaded.audio_path == r"C:\songs\main.flac"
    assert loaded.vocal_path == r"C:\songs\vocals.wav"
    assert loaded.latency_cs == 5
    assert loaded.pages[0].lines[0].syllables[2].start_cs == 1180

    # Create a template KBP with custom style
    tpl = tmp_path / "template.kbp"
    tpl.write_bytes(
        "\r\n".join([
            "-----------------------------",
            "KARAOKE BUILDER STUDIO",
            "HEADERV2",
            "'Palette Colours (0-15)",
            "  000,FFF,000,0F0,050",
            "  Style00,GreenWipe,1,2,3,4",
            "    Tahoma,16,B,0",
            "    3,3,3,3,0,0,0,L",
            "  StyleEnd",
            "Title     Old",
            "Artist    Old",
            "Audio     Old",
            "-----------------------------",
            "PAGEV2",
            "C/A/100/200/0/0/0",
            "x/ 100/150/0",
            "",
        ]).encode("utf-8")
    )
    loaded.template_kbp_path = str(tpl)
    proj = loaded.build_kbp_project()
    assert proj.header.styles["A"].font_name == "Tahoma"
    assert proj.header.title == "My Song"
    assert proj.header.audio_path == r"C:\songs\main.flac"
    assert len(proj.pages) == 2
    assert proj.pages[0].lines[0].syllables[1].start == 1135
    assert proj.pages[0].lines[0].syllables[1].end == 1180
    # Verify roundtrip save/load of the built KBP
    out_kbp = tmp_path / "built.kbp"
    proj.save(out_kbp)
    reloaded = KbpProject.load(out_kbp)
    assert len(reloaded.pages) == 2
    assert reloaded.header.styles["A"].font_name == "Tahoma"


def test_export_and_import_portable_project_bundle(tmp_path):
    main_wav = tmp_path / "src_main.wav"
    voc_wav = tmp_path / "src_vocals.wav"
    main_wav.write_bytes(b"FAKE_MAIN_AUDIO")
    voc_wav.write_bytes(b"FAKE_VOCAL_AUDIO")

    draft = TapSyncDraft.from_lyrics_text("Hel/lo world")
    draft.artist = "Test Artist"
    draft.title = "Test Song"
    draft.audio_path = str(main_wav)
    draft.vocal_path = str(voc_wav)
    draft.pages[0].lines[0].syllables[0].start_cs = 100
    draft.pages[0].lines[0].syllables[0].end_cs = 150

    bundle = tmp_path / "transfer.zip"
    draft.export_bundle_zip(bundle, include_audio=True)
    assert bundle.exists()

    # Simulate another person extracting to a totally different directory
    recv_dir = tmp_path / "other_person" / "Test Song"
    imported, json_path = TapSyncDraft.import_bundle_zip(bundle, recv_dir)
    assert json_path.exists()
    assert imported.display_name == "Test Artist - Test Song"
    assert imported.pages[0].lines[0].syllables[0].start_cs == 100
    assert Path(imported.audio_path).is_file() and Path(imported.audio_path).read_bytes() == b"FAKE_MAIN_AUDIO"
    assert Path(imported.vocal_path).is_file() and Path(imported.vocal_path).read_bytes() == b"FAKE_VOCAL_AUDIO"


def _write_synced_kbp(path: Path, title: str = "Synced Song") -> Path:
    path.write_bytes(
        "\r\n".join([
            "-----------------------------",
            "KARAOKE BUILDER STUDIO",
            "HEADERV2",
            "'Palette Colours (0-15)",
            "  055,FFF,000,E70,940",
            "  Style00,Default,1,2,3,4",
            "    Arial,12,B,0",
            "    2,2,2,2,0,0,0,L",
            "  StyleEnd",
            f"Title     {title}",
            "Artist    Synced Band",
            "Audio     ",
            "-----------------------------",
            "PAGEV2",
            "C/A/100/400/0/0/0",
            "Hel/ 150/200/0",
            "lo/ 200/280/0",
            "world/ 280/360/0",
            "",
        ]).encode("utf-8")
    )
    return path


def _write_test_wav(path: Path, duration_sec: float = 12.0, sr: int = 8000) -> Path:
    import wave

    n_frames = max(1, int(round(duration_sec * sr)))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"\x10\x00" * n_frames)
    return path


def _write_unsynced_kbp(path: Path, title: str = "Unsynced Song") -> Path:
    path.write_bytes(
        "\r\n".join([
            "-----------------------------",
            "KARAOKE BUILDER STUDIO",
            "HEADERV2",
            "'Palette Colours (0-15)",
            "  055,FFF,000,E70,940",
            "  Style00,Default,1,2,3,4",
            "    Arial,12,B,0",
            "    2,2,2,2,0,0,0,L",
            "  StyleEnd",
            f"Title     {title}",
            "Artist    Unsynced Band",
            "Audio     ",
            "-----------------------------",
            "LYRICSV2",
            "Other/ song lyr/ics",
            "-----------------------------",
            "",
        ]).encode("utf-8")
    )
    return path


def test_from_kbp_project_preserves_timings_and_header(tmp_path):
    kbp_path = _write_synced_kbp(tmp_path / "synced.kbp")
    proj = KbpProject.load(kbp_path)
    draft = TapSyncDraft.from_kbp_project(proj)
    assert draft.title == "Synced Song"
    assert draft.artist == "Synced Band"
    assert draft.total_syllables() == 3
    assert draft.synced_syllables() == 3
    assert draft.pages[0].lines[0].syllables[0].start_cs == 150
    assert draft.pages[0].lines[0].syllables[2].end_cs == 360
    assert draft.raw_header_lines is not None


def test_synced_kbp_locks_tap_sync_and_blocks_unsynced_import(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from kbp_editor.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    synced_path = _write_synced_kbp(tmp_path / "synced.kbp")
    unsynced_path = _write_unsynced_kbp(tmp_path / "unsynced.kbp")

    win = MainWindow()
    try:
        win.open_kbp(synced_path)
        assert win.project is not None
        assert win.tap_sync_view.is_locked is True
        assert win.tap_sync_view.has_synced_project is True
        assert win.tap_sync_view.draft.title == "Synced Song"
        assert win.tap_sync_view.draft.synced_syllables() == 3
        assert win.tap_sync_view._sync_btn.isEnabled() is False
        assert win.tap_sync_view._btn_load_lyr.isEnabled() is False
        assert win.tap_sync_view._resume_btn.isEnabled() is True

        # Attempting to open another .kbp (unsynced or synced) while a project is open
        # automatically opens it in a new window without modifying the current window
        launched = []
        monkeypatch.setattr(
            win,
            "_launch_new_window",
            lambda target=None: (launched.append(Path(target) if target else None), True)[1],
        )
        win.open_kbp(unsynced_path)
        assert launched == [unsynced_path]
        assert win.tap_sync_view.draft.title == "Synced Song"
        assert win.project.header.title == "Synced Song"
        assert not hasattr(win, "_recent_menu")

        # Opening Project Organizer while a synced .kbp is loaded (and Tap Sync is frozen/inactive)
        # works and opens the selected project in a new window
        from PySide6.QtWidgets import QDialog
        from kbp_editor.ui import tap_sync_view as tsv_mod

        opened_parents = []

        class _FakeOrganizer:
            def __init__(self, parent=None):
                opened_parents.append(parent)
                self.selected_project_path = unsynced_path

            def exec(self):
                return QDialog.DialogCode.Accepted

        monkeypatch.setattr(tsv_mod, "ProjectOrganizerDialog", _FakeOrganizer)
        launched.clear()
        win._open_project_organizer()
        assert opened_parents == [win]
        assert launched == [unsynced_path]
        assert win.project.header.title == "Synced Song"

        # Unfreezing without Main Audio loaded still keeps syncing/re-tap disabled until Main Audio is loaded
        win.tap_sync_view.set_locked(False)
        assert win.tap_sync_view.is_locked is False
        assert win.tap_sync_view._sync_btn.isEnabled() is False
        assert win.tap_sync_view._btn_retap.isEnabled() is False
        assert win.tap_sync_view._build_btn.isEnabled() is True
        assert win.tap_sync_view._btn_load_lyr.isEnabled() is False
        assert win.tap_sync_view._resume_btn.isEnabled() is True

        # Loading Main Audio immediately enables Start Sync and Re-tap Line
        assert win.audio.load_main(_write_test_wav(tmp_path / "synced_main.wav")) is True
        assert win.tap_sync_view._sync_btn.isEnabled() is True
        assert win.tap_sync_view._btn_retap.isEnabled() is True

        # Saving re-locks Tap Sync
        win.save_kbp()
        assert win.tap_sync_view.is_locked is True

        # Starting a fresh project clears synced project and unlocks Tap Sync
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
        win.new_project()
        assert win.project is None
        assert win.tap_sync_view.is_locked is False
        assert win.tap_sync_view.has_synced_project is False
        assert win.tap_sync_view._btn_load_lyr.isEnabled() is True
    finally:
        win.tap_sync_view.mark_clean()
        win.close()
        app.processEvents()


def test_close_prompts_for_unsaved_lyrics_and_tap_sync_changes(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QCloseEvent
    from PySide6.QtWidgets import QApplication, QMessageBox
    from kbp_editor.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    synced_path = _write_synced_kbp(tmp_path / "synced_close.kbp")
    unsynced_path = _write_unsynced_kbp(tmp_path / "unsynced_close.kbp")

    win = MainWindow()
    try:
        # 1) Unsaved Lyrics Wiping edit -> Cancel blocks close, Save saves & allows close
        win.open_kbp(synced_path)
        assert not win._has_unsaved_changes()
        win.project.shift_all(10)
        win._on_project_mutated("Shift +10 cs")
        assert win.history.is_dirty is True
        assert win.windowTitle().startswith("*")

        prompts = []
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda *a, **kw: (prompts.append(a[2]), QMessageBox.StandardButton.Cancel)[1],
        )
        ev = QCloseEvent()
        win.closeEvent(ev)
        assert ev.isAccepted() is False
        assert len(prompts) == 1

        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda *a, **kw: (prompts.append(a[2]), QMessageBox.StandardButton.Save)[1],
        )
        ev2 = QCloseEvent()
        win.closeEvent(ev2)
        assert ev2.isAccepted() is True
        assert win.history.is_dirty is False
        assert KbpProject.load(synced_path).pages[0].lines[0].syllables[0].start == 160

        # 2) Unsaved Tap Sync edit on an unsynced draft -> Cancel blocks close, Discard allows close
        win.new_project()
        win.open_kbp(unsynced_path)
        assert win.tap_sync_view.is_dirty is False
        win.tap_sync_view._clear_selected_line()
        assert win.tap_sync_view.is_dirty is True
        assert win.windowTitle().startswith("*")

        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda *a, **kw: QMessageBox.StandardButton.Cancel,
        )
        ev3 = QCloseEvent()
        win.closeEvent(ev3)
        assert ev3.isAccepted() is False

        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda *a, **kw: QMessageBox.StandardButton.Discard,
        )
        ev4 = QCloseEvent()
        win.closeEvent(ev4)
        assert ev4.isAccepted() is True
    finally:
        win.tap_sync_view.mark_clean()
        win.history.mark_saved()
        win.close()
        app.processEvents()


def test_project_organizer_multi_delete_and_skip_confirm(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QItemSelectionModel
    from PySide6.QtWidgets import QApplication, QMessageBox, QTableWidget
    from kbp_editor.tap_sync import register_saved_project
    from kbp_editor.ui.project_organizer import ProjectOrganizerDialog

    app = QApplication.instance() or QApplication([])
    autosaves_dir = tmp_path / "autosaves"
    autosaves_dir.mkdir()
    reg_path = tmp_path / "saved_projects.json"

    saved_kbp = _write_synced_kbp(tmp_path / "explicit.kbp", title="Explicitly Saved")
    register_saved_project(saved_kbp, registry_path=reg_path)

    for name in ("Song A", "Song B", "Song C"):
        d = TapSyncDraft.from_lyrics_text("Hel/lo world")
        d.title = name
        d.save_json(autosaves_dir / d.default_archive_filename())

    dlg = ProjectOrganizerDialog(drafts_dir=autosaves_dir, registry_path=reg_path)
    orig_confirm = dlg._settings.value("confirm_delete_draft", True, type=bool)
    try:
        # Saved Projects tab shows only explicitly saved projects; Autosaves tab shows autosaves
        assert dlg._saved_table.selectionMode() == QTableWidget.SelectionMode.ExtendedSelection
        assert dlg._autosave_table.selectionMode() == QTableWidget.SelectionMode.ExtendedSelection
        assert dlg._saved_table.rowCount() == 1
        assert dlg._autosave_table.rowCount() == 3

        # Switch to Autosaves tab, enable confirmation, check "Do not remind me again" and delete 2 rows at once
        dlg._tabs.setCurrentWidget(dlg._autosave_table)
        dlg._settings.setValue("confirm_delete_draft", True)
        dlg._confirm_del_cb.setChecked(True)
        sel = dlg._autosave_table.selectionModel()
        sel.clearSelection()
        sel.select(dlg._autosave_table.model().index(0, 0), QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        sel.select(dlg._autosave_table.model().index(2, 0), QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        assert len(dlg._selected_entries()) == 2

        exec_calls = []

        def _fake_exec(msg_self):
            exec_calls.append(msg_self.text())
            cb = msg_self.checkBox()
            assert cb is not None and cb.text() == "Do not remind me again"
            cb.setChecked(True)
            return QMessageBox.StandardButton.Yes

        monkeypatch.setattr(QMessageBox, "exec", _fake_exec)
        dlg._delete_selected()
        assert len(exec_calls) == 1
        assert "2 selected autosaves" in exec_calls[0]
        assert dlg._autosave_table.rowCount() == 1
        assert dlg._confirm_del_cb.isChecked() is False

        # Deleting the remaining autosave should NOT show the popup again
        dlg._autosave_table.selectRow(0)
        dlg._delete_selected()
        assert len(exec_calls) == 1
        assert dlg._autosave_table.rowCount() == 0

        # Removing from Saved Projects removes from registry without deleting the .kbp on disk
        dlg._tabs.setCurrentWidget(dlg._saved_table)
        dlg._saved_table.selectRow(0)
        dlg._delete_selected()
        assert dlg._saved_table.rowCount() == 0
        assert saved_kbp.exists()
    finally:
        dlg._settings.setValue("confirm_delete_draft", orig_confirm)
        dlg._settings.sync()
        dlg.close()
        app.processEvents()


def test_default_kbp_comments_exact_format_and_preserve(tmp_path):
    # 1) Freshly built KBP from TapSyncDraft gets the exact 10-column KBS Comments block
    draft = TapSyncDraft.from_lyrics_text("Hel/lo world")
    draft.pages[0].lines[0].syllables[0].start_cs = 100
    draft.pages[0].lines[0].syllables[0].end_cs = 150
    proj = draft.build_kbp_project()
    raw_bytes = proj.to_bytes()
    assert b"Comments  Hacked by Matt Joy\r\n          github.com/mattjoykaraoke\r\n\r\n-----------------------------\r\nPAGEV2\r\n" in raw_bytes
    assert proj.header.comments == ["Hacked by Matt Joy", "github.com/mattjoykaraoke"]

    # 2) Unsynced KBP with blank Comments field also gets the default comments on build
    unsynced = _write_unsynced_kbp(tmp_path / "blank_comments.kbp")
    draft2 = TapSyncDraft.from_kbp_file(unsynced)
    proj2 = draft2.build_kbp_project()
    assert b"Comments  Hacked by Matt Joy\r\n          github.com/mattjoykaraoke\r\n" in proj2.to_bytes()

    # 3) Existing custom multi-line comments are parsed and preserved verbatim
    proj.header.set_comments(["Custom Line 1", "Custom Line 2", "Tag: v1"])
    out = tmp_path / "custom_comments.kbp"
    proj.save(out)
    reloaded = KbpProject.load(out)
    assert reloaded.header.comments == ["Custom Line 1", "Custom Line 2", "Tag: v1"]
    reloaded.header.ensure_default_comments()
    assert reloaded.header.comments == ["Custom Line 1", "Custom Line 2", "Tag: v1"]
    assert b"Comments  Custom Line 1\r\n          Custom Line 2\r\n          Tag: v1\r\n" in reloaded.to_bytes()


def test_unified_save_works_for_unsynced_tap_sync_project(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QFileDialog
    from kbp_editor.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    unsynced_path = _write_unsynced_kbp(tmp_path / "partial.kbp")
    saved_draft = tmp_path / "partial.mjkp"

    win = MainWindow()
    try:
        assert win._act_save.isEnabled() is False
        assert win._act_save_as.isEnabled() is False

        win.open_kbp(unsynced_path)
        assert win.project is None
        assert bool(win.tap_sync_view.draft.pages) is True
        assert win._act_save.isEnabled() is True
        assert win._act_save_as.isEnabled() is True

        # Before any syncing, saving an imported unsynced .kbp writes directly back to .kbp
        captured_default = []

        def _fake_save(parent, caption, directory, filter_str):
            captured_default.append(directory)
            return (str(saved_draft), "")

        monkeypatch.setattr(QFileDialog, "getSaveFileName", _fake_save)
        assert win.save_kbp() is True
        assert captured_default == []
        assert win.tap_sync_view.is_dirty is False

        # Once partially synced, unified save prompts to save a .mjkp draft
        win.tap_sync_view.draft.pages[0].lines[0].syllables[0].start_cs = 100
        win.tap_sync_view.draft.pages[0].lines[0].syllables[0].end_cs = 150
        assert win.save_kbp() is True
        assert captured_default == [str(unsynced_path.with_suffix(".mjkp"))]
        assert saved_draft.exists()
        assert win.tap_sync_view.is_dirty is False
    finally:
        win.tap_sync_view.mark_clean()
        win.close()
        app.processEvents()


def test_teleprompter_wheel_scrolls_lines_and_resets_on_start_sync(tmp_path):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.tap_sync_view import TapSyncView

    app = QApplication.instance() or QApplication([])
    audio = AudioEngine()
    view = TapSyncView(audio)
    try:
        draft = TapSyncDraft.from_lyrics_text(
            "Line one syl/la/bles\nLine two here\n\nLine three page two\nLine four end"
        )
        view._apply_draft(draft, load_audio=False)
        tp = view._teleprompter
        assert tp.preview_flat_idx is None
        assert view._cursor == (0, 0, 0)

        def _wheel(dy: int) -> None:
            ev = QWheelEvent(
                QPointF(100.0, 100.0),
                QPointF(100.0, 100.0),
                QPoint(0, 0),
                QPoint(0, dy),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            tp.wheelEvent(ev)

        # Scroll down 3 notches -> line indices 1, 2, 3 (clamped at 3)
        _wheel(-120)
        assert tp.preview_flat_idx == 1
        _wheel(-120)
        assert tp.preview_flat_idx == 2
        _wheel(-120)
        assert tp.preview_flat_idx == 3
        _wheel(-120)
        assert tp.preview_flat_idx == 3

        # Scroll back up 1 notch -> index 2
        _wheel(120)
        assert tp.preview_flat_idx == 2
        # Cursor itself was never displaced
        assert view._cursor == (0, 0, 0)

        # Before Main Audio is loaded, start_syncing is blocked and preview scroll remains intact
        view.start_syncing()
        assert view.is_syncing is False
        assert tp.preview_flat_idx == 2

        # Once Main Audio is loaded, starting sync resets preview scroll back to the beginning/cursor
        assert audio.load_main(_write_test_wav(tmp_path / "wheel_main.wav")) is True
        view.start_syncing()
        assert view.is_syncing is True
        assert tp.preview_flat_idx is None
        assert view._cursor == (0, 0, 0)
        view.stop_syncing()
    finally:
        view.close()
        app.processEvents()


def test_drag_and_drop_mjkp_loads_project_and_updates_organizer(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent
    from PySide6.QtWidgets import QApplication
    from kbp_editor.tap_sync import list_saved_projects
    from kbp_editor.ui import tap_sync_view as tsv_mod
    from kbp_editor.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])

    reg_path = tmp_path / "saved_projects.json"
    monkeypatch.setattr(
        tsv_mod,
        "register_saved_project",
        lambda p, registry_path=None: __import__("kbp_editor.tap_sync", fromlist=["register_saved_project"]).register_saved_project(p, registry_path=reg_path),
    )

    draft = TapSyncDraft.from_lyrics_text("Drop/ped lyr/ics")
    draft.artist = "Drop Band"
    draft.title = "Drop Song"
    mjkp_path = tmp_path / "Drop Band - Drop Song.mjkp"
    draft.save_json(mjkp_path)

    win = MainWindow()
    try:
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(mjkp_path))])

        enter_ev = QDragEnterEvent(
            QPointF(10, 10).toPoint(),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        win.dragEnterEvent(enter_ev)
        assert enter_ev.isAccepted() is True

        drop_ev = QDropEvent(
            QPointF(10, 10),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        win.dropEvent(drop_ev)
        assert drop_ev.isAccepted() is True
        assert win.tap_sync_view.draft.artist == "Drop Band"
        assert win.tap_sync_view.draft.title == "Drop Song"
        assert win._tabs.currentWidget() is win.tap_sync_view
        assert [p.resolve() for p in list_saved_projects(reg_path)] == [mjkp_path.resolve()]
    finally:
        win.tap_sync_view.mark_clean()
        win.close()
        app.processEvents()

    # Also silently accepts .txt drag-and-drop into a fresh window
    txt_path = tmp_path / "Txt Artist - Txt Song.txt"
    txt_path.write_text("Hel/lo world\n\nSec/ond page", encoding="utf-8")
    win2 = MainWindow()
    try:
        mime2 = QMimeData()
        mime2.setUrls([QUrl.fromLocalFile(str(txt_path))])
        drop_ev2 = QDropEvent(
            QPointF(10, 10),
            Qt.DropAction.CopyAction,
            mime2,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        win2.dropEvent(drop_ev2)
        assert drop_ev2.isAccepted() is True
        assert win2.tap_sync_view.draft.artist == "Txt Artist"
        assert win2.tap_sync_view.draft.title == "Txt Song"
        assert win2.tap_sync_view.draft.total_syllables() == 6
    finally:
        win2.tap_sync_view.mark_clean()
        win2.close()
        app.processEvents()


def test_tap_sync_direct_coord_stepping_and_preview_cache_retention(tmp_path):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QApplication
    from kbp_editor.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    synced_path = _write_synced_kbp(tmp_path / "cache_test.kbp")
    win = MainWindow()
    try:
        win.open_kbp(synced_path)
        draft = TapSyncDraft.from_lyrics_text("One/ two\nThree\n\nFour/ five")
        tsv = win.tap_sync_view
        tsv._apply_draft(draft, load_audio=False)

        # Verify allocation-free _next_coord and _prev_coord across line and page boundaries
        coords = []
        cur = (0, 0, 0)
        while cur is not None:
            coords.append(cur)
            cur = tsv._next_coord(cur)
        assert coords == [(0, 0, 0), (0, 0, 1), (0, 1, 0), (1, 0, 0), (1, 0, 1)]

        rev = []
        cur = coords[-1]
        while cur is not None:
            rev.append(cur)
            cur = tsv._prev_coord(cur)
        assert rev == list(reversed(coords))

        # Populate PreviewCanvas line cache and WipingTimelineCanvas sublane cache
        win.preview_win.canvas.set_time_cs(200.0)
        img = QImage(512, 288, QImage.Format.Format_ARGB32_Premultiplied)
        win.preview_win.canvas.render(img)
        assert len(win.preview_win.canvas._line_cache) > 0

        # Timing-only mutation in MainWindow preserves PreviewCanvas 1080p text pixmap cache
        win.project.pages[0].lines[0].syllables[0].end += 5
        win._on_project_mutated("Nudge Syllable")
        assert len(win.preview_win.canvas._line_cache) > 0

        # WipingTimelineCanvas sublane layout cache builds on demand and invalidates on mutation
        style_order, sublanes = win.wiping_view.canvas._ensure_sublane_layout()
        assert "A" in style_order and len(sublanes["A"]) == 1
        win._on_project_mutated("Second Nudge")
        assert win.wiping_view.canvas._sublane_cache is None
    finally:
        win.tap_sync_view.mark_clean()
        win.history.mark_saved()
        win.close()
        app.processEvents()


def test_duet_mode_setup_two_pass_sync_and_overlapping_kbp_build(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QImage, QWheelEvent
    from PySide6.QtWidgets import QApplication, QMessageBox
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.tap_sync_view import TapSyncView

    app = QApplication.instance() or QApplication([])
    audio = AudioEngine()
    assert audio.load_main(_write_test_wav(tmp_path / "duet_main.wav", duration_sec=15.0)) is True
    view = TapSyncView(audio)
    view.resize(1000, 620)
    try:
        draft = TapSyncDraft.from_lyrics_text(
            "Sing/er one\n"
            "Sing/er two\n"
            "\n"
            "Both to/geth/er\n"
            "Sec/ond so/lo\n"
        )
        draft.latency_enabled = False
        view._apply_draft(draft, load_audio=False)

        # 1) Enter Duet Mode -> opens Duet Setup Mode; Start Sync disabled until 'Ready to Sync'
        view.set_duet_mode(True, enter_setup=True)
        assert view.draft.duet_mode is True
        assert view._duet_setup_mode is True
        assert view._sync_btn.isEnabled() is False

        # Assign styles: P0 L0 = [A], P0 L1 = [B] (via cycle), P1 L0 = [C], P1 L1 = [B]
        view._cycle_line_duet_style(0, 1)  # A -> B
        assert view.draft.pages[0].lines[1].style == "B"
        view._cycle_line_duet_style(1, 0)  # A -> B
        view._cycle_line_duet_style(1, 0)  # B -> C
        assert view.draft.pages[1].lines[0].style == "C"
        view._cycle_line_duet_style(1, 1)  # A -> B
        assert view.draft.pages[1].lines[1].style == "B"

        # Render teleprompter & waveform in Setup Mode (verifies Red/Blue/Purple setup paint path)
        img = QImage(800, 400, QImage.Format.Format_ARGB32_Premultiplied)
        view._teleprompter.render(img)

        # 2) Click '✓ Ready to Sync' -> cues Round 1 ([A] + [C]), skips [B]
        view.finish_duet_setup()
        assert view._duet_setup_mode is False
        assert view.draft.duet_pass == 1
        assert view._sync_btn.isEnabled() is True
        assert view._cursor == (0, 0, 0)

        pass1_coords = []
        cur = view._cursor
        while cur is not None:
            pass1_coords.append(cur)
            cur = view._next_coord(cur)
        # Only P0 L0 ([A], 3 syls: Sing/er/one) and P1 L0 ([C], 4 syls: Both/to/geth/er) are visited in Round 1!
        assert pass1_coords == [
            (0, 0, 0), (0, 0, 1), (0, 0, 2),
            (1, 0, 0), (1, 0, 1), (1, 0, 2), (1, 0, 3),
        ]

        # 3) Tap Round 1 ([A] + [C]) and verify wheel scrolling works even while syncing
        view.start_syncing()
        ev = QWheelEvent(
            QPointF(100.0, 100.0),
            QPointF(100.0, 100.0),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        view._teleprompter.wheelEvent(ev)
        assert view._teleprompter.preview_flat_idx == 1  # scrolled to greyed-out [B] line while rolling

        round1_times = [100, 150, 200, 500, 550, 600, 650]
        for t_cs in round1_times:
            audio.set_position_cs(float(t_cs), scrub_audio=False)
            view._tap_next_syllable()
        # Tapping snaps teleprompter scroll back to active cursor
        assert view._teleprompter.preview_flat_idx is None

        # Finish Round 1 -> automatically offers switching to Round 2 ([B]) & rewinding to 0.0
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
        audio.set_position_cs(720.0, scrub_audio=False)
        view._end_current_phrase()

        assert view.draft.duet_pass == 2
        assert view._cursor == (0, 1, 0)
        assert audio.position_cs == 0

        # Pre-roll for Singer 2's first line ignores Singer 1's [A] timestamps so overlapping vocals work!
        assert view._pre_roll_start_for((0, 1, 0)) is None

        # Render Round 2 teleprompter & waveform (verifies Blue/White active + greyed-out [A]/[C])
        view._teleprompter.render(img)
        view._waveform.render(img)

        # 4) Tap Round 2 ([B]: 3 syls on P0 L1 + 4 syls on P1 L1) overlapping Singer 1!
        view.start_syncing()
        for t_cs in [120, 170, 220, 820, 860, 900, 940]:
            audio.set_position_cs(float(t_cs), scrub_audio=False)
            view._tap_next_syllable()

        # Verify Back Line (Left Arrow) in Round 2 ONLY clears [B] and NEVER erases Round 1 ([A]/[C])!
        view.restart_or_back_line()
        assert view.draft.pages[0].lines[0].sync_state == "full"  # [A] untouched!
        assert view.draft.pages[1].lines[0].sync_state == "full"  # [C] untouched!
        assert view.draft.pages[1].lines[1].sync_state == "none"  # [B] line 2 cleared for re-tap
        assert view._cursor == (1, 1, 0)

        # Re-tap P1 L1 [B] (4 syls) and finish song
        if not view.is_syncing:
            view.start_syncing()
        for t_cs in [830, 870, 910, 950]:
            audio.set_position_cs(float(t_cs), scrub_audio=False)
            view._tap_next_syllable()

        # Decline immediate build prompt so we can inspect JSON roundtrip & built KBP
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.No)
        audio.set_position_cs(1030.0, scrub_audio=False)
        view._end_current_phrase()

        assert view.draft.synced_syllables() == view.draft.total_syllables()

        # 5) JSON round-trip preserves duet_mode, duet_pass, and line styles
        mjkp = tmp_path / "duet.mjkp"
        view.draft.save_json(mjkp)
        reloaded = TapSyncDraft.load_json(mjkp)
        assert reloaded.duet_mode is True
        assert reloaded.duet_pass == 2
        assert [ln.style for _, _, ln in reloaded.flat_lines()] == ["A", "B", "C", "B"]

        # 6) Built KBP has Singer 1 / Singer 2 / Together styles with light-tinted base + vivid wipe colors
        proj = reloaded.build_kbp_project()
        st_a = proj.header.styles["A"]
        st_b = proj.header.styles["B"]
        st_c = proj.header.styles["C"]
        assert st_a.name == "Singer 1"
        assert st_b.name == "Singer 2"
        assert st_c.name == "Together"
        # Base (unwiped) colors are light-saturated Red / Blue / Purple; wipes are vivid Red / Blue / Purple
        assert proj.header.color(st_a.text_color_idx) == (255, 204, 204)   # #FFCCCC light blush red
        assert proj.header.color(st_a.wipe_color_idx) == (255, 51, 51)     # #FF3333 vivid red wipe
        assert proj.header.color(st_b.text_color_idx) == (204, 238, 255)   # #CCEEFF light ice blue
        assert proj.header.color(st_b.wipe_color_idx) == (51, 136, 255)    # #3388FF vivid blue wipe
        assert proj.header.color(st_c.text_color_idx) == (238, 204, 255)   # #EECCFF light lavender purple
        assert proj.header.color(st_c.wipe_color_idx) == (187, 68, 255)    # #BB44FF vivid purple wipe
        assert proj.pages[0].lines[0].style == "A"
        assert proj.pages[0].lines[0].first_syl_start == 100
        assert proj.pages[0].lines[1].style == "B"
        assert proj.pages[0].lines[1].first_syl_start == 120  # overlaps Singer 1!
        assert proj.pages[1].lines[0].style == "C"
        assert proj.pages[1].lines[0].first_syl_start == 500
    finally:
        view.stop_syncing()
        view.close()
        app.processEvents()


def test_replace_page_from_text_preserves_timings_and_supports_splitting():
    draft = TapSyncDraft.from_lyrics_text(
        "Hel/lo world\n"
        "A ver/y long sec/ond line\n"
        "\n"
        "Page two stays un/touched\n"
    )
    # Sync Page 1 Line 1 and give it a custom style
    ln0 = draft.pages[0].lines[0]
    ln0.style = "B"
    ln0.syllables[0].start_cs, ln0.syllables[0].end_cs = 100, 140
    ln0.syllables[1].start_cs, ln0.syllables[1].end_cs = 140, 180
    ln0.syllables[2].start_cs, ln0.syllables[2].end_cs = 180, 240

    # Edit Page 1: keep line 1 unchanged, split line 2 across two lines
    focus_idx, inserted = draft.replace_page_from_text(
        0,
        "Hel/lo world\nA ver/y long\nsec/ond line\n",
    )
    assert (focus_idx, inserted) == (0, 1)
    assert len(draft.pages) == 2
    assert len(draft.pages[0].lines) == 3
    assert draft.pages[0].lines[0].style == "B"
    assert draft.pages[0].lines[0].syllables[0].start_cs == 100
    assert draft.pages[0].lines[0].syllables[2].end_cs == 240
    assert draft.pages[0].lines[1].full_text == "A very long"
    assert draft.pages[0].lines[2].full_text == "second line"
    assert draft.pages[1].lines[0].full_text == "Page two stays untouched"

    # Splitting Page 1 with a blank line creates two pages in place
    focus_idx, inserted = draft.replace_page_from_text(
        0,
        "Hel/lo world\n\nA ver/y long\nsec/ond line\n",
    )
    assert (focus_idx, inserted) == (0, 2)
    assert len(draft.pages) == 3
    assert draft.pages[0].lines[0].syllables[0].start_cs == 100
    assert draft.pages[1].lines[0].full_text == "A very long"
    assert draft.pages[2].lines[0].full_text == "Page two stays untouched"

    # Clearing a page removes it cleanly
    focus_idx, inserted = draft.replace_page_from_text(1, "   \n")
    assert inserted == 0
    assert len(draft.pages) == 2


def test_teleprompter_border_guide_and_double_click_page_editor(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QImage, QMouseEvent
    from PySide6.QtWidgets import QApplication, QDialog
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui import tap_sync_view as tsv_mod
    from kbp_editor.ui.tap_sync_view import TapSyncView, _PageLyricsEditDialog

    app = QApplication.instance() or QApplication([])
    audio = AudioEngine()
    assert audio.load_main(_write_test_wav(tmp_path / "duet_main.wav", duration_sec=15.0)) is True
    view = TapSyncView(audio)
    try:
        draft = TapSyncDraft.from_lyrics_text(
            "Short line one\n"
            "This is a much lon/ger line that we might want to split in/to two lines\n"
            "\n"
            "Sec/ond page line one\n"
        )
        view._apply_draft(draft, load_audio=False)
        tp = view._teleprompter
        tp.resize(860, 320)

        # Paint the teleprompter to populate hit-test rects and exercise the 16:9 vertical border drawing
        img = QImage(860, 320, QImage.Format.Format_ARGB32)
        tp.render(img)
        assert len(tp._rendered_line_rects) >= 2

        # Double-clicking a line in the teleprompter emits page_edit_requested with (page_idx, line_idx)
        emitted = []
        tp.page_edit_requested.connect(lambda p, l: emitted.append((p, l)))
        rect0, p0, l0 = tp._rendered_line_rects[0]
        dbl = QMouseEvent(
            QEvent.Type.MouseButtonDblClick,
            rect0.center(),
            rect0.center(),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        # Intercept the modal dialog so it doesn't block the test
        monkeypatch.setattr(_PageLyricsEditDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
        tp.mouseDoubleClickEvent(dbl)
        assert emitted == [(p0, l0)]

        # Double-clicking while syncing or locked does NOT open the page editor
        emitted.clear()
        tp.is_syncing = True
        tp.mouseDoubleClickEvent(dbl)
        assert emitted == []
        tp.is_syncing = False

        # Test _PageLyricsEditDialog directly for live 16:9 fit status and editing
        dlg = _PageLyricsEditDialog(0, view.draft.pages[0], view.draft.resolve_header(), focus_line_idx=1)
        assert "Short line one" in dlg.lyrics_text
        assert "16:9 border" in dlg._fit_label.text()
        assert "exceeds 16:9 border" in dlg._fit_label.text()
        assert not dlg._fit_note_label.isHidden()
        assert (
            dlg._fit_note_label.text()
            == "You can adjust font size later in ChromaLyric to fit if you don't want to break the line."
        )
        dlg._text_edit.setPlainText("Short line one\nFixed ty/po\nSplit line two")
        assert dlg._fit_label.text()
        assert dlg._fit_note_label.isHidden()
        dlg.close()

        # Test TapSyncView._open_page_lyrics_editor accepting edits to Page 1 only
        class _FakePageDialog:
            def __init__(self, page_idx, page, header, focus_line_idx=0, parent=None):
                self.page_idx = page_idx
                self.focus_line_idx = focus_line_idx
                self.lyrics_text = "Short line one\nSplit first half\nSplit sec/ond half"

            def exec(self):
                return QDialog.DialogCode.Accepted

        monkeypatch.setattr(tsv_mod, "_PageLyricsEditDialog", _FakePageDialog)
        view._open_page_lyrics_editor(0, 1)
        assert len(view.draft.pages) == 2
        assert [ln.full_text for ln in view.draft.pages[0].lines] == [
            "Short line one",
            "Split first half",
            "Split second half",
        ]
        assert view.draft.pages[1].lines[0].full_text == "Second page line one"
        assert view.is_dirty is True

        # Undo restores Page 1 to its original pre-edit lyrics, and Redo re-applies the split
        assert view.can_undo is True
        assert view.undo_label == "Edit Page 1 Lyrics"
        assert view.undo_edit() is True
        assert [ln.full_text for ln in view.draft.pages[0].lines] == [
            "Short line one",
            "This is a much longer line that we might want to split into two lines",
        ]
        assert view.can_undo is False
        assert view.can_redo is True
        assert view.redo_edit() is True
        assert [ln.full_text for ln in view.draft.pages[0].lines] == [
            "Short line one",
            "Split first half",
            "Split second half",
        ]
    finally:
        view.stop_syncing()
        view.close()
        app.processEvents()


def test_main_window_undo_redo_routes_to_tap_sync_lyric_edits(monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QDialog
    from kbp_editor.ui import tap_sync_view as tsv_mod
    from kbp_editor.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    try:
        win._tabs.setCurrentWidget(win.tap_sync_view)
        draft = TapSyncDraft.from_lyrics_text("Line one\nLine two\n\nPage two")
        win.tap_sync_view._apply_draft(draft, load_audio=False)
        win._refresh_actions()
        assert win._act_undo.isEnabled() is False

        class _FakePageDialog:
            def __init__(self, page_idx, page, header, focus_line_idx=0, parent=None):
                self.lyrics_text = "Line one fixed\nLine two"

            def exec(self):
                return QDialog.DialogCode.Accepted

        monkeypatch.setattr(tsv_mod, "_PageLyricsEditDialog", _FakePageDialog)
        win.tap_sync_view._open_page_lyrics_editor(0, 0)
        assert win.tap_sync_view.draft.pages[0].lines[0].full_text == "Line one fixed"
        assert win._act_undo.isEnabled() is True
        assert "Edit Page 1 Lyrics" in win._act_undo.text()

        # Trigger MainWindow Undo (same path as Ctrl+Z / Edit -> Undo)
        win.undo()
        assert win.tap_sync_view.draft.pages[0].lines[0].full_text == "Line one"
        assert win._act_undo.isEnabled() is False
        assert win._act_redo.isEnabled() is True

        # Trigger MainWindow Redo (same path as Ctrl+Y / Edit -> Redo)
        win.redo()
        assert win.tap_sync_view.draft.pages[0].lines[0].full_text == "Line one fixed"
        assert win._act_undo.isEnabled() is True
        assert win._act_redo.isEnabled() is False
    finally:
        win.tap_sync_view.mark_clean()
        win.close()
        app.processEvents()


def test_tap_sync_requires_main_audio_and_space_vs_shift_space_controls(tmp_path):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication
    from kbp_editor.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    try:
        win._tabs.setCurrentWidget(win.tap_sync_view)
        tsv = win.tap_sync_view
        draft = TapSyncDraft.from_lyrics_text("Hel/lo world\nSec/ond line")
        draft.latency_enabled = False
        tsv._apply_draft(draft, load_audio=False)

        # 1) Start Sync button uses recording-red styling and advertises Shift+Space
        assert "Shift+Space" in tsv._sync_btn.text()
        assert "#dc2626" in tsv._sync_btn.styleSheet()

        # 2) Before Main Audio is loaded (even if Vocal Stem alone is loaded), syncing is blocked
        vocal_only = _write_test_wav(tmp_path / "vocals_only.wav", duration_sec=6.0)
        assert win.audio.load_vocal_stem(vocal_only) is True
        assert win.audio.has_main_audio is False
        assert tsv._sync_btn.isEnabled() is False
        assert tsv._btn_retap.isEnabled() is False
        assert tsv._btn_back_line.isEnabled() is False

        statuses = []
        tsv.status_message.connect(lambda msg, _ms: statuses.append(msg))

        def _press_space(shift: bool = False, target=tsv) -> None:
            mods = Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
            ev_p = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, mods, " ")
            ev_r = QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_Space, mods, " ")
            QApplication.sendEvent(target, ev_p)
            QApplication.sendEvent(target, ev_r)

        # Shift+Space, start_syncing, Re-tap, and Back Line all refuse to sync without Main Audio
        _press_space(shift=True)
        assert tsv.is_syncing is False
        assert any("Main Audio" in s for s in statuses)

        tsv.draft.pages[0].lines[0].syllables[0].start_cs = 50
        tsv.draft.pages[0].lines[0].syllables[0].end_cs = 90
        tsv.start_retap_selected_line()
        tsv.restart_or_back_line()
        assert tsv.draft.pages[0].lines[0].syllables[0].start_cs == 50  # not erased!
        tsv.draft.pages[0].lines[0].clear_timing()
        tsv._cursor = (0, 0, 0)

        # 3) Load Main Audio -> Start Sync, Re-tap Line, and Back Line immediately enable
        main_wav = _write_test_wav(tmp_path / "main_song.wav", duration_sec=10.0)
        assert win.audio.load_main(main_wav) is True
        assert tsv.has_main_audio is True
        assert tsv._sync_btn.isEnabled() is True
        assert tsv._btn_retap.isEnabled() is True
        assert tsv._btn_back_line.isEnabled() is True

        # 4) Spacebar (without Shift) plays/pauses audio so the user can listen & read lyrics without syncing
        _press_space(shift=False)
        assert win.audio.is_playing is True
        assert tsv.is_syncing is False
        assert tsv.draft.synced_syllables() == 0

        _press_space(shift=False)
        assert win.audio.is_playing is False
        assert tsv.is_syncing is False

        # Even if the sidebar tree holds focus, Space still plays/pauses and does not get eaten by QTreeWidget
        tsv._line_tree.setFocus()
        _press_space(shift=False, target=tsv._line_tree)
        assert win.audio.is_playing is True
        assert tsv.is_syncing is False
        _press_space(shift=False, target=tsv._line_tree)
        assert win.audio.is_playing is False

        # 5) Shift+Space starts syncing (and releasing Space from Shift+Space does NOT tap syllable 0)
        win.audio.set_position_cs(100.0, scrub_audio=False)
        _press_space(shift=True)
        assert tsv.is_syncing is True
        assert win.audio.is_playing is True
        assert tsv._cursor == (0, 0, 0)
        assert tsv.draft.pages[0].lines[0].syllables[0].start_cs is None

        # 6) While syncing, Space taps syllables; Shift+Space pauses/exits syncing
        win.audio.set_position_cs(150.0, scrub_audio=False)
        ev_tap = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, " ")
        tsv.keyPressEvent(ev_tap)
        assert tsv.draft.pages[0].lines[0].syllables[0].start_cs == 150
        assert tsv._cursor == (0, 0, 1)

        win.audio.set_position_cs(210.0, scrub_audio=False)
        _press_space(shift=True)
        assert tsv.is_syncing is False
        assert win.audio.is_playing is False
        assert tsv.draft.pages[0].lines[0].syllables[0].end_cs == 210

        # Back out of syncing, Space returns to Play/Pause
        _press_space(shift=False)
        assert win.audio.is_playing is True
        assert tsv.is_syncing is False
        win.audio.pause()

        # 7) Clicking the Start Sync button (which emits Qt's clicked(bool)) must NOT set punch_line=False
        from PySide6.QtGui import QImage

        tsv._sync_btn.click()
        assert tsv.is_syncing is True
        assert tsv._punch_line is None
        img = QImage(640, 260, QImage.Format.Format_ARGB32)
        tsv._teleprompter.resize(640, 260)
        tsv._teleprompter.render(img)

        # Pressing & releasing Space after clicking Start Sync taps normally and stays in syncing mode
        win.audio.set_position_cs(260.0, scrub_audio=False)
        _press_space(shift=False)
        assert tsv.is_syncing is True
        assert tsv.draft.pages[0].lines[0].syllables[1].start_cs == 260
        tsv.stop_syncing()
    finally:
        win.tap_sync_view.mark_clean()
        win.close()
        app.processEvents()


def test_imported_unsynced_kbp_saves_back_to_kbp_until_synced(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QFileDialog
    from kbp_editor.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    kbp_path = tmp_path / "custom_unsynced.kbp"
    kbp_path.write_bytes(
        "\r\n".join([
            "-----------------------------",
            "KARAOKE BUILDER STUDIO",
            "HEADERV2",
            "'Palette Colours (0-15)",
            "  055,FFF,000,E70,940",
            "  Style00,CustomFont,1,2,3,4",
            "    Verdana,15,B,0",
            "    2,2,2,2,0,0,0,L",
            "  StyleEnd",
            "Title     Original Title",
            "Artist    Original Artist",
            "Audio     ",
            "-----------------------------",
            "LYRICSV2",
            "Hel/lo world",
            "sec/ond line",
            "-----------------------------",
            "",
        ]).encode("utf-8")
    )

    win = MainWindow()
    try:
        # 1) Open imported unsynced .kbp -> remembers source_kbp_path & shows filename in title
        win.open_kbp(kbp_path)
        tsv = win.tap_sync_view
        assert win.project is None
        assert tsv.source_kbp_path == kbp_path
        assert tsv.will_save_to_unsynced_kbp is True
        assert kbp_path.name in win.windowTitle()

        # Edit lyrics before starting any sync
        tsv.draft.replace_page_from_text(0, "Up/da/ted line\n\nNew page two")
        tsv._set_dirty(True)
        assert win.windowTitle().startswith(f"*{kbp_path.name}")

        # Ctrl+S / save_kbp() writes directly back to the .kbp (LYRICSV2) without opening a Save dialog
        dialog_calls = []
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *a, **kw: (dialog_calls.append(a), ("", ""))[1],
        )
        assert win.save_kbp() is True
        assert dialog_calls == []
        assert tsv.is_dirty is False

        # Re-parsing the saved .kbp preserves custom HEADERV2 style and updated lyrics
        reloaded = TapSyncDraft.from_kbp_file(kbp_path)
        assert reloaded.to_lyrics_text() == "Up/da/ted line\n\nNew page two"
        assert reloaded.resolve_header().styles["A"].font_name == "Verdana"
        assert reloaded.resolve_header().styles["A"].font_size == 15
        assert "LYRICSV2" in kbp_path.read_text(encoding="utf-8")

        # 2) Once partially synced, save_kbp() must NOT overwrite .kbp — it prompts for .mjkp instead
        tsv.draft.pages[0].lines[0].syllables[0].start_cs = 120
        tsv.draft.pages[0].lines[0].syllables[0].end_cs = 180
        tsv._set_dirty(True)
        assert tsv.will_save_to_unsynced_kbp is False

        mjkp_out = tmp_path / "custom_unsynced.mjkp"
        captured_defaults = []

        def _fake_save_mjkp(_parent, _title, default_target, _filter):
            captured_defaults.append((default_target, _filter))
            return (str(mjkp_out), _filter)

        monkeypatch.setattr(QFileDialog, "getSaveFileName", _fake_save_mjkp)
        assert win.save_kbp() is True
        assert mjkp_out.exists()
        assert len(captured_defaults) == 1
        assert captured_defaults[0][0].endswith(".mjkp")
        assert "*.mjkp" in captured_defaults[0][1]

        # 3) Fresh draft (not imported from .kbp) still defaults to .mjkp even when unsynced
        tsv.reset_fresh()
        assert tsv.source_kbp_path is None
        fresh = TapSyncDraft.from_lyrics_text("Brand new/ lyrics")
        tsv._apply_draft(fresh, load_audio=False)
        assert tsv.will_save_to_unsynced_kbp is False

        captured_defaults.clear()
        fresh_mjkp = tmp_path / "fresh.mjkp"
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda _p, _t, default_target, flt: (captured_defaults.append((default_target, flt)), (str(fresh_mjkp), flt))[1],
        )
        assert win.save_kbp() is True
        assert fresh_mjkp.exists()
        assert len(captured_defaults) == 1
        assert "*.mjkp" in captured_defaults[0][1]
    finally:
        win.tap_sync_view.mark_clean()
        win.close()
        app.processEvents()


def test_ctrl_z_does_not_erase_partial_tap_sync(tmp_path, monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication, QDialog
    from kbp_editor.ui import tap_sync_view as tsv_mod
    from kbp_editor.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    try:
        win._tabs.setCurrentWidget(win.tap_sync_view)
        tsv = win.tap_sync_view
        main_wav = _write_test_wav(tmp_path / "ctrl_z_guard.wav", duration_sec=10.0)
        assert win.audio.load_main(main_wav) is True

        statuses = []
        tsv.status_message.connect(lambda msg, _ms: statuses.append(msg))

        # 1) Pre-sync lyric edits (two edits, plus undo one to also populate redo stack)
        class _FakeLyricsDialog:
            def __init__(self, lyrics_text: str):
                self.lyrics_text = lyrics_text
                self.title_text = "Song"
                self.artist_text = "Artist"

            def exec(self):
                return QDialog.DialogCode.Accepted

        monkeypatch.setattr(
            tsv_mod,
            "_LyricsInputDialog",
            lambda draft, parent=None, settings=None: _FakeLyricsDialog("Hel/lo world\nSec/ond line"),
        )
        tsv._open_lyrics_editor()
        assert tsv.can_undo is True
        assert win._act_undo.isEnabled() is True

        monkeypatch.setattr(
            tsv_mod,
            "_LyricsInputDialog",
            lambda draft, parent=None, settings=None: _FakeLyricsDialog("Hel/lo world\nSec/ond line!\nThird line"),
        )
        tsv._open_lyrics_editor()
        assert win.undo() is None  # returns None; undoes second edit so redo stack is non-empty
        assert tsv.can_undo is True
        assert tsv.can_redo is True
        assert win._act_undo.isEnabled() is True
        assert win._act_redo.isEnabled() is True

        # 2) Starting sync disables MainWindow Undo; pressing Ctrl+Z while syncing shows tip and does not undo
        tsv.draft.latency_enabled = False
        tsv.start_syncing()
        assert tsv.is_syncing is True
        assert win._act_undo.isEnabled() is False

        statuses.clear()
        ev_ctrl_z = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier, "")
        QApplication.sendEvent(tsv, ev_ctrl_z)
        assert ev_ctrl_z.isAccepted() is True
        assert any("Z (or Backspace)" in s for s in statuses)
        assert tsv.draft.pages[0].lines[0].full_text == "Hello world"

        # 3) Tap two syllables, then pause -> stale pre-sync undo & redo history are cleared
        win.audio.set_position_cs(120.0, scrub_audio=False)
        QApplication.sendEvent(
            tsv, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, " ")
        )
        win.audio.set_position_cs(180.0, scrub_audio=False)
        QApplication.sendEvent(
            tsv, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, " ")
        )
        win.audio.set_position_cs(240.0, scrub_audio=False)
        tsv.stop_syncing()

        assert tsv.is_syncing is False
        assert tsv.draft.pages[0].lines[0].syllables[0].start_cs == 120
        assert tsv.draft.pages[0].lines[0].syllables[0].end_cs == 180
        assert tsv.draft.pages[0].lines[0].syllables[1].start_cs == 180
        assert tsv.draft.pages[0].lines[0].syllables[1].end_cs == 240
        assert tsv.can_undo is False
        assert tsv.can_redo is False
        assert win._act_undo.isEnabled() is False
        assert win._act_redo.isEnabled() is False

        # 4) Calling win.undo() or pressing Ctrl+Z while paused does NOT erase the partial sync;
        #    plain Z (without Ctrl) undoes only the last tapped syllable
        win.undo()
        assert tsv.draft.pages[0].lines[0].syllables[0].start_cs == 120
        assert tsv.draft.pages[0].lines[0].syllables[1].start_cs == 180

        statuses.clear()
        ev_ctrl_z_paused = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier, "")
        QApplication.sendEvent(tsv, ev_ctrl_z_paused)
        assert ev_ctrl_z_paused.isAccepted() is True
        assert any("Z (or Backspace)" in s for s in statuses)
        assert tsv.draft.pages[0].lines[0].syllables[0].start_cs == 120
        assert tsv.draft.pages[0].lines[0].syllables[1].start_cs == 180

        ev_plain_z = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Z, Qt.KeyboardModifier.NoModifier, "z")
        QApplication.sendEvent(tsv, ev_plain_z)
        assert tsv.draft.pages[0].lines[0].syllables[0].start_cs == 120
        assert tsv.draft.pages[0].lines[0].syllables[1].start_cs is None
        assert tsv.draft.pages[0].lines[0].syllables[1].end_cs is None

        # 5) Editing a page while paused preserves partial sync on Undo, and tapping again clears that undo
        class _FakePageDialog:
            def __init__(self, page_idx, page, header, focus_line_idx=0, parent=None):
                self.lyrics_text = "Hel/lo world!\nSec/ond line"

            def exec(self):
                return QDialog.DialogCode.Accepted

        monkeypatch.setattr(tsv_mod, "_PageLyricsEditDialog", _FakePageDialog)
        tsv._open_page_lyrics_editor(0, 0)
        assert tsv.draft.pages[0].lines[0].full_text == "Hello world!"
        assert tsv.can_undo is True

        win.undo()
        assert tsv.draft.pages[0].lines[0].full_text == "Hello world"
        assert tsv.draft.pages[0].lines[0].syllables[0].start_cs == 120
        assert tsv.draft.pages[0].lines[0].syllables[0].end_cs == 180

        # Re-apply page edit, then tap another syllable -> clears page-edit undo so Ctrl+Z cannot erase the tap
        tsv._open_page_lyrics_editor(0, 0)
        assert tsv.can_undo is True
        tsv.start_syncing()
        win.audio.set_position_cs(300.0, scrub_audio=False)
        QApplication.sendEvent(
            tsv, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, " ")
        )
        tsv.stop_syncing()
        assert tsv.can_undo is False
        assert win._act_undo.isEnabled() is False
    finally:
        win.tap_sync_view.mark_clean()
        win.close()
        app.processEvents()


def test_underscore_joiner_parse_roundtrip_and_build(tmp_path):
    assert parse_line_to_syllables("he/llo_there") == ["he", "llo there"]
    assert parse_line_to_syllables("Pa/ro lo/go_em teu ol/har") == [
        "Pa", "ro ", "lo", "go em ", "teu ", "ol", "har"
    ]
    assert parse_line_to_syllables("Me_a/bri/gar em seu ca/lor") == [
        "Me a", "bri", "gar ", "em ", "seu ", "ca", "lor"
    ]
    assert parse_line_to_syllables("(Me_tirar_da solidão)") == ["(Me tirar da ", "solidão)"]
    assert parse_line_to_syllables("(Me_tirar_da_solidão)") == ["(Me tirar da solidão)"]
    # Decorative/progress-bar underscores and censored runs remain untouched
    assert parse_line_to_syllables("____") == ["____"]
    assert parse_line_to_syllables("f___ing") == ["f___ing"]

    raw = (
        "he/llo_there\n"
        "Pa/ro lo/go_em teu ol/har\n"
        "(Me_tirar_da_solidão)\n"
    )
    draft = TapSyncDraft.from_lyrics_text(raw)
    assert [s.text for s in draft.pages[0].lines[0].syllables] == ["he", "llo there"]
    assert draft.pages[0].lines[0].full_text == "hello there"
    assert [s.text for s in draft.pages[0].lines[1].syllables] == [
        "Pa", "ro ", "lo", "go em ", "teu ", "ol", "har"
    ]
    assert [s.text for s in draft.pages[0].lines[2].syllables] == ["(Me tirar da solidão)"]

    # Round-trip back to slash/underscore guide syntax for Obtain/Enter Lyrics & Edit Page Lyrics
    assert draft.to_lyrics_text() == (
        "he/llo_there\n"
        "Pa/ro lo/go_em teu ol/har\n"
        "(Me_tirar_da_solidão)"
    )

    # Unsynced .kbp keeps underscore guides in LYRICSV2
    unsynced_kbp = tmp_path / "unsynced_guides.kbp"
    draft.save_unsynced_kbp(unsynced_kbp)
    unsynced_txt = unsynced_kbp.read_text(encoding="utf-8")
    assert "he/llo_there" in unsynced_txt
    assert "lo/go_em " in unsynced_txt

    # Add timing and verify replace_page_from_text preserves timings on lines with underscores
    draft.pages[0].lines[0].syllables[0].start_cs = 100
    draft.pages[0].lines[0].syllables[0].end_cs = 140
    draft.pages[0].lines[0].syllables[1].start_cs = 140
    draft.pages[0].lines[0].syllables[1].end_cs = 220
    draft.replace_page_from_text(
        0,
        "he/llo_there\nPa/ro lo/go_em teu ol/har\n(Me_tirar_da_solidão)\n",
    )
    assert draft.pages[0].lines[0].syllables[0].start_cs == 100
    assert draft.pages[0].lines[0].syllables[1].end_cs == 220

    # Build synced KbpProject -> mid-syllable underscores are NOT present in PAGEV2
    proj = draft.build_kbp_project()
    assert proj.pages[0].lines[0].syllables[1].text == "llo there"
    assert proj.pages[0].lines[1].syllables[3].text == "go em "
    assert proj.pages[0].lines[2].syllables[0].text == "(Me tirar da solidão)"
    built_bytes = proj.to_bytes().decode("utf-8")
    assert "llo_there" not in built_bytes
    assert "go_em" not in built_bytes
    assert "Me_tirar" not in built_bytes

    # Legacy .mjkp draft containing mid-syllable underscores is cleaned on load
    legacy_dict = draft.to_dict()
    legacy_dict["pages"][0]["lines"][0]["syllables"][1]["text"] = "llo_there"
    reloaded = TapSyncDraft.from_dict(legacy_dict)
    assert reloaded.pages[0].lines[0].syllables[1].text == "llo there"
    assert reloaded.pages[0].lines[0].slash_text == "he/llo_there"






