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
