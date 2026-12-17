from __future__ import annotations

import os
from typing import List, Tuple

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _make_project(pages_spec: List[List[Tuple[str, str, int, int]]]):
    """
    Build a KbpProject from pages_spec: each entry is (style, text, start_cs, end_cs).
    Empty text creates a blank spacer line.
    """
    from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES

    header = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    pages: List[Page] = []
    for page_lines in pages_spec:
        lines: List[Line] = []
        for style, text, start_cs, end_cs in page_lines:
            if text == "":
                lines.append(
                    Line(
                        align="C",
                        style=style,
                        display_start=0,
                        display_end=0,
                        syllables=[Syllable(text="", start=0, end=0)],
                    )
                )
            else:
                mid = (start_cs + end_cs) // 2
                lines.append(
                    Line(
                        align="C",
                        style=style,
                        display_start=max(0, start_cs - 50),
                        display_end=end_cs + 50,
                        syllables=[
                            Syllable(text=f"{text} ", start=start_cs, end=mid),
                            Syllable(text="end", start=mid, end=end_cs),
                        ],
                    )
                )
        pages.append(Page(lines=lines))
    return KbpProject(header=header, pages=pages)


def _select_tree_lines(view, coords: List[Tuple[int, int]]) -> None:
    tree = view._line_tree
    tree.clearSelection()
    for i, coord in enumerate(coords):
        item = view._item_by_coord[coord]
        if i == 0:
            tree.setCurrentItem(item)
        item.setSelected(True)


def test_tree_single_click_highlights_only_without_scrolling_or_moving_playhead():
    _app()
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = _make_project([
        [("A", "Line1", 500, 700), ("B", "Line2", 2500, 2700)],
        [("A", "Page2", 4200, 4500)],
    ])
    view = LyricsWipingView(AudioEngine())
    try:
        view.set_project(proj)
        view.resize(900, 600)
        view.canvas.set_scroll_x_cs(100.0)
        view.canvas.playhead_cs = 150.0

        _select_tree_lines(view, [(0, 1)])
        assert view.canvas.page_idx == 0
        assert view.canvas.line_idx == 1
        assert view.canvas.selected_syls == {(0, 1, 0)}
        assert view.canvas.scroll_x_cs == 100.0
        assert view.canvas.playhead_cs == 150.0

        # Clicking a page header selects whole page without scrolling or moving playhead
        page_item = view._page_item_by_idx[1]
        view._on_tree_item_clicked(page_item, 0)
        assert view.canvas.page_idx == 1
        assert view.canvas.selected_syls == {(1, 0, 0), (1, 0, 1)}
        assert view.canvas.scroll_x_cs == 100.0
        assert view.canvas.playhead_cs == 150.0
    finally:
        view.close()


def test_tree_double_click_snaps_playhead_without_autoplay():
    _app()
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = _make_project([
        [("A", "Early", 100, 250), ("A", "", 0, 0), ("B", "Late", 4000, 4200)],
        [("A", "P2L1", 5200, 5400)],
    ])
    view = LyricsWipingView(AudioEngine())
    try:
        view.set_project(proj)
        view.resize(900, 600)
        view.show()

        scrubbed: List[float] = []
        played_lines: List[Tuple[int, int]] = []
        view.playhead_scrubbed.connect(scrubbed.append)
        view.play_line_requested.connect(lambda s, e: played_lines.append((s, e)))

        # Double-clicking an already-visible line snaps playhead and preserves viewport
        view.canvas.set_scroll_x_cs(0.0)
        view._on_tree_double_clicked(view._item_by_coord[(0, 0)], 0)
        assert view.canvas.playhead_cs == 100.0
        assert scrubbed[-1] == 100.0
        assert view.canvas.scroll_x_cs == 0.0
        assert played_lines == []

        # Double-clicking an off-screen line snaps playhead and scrolls it into view
        view._on_tree_double_clicked(view._item_by_coord[(0, 2)], 0)
        assert view.canvas.playhead_cs == 4000.0
        assert scrubbed[-1] == 4000.0
        assert view.canvas.scroll_x_cs > 0.0
        assert played_lines == []

        # Double-clicking a blank spacer line does nothing
        prev_ph = view.canvas.playhead_cs
        prev_cnt = len(scrubbed)
        view._on_tree_double_clicked(view._item_by_coord[(0, 1)], 0)
        assert view.canvas.playhead_cs == prev_ph
        assert len(scrubbed) == prev_cnt

        # Double-clicking a Page header snaps playhead to page's first timed syllable
        view._on_tree_double_clicked(view._page_item_by_idx[1], 0)
        assert view.canvas.playhead_cs == 5200.0
        assert scrubbed[-1] == 5200.0
        assert played_lines == []
    finally:
        view.close()


def test_context_menu_move_to_playhead_line_multi_and_page(monkeypatch):
    app = _app()
    from PySide6.QtWidgets import QMenu
    import kbp_editor.ui.wiping_view as wiping_view_mod
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = _make_project([
        [("A", "L1", 500, 700), ("A", "", 0, 0), ("B", "L2", 900, 1100)],
        [("C", "P2L1", 1500, 1700), ("C", "P2L2", 1800, 2000)],
    ])
    view = LyricsWipingView(AudioEngine())
    try:
        view.set_project(proj)
        view.resize(900, 600)
        view.show()
        app.processEvents()

        mutated: List[str] = []
        view.project_mutated.connect(mutated.append)

        captured_menus: List[QMenu] = []

        class _FakeMenu(QMenu):
            def exec(self, *args, **kwargs):
                captured_menus.append(self)
                return None

        monkeypatch.setattr(wiping_view_mod, "QMenu", _FakeMenu)

        # 1. Single line -> Move Line to Playhead
        view.canvas.playhead_cs = 3000.0
        rect_l1 = view._line_tree.visualItemRect(view._item_by_coord[(0, 0)])
        view._on_tree_context_menu(rect_l1.center())
        act_move = next(a for a in captured_menus[-1].actions() if a.text() == "Move Line to Playhead")
        assert act_move.isEnabled()
        act_move.trigger()

        ln0 = proj.pages[0].lines[0]
        assert ln0.first_syl_start == 3000
        assert ln0.last_syl_end == 3200
        assert ln0.display_start == 2950
        assert ln0.display_end == 3250
        assert len(proj.pages[0].lines) == 3  # stays in its original page/slot
        assert mutated[-1].startswith("Move ")

        # 2. Blank spacer -> Move Line to Playhead is disabled
        rect_blank = view._line_tree.visualItemRect(view._item_by_coord[(0, 1)])
        view._on_tree_context_menu(rect_blank.center())
        act_blank_move = next(a for a in captured_menus[-1].actions() if a.text() == "Move Line to Playhead")
        assert not act_blank_move.isEnabled()

        # 3. Multi-selected lines (including a blank spacer) -> Move 2 Lines to Playhead
        view.canvas.playhead_cs = 6000.0
        _select_tree_lines(view, [(0, 1), (0, 2), (1, 0)])
        rect_l2 = view._line_tree.visualItemRect(view._item_by_coord[(0, 2)])
        view._on_tree_context_menu(rect_l2.center())
        act_multi = next(a for a in captured_menus[-1].actions() if a.text() == "Move 2 Lines to Playhead")
        assert act_multi.isEnabled()
        act_multi.trigger()

        assert proj.pages[0].lines[2].first_syl_start == 6000
        assert proj.pages[0].lines[2].last_syl_end == 6200
        assert proj.pages[1].lines[0].first_syl_start == 6600  # preserved 600 cs offset from 900 -> 1500
        assert proj.pages[1].lines[0].last_syl_end == 6800

        # 4. Page header -> Move Page 2 to Playhead
        view.canvas.playhead_cs = 8000.0
        rect_p2 = view._line_tree.visualItemRect(view._page_item_by_idx[1])
        view._on_tree_context_menu(rect_p2.center())
        act_page = next(a for a in captured_menus[-1].actions() if a.text() == "Move Page 2 to Playhead")
        assert act_page.isEnabled()
        act_page.trigger()

        # Earlier timed line on Page 2 was P2L2 (1800) vs P2L1 (now 6600) -> min is 1800, shifted to 8000 (delta +6200)
        assert proj.pages[1].lines[1].first_syl_start == 8000
        assert proj.pages[1].lines[0].first_syl_start == 12800
    finally:
        view.close()


def test_context_menu_snap_after_previous_line_skips_spacers_and_crosses_pages(monkeypatch):
    app = _app()
    from PySide6.QtWidgets import QMenu
    import kbp_editor.ui.wiping_view as wiping_view_mod
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = _make_project([
        [("A", "P1L1", 500, 750), ("A", "", 0, 0)],
        [("B", "P2L1", 2000, 2250), ("C", "P2L2", 2600, 2800)],
    ])
    view = LyricsWipingView(AudioEngine())
    try:
        view.set_project(proj)
        view.resize(900, 600)
        view.show()
        app.processEvents()

        captured_menus: List[QMenu] = []

        class _FakeMenu(QMenu):
            def exec(self, *args, **kwargs):
                captured_menus.append(self)
                return None

        monkeypatch.setattr(wiping_view_mod, "QMenu", _FakeMenu)

        # Page 1 Line 1 has no previous timed line -> disabled
        rect_p1 = view._line_tree.visualItemRect(view._item_by_coord[(0, 0)])
        view._on_tree_context_menu(rect_p1.center())
        act_first = next(a for a in captured_menus[-1].actions() if a.text() == "Snap Line After Previous Line")
        assert not act_first.isEnabled()

        # Page 2 Line 1 snaps after Page 1 Line 1 (skipping blank spacer at (0, 1))
        rect_p2 = view._line_tree.visualItemRect(view._item_by_coord[(1, 0)])
        view._on_tree_context_menu(rect_p2.center())
        act_snap = next(a for a in captured_menus[-1].actions() if a.text() == "Snap Line After Previous Line")
        assert act_snap.isEnabled()
        act_snap.trigger()

        assert proj.pages[1].lines[0].first_syl_start == 750
        assert proj.pages[1].lines[0].last_syl_end == 1000
    finally:
        view.close()


def test_timeline_edge_autoscroll_during_drag():
    app = _app()
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtCore import QEvent
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = _make_project([
        [("A", "DragMe", 200, 350), ("A", "SongEnd", 5000, 5200)],
    ])
    view = LyricsWipingView(AudioEngine())
    try:
        view.set_project(proj)
        view.resize(900, 600)
        view.show()
        app.processEvents()

        canvas = view.canvas
        canvas.repaint()
        mutated: List[str] = []
        view.project_mutated.connect(mutated.append)

        # Find the rendered line header rect for (0, 0)
        hdr_rect = next(r for r, p, l in canvas._rendered_line_headers if p == 0 and l == 0)
        start_pos = hdr_rect.center()

        press_ev = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            start_pos,
            canvas.mapToGlobal(start_pos.toPoint()),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        canvas.mousePressEvent(press_ev)
        assert canvas._drag_mode == "group_move"
        assert not canvas._edge_scroll_timer.isActive()

        # Move pointer past the right edge -> timer activates
        right_edge_pos = QPointF(float(canvas.width()) + 20.0, start_pos.y())
        move_ev = QMouseEvent(
            QEvent.Type.MouseMove,
            right_edge_pos,
            canvas.mapToGlobal(right_edge_pos.toPoint()),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        canvas.mouseMoveEvent(move_ev)
        assert canvas._edge_scroll_timer.isActive()
        scroll_before = canvas.scroll_x_cs
        syl_before = proj.pages[0].lines[0].first_syl_start

        # Simulate auto-scroll ticks; viewport scrolls right AND line shifts along with it
        canvas._on_edge_scroll_tick(dt_override=0.05)
        canvas._on_edge_scroll_tick(dt_override=0.05)
        assert canvas.scroll_x_cs > scroll_before
        assert proj.pages[0].lines[0].first_syl_start > syl_before

        # Moving back to the middle of the canvas stops the auto-scroll timer
        mid_pos = QPointF(canvas.width() * 0.5, start_pos.y())
        mid_ev = QMouseEvent(
            QEvent.Type.MouseMove,
            mid_pos,
            canvas.mapToGlobal(mid_pos.toPoint()),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        canvas.mouseMoveEvent(mid_ev)
        assert not canvas._edge_scroll_timer.isActive()

        # Moving to the left edge scrolls back left toward 0
        scroll_mid = canvas.scroll_x_cs
        syl_mid = proj.pages[0].lines[0].first_syl_start
        left_pos = QPointF(4.0, start_pos.y())
        left_ev = QMouseEvent(
            QEvent.Type.MouseMove,
            left_pos,
            canvas.mapToGlobal(left_pos.toPoint()),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        canvas.mouseMoveEvent(left_ev)
        assert canvas._edge_scroll_timer.isActive()
        canvas._on_edge_scroll_tick(dt_override=0.05)
        assert canvas.scroll_x_cs < scroll_mid
        assert proj.pages[0].lines[0].first_syl_start < syl_mid

        # Mouse release stops timer and records mutation
        rel_ev = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            left_pos,
            canvas.mapToGlobal(left_pos.toPoint()),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        canvas.mouseReleaseEvent(rel_ev)
        assert not canvas._edge_scroll_timer.isActive()
        assert canvas._drag_mode is None
        assert mutated and mutated[-1].startswith("Slide Line")
    finally:
        view.close()
