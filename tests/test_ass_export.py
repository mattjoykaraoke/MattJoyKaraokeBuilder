from __future__ import annotations

from pathlib import Path

from kbp_editor.ass_export import (
    OVERFLOW_EVEN_SPLIT,
    OVERFLOW_NO_WRAP,
    AssExportOptions,
    convert_kbp_file_to_ass,
    convert_project_to_ass,
    suggest_ass_path,
)
from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES


def _make_valid_kbp_project(artist: str = "Test Artist", title: str = "Test Song") -> KbpProject:
    raw = []
    for ln in DEFAULT_KBP_HEADER_LINES:
        if ln.startswith("Title"):
            raw.append(f"Title     {title}")
        elif ln.startswith("Artist"):
            raw.append(f"Artist    {artist}")
        else:
            raw.append(ln)
    header = KbpHeader.parse(raw)
    p1 = Page(lines=[
        Line("C", "A", 100, 350, syllables=[
            Syllable("Hel", 120, 180),
            Syllable("lo ", 180, 240),
            Syllable("world", 240, 300),
        ]),
    ])
    return KbpProject(header=header, pages=[p1])


def test_suggest_ass_path_prefers_source_path(tmp_path: Path):
    proj = _make_valid_kbp_project("Blink 182", "All The Small Things")
    kbp_file = tmp_path / "custom_name.kbp"
    proj.source_path = kbp_file

    assert suggest_ass_path(proj) == tmp_path / "custom_name.ass"


def test_suggest_ass_path_from_header_metadata(tmp_path: Path):
    proj = _make_valid_kbp_project("Artist: One", "Song? Two")
    proj.source_path = None

    assert suggest_ass_path(proj, fallback_dir=tmp_path) == tmp_path / "Artist One - Song Two.ass"


def test_convert_project_to_ass_writes_valid_1080p_ass_with_bom(tmp_path: Path):
    proj = _make_valid_kbp_project()
    out_ass = tmp_path / "output.ass"

    result = convert_project_to_ass(proj, out_ass)
    assert result == out_ass
    assert out_ass.is_file()

    raw_bytes = out_ass.read_bytes()
    # UTF-8 BOM (utf_8_sig) for Aegisub / VSFilter / libass compatibility
    assert raw_bytes.startswith(b"\xef\xbb\xbf")

    text = raw_bytes.decode("utf_8_sig")
    assert "[Script Info]" in text
    assert "PlayResX: 1920" in text
    assert "PlayResY: 1080" in text
    assert "[Events]" in text
    assert "Dialogue:" in text
    assert "Hel" in text
    assert "world" in text


def test_convert_project_to_ass_respects_custom_options(tmp_path: Path):
    proj = _make_valid_kbp_project()
    out_ass = tmp_path / "custom_720p.ass"
    opts = AssExportOptions(
        target_x=1280,
        target_y=720,
        fade_in=150,
        fade_out=200,
        overflow=OVERFLOW_EVEN_SPLIT,
    )

    convert_project_to_ass(proj, out_ass, options=opts)
    text = out_ass.read_text(encoding="utf_8_sig")
    assert "PlayResX: 1280" in text
    assert "PlayResY: 720" in text
    assert r"\fad(150,200)" in text


def test_convert_kbp_file_to_ass_handles_cp1252_fallback(tmp_path: Path):
    proj = _make_valid_kbp_project("Café", "Naïve")
    kbp_path = tmp_path / "latin.kbp"
    kbp_path.write_bytes(proj.to_bytes().decode("utf-8").encode("cp1252"))

    out_ass = tmp_path / "latin.ass"
    convert_kbp_file_to_ass(
        kbp_path,
        out_ass,
        options=AssExportOptions(overflow=OVERFLOW_NO_WRAP),
    )

    text = out_ass.read_text(encoding="utf_8_sig")
    assert "[Events]" in text
    assert "Dialogue:" in text


def test_finishing_view_auto_saves_beside_kbp_without_prompt(tmp_path: Path, monkeypatch):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QFileDialog

    from kbp_editor.ui.finishing_view import FinishingView

    app = QApplication.instance() or QApplication([])
    assert app is not None

    # Fail if any save dialog is opened when source_path is present
    def _unexpected_dialog(*args, **kwargs):
        raise AssertionError("QFileDialog should not be prompted when project.source_path is set")

    monkeypatch.setattr(QFileDialog, "getSaveFileName", _unexpected_dialog)

    kbp_path = tmp_path / "My Band - My Song.kbp"
    proj = _make_valid_kbp_project("My Band", "My Song")
    proj.save(kbp_path)

    view = FinishingView()
    emitted: list[tuple[str, int]] = []
    view.status_message.connect(lambda msg, ms: emitted.append((msg, ms)))
    view.set_project(proj)

    view._convert_btn.click()

    expected_ass = tmp_path / "My Band - My Song.ass"
    assert expected_ass.is_file()
    assert not view._status_lbl.isHidden()
    assert "My Band - My Song.ass" in view._status_lbl.text()
    assert emitted and "My Band - My Song.ass" in emitted[-1][0]

    # Mutating the in-memory project and clicking Convert auto-saves the .kbp before converting
    proj.pages[0].lines[0].syllables[2].text = "universe"
    view._convert_btn.click()
    assert "universe" in kbp_path.read_text(encoding="utf-8")
    assert "universe" in expected_ass.read_text(encoding="utf_8_sig")
    view.close()


def test_finishing_view_convert_invokes_save_callback_first(tmp_path: Path):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from kbp_editor.ui.finishing_view import FinishingView

    app = QApplication.instance() or QApplication([])
    assert app is not None

    proj = _make_valid_kbp_project("Callback Band", "Callback Song")
    assert proj.source_path is None

    view = FinishingView()
    try:
        calls: list[str] = []

        # 1. If save callback returns False (user cancelled Save As), conversion aborts cleanly
        view.set_save_callback(lambda: (calls.append("cancel"), False)[1])
        view.set_project(proj)
        view._convert_btn.click()
        assert calls == ["cancel"]
        assert view._last_ass_path is None

        # 2. When save callback saves the .kbp and sets source_path, .ass is written beside it
        target_kbp = tmp_path / "Callback Band - Callback Song.kbp"

        def _do_save() -> bool:
            calls.append("saved")
            proj.save(target_kbp)
            return True

        view.set_save_callback(_do_save)
        view._convert_btn.click()
        assert calls == ["cancel", "saved"]
        assert target_kbp.is_file()
        expected_ass = tmp_path / "Callback Band - Callback Song.ass"
        assert expected_ass.is_file()
        assert view._last_ass_path == expected_ass
    finally:
        view.close()


def test_ass_export_strips_mid_syllable_underscores_and_preserves_progress_bars(tmp_path: Path):
    kbp_path = tmp_path / "dirty_underscores.kbp"
    kbp_path.write_bytes(
        "\r\n".join([
            *DEFAULT_KBP_HEADER_LINES,
            "-----------------------------",
            "PAGEV2",
            "C/A/100/500/0/0/0",
            "go_em /        120/180/0",
            "(Me_tirar_da_solidão)/ 180/320/0",
            "",
            "C/A/100/500/0/0/0",
            "____/          100/500/0",
            "",
            "-----------------------------",
            "",
        ]).encode("utf-8")
    )

    out_ass_file = tmp_path / "from_file.ass"
    convert_kbp_file_to_ass(kbp_path, out_ass_file)
    file_text = out_ass_file.read_text(encoding="utf_8_sig")
    assert "go em " in file_text
    assert "(Me tirar da solidão)" in file_text
    assert "____" in file_text
    assert "go_em" not in file_text
    assert "Me_tirar" not in file_text

    # Also guard convert_project_to_ass even if an uncleaned Syllable was constructed in memory
    proj = _make_valid_kbp_project()
    proj.pages[0].lines[0].syllables[0].text = "he_llo "
    out_ass_proj = tmp_path / "from_proj.ass"
    convert_project_to_ass(proj, out_ass_proj)
    proj_text = out_ass_proj.read_text(encoding="utf_8_sig")
    assert "he llo " in proj_text
    assert "he_llo" not in proj_text


def test_native_ass_export_does_not_import_kbputils_or_ass(tmp_path: Path, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "kbputils", None)
    monkeypatch.setitem(sys.modules, "ass", None)

    proj = _make_valid_kbp_project("Native Band", "Zero Deps")
    out_ass = tmp_path / "native_only.ass"
    convert_project_to_ass(proj, out_ass)
    text = out_ass.read_text(encoding="utf_8_sig")
    assert "Title: Native Band - Zero Deps" in text
    assert "Style: Style01_Default,Arial,84," in text
    assert "Dialogue: 0,0:00:01.00,0:00:03.50,Style01_Default," in text


def test_native_ass_core_features_and_metadata(tmp_path: Path):
    proj = _make_valid_kbp_project("The Artists", "Great Song")
    proj.source_path = tmp_path / "song.kbp"
    proj.header.set_audio_path("backing.mp3")
    # Default detail_level is 2 (progressive); add an instant syllable (flag=5) and default (flag=0)
    proj.pages = [
        Page(lines=[
            Line("C", "A", 100, 350, syllables=[
                Syllable("  Go{~}now", 120, 160, flag="0"),
                Syllable(" ", 161, 170, flag="5"),  # 1 cs gap after 160 -> merged into Go/now
                Syllable(r"a\Nb\nc\hd", 180, 220, flag="5"),
            ]),
            Line("C", "A", 0, 0, syllables=[]),  # spacer row advances vertical grid
            Line("L", "A", 400, 600, extra_fields=["0", "0", "15"], syllables=[
                Syllable("Turned", 410, 500, flag="2"),
            ]),
            Line("R", "A", 650, 800, syllables=[
                Syllable("Right", 660, 740, flag="2"),
            ]),
        ])
    ]
    out_ass = tmp_path / "features.ass"
    convert_project_to_ass(proj, out_ass)
    text = out_ass.read_text(encoding="utf_8_sig")

    assert "Title: The Artists - Great Song" in text
    assert f"; kbputils_audio_1.0 {tmp_path / 'backing.mp3'}" in text
    assert "; kbputils_background_1.0 color: #005555" in text

    dialogues = [ln for ln in text.splitlines() if ln.startswith("Dialogue:")]
    assert len(dialogues) == 3

    # Majority alignment for A is C (2 vs 1 L vs 1 R), so \an omitted on C, present on L/R
    assert r"{\pos(960,95)}{\fad(0,0)}{\k20}{\kf41}\h Go/now{\k9} " in dialogues[0]
    assert "\\\u200bN" in dialogues[0]
    assert "\\\u200bn" in dialogues[0]
    assert "\\\u200bh" in dialogues[0]
    assert r"{\k10}{\k40}a" in dialogues[0]

    # Spacer row 1 skipped, so row_idx=2 -> y = (7 + 2*31 + 12)*5 = 405
    assert r"{\an7\frz15\pos(51,405)}" in dialogues[1]
    assert r"{\an9\pos(1869,560)}" in dialogues[2]


def test_native_ass_bugfixes_braces_fixed_uppercase_and_fades(tmp_path: Path):
    proj = _make_valid_kbp_project("Fix", "Suite")
    proj.header.styles["A"].uppercase = "U"
    proj.pages = [
        Page(lines=[
            Line("C", "A", 100, 150, syllables=[
                Syllable("he{l}lo {~} ", 100, 125),
                Syllable("world", 125, 150),
            ]),
            Line("L", "a", 200, 260, syllables=[
                Syllable(r"  {fixed} {~} line\Nok", 200, 260),
            ]),
        ])
    ]
    out_ass = tmp_path / "fixes.ass"
    convert_project_to_ass(proj, out_ass, options=AssExportOptions(fade_in=400, fade_out=400))
    text = out_ass.read_text(encoding="utf_8_sig")
    dialogues = [ln for ln in text.splitlines() if ln.startswith("Dialogue:")]
    assert len(dialogues) == 2

    # Timed line: uppercase, {~} -> /, { } -> ( ), no \1 corruption, clamped fades (500ms -> 250,250)
    assert r"\fad(250,250)" in dialogues[0]
    assert "HE(L)LO / " in dialogues[0]
    assert "WORLD" in dialogues[0]
    assert r"\1" not in dialogues[0]

    # Fixed line: escapes leading space, braces, {~}, \N, uppercases, clamped fades (600ms -> 300,300)
    assert r"\fad(300,300)" in dialogues[1]
    assert r"\h (FIXED) / LINE" in dialogues[1]
    assert "\\\u200bN" in dialogues[1]
    assert "{FIXED}" not in dialogues[1]


def test_native_ass_real_2d_shadows_and_outline_wipe_layers(tmp_path: Path):
    proj = _make_valid_kbp_project("Shadow", "Test")
    proj.header.styles["A"].shadow_offset = (2, 2)
    out_diag = tmp_path / "diag.ass"
    convert_project_to_ass(proj, out_diag)
    diag_txt = out_diag.read_text(encoding="utf_8_sig")
    assert "Style: Style01_Default,Arial,84," in diag_txt
    assert ",10,10,8,0,0,0,0" in diag_txt
    assert r"\xshad" not in diag_txt

    # Vertical-only shadow (0, 3) -> \xshad0\yshad15
    proj.header.styles["A"].shadow_offset = (0, 3)
    out_vert = tmp_path / "vert.ass"
    convert_project_to_ass(proj, out_vert)
    vert_txt = out_vert.read_text(encoding="utf_8_sig")
    assert r"\xshad0\yshad15" in vert_txt

    # Negative/opposite-sign shadow (-2, 2) -> \xshad-10\yshad10 (never averages to 0!)
    proj.header.styles["A"].shadow_offset = (-2, 2)
    proj.header.outline_wipe_enabled = True
    out_neg = tmp_path / "neg_wipe.ass"
    convert_project_to_ass(proj, out_neg)
    neg_txt = out_neg.read_text(encoding="utf_8_sig")
    dialogues = [ln for ln in neg_txt.splitlines() if ln.startswith("Dialogue:")]
    assert len(dialogues) == 3

    shad_ev, base_ev, wipe_ev = dialogues
    assert "ChromaShadow2D" in shad_ev
    assert r"\xshad-10\yshad10" in shad_ev
    assert "ChromaOutlineWipe" in wipe_ev
    assert r"\xshad0\yshad0" in base_ev
    assert r"\xshad-10" not in base_ev
    assert r"\yshad10" not in base_ev
    assert r"\xshad0\yshad0" in wipe_ev
    assert r"\xshad-10" not in wipe_ev
    assert r"\yshad10" not in wipe_ev

