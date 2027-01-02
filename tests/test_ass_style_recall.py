from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from kbp_editor.ass_export import (
    AssExportOptions,
    convert_kbp_file_to_ass,
    convert_project_to_ass,
)
from kbp_editor.ass_style_recall import (
    extract_ass_style_snapshot,
    snapshot_needs_chromalyric_rebake,
    sync_snapshot_into_kbp_header,
    transplant_ass_style_snapshot_to_text,
)
from kbp_editor.cli import main as cli_main
from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES, TapSyncDraft
import kbp_editor.tap_sync as ts_mod
import kbp_editor.ui.main_window as mw_mod
import kbp_editor.ui.tap_sync_view as tsv_mod


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def _make_sample_project(
    word: str = "world",
    artist: str = "Test Artist",
    title: str = "Test Song",
    style_name_a: Optional[str] = None,
) -> KbpProject:
    raw = []
    for ln in DEFAULT_KBP_HEADER_LINES:
        if ln.startswith("Title"):
            raw.append(f"Title     {title}")
        elif ln.startswith("Artist"):
            raw.append(f"Artist    {artist}")
        else:
            raw.append(ln)
    header = KbpHeader.parse(raw)
    if style_name_a:
        header.set_style_names({"A": style_name_a})
    page = Page(
        lines=[
            Line(
                "C",
                "A",
                100,
                350,
                syllables=[
                    Syllable("Hel", 120, 180),
                    Syllable("lo ", 180, 240),
                    Syllable(word, 240, 300),
                ],
            )
        ]
    )
    return KbpProject(header=header, pages=[page])


def _simulate_chromalyric_edit(
    ass_path: Path,
    *,
    bg_hex: str = "#123456",
    font: str = "Montserrat Black",
    fontsize: str = "92",
    primary: str = "&H0000FF88",
    secondary: str = "&H00F0E0D0",
    outline: str = "&H00112233",
    back: str = "&HFF000000",
    shadow: str = "6",
    is_3d: bool = True,
    steps: int = 8,
    angle: int = 135,
    outline_wipe: bool = True,
    outline_wipe_color: str = "&H00FFAA00",
    add_baked_effect: bool = True,
) -> str:
    """Rewrite a freshly exported .ass file to mimic ChromaLyric's saved styling output."""
    text = ass_path.read_text(encoding="utf-8-sig")
    lines = text.replace("\r\n", "\n").split("\n")
    section = ""
    fmt_cols: list[str] = []
    meta_dict: dict[str, dict[str, object]] = {}
    out_lines: list[str] = []
    wrote_bg = False
    wrote_meta = False

    for ln in lines:
        s = ln.strip()
        low = s.lower()
        if low.startswith("; kbputils_background_1.0 color:"):
            out_lines.append(f"; kbputils_background_1.0 color: {bg_hex}")
            wrote_bg = True
            continue
        if low.startswith("; chromalyric_style_meta:"):
            wrote_meta = True
            continue
        if s.startswith("[") and s.endswith("]"):
            if s.lower() == "[v4+ styles]" and not wrote_bg:
                out_lines.append(f"; kbputils_background_1.0 color: {bg_hex}")
                wrote_bg = True
            section = s[1:-1].strip().lower()
            out_lines.append(ln)
            continue
        if section in ("v4+ styles", "v4 styles"):
            if low.startswith("format:"):
                fmt_cols = [c.strip() for c in s.split(":", 1)[1].split(",") if c.strip()]
                out_lines.append(ln)
                continue
            if low.startswith("style:") and fmt_cols:
                vals = [v.strip() for v in s.split(":", 1)[1].lstrip().split(",")]
                row = dict(zip(fmt_cols, vals))
                row["Fontname"] = font
                row["Fontsize"] = fontsize
                row["PrimaryColour"] = primary
                row["SecondaryColour"] = secondary
                row["OutlineColour"] = outline
                row["BackColour"] = back
                row["Shadow"] = shadow
                row["Bold"] = "-1"
                name = row.get("Name", "")
                if name and not name.endswith("_fixed"):
                    meta_dict[name] = {
                        "angle": angle,
                        "is_3d": is_3d,
                        "steps": steps,
                        "outline_wipe": outline_wipe,
                        "outline_wipe_color": outline_wipe_color,
                    }
                out_lines.append("Style: " + ",".join(row.get(c, "") for c in fmt_cols))
                continue
        if add_baked_effect and section == "events" and s.startswith("Dialogue:"):
            parts = s.split(":", 1)[1].split(",", 9)
            if len(parts) == 10:
                parts[8] = "ChromaShadow"
                out_lines.append("Dialogue:" + ",".join(parts))
                continue
        out_lines.append(ln)

    if meta_dict:
        out_lines.append(f"; chromalyric_style_meta: {json.dumps(meta_dict, separators=(',', ':'))}")
    elif wrote_meta:
        pass
    if not wrote_bg:
        out_lines.append(f"; kbputils_background_1.0 color: {bg_hex}")

    final_text = "\n".join(out_lines)
    ass_path.write_text(final_text, encoding="utf-8")
    return final_text


def test_extract_and_transplant_preserves_colors_alpha_bg_and_meta(tmp_path: Path) -> None:
    proj = _make_sample_project(word="world")
    ass_path = tmp_path / "song.ass"
    convert_project_to_ass(proj, ass_path)

    original_styled = _simulate_chromalyric_edit(ass_path)
    snap = extract_ass_style_snapshot(ass_path)
    assert snap is not None
    assert snap["background_hex"] == "#123456"
    assert snap["has_baked_chromalyric_effects"] is True
    assert snapshot_needs_chromalyric_rebake(snap) is True

    # Verify transparent BackColour alpha & font captured verbatim
    first_style = next(iter(snap["styles"].values()))
    assert first_style["Fontname"] == "Montserrat Black"
    assert first_style["Fontsize"] == "92"
    assert first_style["BackColour"] == "&HFF000000"
    assert first_style["PrimaryColour"] == "&H0000FF88"
    assert first_style["Shadow"] == "6"

    # Now fix a lyric word in project and re-export preserving styling + creating .ass.bak
    fixed_proj = _make_sample_project(word="everyone")
    convert_project_to_ass(
        fixed_proj,
        ass_path,
        AssExportOptions(),
        preserve_from_ass=ass_path,
        backup_existing=True,
        chromalyric_exe=tmp_path / "nonexistent_chromalyric.exe",
    )

    bak_path = tmp_path / "song.ass.bak"
    assert bak_path.is_file()
    assert bak_path.read_text(encoding="utf-8") == original_styled

    updated = ass_path.read_text(encoding="utf-8-sig")
    assert "everyone" in updated
    assert "world" not in updated
    assert "Montserrat Black,92,&H0000FF88,&H00F0E0D0,&H00112233,&HFF000000" in updated
    assert "; kbputils_background_1.0 color: #123456" in updated
    assert '"is_3d":true' in updated
    assert '"steps":8' in updated
    assert '"angle":135' in updated
    assert '"outline_wipe":true' in updated
    assert '"outline_wipe_color":"&H00FFAA00"' in updated


def test_transplant_style_rename_fallback(tmp_path: Path) -> None:
    proj_old = _make_sample_project(style_name_a="LeadOld")
    ass_old = tmp_path / "old.ass"
    convert_project_to_ass(proj_old, ass_old)
    _simulate_chromalyric_edit(ass_old, bg_hex="#ABCDEF", font="Impact", fontsize="88")
    snap = extract_ass_style_snapshot(ass_old)
    assert snap is not None

    proj_new = _make_sample_project(word="renamed", style_name_a="LeadNew")
    ass_new = tmp_path / "new.ass"
    convert_project_to_ass(proj_new, ass_new)
    fresh_text = ass_new.read_text(encoding="utf-8-sig")

    out_text, transplanted = transplant_ass_style_snapshot_to_text(fresh_text, snap)
    assert transplanted is True
    assert "Style01_LeadNew,Impact,88," in out_text
    assert "; kbputils_background_1.0 color: #ABCDEF" in out_text
    assert '"Style01_LeadNew"' in out_text


def test_mjkp_snapshot_survives_deleted_ass(tmp_path: Path) -> None:
    proj = _make_sample_project(word="first")
    kbp_path = tmp_path / "Track.kbp"
    mjkp_path = tmp_path / "Track.mjkp"
    ass_path = tmp_path / "Track.ass"
    proj.save(kbp_path)
    convert_project_to_ass(proj, ass_path)

    _simulate_chromalyric_edit(ass_path, bg_hex="#224466", font="Rubik", fontsize="96")
    snap = extract_ass_style_snapshot(ass_path)
    assert snap is not None
    sync_snapshot_into_kbp_header(proj.header, snap)
    assert proj.header.extended_palette.enabled is True
    assert proj.header.extended_palette.background_rgb == (0x22, 0x44, 0x66)
    assert proj.header.outline_wipe_enabled is True

    draft = TapSyncDraft.from_kbp_project(proj, include_synced_kbp=True)
    draft.save_json(mjkp_path)

    # Delete the .ass file completely!
    ass_path.unlink()
    assert not ass_path.exists()

    # Edit lyric in .kbp and re-export using CLI --preserve-styling (falls back to .mjkp snapshot)
    proj_fixed = _make_sample_project(word="fixed")
    proj_fixed.save(kbp_path)

    rc = cli_main(
        [
            "export-ass",
            str(kbp_path),
            "--out",
            str(ass_path),
            "--preserve-styling",
            "--backup",
            "--chromalyric",
            str(tmp_path / "missing_cl.exe"),
        ]
    )
    assert rc == 0
    assert ass_path.is_file()
    rebuilt = ass_path.read_text(encoding="utf-8-sig")
    assert "fixed" in rebuilt
    assert "Rubik,96," in rebuilt
    assert "; kbputils_background_1.0 color: #224466" in rebuilt


def test_mainwindow_auto_recalls_chromalyric_edits_and_preserves_on_reexport(
    tmp_path: Path, monkeypatch
) -> None:
    app = _ensure_qapp()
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

    proj = _make_sample_project(word="orig")
    kbp_path = tmp_path / "Demo.kbp"
    ass_path = tmp_path / "Demo.ass"
    mjkp_path = tmp_path / "Demo.mjkp"
    proj.save(kbp_path)

    win = mw_mod.MainWindow(initial_file=str(kbp_path))
    win._skip_close_confirm = True
    try:
        # Step 1: initial export from Finishing tab
        win.finishing_view._on_convert_to_ass()
        assert ass_path.is_file()
        assert win.finishing_view._preserve_style_cb.isChecked() is True

        # Step 2: simulate user editing the .ass in ChromaLyric after export
        time.sleep(0.02)
        styled_raw = _simulate_chromalyric_edit(
            ass_path,
            bg_hex="#336699",
            font="Poppins",
            fontsize="84",
            outline_wipe=True,
        )
        st = ass_path.stat()
        os.utime(ass_path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))

        # Trigger watcher check -> must capture styling into header, preview & .mjkp WITHOUT dirtying .kbp
        win.finishing_view._check_watched_ass_changed()
        app.processEvents()

        assert win.history.is_dirty is False
        assert win.project is not None
        assert win.project.header.ass_style_snapshot is not None
        assert win.project.header.ass_style_snapshot["background_hex"] == "#336699"
        assert win.project.header.extended_palette.enabled is True
        assert win.project.header.extended_palette.background_rgb == (0x33, 0x66, 0x99)
        assert win.project.header.outline_wipe_enabled is True
        assert mjkp_path.is_file()
        mjkp_data = json.loads(mjkp_path.read_text(encoding="utf-8"))
        assert mjkp_data["ass_style_snapshot"]["background_hex"] == "#336699"

        # Step 3: fix a lyric word in MJKB and re-export -> .ass.bak created & ChromaLyric styling preserved
        win.project.pages[0].lines[0].syllables[2].text = "fixed"
        win.finishing_view._settings.setValue("chromalyric_exe", str(tmp_path / "missing_cl.exe"))
        win.finishing_view._on_convert_to_ass()

        bak_path = tmp_path / "Demo.ass.bak"
        assert bak_path.is_file()
        assert bak_path.read_text(encoding="utf-8") == styled_raw

        new_ass = ass_path.read_text(encoding="utf-8-sig")
        assert "fixed" in new_ass
        assert "Poppins,84," in new_ass
        assert "; kbputils_background_1.0 color: #336699" in new_ass
    finally:
        win.finishing_view.shutdown()
        win.close()
        app.processEvents()


def test_rebake_invokes_chromalyric_cli_when_needed(tmp_path: Path, monkeypatch) -> None:
    proj = _make_sample_project(word="hello")
    ass_path = tmp_path / "rebake.ass"
    convert_project_to_ass(proj, ass_path)
    _simulate_chromalyric_edit(ass_path, is_3d=True, steps=5, angle=45)

    fake_cl = tmp_path / "ChromaLyric.exe"
    fake_cl.write_bytes(b"fake")

    called_cmds: list[list[str]] = []

    class _DummyResult:
        returncode = 0
        stdout = ""
        stderr = ""

    def _fake_run(cmd, *args, **kwargs):
        called_cmds.append(list(cmd))
        return _DummyResult()

    monkeypatch.setattr("kbp_editor.ass_style_recall.subprocess.run", _fake_run)

    proj_fixed = _make_sample_project(word="goodbye")
    convert_project_to_ass(
        proj_fixed,
        ass_path,
        preserve_from_ass=ass_path,
        backup_existing=True,
        chromalyric_exe=fake_cl,
    )

    assert len(called_cmds) == 1
    assert called_cmds[0][0] == str(fake_cl.resolve())
    assert "--cli" in called_cmds[0]
    assert "--out" in called_cmds[0]
    assert (tmp_path / "rebake.ass.bak").is_file()
    assert "goodbye" in ass_path.read_text(encoding="utf-8-sig")


def _simulate_chromalyric_full_edit(
    ass_path: Path,
    *,
    bg_hex: str = "#80112233",
    font: str = "Impact",
    fontsize: str = "112",
    primary: str = "&H008000FF",
    secondary: str = "&H201E140A",
    outline: str = "&H003C3228",
    back: str = "&H805A5046",
    bold: str = "0",
    italic: str = "-1",
    outline_w: str = "4",
    shadow: str = "6",
    is_3d: bool = True,
    steps: int = 8,
    angle: int = 135,
    outline_wipe: bool = True,
    outline_wipe_color: str = "&H0000FF00",
) -> str:
    text = ass_path.read_text(encoding="utf-8-sig")
    lines = text.replace("\r\n", "\n").split("\n")
    section = ""
    fmt_cols: list[str] = []
    meta_dict: dict[str, dict[str, object]] = {}
    out_lines: list[str] = []

    for ln in lines:
        s = ln.strip()
        low = s.lower()
        if low.startswith("; kbputils_background_1.0 color:") or low.startswith("; chromalyric_style_meta:"):
            continue
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1].strip().lower()
            out_lines.append(ln)
            continue
        if section in ("v4+ styles", "v4 styles"):
            if low.startswith("format:"):
                fmt_cols = [c.strip() for c in s.split(":", 1)[1].split(",") if c.strip()]
                out_lines.append(ln)
                continue
            if low.startswith("style:") and fmt_cols:
                vals = [v.strip() for v in s.split(":", 1)[1].lstrip().split(",")]
                row = dict(zip(fmt_cols, vals))
                row["Fontname"] = font
                row["Fontsize"] = fontsize
                row["PrimaryColour"] = primary
                row["SecondaryColour"] = secondary
                row["OutlineColour"] = outline
                row["BackColour"] = back
                row["Bold"] = bold
                row["Italic"] = italic
                row["Outline"] = outline_w
                row["Shadow"] = shadow
                name = row.get("Name", "")
                if name and not name.endswith("_fixed"):
                    meta_dict[name] = {
                        "angle": angle,
                        "is_3d": is_3d,
                        "steps": steps,
                        "outline_wipe": outline_wipe,
                        "outline_wipe_color": outline_wipe_color,
                    }
                out_lines.append("Style: " + ",".join(row.get(c, "") for c in fmt_cols))
                continue
        out_lines.append(ln)

    if meta_dict:
        out_lines.append(f"; chromalyric_style_meta: {json.dumps(meta_dict, separators=(',', ':'))}")
    out_lines.append(f"; kbputils_background_1.0 color: {bg_hex}")
    final_text = "\n".join(out_lines)
    ass_path.write_text(final_text, encoding="utf-8")
    return final_text


def test_8digit_bg_and_full_typography_outline_shadow_sync(tmp_path: Path) -> None:
    proj = _make_sample_project(word="alpha")
    ass_path = tmp_path / "full.ass"
    convert_project_to_ass(proj, ass_path)

    _simulate_chromalyric_full_edit(ass_path, bg_hex="#80112233")
    snap = extract_ass_style_snapshot(ass_path)
    assert snap is not None
    assert snap["background_hex"] == "#80112233"
    assert snap["play_res_x"] == 1920
    assert snap["play_res_y"] == 1080

    sync_snapshot_into_kbp_header(proj.header, snap)
    assert proj.header.extended_palette.enabled is True
    assert proj.header.extended_palette.background_rgb == (0x11, 0x22, 0x33)
    assert proj.header.outline_wipe_enabled is True

    st_a = proj.header.get_style("A")
    assert st_a.font_name == "Impact"
    assert st_a.font_size == 16  # round(112 / (5.0 * 1.4)) == 16
    assert st_a.font_style == "I"
    assert st_a.outline_widths == (1, 1, 1, 1)  # round(4 / 5.0) == 1
    assert st_a.shadow_offset == (1, 1)  # round(abs(6 * cos/sin(135°)) / 5.0) == 1

    # Verify raw_lines were updated with the recalled font/outline/shadow
    raw_joined = "\n".join(proj.header.raw_lines)
    assert "Impact,16,I," in raw_joined
    assert "1,1,1,1,1,1," in raw_joined

    # Transplant keeps 8-digit #AARRGGBB verbatim
    fresh_path = tmp_path / "fresh.ass"
    convert_project_to_ass(_make_sample_project(word="beta"), fresh_path)
    transplanted, ok = transplant_ass_style_snapshot_to_text(fresh_path.read_text(encoding="utf-8-sig"), snap)
    assert ok is True
    assert "; kbputils_background_1.0 color: #80112233" in transplanted

    # Also verify fully transparent #00000000 background round-trips cleanly
    _simulate_chromalyric_full_edit(ass_path, bg_hex="#00000000")
    snap_zero = extract_ass_style_snapshot(ass_path)
    assert snap_zero is not None
    assert snap_zero["background_hex"] == "#00000000"
    transplanted_zero, ok_zero = transplant_ass_style_snapshot_to_text(
        fresh_path.read_text(encoding="utf-8-sig"), snap_zero
    )
    assert ok_zero is True
    assert "; kbputils_background_1.0 color: #00000000" in transplanted_zero


def test_non_stylenn_style_names_fallback(tmp_path: Path) -> None:
    proj = _make_sample_project(style_name_a="Vocalist")
    ass_path = tmp_path / "custom_names.ass"
    ass_path.write_text(
        "\n".join(
            [
                "[Script Info]",
                "ScriptType: v4.00+",
                "PlayResX: 1920",
                "PlayResY: 1080",
                "; kbputils_background_1.0 color: #102030",
                "",
                "[V4+ Styles]",
                "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
                "Style: Lead,Georgia,98,&H0000AAFF,&H00F0F0F0,&H00111111,&H00000000,0,-1,0,0,100,100,0,0,1,5,0,2,10,10,10,1",
                "Style: Harmony,Tahoma,84,&H00FF00AA,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,3,0,2,10,10,10,1",
                "",
                "[Events]",
                "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
                "Dialogue: 0,0:00:01.00,0:00:03.00,Lead,,0,0,0,,Hello world",
            ]
        ),
        encoding="utf-8",
    )

    snap = extract_ass_style_snapshot(ass_path)
    assert snap is not None
    sync_snapshot_into_kbp_header(proj.header, snap)
    assert proj.header.extended_palette.enabled is True
    assert proj.header.extended_palette.background_rgb == (0x10, 0x20, 0x30)
    assert proj.header.effective_style_colors("A")[2] == (0xFF, 0xAA, 0x00)
    st_a = proj.header.get_style("A")
    assert st_a.font_name == "Georgia"
    assert st_a.font_size == 14
    assert st_a.font_style == "I"
    assert st_a.outline_widths == (1, 1, 1, 1)


def test_import_from_edited_ass_survives_reexport_and_updates_settings(
    tmp_path: Path, monkeypatch
) -> None:
    from PySide6.QtWidgets import QFileDialog
    from kbp_editor.ui.project_settings_dialog import ProjectSettingsDialog

    app = _ensure_qapp()
    settings_ini = str(tmp_path / "mw_import_settings.ini")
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

    proj = _make_sample_project(word="orig")
    kbp_path = tmp_path / "Demo.kbp"
    ass_path = tmp_path / "Demo.ass"
    edited_ass = tmp_path / "Demo_edited.ass"
    proj.save(kbp_path)

    win = mw_mod.MainWindow(initial_file=str(kbp_path))
    win._skip_close_confirm = True
    try:
        win.finishing_view._on_convert_to_ass()
        assert ass_path.is_file()

        # Copy to Demo_edited.ass (ChromaLyric Save As) and style it heavily
        edited_ass.write_bytes(ass_path.read_bytes())
        _simulate_chromalyric_full_edit(
            edited_ass,
            bg_hex="#80123456",
            font="Verdana",
            fontsize="98",
            primary="&H0000AAFF",
            secondary="&H00EFEFEF",
            outline="&H00222222",
            back="&H40000000",
            bold="0",
            italic="-1",
            outline_w="5",
            shadow="4",
        )
        st = edited_ass.stat()
        os.utime(edited_ass, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))

        # Import Styling from Demo_edited.ass
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *a, **kw: (str(edited_ass), "ASS (*.ass)"),
        )
        win.finishing_view._on_import_styling_from_ass()
        app.processEvents()

        assert win.project is not None
        st_a = win.project.header.get_style("A")
        assert st_a.font_name == "Verdana"
        assert st_a.font_size == 14
        assert st_a.font_style == "I"
        assert st_a.outline_widths == (1, 1, 1, 1)
        assert win.project.header.extended_palette.background_rgb == (0x12, 0x34, 0x56)
        assert win.project.header.ass_style_snapshot is not None
        assert win.project.header.ass_style_snapshot["background_hex"] == "#80123456"

        # ProjectSettingsDialog displays the imported font & colors
        dlg = ProjectSettingsDialog(win.project.header)
        try:
            assert "Verdana" in dlg._style_font_btns["A"].text()
            assert "#123456" in dlg._bg_hex_lbl.text().upper()
        finally:
            dlg.close()

        # Re-exporting Demo.ass must preserve Demo_edited.ass styling (NOT overwrite with old Demo.ass)
        win.project.pages[0].lines[0].syllables[2].text = "updated"
        win.finishing_view._settings.setValue("chromalyric_exe", str(tmp_path / "missing_cl.exe"))
        win.finishing_view._on_convert_to_ass()

        rebuilt = ass_path.read_text(encoding="utf-8-sig")
        assert "updated" in rebuilt
        assert "Verdana,98,&H0000AAFF,&H00EFEFEF,&H00222222,&H40000000,0,-1," in rebuilt
        assert "; kbputils_background_1.0 color: #80123456" in rebuilt
    finally:
        win.finishing_view.shutdown()
        win.close()
        app.processEvents()


def test_preview_canvas_renders_snapshot_shadow_alpha_and_transparent_bg(tmp_path: Path) -> None:
    from kbp_editor.ui.preview_widget import PreviewCanvas

    _ensure_qapp()
    proj = _make_sample_project(word="glow")
    ass_path = tmp_path / "preview.ass"
    convert_project_to_ass(proj, ass_path)
    _simulate_chromalyric_full_edit(
        ass_path,
        bg_hex="#80112233",
        font="Arial",
        fontsize="96",
        primary="&H2000FF88",
        secondary="&H20FFFFFF",
        outline="&H00111111",
        back="&H60000000",
        outline_w="4",
        shadow="8",
        is_3d=True,
        steps=6,
        angle=135,
    )
    snap = extract_ass_style_snapshot(ass_path)
    assert snap is not None
    sync_snapshot_into_kbp_header(proj.header, snap)

    canvas = PreviewCanvas()
    canvas.resize(480, 270)
    canvas.set_project(proj)
    canvas.set_time_cs(210.0)
    pm = canvas.grab()
    assert not pm.isNull()
    assert pm.width() > 0 and pm.height() > 0

    # Also test #00000000 fully transparent background
    proj.header.ass_style_snapshot["background_hex"] = "#00000000"  # type: ignore[index]
    canvas.invalidate_cache()
    pm2 = canvas.grab()
    assert not pm2.isNull()


def test_project_settings_edit_syncs_snapshot_and_reopen_kbp_restores_typography(
    tmp_path: Path, monkeypatch
) -> None:
    from kbp_editor.ass_style_recall import sync_kbp_header_into_snapshot
    from kbp_editor.ui.project_settings_dialog import ProjectSettingsDialog

    app = _ensure_qapp()
    settings_ini = str(tmp_path / "mw_reopen_settings.ini")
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

    proj = _make_sample_project(word="save")
    kbp_path = tmp_path / "Reopen.kbp"
    ass_path = tmp_path / "Reopen.ass"
    proj.save(kbp_path)
    convert_project_to_ass(proj, ass_path)
    _simulate_chromalyric_full_edit(
        ass_path,
        bg_hex="#224466",
        font="Impact",
        fontsize="110",  # round(110 / 7.0) == 16; changing ONLY bg color should keep "110"
        outline_w="4",
        shadow="6",
        outline_wipe=True,
    )
    snap = extract_ass_style_snapshot(ass_path)
    assert snap is not None
    sync_snapshot_into_kbp_header(proj.header, snap)

    # Editing ONLY background color via ProjectSettingsDialog updates snapshot bg without quantizing Fontsize
    dlg = ProjectSettingsDialog(proj.header)
    try:
        dlg._header.set_background_rgb((0xAA, 0xBB, 0xCC))
        changed = dlg.apply_appearance_to(proj.header)
        assert changed is True
        assert proj.header.ass_style_snapshot is not None
        assert proj.header.ass_style_snapshot["background_hex"] == "#AABBCC"
        assert proj.header.ass_style_snapshot["styles"]["Style01_Default"]["Fontsize"] == "110"
    finally:
        dlg.close()

    # Toggle outline wipe off -> sync_kbp_header_into_snapshot updates style_meta
    proj.header.outline_wipe_enabled = False
    sync_kbp_header_into_snapshot(proj.header, sync_outline_wipe=True)
    assert proj.header.ass_style_snapshot["style_meta"]["Style01_Default"]["outline_wipe"] is False

    # Persist via TapSyncDraft sibling .mjkp & reopen .kbp in fresh MainWindow
    TapSyncDraft.from_kbp_project(proj, include_synced_kbp=True).save_json(kbp_path.with_suffix(".mjkp"))
    win = mw_mod.MainWindow(initial_file=str(kbp_path))
    win._skip_close_confirm = True
    try:
        assert win.history.is_dirty is False
        assert win.project is not None
        st_a = win.project.header.get_style("A")
        assert st_a.font_name == "Impact"
        assert st_a.font_size == 16
        assert st_a.outline_widths == (1, 1, 1, 1)
        assert win.project.header.extended_palette.background_rgb == (0xAA, 0xBB, 0xCC)
    finally:
        win.finishing_view.shutdown()
        win.close()
        app.processEvents()


def _set_ass_spacing(
    ass_path: Path,
    spacing: str,
    *,
    meta_spacing: Optional[float] = None,
) -> str:
    text = ass_path.read_text(encoding="utf-8-sig")
    lines = text.replace("\r\n", "\n").split("\n")
    section = ""
    fmt_cols: list[str] = []
    out_lines: list[str] = []
    meta_dict: dict[str, dict[str, object]] = {}

    for ln in lines:
        s = ln.strip()
        low = s.lower()
        if low.startswith("; chromalyric_style_meta:"):
            continue
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1].strip().lower()
            out_lines.append(ln)
            continue
        if section in ("v4+ styles", "v4 styles"):
            if low.startswith("format:"):
                fmt_cols = [c.strip() for c in s.split(":", 1)[1].split(",") if c.strip()]
                out_lines.append(ln)
                continue
            if low.startswith("style:") and fmt_cols:
                vals = [v.strip() for v in s.split(":", 1)[1].lstrip().split(",")]
                row = dict(zip(fmt_cols, vals))
                row["Spacing"] = spacing
                name = row.get("Name", "")
                if name and not name.endswith("_fixed") and meta_spacing is not None:
                    meta_dict[name] = {"spacing": meta_spacing}
                out_lines.append("Style: " + ",".join(row.get(c, "") for c in fmt_cols))
                continue
        out_lines.append(ln)

    if meta_dict:
        out_lines.append(f"; chromalyric_style_meta: {json.dumps(meta_dict, separators=(',', ':'))}")
    final_text = "\n".join(out_lines)
    ass_path.write_text(final_text, encoding="utf-8")
    return final_text


def test_kerning_extract_transplant_measure_preview_and_watcher(
    tmp_path: Path, monkeypatch
) -> None:
    from kbp_editor.ass_style_recall import resolve_snapshot_spacing_1080
    from kbp_editor.ui.common import measure_line_16_9
    from kbp_editor.ui.preview_widget import PreviewCanvas

    app = _ensure_qapp()
    settings_ini = str(tmp_path / "mw_kern_settings.ini")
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

    proj = _make_sample_project(word="world")
    kbp_path = tmp_path / "KernSong.kbp"
    ass_path = tmp_path / "KernSong.ass"
    proj.save(kbp_path)
    convert_project_to_ass(proj, ass_path)

    base_w, _, _ = measure_line_16_9("Hello world", proj.header, "A")

    # Positive Spacing extract, measure, and transplant
    _set_ass_spacing(ass_path, "8")
    snap_pos = extract_ass_style_snapshot(ass_path)
    assert snap_pos is not None
    assert snap_pos["styles"]["Style01_Default"]["Spacing"] == "8"
    sync_snapshot_into_kbp_header(proj.header, snap_pos)
    assert resolve_snapshot_spacing_1080(proj.header.ass_style_snapshot, "A") == 8.0
    pos_w, _, _ = measure_line_16_9("Hello world", proj.header, "A")
    assert pos_w > base_w

    # Negative Spacing extract (with meta fallback when column is 0), measure, and \fsp transplant
    _set_ass_spacing(ass_path, "0", meta_spacing=-5.5)
    snap_neg = extract_ass_style_snapshot(ass_path)
    assert snap_neg is not None
    assert snap_neg["styles"]["Style01_Default"]["Spacing"] == "-5.5"
    sync_snapshot_into_kbp_header(proj.header, snap_neg)
    assert resolve_snapshot_spacing_1080(proj.header.ass_style_snapshot, "A") == -5.5
    neg_w, _, _ = measure_line_16_9("Hello world", proj.header, "A")
    assert neg_w < base_w

    fresh_ass = tmp_path / "fresh_kern.ass"
    convert_project_to_ass(_make_sample_project(word="again"), fresh_ass)
    transplanted, ok = transplant_ass_style_snapshot_to_text(fresh_ass.read_text(encoding="utf-8-sig"), snap_neg)
    assert ok is True
    assert r"{\fsp-5.5}" in transplanted
    for ln in transplanted.splitlines():
        if ln.startswith("Dialogue:") and ",Style01_Default," in ln:
            assert ln.count(r"\fsp-5.5") == 1

    # PreviewCanvas cache key includes spacing and renders cleanly
    canvas = PreviewCanvas()
    canvas.resize(480, 270)
    canvas.set_project(proj)
    canvas.set_time_cs(210.0)
    pm_neg = canvas.grab()
    assert not pm_neg.isNull()

    # Switch to positive spacing & verify cache produces a wider render entry
    sync_snapshot_into_kbp_header(proj.header, snap_pos)
    canvas.set_project(proj)
    pm_pos = canvas.grab()
    assert not pm_pos.isNull()
    assert pm_pos.toImage() != pm_neg.toImage()

    # End-to-end watcher test: editing .ass Spacing refreshes snapshot & summary without dirtying .kbp
    win = mw_mod.MainWindow(initial_file=str(kbp_path))
    win._skip_close_confirm = True
    try:
        win.finishing_view._on_convert_to_ass()
        time.sleep(0.02)
        _set_ass_spacing(ass_path, "-4", meta_spacing=-4.0)
        st = ass_path.stat()
        os.utime(ass_path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
        win.finishing_view._check_watched_ass_changed()
        app.processEvents()

        assert win.history.is_dirty is False
        assert win.project is not None
        assert resolve_snapshot_spacing_1080(win.project.header.ass_style_snapshot, "A") == -4.0
        assert "kerning -4px" in win.finishing_view._style_recall_lbl.text()
    finally:
        win.finishing_view.shutdown()
        win.close()
        app.processEvents()
