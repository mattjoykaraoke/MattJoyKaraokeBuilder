from __future__ import annotations

import os
from PySide6.QtCore import QEvent, QPointF, QSettings, Qt
from PySide6.QtGui import QImage, QMouseEvent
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

