from __future__ import annotations

import os
from typing import List

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _build_line_for_ratio(header, target_ratio: float, style: str = "A") -> str:
    """Build a string deterministically whose measured 16:9 width ratio is closest to `target_ratio`."""
    from kbp_editor.ui.common import measure_line_16_9

    best_text = "a"
    best_diff = float("inf")
    cur: List[str] = []
    for idx in range(1, 200):
        cur.append(" " if idx % 6 == 0 else "a")
        candidate = "".join(cur).strip()
        w, usable_w, _ = measure_line_16_9(candidate, header, style)
        ratio = w / usable_w
        diff = abs(ratio - target_ratio)
        if diff < best_diff:
            best_diff = diff
            best_text = candidate
        if ratio > target_ratio + 0.05:
            break
    return best_text


def _make_project_with_lines(lines_spec: List[tuple[str, str]]):
    from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES

    header = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    lines: List[Line] = []
    cur = 100
    for style, text in lines_spec:
        syls = [Syllable(text=text, start=cur, end=cur + 100)]
        lines.append(
            Line(
                align="C",
                style=style,
                display_start=50,
                display_end=1000,
                syllables=syls,
            )
        )
        cur += 120
    return KbpProject(header=header, pages=[Page(lines=lines)])


def test_ass_font_scaling_matches_kbputils_default():
    _app()
    from PySide6.QtGui import QFontMetricsF
    from kbp_editor.model import KbpHeader
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES
    from kbp_editor.ui.common import (
        BORDER_NEAR_RATIO,
        make_video_font,
        video_ass_fontsize,
        video_ass_outline,
    )

    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    style = hdr.get_style("A")

    assert BORDER_NEAR_RATIO == 0.95
    assert video_ass_fontsize(style) == 84.0
    assert video_ass_outline(style) == 10.0

    font = make_video_font(style, scale=1.0)
    fm = QFontMetricsF(font)
    assert abs(fm.height() - 84.0) <= 2.0


def test_preview_canvas_does_not_autoshrink_and_respects_guides_and_ignore():
    _app()
    from PySide6.QtGui import QImage
    from kbp_editor.model import KbpHeader
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES
    from kbp_editor.ui.common import measure_line_16_9
    from kbp_editor.ui.preview_widget import PreviewCanvas

    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    long_text = _build_line_for_ratio(hdr, 1.18, "A")
    short_text = "Short line"
    proj = _make_project_with_lines([("A", short_text), ("A", long_text)])

    canvas = PreviewCanvas()
    canvas.resize(960, 540)
    canvas.set_project(proj)
    canvas.set_time_cs(200.0)

    w = float(canvas.width())
    h = float(canvas.height())
    scale = w / 1920.0
    _pm_s, _pm_s2, _xs, syl_widths_short, overflow_short = canvas._get_line_render(
        proj.pages[0].lines[0], 0, 2, w, h, scale, 0.0, 0.0, 1.0
    )
    _pm_l, _pm_l2, _xl, syl_widths_long, overflow_long = canvas._get_line_render(
        proj.pages[0].lines[1], 1, 2, w, h, scale, 0.0, 0.0, 1.0
    )

    assert overflow_short is False
    assert overflow_long is True

    measured_long_w, usable_w, _ = measure_line_16_9(long_text, hdr, "A")
    assert syl_widths_long[0] == pytest.approx(measured_long_w * scale, abs=1.5)
    assert syl_widths_long[0] > usable_w * scale
    assert syl_widths_short[0] < usable_w * scale

    # Verify synced HUD text includes (N lines) for consistency with static preview
    hud_txt_over, show_over = canvas._format_hud_text(1, True)
    assert hud_txt_over == "00:02.00  |  P1 (2 lines)  |  OVERFLOW"
    assert show_over is True

    hud_txt_ok, show_ok = canvas._format_hud_text(1, False)
    assert hud_txt_ok == "00:02.00  |  P1 (2 lines)"
    assert show_ok is False

    # Paint with guides ON -> overflow reported in HUD rect
    img = QImage(960, 540, QImage.Format.Format_ARGB32)
    canvas.set_show_border_guides(True)
    canvas.render(img)
    hud_w_overflow = canvas.hud_rect_widget().width()

    # Ignored page suppresses overflow HUD warning while still rendering unshrunk
    proj.pages[0].ignore_border_warnings = True
    canvas.render(img)
    hud_w_ignored = canvas.hud_rect_widget().width()
    assert hud_w_ignored <= hud_w_overflow

    # Guides OFF suppresses overflow HUD warning too
    proj.pages[0].ignore_border_warnings = False
    canvas.set_show_border_guides(False)
    canvas.render(img)
    assert canvas.show_border_guides is False


def test_floating_preview_hud_click_and_button_toggle_guides(tmp_path, monkeypatch):
    _app()
    from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt
    from PySide6.QtGui import QImage, QMouseEvent
    from kbp_editor.ui import preview_widget as pw_mod

    ini_path = str(tmp_path / "preview_settings.ini")
    monkeypatch.setattr(
        pw_mod,
        "QSettings",
        lambda *_args, **_kwargs: QSettings(ini_path, QSettings.Format.IniFormat),
    )

    win = pw_mod.FloatingPreviewWindow()
    try:
        win.resize(640, 360)
        img = QImage(640, 360, QImage.Format.Format_ARGB32)
        win.canvas.render(img)

        assert win.canvas.show_border_guides is True
        assert win._guides_btn.isChecked() is True

        # Toggle via the hover button
        win._guides_btn.click()
        assert win.canvas.show_border_guides is False
        assert win._guides_btn.isChecked() is False

        # Toggle back ON by clicking inside the top-left HUD rect
        hud_center = win.canvas.hud_rect_widget().center()
        assert not win.canvas.hud_rect_widget().isEmpty()
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            hud_center,
            hud_center,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            hud_center,
            hud_center,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        win.mousePressEvent(press)
        win.mouseReleaseEvent(release)
        assert win.canvas.show_border_guides is True
        assert win._guides_btn.isChecked() is True

        # Dragging > 4px starting on HUD moves the window instead of toggling
        win.mousePressEvent(press)
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            hud_center + QPointF(20.0, 0.0),
            hud_center + QPointF(20.0, 0.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        win.mouseMoveEvent(move)
        win.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                hud_center + QPointF(20.0, 0.0),
                hud_center + QPointF(20.0, 0.0),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        assert win.canvas.show_border_guides is True
    finally:
        win.close()


def test_wiping_tree_overflow_thresholds_duet_colors_and_ignore_page(tmp_path):
    _app()
    from PySide6.QtGui import QColor
    from kbp_editor.audio import AudioEngine
    from kbp_editor.model import KbpHeader
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES
    from kbp_editor.ui.common import measure_line_16_9, style_palette
    from kbp_editor.ui.wiping_view import LyricsWipingView, _PageHeaderWidget

    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    text_92 = _build_line_for_ratio(hdr, 0.92, "A")
    text_97 = _build_line_for_ratio(hdr, 0.97, "A")
    text_110_b = _build_line_for_ratio(hdr, 1.10, "B")

    w92, uw, _ = measure_line_16_9(text_92, hdr, "A")
    w97, _, _ = measure_line_16_9(text_97, hdr, "A")
    w110, _, _ = measure_line_16_9(text_110_b, hdr, "B")
    assert 0.90 <= (w92 / uw) < 0.945
    assert 0.955 <= (w97 / uw) <= 0.995
    assert (w110 / uw) > 1.05

    proj = _make_project_with_lines([("A", text_92), ("A", text_97), ("B", text_110_b)])
    audio = AudioEngine()
    view = LyricsWipingView(audio)
    try:
        view.set_project(proj)

        item_92 = view._item_by_coord[(0, 0)]
        item_97 = view._item_by_coord[(0, 1)]
        item_110 = view._item_by_coord[(0, 2)]
        page_item = view._page_item_by_idx[0]

        # 92% is below the 95% near-border threshold: no prefix, no tinted background
        assert not item_92.text(0).startswith("⚠")
        assert not item_92.text(0).startswith("✕")
        assert item_92.background(0).style().name == "NoBrush"

        # 97% triggers near-border warning (⚠ + amber bg)
        assert item_97.text(0).startswith("⚠ ")
        assert item_97.background(0).color() == QColor(120, 53, 15, 92)
        assert "Close to 16:9 border" in item_97.toolTip(0)

        # 110% style B triggers overflow (✕ + crimson bg) while keeping Duet B foreground color
        assert item_110.text(0).startswith("✕ [B] ")
        assert item_110.background(0).color() == QColor(127, 29, 29, 108)
        _, _, expected_b_fg = style_palette("B")
        assert item_110.foreground(0).color() == expected_b_fg
        assert "Exceeds 16:9 border!" in item_110.toolTip(0)

        # Page header has clickable "1 over border" pill
        hdr_widget = view._line_tree.itemWidget(page_item, 0)
        assert isinstance(hdr_widget, _PageHeaderWidget)
        assert hdr_widget.overflow_btn.text() == "1 over border"

        # Ignore warnings for Page 1 -> header pill gone, line prefixes & bgs cleared, model stays clean on serialize
        signals_fired: List[bool] = []
        view.border_warnings_changed.connect(lambda: signals_fired.append(True))
        raw_before = proj.to_bytes()
        view._set_page_ignore_border_warnings(0, True)

        assert proj.pages[0].ignore_border_warnings is True
        assert proj.to_bytes() == raw_before
        assert len(signals_fired) == 1
        assert view._line_tree.itemWidget(page_item, 0) is None
        assert page_item.text(0) == "Page 1"
        assert not item_97.text(0).startswith("⚠")
        assert not item_110.text(0).startswith("✕")
        assert item_97.background(0).style().name == "NoBrush"
        assert item_110.background(0).style().name == "NoBrush"

        # Restore warnings -> cues return
        view._set_page_ignore_border_warnings(0, False)
        assert isinstance(view._line_tree.itemWidget(page_item, 0), _PageHeaderWidget)
        assert item_97.text(0).startswith("⚠ ")
        assert item_110.text(0).startswith("✕ [B] ")

        # Editing the overflowing line below 100% removes the page header pill on _update_tree_line
        proj.pages[0].lines[2].syllables[0].text = "Short B"
        view._update_tree_line(0, 2)
        assert view._line_tree.itemWidget(page_item, 0) is None
        assert page_item.text(0) == "Page 1"
        assert not item_110.text(0).startswith("✕")
    finally:
        view.close()


def test_preview_canvas_oversized_progress_bar_renders_on_fixed_row_grid():
    _app()
    from kbp_editor.model import KbpHeader, KbpProject, KbpStyle, Line, Page, Syllable
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES
    from kbp_editor.ui.preview_widget import PreviewCanvas

    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    hdr.margins = (0, 0, 20, 6)
    hdr.styles["D"] = KbpStyle(
        index=3,
        name="PROGRESS BAR",
        text_color_idx=1,
        outline_color_idx=0,
        wipe_color_idx=2,
        wipe_outline_color_idx=3,
        font_name="Arial Rounded MT Bold",
        font_size=73,
        font_style="B",
        charset=0,
        outline_widths=(2, 2, 2, 2),
        shadow_offset=(0, 0),
        wiping=0,
        uppercase="L",
    )
    proj = KbpProject(
        header=hdr,
        pages=[
            Page(
                lines=[
                    Line(
                        align="C",
                        style="e",
                        display_start=100,
                        display_end=1000,
                        syllables=[Syllable(text="intro", start=100, end=900)],
                    ),
                    Line(
                        align="C",
                        style="D",
                        display_start=100,
                        display_end=1000,
                        syllables=[Syllable(text="____", start=100, end=900)],
                    ),
                ]
            )
        ],
    )

    canvas = PreviewCanvas()
    canvas.resize(960, 540)
    canvas.set_project(proj)
    canvas.set_time_cs(500.0)

    w = float(canvas.width())
    h = float(canvas.height())
    scale = w / 1920.0
    unwiped_pm, wiped_pm, _xs, _syl_widths, _overflow = canvas._get_line_render(
        proj.pages[0].lines[1], 1, 2, w, h, scale, 0.0, 0.0, 1.0
    )

    for pm in (unwiped_pm, wiped_pm):
        img = pm.toImage()
        mid_y = img.height() // 2
        has_lower_pixels = any(
            img.pixelColor(x, y).alpha() > 0
            for y in range(mid_y, img.height())
            for x in range(0, img.width(), 4)
        )
        assert has_lower_pixels is True


def test_vertical_safe_bounds_and_capacity_with_margins():
    _app()
    from kbp_editor.model import DEFAULT_KBP_MARGINS, KbpHeader
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES
    from kbp_editor.ui.common import (
        line_vertical_bounds_16_9,
        max_lines_per_page_16_9,
        video_vertical_safe_bounds,
    )

    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    assert hdr.margins == DEFAULT_KBP_MARGINS

    safe_top, safe_bot, usable_h = video_vertical_safe_bounds(hdr)
    assert safe_top == 95.0
    assert safe_bot == 1020.0
    assert usable_h == 925.0

    # Default (2, 2, 7, 12) Arial 12pt -> exactly 6 lines fit (rows 0..5); row 6 overflows
    assert max_lines_per_page_16_9(hdr, "A") == 6
    assert line_vertical_bounds_16_9(5, hdr, "A")[2] is False
    assert line_vertical_bounds_16_9(6, hdr, "A")[2] is True

    # Zero spacing (2, 2, 7, 0) -> fits 9 lines; row 6 now fits cleanly
    hdr.set_margins(2, 2, 7, 0)
    assert max_lines_per_page_16_9(hdr, "A") >= 9
    assert line_vertical_bounds_16_9(6, hdr, "A")[2] is False

    # Zero top & zero spacing (2, 2, 0, 0) -> fits 10 lines
    hdr.set_margins(2, 2, 0, 0)
    assert max_lines_per_page_16_9(hdr, "A") == 10
    assert line_vertical_bounds_16_9(9, hdr, "A")[2] is False
    assert line_vertical_bounds_16_9(10, hdr, "A")[2] is True


def test_page_lyrics_edit_dialog_warns_on_vertical_overflow():
    _app()
    from kbp_editor.model import KbpHeader
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES, TapLine, TapPage, TapSyllable
    from kbp_editor.ui.tap_sync_view import _PageLyricsEditDialog

    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    lines = [TapLine(syllables=[TapSyllable(text=f"Line {i}")]) for i in range(1, 14)]
    dlg = _PageLyricsEditDialog(0, TapPage(lines=lines), hdr)
    try:
        # 13 short lines on 1 page -> fits horizontally, overflows vertically (>6 lines)
        assert "✕" in dlg._fit_label.text()
        assert "Vertical overflow" in dlg._fit_label.text()
        assert "max 6 fit" in dlg._fit_label.text()
        assert not dlg._fit_note_label.isHidden()

        # Splitting into <= 6 lines per page using blank lines clears the vertical warning
        chunked = "\n".join(f"Line {i}" for i in range(1, 6)) + "\n\n" + "\n".join(f"Line {i}" for i in range(6, 11))
        dlg._text_edit.setPlainText(chunked)
        assert dlg._fit_label.text().startswith("✓ ")
        assert dlg._fit_note_label.isHidden()
    finally:
        dlg.close()

    # With spacing=0, 8 lines fit cleanly on a single page
    hdr.set_margins(2, 2, 7, 0)
    eight_lines = [TapLine(syllables=[TapSyllable(text=f"Line {i}")]) for i in range(1, 9)]
    dlg_compact = _PageLyricsEditDialog(0, TapPage(lines=eight_lines), hdr)
    try:
        assert dlg_compact._fit_label.text().startswith("✓ ")
        assert dlg_compact._fit_note_label.isHidden()
    finally:
        dlg_compact.close()


def test_preview_canvas_vertical_overflow_and_margin_updates():
    _app()
    from PySide6.QtGui import QImage
    from kbp_editor.ui.preview_widget import PreviewCanvas

    # 7 short lines: fits horizontally, overflows vertically with default margins (max 6)
    proj = _make_project_with_lines([("A", f"Short {i}") for i in range(1, 8)])
    canvas = PreviewCanvas()
    canvas.resize(960, 540)
    canvas.set_project(proj)
    canvas.set_time_cs(200.0)

    w, h = float(canvas.width()), float(canvas.height())
    scale = w / 1920.0
    _pm5, _pm5w, x5, _sw5, over5 = canvas._get_line_render(proj.pages[0].lines[5], 5, 7, w, h, scale, 0.0, 0.0, 1.0)
    _pm6, _pm6w, x6, _sw6, over6 = canvas._get_line_render(proj.pages[0].lines[6], 6, 7, w, h, scale, 0.0, 0.0, 1.0)
    assert over5 is False
    assert over6 is True

    img = QImage(960, 540, QImage.Format.Format_ARGB32)
    canvas.render(img)
    assert "OVERFLOW" in canvas._format_hud_text(1, True)[0]

    # Set spacing=0 and left=10, alignment L -> clears vertical overflow and shifts left X
    proj.pages[0].lines[6].align = "L"
    proj.header.set_margins(10, 2, 7, 0)
    canvas.invalidate_cache()
    _pm6_new, _pm6w_new, x6_new, _sw6_new, over6_new = canvas._get_line_render(
        proj.pages[0].lines[6], 6, 7, w, h, scale, 0.0, 0.0, 1.0
    )
    assert over6_new is False
    assert x6_new == pytest.approx((6.0 + 10.0) * (1920.0 / 300.0) * scale, abs=0.5)


def test_wiping_settings_dialog_vertical_warnings_and_undo_redo(monkeypatch):
    _app()
    from PySide6.QtWidgets import QDialog
    from kbp_editor.audio import AudioEngine
    from kbp_editor.history import HistoryManager
    from kbp_editor.model import DEFAULT_KBP_MARGINS
    from kbp_editor.ui import wiping_view as wv_mod
    from kbp_editor.ui.project_settings_dialog import ProjectSettingsDialog
    from kbp_editor.ui.wiping_view import LyricsWipingView, _PageHeaderWidget

    # 7 short lines -> row 6 (index 6) exceeds vertical bounding box under defaults
    proj = _make_project_with_lines([("A", f"Short {i}") for i in range(1, 8)])
    audio = AudioEngine()
    view = LyricsWipingView(audio)
    try:
        assert view._settings_btn.isEnabled() is False
        view.set_project(proj)
        assert view._settings_btn.isEnabled() is True

        # Row 5 fits, Row 6 shows vertical overflow warning and page header shows "1 over border"
        assert not view._item_by_coord[(0, 5)].text(0).startswith("✕")
        assert view._item_by_coord[(0, 6)].text(0).startswith("✕ ")
        assert "vertical border" in view._item_by_coord[(0, 6)].toolTip(0)
        hdr_w = view._line_tree.itemWidget(view._page_item_by_idx[0], 0)
        assert isinstance(hdr_w, _PageHeaderWidget)
        assert hdr_w.overflow_btn.text() == "1 over border"

        # 1) Dialog live preview & Cancel reverts margins
        live_events: List[bool] = []
        mutated_labels: List[str] = []
        view.margins_preview_changed.connect(lambda: live_events.append(True))
        view.project_mutated.connect(lambda lbl: mutated_labels.append(lbl))

        def _fake_exec_cancel(self_dlg: ProjectSettingsDialog):
            assert not hasattr(self_dlg, "_left_spin")
            assert not hasattr(self_dlg, "_right_spin")
            self_dlg._spacing_spin.setValue(0)
            assert proj.header.margins == (2, 2, 7, 0)
            self_dlg._reset_margins_btn.click()
            assert self_dlg.margins() == DEFAULT_KBP_MARGINS
            self_dlg._spacing_spin.setValue(0)
            return QDialog.DialogCode.Rejected

        monkeypatch.setattr(wv_mod.ProjectSettingsDialog, "exec", _fake_exec_cancel)
        view._settings_btn.click()
        assert proj.header.margins == DEFAULT_KBP_MARGINS
        assert len(live_events) >= 3
        assert mutated_labels == []

        # 2) Dialog Accept commits Top/Spacing while preserving custom L/R margins, integrates with HistoryManager, and clears vertical warning
        proj.header.set_margins(5, 6, 7, 12)
        history = HistoryManager(proj)

        def _fake_exec_accept(self_dlg: ProjectSettingsDialog):
            self_dlg._top_spin.setValue(4)
            self_dlg._spacing_spin.setValue(0)
            assert self_dlg.margins() == (5, 6, 4, 0)
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(wv_mod.ProjectSettingsDialog, "exec", _fake_exec_accept)
        view._settings_btn.click()
        assert proj.header.margins == (5, 6, 4, 0)
        assert mutated_labels == ["Update Margins (Top 4, Spacing 0)"]

        history.push(mutated_labels[-1], proj)
        view.set_project(proj, preserve_view=True)
        assert not view._item_by_coord[(0, 6)].text(0).startswith("✕")
        assert view._line_tree.itemWidget(view._page_item_by_idx[0], 0) is None

        # Undo restores previous margins (including preserved L/R) and vertical warning
        undone = history.undo()
        assert undone is not None
        assert undone.header.margins == (5, 6, 7, 12)
        view.set_project(undone, preserve_view=True)
        assert view._item_by_coord[(0, 6)].text(0).startswith("✕ ")
    finally:
        view.close()


def test_wiping_settings_dialog_rename_styles_validation_and_undo_redo(monkeypatch):
    _app()
    from PySide6.QtWidgets import QDialog
    from kbp_editor.audio import AudioEngine
    from kbp_editor.history import HistoryManager
    from kbp_editor.model import (
        DEFAULT_KBP_STYLE_NAMES,
        DUET_KBP_STYLE_NAMES,
        KbpHeader,
        KbpProject,
        Line,
        Page,
        Syllable,
    )
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES, DUET_KBP_HEADER_LINES
    from kbp_editor.ui import wiping_view as wv_mod
    from kbp_editor.ui.project_settings_dialog import ProjectSettingsDialog
    from kbp_editor.ui.wiping_view import AddLineDialog, AddPageDialog, LyricsWipingView

    raw_header = list(DEFAULT_KBP_HEADER_LINES)
    style_end_idx = raw_header.index("  StyleEnd")
    raw_header[style_end_idx:style_end_idx] = [
        "  Style04,Imported Custom,1,2,3,4",
        "    Arial,12,B,0",
        "    2,2,2,2,0,0,0,L",
        "",
    ]
    for i, ln in enumerate(raw_header):
        if "Style00,Default," in ln:
            raw_header[i] = ln.replace("Default", "Imported Lead")
        elif "Style01,Male," in ln:
            raw_header[i] = ln.replace("Male", "Imported Guest")

    hdr = KbpHeader.parse(raw_header)
    proj = KbpProject(
        header=hdr,
        pages=[
            Page(
                lines=[
                    Line("C", "A", 100, 400, syllables=[Syllable("Hello", 120, 300)]),
                    Line("C", "B", 100, 500, syllables=[Syllable("World", 320, 450)]),
                ]
            )
        ],
    )

    audio = AudioEngine()
    view = LyricsWipingView(audio)
    try:
        view.set_project(proj)
        assert view._style_combo.itemText(0) == "[A] Imported Lead"
        assert view._style_combo.itemText(1) == "[B] Imported Guest"
        assert view._style_combo.itemText(4) == "[E] Imported Custom"

        mutated_labels: List[str] = []
        view.project_mutated.connect(lambda lbl: mutated_labels.append(lbl))

        # 1) Validation, comma sanitization, Reset Defaults (preserves E), and Cancel
        def _fake_exec_cancel(self_dlg: ProjectSettingsDialog):
            assert list(self_dlg._style_name_edits.keys()) == ["A", "B", "C", "D", "E"]
            assert self_dlg._ok_btn.isEnabled() is True

            self_dlg._style_name_edits["A"].setText("   ")
            assert self_dlg._ok_btn.isEnabled() is False
            assert self_dlg._styles_error_lbl.isHidden() is False

            self_dlg._style_name_edits["A"].setText("Main, Singer")
            assert self_dlg._ok_btn.isEnabled() is True
            assert self_dlg._styles_error_lbl.isHidden() is True
            assert self_dlg.style_names()["A"] == "Main Singer"

            self_dlg._reset_styles_btn.click()
            for lt, def_name in DEFAULT_KBP_STYLE_NAMES.items():
                assert self_dlg.style_names()[lt] == def_name
            assert self_dlg.style_names()["E"] == "Imported Custom"
            return QDialog.DialogCode.Rejected

        monkeypatch.setattr(wv_mod.ProjectSettingsDialog, "exec", _fake_exec_cancel)
        view._settings_btn.click()
        assert proj.header.styles["A"].name == "Imported Lead"
        assert proj.header.styles["E"].name == "Imported Custom"
        assert mutated_labels == []

        # 2) Single style rename + HistoryManager undo/redo
        history = HistoryManager(proj)

        def _fake_exec_rename_one(self_dlg: ProjectSettingsDialog):
            self_dlg._style_name_edits["A"].setText("Taylor")
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(wv_mod.ProjectSettingsDialog, "exec", _fake_exec_rename_one)
        view._settings_btn.click()
        assert proj.header.styles["A"].name == "Taylor"
        assert view._style_combo.itemText(0) == "[A] Taylor"
        assert mutated_labels[-1] == "Rename Style [A]"
        history.push(mutated_labels[-1], proj)

        # 3) Multi-style rename
        def _fake_exec_rename_multi(self_dlg: ProjectSettingsDialog):
            self_dlg._style_name_edits["B"].setText("Ed Sheeran")
            self_dlg._style_name_edits["E"].setText("Harmony")
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(wv_mod.ProjectSettingsDialog, "exec", _fake_exec_rename_multi)
        view._settings_btn.click()
        assert proj.header.styles["B"].name == "Ed Sheeran"
        assert proj.header.styles["E"].name == "Harmony"
        assert view._style_combo.itemText(1) == "[B] Ed Sheeran"
        assert view._style_combo.itemText(4) == "[E] Harmony"
        assert mutated_labels[-1] == "Rename Styles ([B], [E])"
        history.push(mutated_labels[-1], proj)

        # 4) Combined margins + style rename
        def _fake_exec_both(self_dlg: ProjectSettingsDialog):
            self_dlg._top_spin.setValue(4)
            self_dlg._style_name_edits["C"].setText("Chorus")
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(wv_mod.ProjectSettingsDialog, "exec", _fake_exec_both)
        view._settings_btn.click()
        assert proj.header.margins == (2, 2, 4, 12)
        assert proj.header.styles["C"].name == "Chorus"
        assert mutated_labels[-1] == "Update Project Settings (Margins, Styles)"
        history.push(mutated_labels[-1], proj)

        # Undo all the way back to original imported names
        undone1 = history.undo()
        assert undone1 is not None and undone1.header.styles["C"].name == "Female"
        undone2 = history.undo()
        assert undone2 is not None and undone2.header.styles["B"].name == "Imported Guest"
        undone3 = history.undo()
        assert undone3 is not None and undone3.header.styles["A"].name == "Imported Lead"
        view.set_project(undone3, preserve_view=True)
        assert view._style_combo.itemText(0) == "[A] Imported Lead"

        redone = history.redo()
        assert redone is not None and redone.header.styles["A"].name == "Taylor"

        # 5) AddLineDialog & AddPageDialog display renamed styles while returning style letter
        add_line_dlg = AddLineDialog(0.0, header=proj.header)
        try:
            assert add_line_dlg._style_combo.itemText(0) == "[A] Taylor"
            assert add_line_dlg._style_combo.itemText(1) == "[B] Ed Sheeran"
            add_line_dlg._style_combo.setCurrentIndex(1)
            assert add_line_dlg.style_letter == "B"
            add_line_dlg._fixed_cb.setChecked(True)
            assert add_line_dlg.style_letter == "b"
        finally:
            add_line_dlg.close()

        add_page_dlg = AddPageDialog(0.0, header=proj.header)
        try:
            assert add_page_dlg._style_combo.itemText(0) == "[A] Taylor"
            assert add_page_dlg._style_combo.itemText(2) == "[C] Chorus"
            add_page_dlg._style_combo.setCurrentIndex(2)
            assert add_page_dlg.style_letter == "C"
        finally:
            add_page_dlg.close()

        # 6) Duet mode Reset Defaults uses DUET_KBP_STYLE_NAMES
        duet_hdr = KbpHeader.parse(DUET_KBP_HEADER_LINES)
        duet_hdr.set_style_names({"A": "Custom 1", "B": "Custom 2"})
        duet_dlg = ProjectSettingsDialog(duet_hdr, duet_mode=True)
        try:
            assert duet_dlg._reset_styles_btn.isEnabled() is True
            duet_dlg._reset_styles_btn.click()
            for lt, def_name in DUET_KBP_STYLE_NAMES.items():
                assert duet_dlg.style_names()[lt] == def_name
            assert duet_dlg._reset_styles_btn.isEnabled() is False
        finally:
            duet_dlg.close()
    finally:
        view.close()


def test_wiping_settings_dialog_define_style_e_and_add_style_g(monkeypatch, tmp_path):
    _app()
    from PySide6.QtWidgets import QDialog
    from kbp_editor.ass_export import convert_project_to_ass
    from kbp_editor.audio import AudioEngine
    from kbp_editor.history import HistoryManager
    from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES
    from kbp_editor.ui import wiping_view as wv_mod
    from kbp_editor.ui.project_settings_dialog import ProjectSettingsDialog
    from kbp_editor.ui.wiping_view import LyricsWipingView

    # Standard A..D header with a line assigned to [E]
    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    assert set(hdr.styles.keys()) == {"A", "B", "C", "D"}
    proj = KbpProject(
        header=hdr,
        pages=[
            Page(
                lines=[
                    Line("C", "A", 100, 400, syllables=[Syllable("Lead", 120, 300)]),
                    Line("C", "E", 100, 500, syllables=[Syllable("Backing", 320, 450)]),
                ]
            )
        ],
    )

    audio = AudioEngine()
    view = LyricsWipingView(audio)
    try:
        view.set_project(proj)
        mutated_labels: List[str] = []
        view.project_mutated.connect(lambda lbl: mutated_labels.append(lbl))

        # 1) Leaving [E] (and newly added [F]) blank does not disable OK or mutate the header
        def _fake_exec_unchanged(self_dlg: ProjectSettingsDialog):
            assert list(self_dlg._style_name_edits.keys()) == ["A", "B", "C", "D", "E"]
            assert "Used in project" in self_dlg._style_name_edits["E"].placeholderText()
            self_dlg._add_style_btn.click()
            assert "F" in self_dlg._style_name_edits
            assert "Optional" in self_dlg._style_name_edits["F"].placeholderText()
            assert self_dlg._ok_btn.isEnabled() is True
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(wv_mod.ProjectSettingsDialog, "exec", _fake_exec_unchanged)
        view._settings_btn.click()
        assert set(proj.header.styles.keys()) == {"A", "B", "C", "D"}
        assert mutated_labels == []

        # 2) Define [E], click + Add Style twice to add [F] and [G], name [G], and verify persistence + ASS + undo/redo
        history = HistoryManager(proj)

        def _fake_exec_add_eg(self_dlg: ProjectSettingsDialog):
            self_dlg._style_name_edits["E"].setText("Harmony")
            self_dlg._add_style_btn.click()
            self_dlg._add_style_btn.click()
            assert "G" in self_dlg._style_name_edits
            self_dlg._style_name_edits["G"].setText("Guitar Solo")
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(wv_mod.ProjectSettingsDialog, "exec", _fake_exec_add_eg)
        view._settings_btn.click()

        assert "E" in proj.header.styles and proj.header.styles["E"].name == "Harmony"
        assert "G" in proj.header.styles and proj.header.styles["G"].name == "Guitar Solo"
        assert "F" not in proj.header.styles
        assert "  Style04,Harmony,1,2,3,4" in proj.header.raw_lines
        assert "  Style06,Guitar Solo,1,2,3,4" in proj.header.raw_lines
        assert view._style_combo.itemText(4) == "[E] Harmony"
        assert view._style_combo.itemText(6) == "[G] Guitar Solo"
        assert mutated_labels[-1] == "Rename Styles ([E], [G])"

        history.push(mutated_labels[-1], proj)

        out_ass = tmp_path / "style_eg.ass"
        convert_project_to_ass(proj, out_ass)
        ass_txt = out_ass.read_text(encoding="utf_8_sig")
        assert "Style: Style05_Harmony," in ass_txt
        assert "Style: Style07_Guitar Solo," in ass_txt
        assert "Dialogue: 0,0:00:00.80,0:00:04.80,Style05_Harmony," in ass_txt

        undone = history.undo()
        assert undone is not None
        assert set(undone.header.styles.keys()) == {"A", "B", "C", "D"}
        redone = history.redo()
        assert redone is not None
        assert redone.header.styles["E"].name == "Harmony"
        assert redone.header.styles["G"].name == "Guitar Solo"
    finally:
        view.close()


def test_wiping_settings_dialog_remove_style_warns_and_moves_lines_up(monkeypatch):
    _app()
    from PySide6.QtWidgets import QDialog, QMessageBox
    from kbp_editor.audio import AudioEngine
    from kbp_editor.history import HistoryManager
    from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES
    from kbp_editor.ui import project_settings_dialog as psd_mod
    from kbp_editor.ui import wiping_view as wv_mod
    from kbp_editor.ui.project_settings_dialog import ProjectSettingsDialog
    from kbp_editor.ui.wiping_view import LyricsWipingView

    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    hdr.set_style_name("E", "Backing", create_if_missing=True)
    proj = KbpProject(
        header=hdr,
        pages=[
            Page(
                lines=[
                    Line("C", "A", 100, 300, syllables=[Syllable("Lead", 120, 200)]),
                    Line("C", "E", 300, 500, syllables=[Syllable("Back", 320, 400)]),
                    Line("C", "e", 300, 500, syllables=[Syllable("Tag", 300, 300)]),
                ]
            )
        ],
    )

    audio = AudioEngine()
    view = LyricsWipingView(audio)
    try:
        view.set_project(proj)
        mutated_labels: List[str] = []
        view.project_mutated.connect(lambda lbl: mutated_labels.append(lbl))

        warnings_seen: List[str] = []
        warning_reply = QMessageBox.StandardButton.Cancel

        def _fake_warning(_parent, _title, text, *_args, **_kwargs):
            warnings_seen.append(text)
            return warning_reply

        monkeypatch.setattr(psd_mod.QMessageBox, "warning", _fake_warning)

        # 1) [A] cannot be removed; unused [D] removes without warning; [E] warns and Cancel keeps [E]
        def _fake_exec_unused_and_cancel(self_dlg: ProjectSettingsDialog):
            assert self_dlg._style_remove_btns["A"].isEnabled() is False
            self_dlg._style_remove_btns["D"].click()
            assert "D" not in self_dlg._style_name_edits
            assert warnings_seen == []

            self_dlg._style_remove_btns["E"].click()
            assert len(warnings_seen) == 1
            assert "2 lines" in warnings_seen[0]
            assert "[E]" in warnings_seen[0]
            assert "[C]" in warnings_seen[0]  # D was already removed, so next up is C
            assert "E" in self_dlg._style_name_edits
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(wv_mod.ProjectSettingsDialog, "exec", _fake_exec_unused_and_cancel)
        history = HistoryManager(proj)
        view._settings_btn.click()
        assert "D" not in proj.header.styles
        assert "E" in proj.header.styles
        assert proj.pages[0].lines[1].style == "E"
        assert mutated_labels[-1] == "Remove Style [D]"
        history.push(mutated_labels[-1], proj)

        # 2) Confirm warning on [E] -> removes [E], moves E->C and e->c, updates combo & tree, and supports undo/redo
        warning_reply = QMessageBox.StandardButton.Yes
        warnings_seen.clear()

        def _fake_exec_confirm_e(self_dlg: ProjectSettingsDialog):
            self_dlg._style_remove_btns["E"].click()
            assert len(warnings_seen) == 1
            assert "2 lines" in warnings_seen[0]
            assert "[C]" in warnings_seen[0]
            assert "E" not in self_dlg._style_name_edits
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(wv_mod.ProjectSettingsDialog, "exec", _fake_exec_confirm_e)
        view._settings_btn.click()

        assert "E" not in proj.header.styles
        assert proj.pages[0].lines[1].style == "C"
        assert proj.pages[0].lines[2].style == "c"
        assert proj.pages[0].lines[2].is_fixed is True
        assert view._style_combo.itemText(4) == "Style [E]"
        assert "[C]" in view._item_by_coord[(0, 1)].text(0)
        assert mutated_labels[-1] == "Remove Style [E]"
        history.push(mutated_labels[-1], proj)

        undone = history.undo()
        assert undone is not None
        assert "E" in undone.header.styles
        assert undone.pages[0].lines[1].style == "E"
        assert undone.pages[0].lines[2].style == "e"
        redone = history.redo()
        assert redone is not None
        assert "E" not in redone.header.styles
        assert redone.pages[0].lines[1].style == "C"

        # 3) Removing an undefined-but-used [E] also warns and moves its line up to [D]
        hdr_undef = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
        proj_undef = KbpProject(
            header=hdr_undef,
            pages=[
                Page(
                    lines=[
                        Line("C", "A", 100, 300, syllables=[Syllable("Lead", 120, 200)]),
                        Line("C", "E", 300, 500, syllables=[Syllable("Orphan", 320, 400)]),
                    ]
                )
            ],
        )
        view.set_project(proj_undef)
        warnings_seen.clear()

        def _fake_exec_undef_e(self_dlg: ProjectSettingsDialog):
            assert "E" in self_dlg._style_name_edits
            self_dlg._style_remove_btns["E"].click()
            assert len(warnings_seen) == 1
            assert "1 line" in warnings_seen[0]
            assert "[D]" in warnings_seen[0]
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(wv_mod.ProjectSettingsDialog, "exec", _fake_exec_undef_e)
        view._settings_btn.click()
        assert proj_undef.pages[0].lines[1].style == "D"
        assert mutated_labels[-1] == "Remove Style [E]"
    finally:
        view.close()


def test_project_settings_dialog_add_remove_style_no_overlap():
    app = _app()
    from kbp_editor.model import KbpHeader
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES
    from kbp_editor.ui.project_settings_dialog import ProjectSettingsDialog

    hdr = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    dlg = ProjectSettingsDialog(hdr)
    try:
        dlg.show()
        app.processEvents()
        init_scroll_h = dlg._styles_scroll.height()
        assert dlg._styles_scroll.geometry().bottom() < dlg._add_style_btn.geometry().top()
        assert dlg._styles_scroll.geometry().bottom() < dlg._reset_styles_btn.geometry().top()

        for expected_letter in ("E", "F", "G", "H"):
            dlg._add_style_btn.click()
            app.processEvents()
            assert expected_letter in dlg._style_name_edits
            assert dlg._style_row_widgets[expected_letter].height() >= 20
            if len(dlg._style_name_edits) <= 6:
                assert dlg._styles_grid_container.height() <= dlg._styles_scroll.height()
            assert dlg._styles_scroll.geometry().bottom() < dlg._add_style_btn.geometry().top()
            assert dlg._styles_scroll.geometry().bottom() < dlg._reset_styles_btn.geometry().top()

        for lt in ("H", "G", "F", "E"):
            dlg._style_remove_btns[lt].click()
            app.processEvents()
            assert lt not in dlg._style_name_edits
            assert dlg._styles_scroll.geometry().bottom() < dlg._add_style_btn.geometry().top()
            assert dlg._styles_scroll.geometry().bottom() < dlg._reset_styles_btn.geometry().top()

        assert dlg._styles_scroll.height() == init_scroll_h
    finally:
        dlg.close()


