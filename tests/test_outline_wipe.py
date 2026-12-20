from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from kbp_editor.ass_export import (
    AssExportOptions,
    convert_kbp_file_to_ass,
    convert_project_to_ass,
)
from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES, TapSyncDraft
from kbp_editor.video_export import check_ass_should_be_transparent, find_ffmpeg_exe


def _make_project(
    *,
    outline_wipe_enabled: bool = False,
    text_rgb=(255, 255, 255),
    outline_rgb=(0, 0, 255),
    wipe_rgb=(255, 255, 0),
    wipe_outline_rgb=(255, 0, 0),
) -> KbpProject:
    header = KbpHeader.parse(list(DEFAULT_KBP_HEADER_LINES))
    header.set_artist("Test Artist")
    header.set_title("Outline Wipe Song")
    header.set_extended_palette_enabled(True)
    header.set_background_rgb((0, 0, 0))
    header.set_style_colors(
        "A",
        text_rgb=text_rgb,
        outline_rgb=outline_rgb,
        wipe_rgb=wipe_rgb,
        wipe_outline_rgb=wipe_outline_rgb,
    )
    header.outline_wipe_enabled = outline_wipe_enabled
    page = Page(
        lines=[
            Line(
                "C",
                "A",
                100,
                400,
                syllables=[
                    Syllable("Hel", 120, 200),
                    Syllable("lo ", 200, 260),
                    Syllable("world", 260, 360),
                ],
            )
        ]
    )
    return KbpProject(header=header, pages=[page])


def test_ass_export_default_has_no_outline_wipe_but_writes_style_meta(tmp_path: Path):
    proj = _make_project(outline_wipe_enabled=False)
    assert proj.header.outline_wipe_enabled is False

    out_ass = tmp_path / "default.ass"
    convert_project_to_ass(proj, out_ass)
    text = out_ass.read_text(encoding="utf_8_sig")

    assert "ChromaOutlineWipe" not in text
    assert r"\iclip(" not in text
    assert r"\clip(" not in text
    assert "; chromalyric_style_meta:" in text

    meta_line = next(ln for ln in text.splitlines() if ln.startswith("; chromalyric_style_meta:"))
    meta = json.loads(meta_line.split(":", 1)[1].strip())
    assert meta["Style01_Default"]["outline_wipe"] is False
    assert meta["Style01_Default"]["outline_wipe_color"] == "&H000000FF"


def test_ass_export_outline_wipe_enabled_emits_iclip_and_clip_layers(tmp_path: Path):
    proj = _make_project(outline_wipe_enabled=True)
    out_ass = tmp_path / "wipe.ass"
    convert_project_to_ass(proj, out_ass)
    text = out_ass.read_text(encoding="utf_8_sig")

    dialogue_lines = [ln for ln in text.splitlines() if ln.startswith("Dialogue:")]
    assert len(dialogue_lines) == 2

    base_line, wipe_line = dialogue_lines
    assert r"\iclip(" in base_line
    assert r"\1c&HFFFFFF&" in base_line
    assert r"\kf" in base_line
    assert "ChromaOutlineWipe" not in base_line

    assert "ChromaOutlineWipe" in wipe_line
    assert r"\clip(" in wipe_line
    assert r"\3c&H0000FF&" in wipe_line
    assert r"\kf" not in wipe_line
    assert r"\k" not in wipe_line

    meta_line = next(ln for ln in text.splitlines() if ln.startswith("; chromalyric_style_meta:"))
    meta = json.loads(meta_line.split(":", 1)[1].strip())
    assert meta["Style01_Default"]["outline_wipe"] is True
    assert check_ass_should_be_transparent(out_ass) is False


def test_mjkp_roundtrip_and_sibling_ass_export(tmp_path: Path):
    proj = _make_project(outline_wipe_enabled=True)
    kbp_path = tmp_path / "song.kbp"
    mjkp_path = tmp_path / "song.mjkp"
    proj.save(kbp_path)

    draft = TapSyncDraft.from_kbp_project(proj, include_synced_kbp=True)
    assert draft.outline_wipe_enabled is True
    draft.save_json(mjkp_path)

    loaded_draft = TapSyncDraft.load_json(mjkp_path)
    assert loaded_draft.outline_wipe_enabled is True
    rebuilt = loaded_draft.to_synced_kbp_project(source_path=kbp_path)
    assert rebuilt is not None
    assert rebuilt.header.outline_wipe_enabled is True

    out_ass = tmp_path / "from_disk.ass"
    convert_kbp_file_to_ass(kbp_path, out_ass, options=AssExportOptions())
    text = out_ass.read_text(encoding="utf_8_sig")
    assert "ChromaOutlineWipe" in text
    assert r"\iclip(" in text


def test_preview_and_finishing_outline_wipe_toggles_stay_synced(tmp_path: Path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    import kbp_editor.tap_sync as ts_mod
    import kbp_editor.ui.main_window as mw_mod
    import kbp_editor.ui.tap_sync_view as tsv_mod

    app = QApplication.instance() or QApplication([])
    assert app is not None

    settings_ini = str(tmp_path / "mw_settings.ini")
    reg_path = tmp_path / "saved_projects.json"
    monkeypatch.setattr(mw_mod, "make_app_settings", lambda *a, **kw: QSettings(settings_ini, QSettings.Format.IniFormat))
    monkeypatch.setattr(tsv_mod, "make_app_settings", lambda *a, **kw: QSettings(settings_ini, QSettings.Format.IniFormat))
    monkeypatch.setattr(
        mw_mod,
        "register_saved_project",
        lambda p, registry_path=None: ts_mod.register_saved_project(p, registry_path=reg_path),
    )
    monkeypatch.setattr(
        tsv_mod,
        "register_saved_project",
        lambda p, registry_path=None: ts_mod.register_saved_project(p, registry_path=reg_path),
    )

    proj = _make_project(outline_wipe_enabled=False)
    kbp_path = tmp_path / "sync_test.kbp"
    proj.save(kbp_path)

    win = mw_mod.MainWindow()
    win._skip_close_confirm = True
    try:
        win.project = proj
        win.history.reset(proj, label="Init")
        win._bind_project_to_views(preserve_view=False)

        assert win.preview_win._outline_wipe_btn.isChecked() is False
        assert win.finishing_view._outline_wipe_cb.isChecked() is False

        # Grab wiped pixmap with outline wipe OFF
        pm_off = win.preview_win.canvas._get_line_render(
            proj.pages[0].lines[0], 0, 512.0, 288.0, 512.0 / 1920.0, 0.0, 0.0, 1.0
        )[1].toImage()

        # Toggle from the 16:9 preview button -> updates project + Finishing checkbox
        win.preview_win._outline_wipe_btn.setChecked(True)
        assert proj.header.outline_wipe_enabled is True
        assert win.finishing_view._outline_wipe_cb.isChecked() is True

        pm_on = win.preview_win.canvas._get_line_render(
            proj.pages[0].lines[0], 0, 512.0, 288.0, 512.0 / 1920.0, 0.0, 0.0, 1.0
        )[1].toImage()
        assert pm_off != pm_on

        # Save .kbp -> persists outline_wipe_enabled; toggle OFF from Finishing -> syncs preview
        assert win.save_kbp() is True
        win.finishing_view._outline_wipe_cb.setChecked(False)
        assert proj.header.outline_wipe_enabled is False
        assert win.preview_win._outline_wipe_btn.isChecked() is False

        # Re-seed ON, save, and reopen in a clean window to verify persistence
        win.preview_win._outline_wipe_btn.setChecked(True)
        assert win.save_kbp() is True
    finally:
        win.close()
        app.processEvents()

    win2 = mw_mod.MainWindow()
    win2._skip_close_confirm = True
    try:
        win2.open_kbp(kbp_path)
        assert win2.project is not None
        assert win2.project.header.outline_wipe_enabled is True
        assert win2.preview_win._outline_wipe_btn.isChecked() is True
        assert win2.finishing_view._outline_wipe_cb.isChecked() is True
    finally:
        win2.close()
        app.processEvents()


def test_ffmpeg_libass_renders_distinct_outline_wipe_colors(tmp_path: Path):
    ffmpeg_exe = find_ffmpeg_exe()
    if ffmpeg_exe is None:
        pytest.skip("FFmpeg not installed")

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    assert app is not None

    def _render_frame(ass_file: Path, out_png: Path) -> QImage:
        creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        cmd = [
            str(ffmpeg_exe),
            "-hide_banner",
            "-loglevel",
            "error",
            "-filter_complex",
            f"color=color=000000:d=4:r=10:s=1920x1080[s0];[s0]ass={ass_file.name}[s1]",
            "-map",
            "[s1]",
            "-ss",
            "2.4",
            "-frames:v",
            "1",
            "-y",
            str(out_png),
        ]
        res = subprocess.run(
            cmd,
            cwd=str(ass_file.parent),
            capture_output=True,
            text=True,
            creationflags=creationflags,
            timeout=30,
            check=False,
        )
        assert res.returncode == 0, f"FFmpeg failed: {res.stderr}"
        img = QImage(str(out_png))
        assert not img.isNull()
        return img

    def _count_colors(img: QImage, x0: int, x1: int) -> dict[str, int]:
        counts = {"red": 0, "blue": 0, "yellow": 0, "white": 0}
        for y in range(60, 260, 2):
            for x in range(x0, x1, 2):
                c = img.pixelColor(x, y)
                r, g, b = c.red(), c.green(), c.blue()
                if r > 180 and g < 60 and b < 60:
                    counts["red"] += 1
                elif b > 180 and r < 60 and g < 60:
                    counts["blue"] += 1
                elif r > 180 and g > 180 and b < 60:
                    counts["yellow"] += 1
                elif r > 180 and g > 180 and b > 180:
                    counts["white"] += 1
        return counts

    # 1) Outline wipe ON: Red wipe outline + Yellow fill on left, Blue base outline + White fill on right
    proj_on = _make_project(outline_wipe_enabled=True)
    proj_on.header.styles["A"].font_size = 24
    proj_on.header.styles["A"].outline_widths = (4, 4, 4, 4)
    ass_on = tmp_path / "wipe_on.ass"
    convert_project_to_ass(proj_on, ass_on)
    img_on = _render_frame(ass_on, tmp_path / "frame_on.png")

    left_on = _count_colors(img_on, 500, 900)
    right_on = _count_colors(img_on, 1020, 1420)
    assert left_on["red"] > 20
    assert left_on["yellow"] > 20
    assert left_on["blue"] == 0
    assert right_on["blue"] > 20
    assert right_on["white"] > 20
    assert right_on["red"] == 0

    # 2) Outline wipe OFF: Blue outline on both sides, no Red pixels anywhere
    proj_off = _make_project(outline_wipe_enabled=False)
    proj_off.header.styles["A"].font_size = 24
    proj_off.header.styles["A"].outline_widths = (4, 4, 4, 4)
    ass_off = tmp_path / "wipe_off.ass"
    convert_project_to_ass(proj_off, ass_off)
    img_off = _render_frame(ass_off, tmp_path / "frame_off.png")

    left_off = _count_colors(img_off, 500, 900)
    right_off = _count_colors(img_off, 1020, 1420)
    assert left_off["red"] == 0
    assert right_off["red"] == 0
    assert left_off["blue"] > 20
    assert right_off["blue"] > 20
