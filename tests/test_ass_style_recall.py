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
