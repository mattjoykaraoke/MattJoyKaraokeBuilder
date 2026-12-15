from __future__ import annotations

import os
from typing import List, Tuple

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _make_multi_page_project(pages_spec: List[List[Tuple[str, str]]]):
    from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES

    header = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    pages: List[Page] = []
    cur = 500
    for page_lines in pages_spec:
        lines: List[Line] = []
        for style, text in page_lines:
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
                lines.append(
                    Line(
                        align="C",
                        style=style,
                        display_start=cur - 50,
                        display_end=cur + 150,
                        syllables=[
                            Syllable(text=f"{text} ", start=cur, end=cur + 50),
                            Syllable(text="end", start=cur + 50, end=cur + 100),
                        ],
                    )
                )
                cur += 120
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


def test_tree_uses_extended_selection_mode():
    _app()
    from PySide6.QtWidgets import QAbstractItemView
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    view = LyricsWipingView(AudioEngine())
    try:
        assert view._line_tree.selectionMode() == QAbstractItemView.SelectionMode.ExtendedSelection
    finally:
        view.close()


def test_multiselect_across_pages_highlights_canvas_and_syncs_style_combo():
    _app()
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = _make_multi_page_project([
        [("A", "Page1 Line1"), ("B", "Page1 Line2")],
        [("A", "Page2 Line1"), ("C", "Page2 Line2")],
    ])
    view = LyricsWipingView(AudioEngine())
    try:
        view.set_project(proj)

        # Select two lines with the same style ("A") across pages
        _select_tree_lines(view, [(0, 0), (1, 0)])
        assert view.canvas.selected_syls == {(0, 0, 0), (0, 0, 1), (1, 0, 0), (1, 0, 1)}
        assert view._style_combo.currentData() == "A"

        # Select lines with differing styles -> Mixed (-1)
        _select_tree_lines(view, [(0, 0), (0, 1), (1, 1)])
        assert view.canvas.selected_syls == {
            (0, 0, 0), (0, 0, 1),
            (0, 1, 0), (0, 1, 1),
            (1, 1, 0), (1, 1, 1),
        }
        assert view._style_combo.currentIndex() == -1
        assert view._style_combo.placeholderText() == "Mixed"
    finally:
        view.close()


def test_assign_style_via_combo_updates_all_selected_lines_and_preserves_selection():
    _app()
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = _make_multi_page_project([
        [("A", "Line1"), ("B", "Line2"), ("A", "")],
        [("C", "Line4"), ("A", "Line5")],
    ])
    view = LyricsWipingView(AudioEngine())
    try:
        view.set_project(proj)
        emitted: List[str] = []
        view.project_mutated.connect(emitted.append)

        # Select (0, 0)[A], (0, 1)[B], spacer (0, 2)[A], and (1, 0)[C]
        _select_tree_lines(view, [(0, 0), (0, 1), (0, 2), (1, 0)])
        idx_b = view._style_combo.findData("B")
        assert idx_b >= 0

        # Activating Style [B] (even though (0, 1) is already B) applies to all non-spacer lines
        view._style_combo.activated.emit(idx_b)

        assert proj.pages[0].lines[0].style == "B"
        assert proj.pages[0].lines[1].style == "B"
        assert proj.pages[0].lines[2].style == "A"  # blank spacer skipped
        assert proj.pages[1].lines[0].style == "B"
        assert proj.pages[1].lines[1].style == "A"  # unselected untouched
        assert emitted == ["Set 3 Lines to Style [B]"]

        # Simulate MainWindow._on_project_mutated calling set_project(..., preserve_view=True)
        view.set_project(proj, preserve_view=True)
        assert view._selected_tree_line_coords() == [(0, 0), (0, 1), (0, 2), (1, 0)]
        assert view._style_combo.currentData() == "B"
    finally:
        view.close()


def test_fixed_btn_toggled_updates_all_selected_non_spacer_lines():
    _app()
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = _make_multi_page_project([
        [("A", "Line1"), ("B", "Line2"), ("A", "")],
        [("C", "Line4")],
    ])
    view = LyricsWipingView(AudioEngine())
    try:
        view.set_project(proj)
        emitted: List[str] = []
        view.project_mutated.connect(emitted.append)

        _select_tree_lines(view, [(0, 0), (0, 1), (0, 2)])
        view._fixed_btn.click()

        assert proj.pages[0].lines[0].style == "a"
        assert proj.pages[0].lines[1].style == "b"
        assert proj.pages[0].lines[2].style == "A"  # blank spacer untouched
        assert proj.pages[1].lines[0].style == "C"  # unselected untouched
        assert emitted == ["Fixed Text ON (2 lines)"]
        assert view._fixed_btn.isChecked() is True
    finally:
        view.close()


def test_tree_context_menu_preserves_multiselect_or_collapses_on_unselected(monkeypatch):
    app = _app()
    from PySide6.QtWidgets import QMenu
    import kbp_editor.ui.wiping_view as wiping_view_mod
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = _make_multi_page_project([
        [("A", "Line1"), ("B", "Line2"), ("C", "Line3")],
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

        # 1. Right-click on one of the multi-selected items preserves selection & offers multi-line style menu
        _select_tree_lines(view, [(0, 0), (0, 1)])
        rect_0 = view._line_tree.visualItemRect(view._item_by_coord[(0, 0)])
        assert not rect_0.isEmpty()
        view._on_tree_context_menu(rect_0.center())

        assert view._selected_tree_line_coords() == [(0, 0), (0, 1)]
        menu_multi = captured_menus[-1]
        style_sub = next(
            act.menu() for act in menu_multi.actions() if act.menu() is not None and "Set Line Style" in act.text()
        )
        assert style_sub.title() == "Set Line Style (2 Lines)"
        act_c = next(act for act in style_sub.actions() if "[C]" in act.text())
        act_c.trigger()
        assert proj.pages[0].lines[0].style == "C"
        assert proj.pages[0].lines[1].style == "C"
        assert proj.pages[0].lines[2].style == "C"

        # 2. Right-click on an unselected item collapses selection to that item and shows single-line menu
        _select_tree_lines(view, [(0, 0), (0, 1)])
        rect_2 = view._line_tree.visualItemRect(view._item_by_coord[(0, 2)])
        assert not rect_2.isEmpty()
        view._on_tree_context_menu(rect_2.center())

        assert view._selected_tree_line_coords() == [(0, 2)]
        menu_single = captured_menus[-1]
        top_labels = [act.text() for act in menu_single.actions() if not act.isSeparator()]
        assert "Delete Line" in top_labels
        style_sub_single = next(
            act.menu() for act in menu_single.actions() if act.menu() is not None and "Set Line Style" in act.text()
        )
        assert style_sub_single.title() == "Set Line Style"
    finally:
        view.close()


def test_collapsing_from_multiselect_to_single_line_clears_other_canvas_syllables():
    _app()
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = _make_multi_page_project([
        [("A", "Line1"), ("B", "Line2"), ("A", "Line3")],
    ])
    view = LyricsWipingView(AudioEngine())
    try:
        view.set_project(proj)

        _select_tree_lines(view, [(0, 0), (0, 1)])
        assert view.canvas.selected_syls == {(0, 0, 0), (0, 0, 1), (0, 1, 0), (0, 1, 1)}

        # Collapse back to single line (0, 2)
        _select_tree_lines(view, [(0, 2)])
        assert view.canvas.page_idx == 0
        assert view.canvas.line_idx == 2
        assert view.canvas.selected_syls == {(0, 2, 0)}

        idx_c = view._style_combo.findData("C")
        view._style_combo.activated.emit(idx_c)
        assert proj.pages[0].lines[0].style == "A"
        assert proj.pages[0].lines[1].style == "B"
        assert proj.pages[0].lines[2].style == "C"
    finally:
        view.close()

