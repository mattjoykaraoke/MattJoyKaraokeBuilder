from __future__ import annotations

import os
from PySide6.QtCore import QEvent, QPointF, QSettings, Qt
from PySide6.QtGui import QImage, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from kbp_editor.model import DEFAULT_GAP_THRESHOLD_CS, KbpHeader, KbpProject, Line, Page, Syllable
from kbp_editor.ui import display_view as dv_mod
from kbp_editor.ui.display_view import DisplayRemoveView


def _make_two_page_project() -> KbpProject:
    header = KbpHeader.parse(["HEADERV2", "Status    1"])
    p0 = Page(lines=[
        Line("C", "A", 100, 1050, syllables=[Syllable("One", 400, 1000)]),
        Line("C", "A", 100, 1050, syllables=[Syllable("Two", 700, 1000)]),
    ])
    p1 = Page(lines=[
        Line("C", "A", 1250, 1850, syllables=[Syllable("Three", 1550, 1800)]),
        Line("C", "A", 1250, 1850, syllables=[Syllable("Four", 1600, 1800)]),
    ])
    return KbpProject(header=header, pages=[p0, p1])


def test_display_view_defaults_and_snap_gapless_dragging(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    ini_path = str(tmp_path / "display_settings.ini")
    monkeypatch.setattr(
        dv_mod,
        "make_app_settings",
        lambda *_args, **_kwargs: QSettings(ini_path, QSettings.Format.IniFormat),
    )

    app = QApplication.instance() or QApplication([])
    view = DisplayRemoveView()
    try:
        assert view.gap_threshold_cs == DEFAULT_GAP_THRESHOLD_CS == 1000
        assert view._gap_spin.value() == 1000
        assert view._snap_gapless_cb.isChecked() is True
        assert view.canvas.snap_gapless_mode is True

        proj = _make_two_page_project()
        view.set_project(proj)
        view.resize(960, 400)
        view.canvas.resize(940, 320)
        view.canvas.px_per_cs = 0.5  # 1 px = 2 cs -> SNAP_THRESHOLD_PX (10 px) = 20 cs
        view.canvas.set_scroll_x_cs(0.0)

        mutated = []
        view.project_mutated.connect(mutated.append)

        # Find row Y center for Page 1, Line 0
        row_y = next(ry for ry, p_i, l_i, _ in view.canvas._rows if (p_i, l_i) == (1, 0)) + 12

        def _drag(start_x: float, end_x: float) -> None:
            press = QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(start_x, row_y),
                QPointF(start_x, row_y),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            move = QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(end_x, row_y),
                QPointF(end_x, row_y),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            release = QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(end_x, row_y),
                QPointF(end_x, row_y),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
            view.canvas.mousePressEvent(press)
            view.canvas.mouseMoveEvent(move)
            # Render mid-drag to exercise _paint_snap_guide
            img = QImage(940, 320, QImage.Format.Format_ARGB32)
            view.canvas.render(img)
            view.canvas.mouseReleaseEvent(release)

        # 1) Page Display ON + Snap Gapless ON: dragging Page 1 start handle near 1051 cs (within 10px)
        #    snaps both lines of Page 1 to 1051 cs and activates the snap guide mid-drag.
        view._page_disp_cb.setChecked(True)
        start_x_p1 = view.canvas.cs_to_x(1250)
        near_gapless_x = view.canvas.cs_to_x(1059)  # 4 px away from 1051 -> snaps!
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(start_x_p1, row_y),
            QPointF(start_x_p1, row_y),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(near_gapless_x, row_y),
            QPointF(near_gapless_x, row_y),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        view.canvas.mousePressEvent(press)
        view.canvas.mouseMoveEvent(move)
        assert view.canvas._snap_guide_cs == 1051
        assert proj.pages[1].lines[0].display_start == 1051
        assert proj.pages[1].lines[1].display_start == 1051

        img = QImage(940, 320, QImage.Format.Format_ARGB32)
        view.canvas.render(img)

        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(near_gapless_x, row_y),
            QPointF(near_gapless_x, row_y),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        view.canvas.mouseReleaseEvent(release)
        assert view.canvas._snap_guide_cs is None
        assert len(mutated) == 1

        # 2) Dragging outside SNAP_THRESHOLD_PX (>10px away) does NOT snap
        far_x = view.canvas.cs_to_x(1150)  # 49.5 px away from 1051
        _drag(view.canvas.cs_to_x(1051), far_x)
        assert proj.pages[1].lines[0].display_start == 1150
        assert view.canvas._snap_guide_cs is None

        # 3) Toggling Snap Gapless OFF prevents snapping even within 10px
        view._snap_gapless_cb.setChecked(False)
        assert view.canvas.snap_gapless_mode is False
        _drag(view.canvas.cs_to_x(1150), view.canvas.cs_to_x(1058))
        assert proj.pages[1].lines[0].display_start == 1058
        assert view.canvas._snap_guide_cs is None

        # 4) Page Removal ON + Snap Gapless ON: dragging Page 0's yellow end handle near Page 1's start (1058)
        #    snaps Page 0's lines to 1057 (next_page.display_start - 1) with zero overlap
        view._snap_gapless_cb.setChecked(True)
        view._page_rem_cb.setChecked(True)
        row_y_p0 = next(ry for ry, p_i, l_i, _ in view.canvas._rows if (p_i, l_i) == (0, 0)) + 12
        end_x_p0 = view.canvas.cs_to_x(1050)
        near_next_x = view.canvas.cs_to_x(1053)  # 2 px away from 1057
        view.canvas.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(end_x_p0, row_y_p0),
                QPointF(end_x_p0, row_y_p0),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        view.canvas.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(near_next_x, row_y_p0),
                QPointF(near_next_x, row_y_p0),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        assert view.canvas._snap_guide_cs == 1057
        assert proj.pages[0].lines[0].display_end == 1057
        assert proj.pages[0].lines[1].display_end == 1057
        view.canvas.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(near_next_x, row_y_p0),
                QPointF(near_next_x, row_y_p0),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        assert view.canvas._snap_guide_cs is None
    finally:
        view.close()
        app.processEvents()


def test_gapless_glyph_page_keeps_green_lead_in_highlight(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    ini_path = str(tmp_path / "display_green_leadin.ini")
    monkeypatch.setattr(
        dv_mod,
        "make_app_settings",
        lambda *_args, **_kwargs: QSettings(ini_path, QSettings.Format.IniFormat),
    )

    app = QApplication.instance() or QApplication([])
    view = DisplayRemoveView()
    try:
        header = KbpHeader.parse(["HEADERV2", "Status    1"])
        # Page 1 ends at 4202 -> display_end = 4252
        p0 = Page(lines=[
            Line("C", "A", 0, 0, syllables=[Syllable("➣➣➣", 2001, 2136), Syllable("Shin", 2137, 2738)]),
            Line("C", "A", 0, 0, syllables=[Syllable("Are", 3601, 4202)]),
        ])
        # Page 2 starts with ➣➣➣ at 4637 after a ~4.35s gap (< 10s default threshold)
        p1 = Page(lines=[
            Line("C", "A", 0, 0, syllables=[Syllable("➣➣➣", 4637, 4772), Syllable("You're", 4773, 5356)]),
        ])
        proj = KbpProject(header=header, pages=[p0, p1])
        proj.optimize_windows()

        # Gapless transition: Page 2 starts at prev_page.display_end + 1 (4253), NOT 25 cs (4612)
        assert proj.pages[0].display_end == 4252
        assert proj.pages[1].lines[0].display_start == 4253

        view.set_project(proj)
        view.resize(960, 360)
        view.canvas.resize(940, 280)
        view.canvas.px_per_cs = 0.25
        view.canvas.set_scroll_x_cs(1800.0)

        img = QImage(940, 280, QImage.Format.Format_ARGB32)
        view.canvas.render(img)

        p1_hdr_y = next(ry for ry, p_i in view.canvas._page_headers if p_i == 1) + 12
        hdr_c = img.pixelColor(4, p1_hdr_y)
        assert (hdr_c.red(), hdr_c.green(), hdr_c.blue()) == (34, 58, 48)

        p1_row_y = next(ry for ry, p_i, l_i, _ in view.canvas._rows if (p_i, l_i) == (1, 0)) + 12
        lead_mid_x = int(round((view.canvas.cs_to_x(4253) + view.canvas.cs_to_x(4637)) * 0.5))
        lead_c = img.pixelColor(lead_mid_x, p1_row_y)
        assert (lead_c.red(), lead_c.green(), lead_c.blue()) == (85, 130, 105)
    finally:
        view.close()
        app.processEvents()


def _make_rich_project() -> KbpProject:
    header = KbpHeader.parse(["HEADERV2", "Status    1"])
    p0 = Page(lines=[
        Line("C", "A", 100, 1050, syllables=[Syllable("One", 400, 900)]),
        Line("C", "A", 200, 1100, syllables=[Syllable("Two", 500, 950)]),
        Line("C", "A", 0, 0, syllables=[Syllable("", 0, 0)]),  # blank spacer
    ])
    p1 = Page(lines=[
        Line("C", "A", 1250, 1850, syllables=[Syllable("Three", 1500, 1750)]),
        Line("C", "a", 1300, 1900, syllables=[Syllable("Label", 1550, 1700)]),  # fixed text
        Line("C", "A", 1400, 2000, syllables=[Syllable("Four", 1600, 1800)]),
    ])
    return KbpProject(header=header, pages=[p0, p1])


def _row_y(view: DisplayRemoveView, p_idx: int, l_idx: int) -> float:
    return next(ry for ry, p_i, l_i, _ in view.canvas._rows if (p_i, l_i) == (p_idx, l_idx)) + 12.0


def _hdr_y(view: DisplayRemoveView, p_idx: int) -> float:
    return next(ry for ry, p_i in view.canvas._page_headers if p_i == p_idx) + 12.0


def _mouse(view: DisplayRemoveView, typ: QEvent.Type, x: float, y: float, mods=Qt.KeyboardModifier.NoModifier) -> None:
    btn = Qt.MouseButton.LeftButton if typ != QEvent.Type.MouseMove else Qt.MouseButton.NoButton
    btns = Qt.MouseButton.LeftButton if typ != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton
    ev = QMouseEvent(typ, QPointF(x, y), QPointF(x, y), btn, btns, mods)
    if typ == QEvent.Type.MouseButtonPress:
        view.canvas.mousePressEvent(ev)
    elif typ == QEvent.Type.MouseMove:
        view.canvas.mouseMoveEvent(ev)
    elif typ == QEvent.Type.MouseButtonRelease:
        view.canvas.mouseReleaseEvent(ev)


def _key(view: DisplayRemoveView, key: Qt.Key, mods=Qt.KeyboardModifier.NoModifier) -> None:
    view.canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, mods))


def test_display_view_multiselect_gestures_and_preserve(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    ini_path = str(tmp_path / "display_multiselect.ini")
    monkeypatch.setattr(
        dv_mod,
        "make_app_settings",
        lambda *_args, **_kwargs: QSettings(ini_path, QSettings.Format.IniFormat),
    )

    app = QApplication.instance() or QApplication([])
    view = DisplayRemoveView()
    try:
        proj = _make_rich_project()
        view.set_project(proj)
        view.resize(960, 420)
        view.canvas.resize(940, 340)
        view.canvas.px_per_cs = 0.5
        view.canvas.set_scroll_x_cs(0.0)

        # Ctrl+Click adds/toggles lines without moving playhead
        view.canvas.playhead_cs = 333.0
        _mouse(view, QEvent.Type.MouseButtonPress, 80.0, _row_y(view, 0, 0))
        _mouse(view, QEvent.Type.MouseButtonRelease, 80.0, _row_y(view, 0, 0))
        assert view.canvas.effective_selected_lines() == [(0, 0)]

        _mouse(view, QEvent.Type.MouseButtonPress, 80.0, _row_y(view, 1, 0), Qt.KeyboardModifier.ControlModifier)
        _mouse(view, QEvent.Type.MouseButtonRelease, 80.0, _row_y(view, 1, 0), Qt.KeyboardModifier.ControlModifier)
        assert view.canvas.effective_selected_lines() == [(0, 0), (1, 0)]
        assert view.canvas.playhead_cs == 333.0

        # Ctrl+Click on already-selected line removes it
        _mouse(view, QEvent.Type.MouseButtonPress, 80.0, _row_y(view, 0, 0), Qt.KeyboardModifier.ControlModifier)
        _mouse(view, QEvent.Type.MouseButtonRelease, 80.0, _row_y(view, 0, 0), Qt.KeyboardModifier.ControlModifier)
        assert view.canvas.effective_selected_lines() == [(1, 0)]

        # Ctrl+Click on timeline bar also toggles without scrubbing
        _mouse(
            view,
            QEvent.Type.MouseButtonPress,
            view.canvas.cs_to_x(600),
            _row_y(view, 0, 1),
            Qt.KeyboardModifier.ControlModifier,
        )
        _mouse(
            view,
            QEvent.Type.MouseButtonRelease,
            view.canvas.cs_to_x(600),
            _row_y(view, 0, 1),
            Qt.KeyboardModifier.ControlModifier,
        )
        assert view.canvas.effective_selected_lines() == [(0, 1), (1, 0)]
        assert view.canvas.playhead_cs == 333.0

        # Shift+Click selects contiguous range from anchor (0, 1) to (1, 2)
        _mouse(view, QEvent.Type.MouseButtonPress, 80.0, _row_y(view, 1, 2), Qt.KeyboardModifier.ShiftModifier)
        _mouse(view, QEvent.Type.MouseButtonRelease, 80.0, _row_y(view, 1, 2), Qt.KeyboardModifier.ShiftModifier)
        assert view.canvas.effective_selected_lines() == [(0, 1), (0, 2), (1, 0), (1, 1), (1, 2)]

        # Page header click selects whole page; Ctrl+Click adds another page; Shift+Click extends
        _mouse(view, QEvent.Type.MouseButtonPress, 80.0, _hdr_y(view, 0))
        _mouse(view, QEvent.Type.MouseButtonRelease, 80.0, _hdr_y(view, 0))
        assert view.canvas.effective_selected_lines() == [(0, 0), (0, 1), (0, 2)]

        _mouse(view, QEvent.Type.MouseButtonPress, 80.0, _hdr_y(view, 1), Qt.KeyboardModifier.ControlModifier)
        _mouse(view, QEvent.Type.MouseButtonRelease, 80.0, _hdr_y(view, 1), Qt.KeyboardModifier.ControlModifier)
        assert len(view.canvas.effective_selected_lines()) == 6

        # Ctrl+Click on already-selected page removes that page
        _mouse(view, QEvent.Type.MouseButtonPress, 80.0, _hdr_y(view, 0), Qt.KeyboardModifier.ControlModifier)
        _mouse(view, QEvent.Type.MouseButtonRelease, 80.0, _hdr_y(view, 0), Qt.KeyboardModifier.ControlModifier)
        assert view.canvas.effective_selected_lines() == [(1, 0), (1, 1), (1, 2)]

        # Left-label drag selects a contiguous range
        _mouse(view, QEvent.Type.MouseButtonPress, 80.0, _row_y(view, 0, 0))
        _mouse(view, QEvent.Type.MouseMove, 80.0, _row_y(view, 1, 0))
        _mouse(view, QEvent.Type.MouseButtonRelease, 80.0, _row_y(view, 1, 0))
        assert view.canvas.effective_selected_lines() == [(0, 0), (0, 1), (0, 2), (1, 0)]

        # Selecting blank spacer preserves horizontal scroll
        view.canvas.set_scroll_x_cs(500.0)
        _mouse(view, QEvent.Type.MouseButtonPress, 80.0, _row_y(view, 0, 2))
        _mouse(view, QEvent.Type.MouseButtonRelease, 80.0, _row_y(view, 0, 2))
        assert view.canvas.scroll_x_cs == 500.0

        # Ctrl+A selects all lines; preserve_view retains multi-selection; render smoke check
        _key(view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        assert len(view.canvas.effective_selected_lines()) == 6

        view.set_project(proj, preserve_view=True)
        assert len(view.canvas.effective_selected_lines()) == 6

        img = QImage(940, 340, QImage.Format.Format_ARGB32)
        view.canvas.render(img)

        # Escape collapses multi-select to primary line
        _key(view, Qt.Key.Key_Escape)
        assert len(view.canvas.effective_selected_lines()) == 1
    finally:
        view.close()
        app.processEvents()


def test_multiselect_handle_drag_preserves_stagger_and_clamps(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    ini_path = str(tmp_path / "display_handle_stagger.ini")
    monkeypatch.setattr(
        dv_mod,
        "make_app_settings",
        lambda *_args, **_kwargs: QSettings(ini_path, QSettings.Format.IniFormat),
    )

    app = QApplication.instance() or QApplication([])
    view = DisplayRemoveView()
    try:
        proj = _make_rich_project()
        view.set_project(proj)
        view.resize(960, 420)
        view.canvas.resize(940, 340)
        view.canvas.px_per_cs = 0.5
        view.canvas.set_scroll_x_cs(0.0)

        mutated = []
        view.project_mutated.connect(mutated.append)

        # Turn Page Display / Page Removal ON to verify explicit multi-select takes precedence
        view._page_disp_cb.setChecked(True)
        view._page_rem_cb.setChecked(True)
        view._snap_gapless_cb.setChecked(False)

        # Select (0, 0)[100..1050], (0, 2)[spacer], and (1, 0)[1250..1850] — leave (0, 1) & (1, 2) unselected
        view.canvas.selected_lines = {(0, 0), (0, 2), (1, 0)}
        view.canvas.selected_page = 0
        view.canvas.selected_line = 0

        orig_syls = [
            [(s.start, s.end) for s in ln.syllables]
            for pg in proj.pages
            for ln in pg.lines
        ]

        # Drag (0, 0) start handle from 100 -> 180 (delta = +80)
        y0 = _row_y(view, 0, 0)
        _mouse(view, QEvent.Type.MouseButtonPress, view.canvas.cs_to_x(100), y0)
        _mouse(view, QEvent.Type.MouseMove, view.canvas.cs_to_x(180), y0)
        _mouse(view, QEvent.Type.MouseButtonRelease, view.canvas.cs_to_x(180), y0)

        assert proj.pages[0].lines[0].display_start == 180
        assert proj.pages[1].lines[0].display_start == 1330  # stagger preserved (+80)
        assert proj.pages[0].lines[1].display_start == 200   # unselected untouched
        assert proj.pages[1].lines[2].display_start == 1400  # unselected untouched
        assert (proj.pages[0].lines[2].display_start, proj.pages[0].lines[2].display_end) == (0, 0)  # spacer untouched
        assert mutated[-1] == "Adjust Display Start (2 Lines)"
        assert not mutated[-1].startswith("Move ")

        # Drag (1, 0) start handle left by -300 (1330 -> 1030): (0, 0) clamps at 0 while (1, 0) moves full -300
        y1 = _row_y(view, 1, 0)
        _mouse(view, QEvent.Type.MouseButtonPress, view.canvas.cs_to_x(1330), y1)
        _mouse(view, QEvent.Type.MouseMove, view.canvas.cs_to_x(1030), y1)
        _mouse(view, QEvent.Type.MouseButtonRelease, view.canvas.cs_to_x(1030), y1)

        assert proj.pages[0].lines[0].display_start == 0
        assert proj.pages[1].lines[0].display_start == 1030

        # Snap Gapless ON: p0.display_end is 1100 -> gapless_page_start(1) is 1101.
        # Dragging (1, 0) start handle near 1101 (within 10px) snaps (1, 0)->1101 (+71) and (0, 0)->71
        view._snap_gapless_cb.setChecked(True)
        _mouse(view, QEvent.Type.MouseButtonPress, view.canvas.cs_to_x(1030), y1)
        _mouse(view, QEvent.Type.MouseMove, view.canvas.cs_to_x(1108), y1)
        assert view.canvas._snap_guide_cs == 1101
        assert proj.pages[1].lines[0].display_start == 1101
        assert proj.pages[0].lines[0].display_start == 71
        _mouse(view, QEvent.Type.MouseButtonRelease, view.canvas.cs_to_x(1108), y1)

        # Drag (0, 0) end handle left by -250 (1050 -> 800): (0, 0) clamps at last_syl_end (900),
        # while (1, 0) applies full delta -250 (1850 -> 1600, then clamps at its last_syl_end 1750)
        view._snap_gapless_cb.setChecked(False)
        _mouse(view, QEvent.Type.MouseButtonPress, view.canvas.cs_to_x(1050), y0)
        _mouse(view, QEvent.Type.MouseMove, view.canvas.cs_to_x(800), y0)
        _mouse(view, QEvent.Type.MouseButtonRelease, view.canvas.cs_to_x(800), y0)
        assert proj.pages[0].lines[0].display_end == 900
        assert proj.pages[1].lines[0].display_end == 1750
        assert mutated[-1] == "Adjust Display End (2 Lines)"

        # Drag (0, 0) end handle right by +120 (900 -> 1020): (1, 0) moves 1750 -> 1870
        _mouse(view, QEvent.Type.MouseButtonPress, view.canvas.cs_to_x(900), y0)
        _mouse(view, QEvent.Type.MouseMove, view.canvas.cs_to_x(1020), y0)
        _mouse(view, QEvent.Type.MouseButtonRelease, view.canvas.cs_to_x(1020), y0)
        assert proj.pages[0].lines[0].display_end == 1020
        assert proj.pages[1].lines[0].display_end == 1870

        # Escape mid-drag reverts all selected lines with no extra mutation
        prev_len = len(mutated)
        _mouse(view, QEvent.Type.MouseButtonPress, view.canvas.cs_to_x(1020), y0)
        _mouse(view, QEvent.Type.MouseMove, view.canvas.cs_to_x(1200), y0)
        assert proj.pages[0].lines[0].display_end == 1200
        assert proj.pages[1].lines[0].display_end == 2050
        _key(view, Qt.Key.Key_Escape)
        assert proj.pages[0].lines[0].display_end == 1020
        assert proj.pages[1].lines[0].display_end == 1870
        assert len(mutated) == prev_len

        # Syllable timings remain 100% untouched
        after_syls = [
            [(s.start, s.end) for s in ln.syllables]
            for pg in proj.pages
            for ln in pg.lines
        ]
        assert after_syls == orig_syls
    finally:
        view.close()
        app.processEvents()


def test_drag_whole_window_mode_and_toolbar_multiselect(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    ini_path = str(tmp_path / "display_whole_window.ini")
    monkeypatch.setattr(
        dv_mod,
        "make_app_settings",
        lambda *_args, **_kwargs: QSettings(ini_path, QSettings.Format.IniFormat),
    )

    app = QApplication.instance() or QApplication([])
    view = DisplayRemoveView()
    try:
        assert view._drag_window_cb.isChecked() is False
        assert view.canvas.drag_whole_window_mode is False

        proj = _make_rich_project()
        view.set_project(proj)
        view.resize(960, 420)
        view.canvas.resize(940, 340)
        view.canvas.px_per_cs = 0.5
        view.canvas.set_scroll_x_cs(0.0)

        mutated = []
        view.project_mutated.connect(mutated.append)

        # With checkbox OFF, dragging the body of a bar scrubs playhead instead of shifting window
        y0 = _row_y(view, 0, 0)
        _mouse(view, QEvent.Type.MouseButtonPress, view.canvas.cs_to_x(600), y0)
        _mouse(view, QEvent.Type.MouseMove, view.canvas.cs_to_x(700), y0)
        _mouse(view, QEvent.Type.MouseButtonRelease, view.canvas.cs_to_x(700), y0)
        assert (proj.pages[0].lines[0].display_start, proj.pages[0].lines[0].display_end) == (100, 1050)
        assert int(round(view.canvas.playhead_cs)) == 700
        assert mutated == []

        # Enable Drag Whole Window; verify it is NOT persisted as checked in a new view instance
        view._drag_window_cb.setChecked(True)
        assert view.canvas.drag_whole_window_mode is True
        view2 = DisplayRemoveView()
        try:
            assert view2._drag_window_cb.isChecked() is False
            assert view2.canvas.drag_whole_window_mode is False
        finally:
            view2.close()

        # Single-line whole-window drag moves start & end rigidly around stationary syllables
        view._snap_gapless_cb.setChecked(False)
        _mouse(view, QEvent.Type.MouseButtonPress, view.canvas.cs_to_x(600), y0)
        _mouse(view, QEvent.Type.MouseMove, view.canvas.cs_to_x(700), y0)  # +100
        assert (proj.pages[0].lines[0].display_start, proj.pages[0].lines[0].display_end) == (200, 1150)
        assert (proj.pages[0].lines[0].first_syl_start, proj.pages[0].lines[0].last_syl_end) == (400, 900)
        # Drag far right -> clamps rigidly so display_start == first_syl_start (400) preserving width 950
        _mouse(view, QEvent.Type.MouseMove, view.canvas.cs_to_x(1200), y0)
        assert (proj.pages[0].lines[0].display_start, proj.pages[0].lines[0].display_end) == (400, 1350)
        # Drag far left -> clamps rigidly so display_end == last_syl_end (900), width 950 -> start 0?
        # Wait: orig width is 950, so min_d = max(-100, 900 - 1050) = -100 -> (0, 950)
        _mouse(view, QEvent.Type.MouseMove, view.canvas.cs_to_x(100), y0)
        assert (proj.pages[0].lines[0].display_start, proj.pages[0].lines[0].display_end) == (0, 950)
        _mouse(view, QEvent.Type.MouseButtonRelease, view.canvas.cs_to_x(100), y0)
        assert mutated[-1] == "Adjust Display Window (P1 L1)"
        assert not mutated[-1].startswith("Move ")

        # Multi-select whole-window drag (timed + fixed + spacer)
        view.canvas.selected_lines = {(0, 0), (0, 2), (1, 1)}  # (1, 1) is fixed [1300..1900]
        view.canvas.selected_page = 0
        view.canvas.selected_line = 0
        _mouse(view, QEvent.Type.MouseButtonPress, view.canvas.cs_to_x(500), y0)
        _mouse(view, QEvent.Type.MouseMove, view.canvas.cs_to_x(620), y0)  # +120
        _mouse(view, QEvent.Type.MouseButtonRelease, view.canvas.cs_to_x(620), y0)
        assert (proj.pages[0].lines[0].display_start, proj.pages[0].lines[0].display_end) == (120, 1070)
        assert (proj.pages[1].lines[1].display_start, proj.pages[1].lines[1].display_end) == (1420, 2020)
        assert (proj.pages[0].lines[2].display_start, proj.pages[0].lines[2].display_end) == (0, 0)
        assert mutated[-1] == "Adjust Display Window (2 Lines)"

        # Escape mid-window-drag reverts all lines
        prev_len = len(mutated)
        _mouse(view, QEvent.Type.MouseButtonPress, view.canvas.cs_to_x(500), y0)
        _mouse(view, QEvent.Type.MouseMove, view.canvas.cs_to_x(580), y0)
        assert (proj.pages[0].lines[0].display_start, proj.pages[0].lines[0].display_end) == (200, 1150)
        _key(view, Qt.Key.Key_Escape)
        assert (proj.pages[0].lines[0].display_start, proj.pages[0].lines[0].display_end) == (120, 1070)
        assert (proj.pages[1].lines[1].display_start, proj.pages[1].lines[1].display_end) == (1420, 2020)
        assert len(mutated) == prev_len

        # Click-without-drag on a multi-selected bar body collapses selection with zero mutation
        _mouse(view, QEvent.Type.MouseButtonPress, view.canvas.cs_to_x(500), y0)
        _mouse(view, QEvent.Type.MouseButtonRelease, view.canvas.cs_to_x(500), y0)
        assert view.canvas.effective_selected_lines() == [(0, 0)]
        assert len(mutated) == prev_len

        # Toolbar multi-select actions: Snap Start/End -> Playhead, Fixed Text, Reset/Optimize Page(s)
        view.canvas.selected_lines = {(0, 0), (1, 0)}
        view.canvas.selected_page = 0
        view.canvas.selected_line = 0
        view.canvas.playhead_cs = 250.0
        view._snap_start_to_playhead()
        assert proj.pages[0].lines[0].display_start == 250
        assert proj.pages[1].lines[0].display_start == 250
        assert mutated[-1] == "Snap 2 Lines Display Start"

        view.canvas.playhead_cs = 2200.0
        view._snap_end_to_playhead()
        assert proj.pages[0].lines[0].display_end == 2200
        assert proj.pages[1].lines[0].display_end == 2200
        assert mutated[-1] == "Snap 2 Lines Display End"

        view._sync_fixed_checkbox()
        assert view._fixed_cb.isChecked() is False
        view._fixed_cb.toggle()
        assert proj.pages[0].lines[0].is_fixed is True
        assert proj.pages[1].lines[0].is_fixed is True
        assert mutated[-1] == "Fixed Text ON (2 lines)"

        view._reset_windows(all_pages=False)
        assert mutated[-1] == "Reset 2 Pages Windows to Default"

        view._optimize_windows(all_pages=False)
        assert mutated[-1] == "Apply Optimized Windows (2 Pages)"
    finally:
        view.close()
        app.processEvents()

