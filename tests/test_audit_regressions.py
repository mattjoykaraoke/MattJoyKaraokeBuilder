from __future__ import annotations

import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import urllib.request
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from kbp_editor.ass_export import _apply_extended_palette_to_ass_doc, convert_project_to_ass
from kbp_editor.ass_outline_wipe import (
    KaraokeSegment,
    build_clip_tag_sequence,
    _format_fill_override,
    _format_outline_override,
)
from kbp_editor.history import HistoryManager
from kbp_editor.model import (
    KbpExtendedPalette,
    KbpHeader,
    KbpProject,
    KbpStyleExtendedColors,
    Line,
    Page,
    Syllable,
)
from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES, TapSyncDraft
from kbp_editor.ui.common import escape_qt_mnemonic, format_time_cs
from kbp_editor.ui.finishing_view import FinishingView
from kbp_editor.updater import InstallerDownloadWorker, ReleaseInfo, is_newer_version


def _app():
    return QApplication.instance() or QApplication([])


def _make_sample_project() -> KbpProject:
    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    return KbpProject(
        header=hdr,
        pages=[
            Page(
                lines=[
                    Line(
                        align="C",
                        style="A",
                        display_start=100,
                        display_end=600,
                        syllables=[Syllable("Hel", 200, 300), Syllable("lo", 300, 400)],
                    ),
                ]
            )
        ],
    )


def test_history_manager_preserves_source_path_on_undo_redo(tmp_path: Path):
    proj = _make_sample_project()
    proj.source_path = tmp_path / "original.kbp"
    hist = HistoryManager(max_entries=10)
    hist.reset(proj)

    # Mutate lyrics and record undo entry
    proj.pages[0].lines[0].syllables[0].text = "Hi"
    hist.push("Rename syllable", proj)

    # Simulate Save As updating source_path
    new_path = tmp_path / "saved_as.kbp"
    proj.source_path = new_path

    # Undo and Redo must NOT rewind source_path back to original.kbp
    undone = hist.undo()
    assert undone is not None
    assert undone.pages[0].lines[0].syllables[0].text == "Hel"
    assert undone.source_path is None  # transient field stripped from snapshot

    redone = hist.redo()
    assert redone is not None
    assert redone.pages[0].lines[0].syllables[0].text == "Hi"
    assert redone.source_path is None


def test_import_bundle_zip_blocks_zipslip_and_external_audio(tmp_path: Path):
    extract_dir = tmp_path / "dest"
    evil_dir = tmp_path / "dest_evil"
    evil_dir.mkdir()
    outside_audio = tmp_path / "secret.mp3"
    outside_audio.write_bytes(b"SECRET")

    draft = TapSyncDraft.from_lyrics_text("One two")
    payload = draft.to_dict()
    payload["bundle_audio_rel"] = "../secret.mp3"

    zip_path = tmp_path / "bundle.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("project.mjkp", json.dumps(payload))
        zf.writestr("../dest_evil/pwned.txt", "evil")
        zf.writestr("../outside.txt", "evil")

    imported, _ = TapSyncDraft.import_bundle_zip(zip_path, extract_dir)
    assert not (evil_dir / "pwned.txt").exists()
    assert not (tmp_path / "outside.txt").exists()
    assert imported.audio_path == ""


def test_updater_prerelease_sort_and_truncated_download(tmp_path: Path, monkeypatch):
    assert is_newer_version("1.2.0", "1.2.0-beta.1") is True
    assert is_newer_version("1.2.0-beta.1", "1.2.0") is False
    assert is_newer_version("1.2.0-beta.2", "1.2.0-beta.1") is True

    class _FakeResp(io.BytesIO):
        def __init__(self, data: bytes, headers: dict, url: str) -> None:
            super().__init__(data)
            self.headers = headers
            self._url = url

        def geturl(self) -> str:
            return self._url

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    class _FakeOpener:
        def open(self, _req, timeout=15.0):
            return _FakeResp(
                b"short",
                {"Content-Length": "100"},
                "https://github.com/MattJoyKaraoke/MattJoyKaraokeBuilder/releases/download/v2.0.0/setup.exe",
            )

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_a, **_kw: _FakeOpener())

    _app()
    rel = ReleaseInfo(
        version="2.0.0",
        tag_name="v2.0.0",
        name="v2.0.0",
        html_url="https://github.com/MattJoyKaraoke/MattJoyKaraokeBuilder/releases/tag/v2.0.0",
        notes="notes",
        installer_url="https://github.com/MattJoyKaraoke/MattJoyKaraokeBuilder/releases/download/v2.0.0/setup.exe",
        installer_name="setup.exe",
        installer_size=100,
    )
    worker = InstallerDownloadWorker(rel)
    errors = []
    oks = []
    worker.failed.connect(errors.append)
    worker.finished_ok.connect(oks.append)
    worker.run()
    assert oks == []
    assert len(errors) == 1
    assert "incomplete" in errors[0].lower() or "size" in errors[0].lower() or "truncat" in errors[0].lower() or errors[0]


def test_ass_export_offset_false_style_comma_and_alpha(tmp_path: Path, monkeypatch):
    import kbputils

    seen_kwargs = {}
    orig_converter = kbputils.AssConverter

    class _SpyConverter(orig_converter):
        def __init__(self, *args, **kwargs):
            seen_kwargs.update(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(kbputils, "AssConverter", _SpyConverter)

    proj = _make_sample_project()
    proj.header.set_style_names({"A": "Lead, Singer"})
    out = tmp_path / "out.ass"
    convert_project_to_ass(proj, out)
    assert seen_kwargs.get("offset") is False
    ass_text = out.read_text(encoding="utf-8")
    assert "Lead, Singer" not in ass_text.splitlines()[0]

    # Verify index-0 alpha preservation in _apply_extended_palette_to_ass_doc
    fake_style = SimpleNamespace(
        name="Style01_Lead",
        secondary_color="&H80112233",
        primary_color="&HFF445566",
        outline_color="&H00000000",
        back_color="&H40000000",
    )
    fake_doc = SimpleNamespace(styles=[fake_style], events=[], info={})
    ext = KbpExtendedPalette(
        enabled=True,
        styles={
            "A": KbpStyleExtendedColors(
                text_rgb=(255, 0, 0),
                outline_rgb=(0, 255, 0),
                wipe_rgb=(0, 0, 255),
                wipe_outline_rgb=(255, 255, 0),
            )
        },
    )
    _apply_extended_palette_to_ass_doc(fake_doc, ext)
    assert fake_style.secondary_color.upper().startswith("&H80")
    assert fake_style.primary_color.upper().startswith("&HFF")
    assert fake_style.outline_color.upper().startswith("&H00")
    assert fake_style.back_color.upper().startswith("&H40")


def test_ass_outline_wipe_no_zero_duration_transform_and_explicit_alpha():
    seg = KaraokeSegment(start_cs=0, end_cs=0, progressive=False, char_end_idx=2)
    tags = build_clip_tag_sequence(
        cmd="clip",
        x_start=100.0,
        outline_w=4.0,
        play_res_x=1920.0,
        play_res_y=1080.0,
        segments=[seg],
        seg_x_ends_rel=[50.0],
    )
    assert "\\t(0,0," not in tags
    assert tags.startswith("\\clip(")

    fill_ov = _format_fill_override((255, 255, 255, 0))
    out_ov = _format_outline_override((0, 0, 0, 0))
    assert "\\1a&H00&" in fill_ov
    assert "\\3a&H00&" in out_ov


def test_format_time_cs_rounding_and_negative_clamp():
    assert format_time_cs(5999.6) == "01:00.00"
    assert format_time_cs(-250) == "00:00.00"


def test_blank_spacer_survives_shift_duplicate_and_snap():
    proj = _make_sample_project()
    spacer = Line(align="C", style="A", display_start=0, display_end=0, syllables=[])
    assert spacer.is_spacer is True
    proj.pages[0].lines.insert(0, spacer)

    # Shift must skip spacer
    spacer.shift(500)
    assert spacer.display_start == 0
    assert spacer.display_end == 0
    assert spacer.is_spacer is True

    # Duplicate page preserves spacer
    dup = proj.duplicate_page(page_number=1, in_place=True)
    assert dup is not None
    assert dup.lines[0].is_spacer is True

    # snap_syllable_* must safely return False on spacer without crashing
    assert proj.snap_syllable_start(0, 0, 0) is False
    assert proj.snap_syllable_end(0, 0, 0) is False
    assert proj.snap_syllable_both(0, 0, 0) is False


def test_wiping_canvas_drag_preserves_fixed_text_lowercase():
    from PySide6.QtCore import QRectF
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import _WipingTimelineCanvas

    _app()
    proj = _make_sample_project()
    proj.pages[0].lines[0].set_fixed(True)
    assert proj.pages[0].lines[0].style == "a"
    assert proj.pages[0].lines[0].is_fixed is True

    canvas = _WipingTimelineCanvas(AudioEngine())
    try:
        canvas.project = proj
        canvas.resize(800, 400)
        canvas._rendered_style_bands = [(50.0, 120.0, "A"), (120.0, 200.0, "B")]
        canvas._drag_mode = "group_move"
        canvas._drag_button = Qt.MouseButton.LeftButton
        canvas._drag_start_cs = 200
        canvas._drag_orig_syls = {(0, 0, 0): (200, 300), (0, 0, 1): (300, 400)}
        canvas._drag_orig_lines = {(0, 0): (100, 600)}
        canvas._drag_orig_styles = {(0, 0): "a"}

        canvas._apply_drag_at(QPointF(100.0, 150.0))
        ln = proj.pages[0].lines[0]
        assert ln.style == "b"
        assert ln.is_fixed is True

        # Release cleanly
        rel = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            QPointF(100.0, 150.0),
            QPointF(100.0, 150.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        canvas.mouseReleaseEvent(rel)
    finally:
        canvas.close()


def test_finishing_view_set_project_preserve_state(tmp_path: Path):
    _app()
    view = FinishingView()
    try:
        proj = _make_sample_project()
        proj.source_path = tmp_path / "song.kbp"
        view.set_project(proj, reset_state=True)
        custom_out = str(tmp_path / "custom_render.mp4")
        view._vid_out_edit.setText(custom_out)

        view.set_project(proj, reset_state=False)
        assert view._vid_out_edit.text() == custom_out
    finally:
        view.shutdown()
        view.close()


def test_escape_qt_mnemonic():
    assert escape_qt_mnemonic("A & B") == "A && B"
    assert escape_qt_mnemonic("NoAmp") == "NoAmp"
