from __future__ import annotations

import os
from typing import List

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _make_project(lines_spec: List[tuple[str, str]]):
    from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES

    header = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    lines: List[Line] = []
    cur = 500
    for style, text in lines_spec:
        lines.append(
            Line(
                align="C",
                style=style,
                display_start=cur - 50,
                display_end=cur + 150,
                syllables=[Syllable(text=text, start=cur, end=cur + 100)],
            )
        )
        cur += 120
    return KbpProject(header=header, pages=[Page(lines=lines)])


def test_blank_ribbon_button_inserts_before_selected_line():
    _app()
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = _make_project([("A", "First line"), ("B", "Second line")])
    view = LyricsWipingView(AudioEngine())
    try:
        view.set_project(proj)
        emitted: List[str] = []
        view.project_mutated.connect(emitted.append)

        # Insert before line 1 ("Second line")
        view.set_selection(0, 1, center=False)
        view._add_blank_btn.click()

        assert len(proj.pages[0].lines) == 3
        assert proj.pages[0].lines[0].full_text == "First line"
        assert proj.pages[0].lines[1].is_spacer is True
        assert proj.pages[0].lines[2].full_text == "Second line"
        assert view._item_by_coord[(0, 1)].text(0) == "(blank spacer)"
        assert view.canvas.page_idx == 0
        assert view.canvas.line_idx == 1
        assert view.canvas.selected_syls == {(0, 1, 0)}
        assert view._fixed_btn.isEnabled() is False
        assert emitted[-1] == "Add Blank Spacer Line (P1 L2)"

        # Insert before line 0 ("First line")
        view.set_selection(0, 0, center=False)
        view._add_blank_btn.click()

        assert len(proj.pages[0].lines) == 4
        assert proj.pages[0].lines[0].is_spacer is True
        assert proj.pages[0].lines[1].full_text == "First line"
        assert proj.pages[0].lines[2].is_spacer is True
        assert proj.pages[0].lines[3].full_text == "Second line"
        assert view._item_by_coord[(0, 0)].text(0) == "(blank spacer)"
        assert view.canvas.selected_syls == {(0, 0, 0)}
        assert view._fixed_btn.isEnabled() is False
        assert emitted[-1] == "Add Blank Spacer Line (P1 L1)"
    finally:
        view.close()


def test_line_context_menu_includes_and_triggers_add_blank_line_before():
    _app()
    from PySide6.QtWidgets import QMenu
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = _make_project([("A", "First line"), ("A", "Second line")])
    view = LyricsWipingView(AudioEngine())
    try:
        view.set_project(proj)
        view.set_selection(0, 1, center=False)

        menu = QMenu(view)
        view._populate_line_menu(menu, 0, 1)
        labels = [act.text() for act in menu.actions() if not act.isSeparator()]
        add_idx = labels.index("Add Line…")
        assert labels[add_idx + 1] == "Add Blank Line Before"

        act_blank = next(act for act in menu.actions() if act.text() == "Add Blank Line Before")
        act_blank.trigger()

        assert len(proj.pages[0].lines) == 3
        assert proj.pages[0].lines[1].is_spacer is True
        assert proj.pages[0].lines[2].full_text == "Second line"
    finally:
        view.close()


def test_selecting_blank_spacer_in_tree_preserves_scroll():
    _app()
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = _make_project([("A", "First line"), ("A", "Second line")])
    view = LyricsWipingView(AudioEngine())
    try:
        view.set_project(proj)
        view.set_selection(0, 1, center=False)
        view._add_blank_line_before()

        view._line_tree.setCurrentItem(view._item_by_coord[(0, 0)])
        view.canvas.set_scroll_x_cs(420.0)
        view._line_tree.setCurrentItem(view._item_by_coord[(0, 1)])

        assert view.canvas.scroll_x_cs == 420.0
    finally:
        view.close()


def test_add_blank_line_before_without_project_is_noop():
    _app()
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    view = LyricsWipingView(AudioEngine())
    try:
        view._add_blank_line_before()
        assert view.project is None
    finally:
        view.close()
