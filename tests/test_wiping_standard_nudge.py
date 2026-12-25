from __future__ import annotations

import os
from typing import Dict

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


class _MemorySettings:
    def __init__(self, initial: Dict[str, object] | None = None) -> None:
        self._data: Dict[str, object] = dict(initial or {})

    def value(self, key: str, default=None, type=None):
        val = self._data.get(key, default)
        if type is not None and val is not None:
            return type(val)
        return val

    def setValue(self, key: str, val) -> None:
        self._data[key] = val

    def sync(self) -> None:
        pass


def _make_project():
    from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES

    return KbpProject(
        header=KbpHeader.parse(DEFAULT_KBP_HEADER_LINES),
        pages=[
            Page(
                lines=[
                    Line(
                        align="C",
                        style="A",
                        display_start=50,
                        display_end=600,
                        syllables=[
                            Syllable(text="Hel", start=100, end=150),
                            Syllable(text="lo ", start=155, end=200),
                            Syllable(text="world", start=205, end=260),
                        ],
                    ),
                    Line(
                        align="C",
                        style="A",
                        display_start=620,
                        display_end=900,
                        syllables=[
                            Syllable(text="Next", start=650, end=750),
                        ],
                    ),
                ]
            )
        ],
    )


def _make_view(sticky_default: bool = True):
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

    _app()
    view = LyricsWipingView(AudioEngine())
    mem = _MemorySettings(
        {
            "wiping_sticky_borders": sticky_default,
            "wiping_follow_playhead": True,
            "wiping_snap_to_playhead": True,
        }
    )
    view._settings = mem
    view._sticky_cb.blockSignals(True)
    view._sticky_cb.setChecked(sticky_default)
    view._sticky_cb.blockSignals(False)
    view.canvas.set_sticky_borders(sticky_default)
    view.set_project(_make_project())
    view.resize(960, 520)
    view.show()
    _app().processEvents()
    return view, mem


def _send_key(target, key, text: str = "", *, mods=None, auto_repeat: bool = False, press: bool = True):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication

    etype = QEvent.Type.KeyPress if press else QEvent.Type.KeyRelease
    ev = QKeyEvent(
        etype,
        key,
        mods if mods is not None else Qt.KeyboardModifier.NoModifier,
        text,
        auto_repeat,
    )
    QApplication.sendEvent(target, ev)
    _app().processEvents()
    return ev.isAccepted()


def test_standard_view_q_w_left_right_and_shift_nudge():
    from PySide6.QtCore import Qt

    view, _ = _make_view(sticky_default=True)
    try:
        assert not view.is_word_adjust_mode
        view.canvas.select_single(0, 0, 1)  # "lo " 155..200
        view.canvas.setFocus()
        _app().processEvents()
        ln = view.project.pages[0].lines[0]

        # Q nudges start -1 cs
        assert _send_key(view.canvas, Qt.Key.Key_Q, "q")
        assert ln.syllables[1].start == 154
        assert ln.syllables[1].end == 200

        # W nudges start +1 cs
        assert _send_key(view.canvas, Qt.Key.Key_W, "w")
        assert ln.syllables[1].start == 155

        # Left nudges end -1 cs
        assert _send_key(view.canvas, Qt.Key.Key_Left)
        assert ln.syllables[1].end == 199

        # Right nudges end +1 cs
        assert _send_key(view.canvas, Qt.Key.Key_Right)
        assert ln.syllables[1].end == 200

        # Shift+Q / Shift+W / Shift+Left / Shift+Right nudge ±5 cs
        assert _send_key(view.canvas, Qt.Key.Key_Q, "Q", mods=Qt.KeyboardModifier.ShiftModifier)
        assert ln.syllables[1].start == 150
        assert ln.syllables[0].end == 150

        assert _send_key(view.canvas, Qt.Key.Key_W, "W", mods=Qt.KeyboardModifier.ShiftModifier)
        assert ln.syllables[1].start == 155
        # Within tolerance 2 cs when starting at 150->150, moving away stretches neighbor
        assert ln.syllables[0].end == 155

        assert _send_key(view.canvas, Qt.Key.Key_Right, mods=Qt.KeyboardModifier.ShiftModifier)
        assert ln.syllables[1].end == 205
        assert ln.syllables[2].start == 205

        assert _send_key(view.canvas, Qt.Key.Key_Left, mods=Qt.KeyboardModifier.ShiftModifier)
        assert ln.syllables[1].end == 200
        assert ln.syllables[2].start == 200
    finally:
        view.close()


def test_standard_view_nudge_requires_single_syllable():
    from PySide6.QtCore import Qt

    view, _ = _make_view(sticky_default=True)
    try:
        ln = view.project.pages[0].lines[0]
        view.canvas.setFocus()

        # 0 syllables selected
        view.canvas.clear_selection()
        _app().processEvents()
        _send_key(view.canvas, Qt.Key.Key_Q, "q")
        _send_key(view.canvas, Qt.Key.Key_Right)
        assert (ln.syllables[1].start, ln.syllables[1].end) == (155, 200)

        # Whole line selected (3 syllables)
        view.canvas.select_whole_line(0, 0)
        _app().processEvents()
        _send_key(view.canvas, Qt.Key.Key_Q, "q")
        _send_key(view.canvas, Qt.Key.Key_Right)
        assert (ln.syllables[0].start, ln.syllables[0].end) == (100, 150)
        assert (ln.syllables[1].start, ln.syllables[1].end) == (155, 200)
        assert (ln.syllables[2].start, ln.syllables[2].end) == (205, 260)

        # Whole page selected
        view.canvas.select_whole_page(0)
        _app().processEvents()
        _send_key(view.canvas, Qt.Key.Key_W, "w")
        _send_key(view.canvas, Qt.Key.Key_Left)
        assert (ln.syllables[0].start, ln.syllables[0].end) == (100, 150)
        assert (ln.syllables[2].start, ln.syllables[2].end) == (205, 260)

        # 2 syllables multi-selected
        view.canvas.selected_syls = {(0, 0, 0), (0, 0, 1)}
        _app().processEvents()
        _send_key(view.canvas, Qt.Key.Key_Q, "q")
        _send_key(view.canvas, Qt.Key.Key_Right)
        assert (ln.syllables[0].start, ln.syllables[0].end) == (100, 150)
        assert (ln.syllables[1].start, ln.syllables[1].end) == (155, 200)
    finally:
        view.close()


def test_standard_view_focus_and_input_exclusions():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLineEdit

    view, _ = _make_view(sticky_default=True)
    edit = QLineEdit(view)
    edit.show()
    try:
        ln = view.project.pages[0].lines[0]
        view.canvas.select_single(0, 0, 1)  # "lo " 155..200

        # Focus on _line_tree: nudges ONCE (no double firing) and does NOT steal focus
        view._line_tree.setFocus()
        _app().processEvents()
        assert _send_key(view._line_tree, Qt.Key.Key_Q, "q")
        assert ln.syllables[1].start == 154
        assert view._line_tree.hasFocus()

        # Focus on ribbon checkbox/button: nudges ONCE
        view._sticky_cb.setFocus()
        _app().processEvents()
        assert _send_key(view._sticky_cb, Qt.Key.Key_Right)
        assert ln.syllables[1].end == 201

        # Focus on QLineEdit: does NOT hijack typing or arrows
        edit.setFocus()
        _app().processEvents()
        _send_key(edit, Qt.Key.Key_Q, "q")
        _send_key(edit, Qt.Key.Key_Right)
        assert ln.syllables[1].start == 154
        assert ln.syllables[1].end == 201
        assert edit.text() == "q"

        # Focus on QComboBox (style combo): does NOT hijack arrow keys
        view._style_combo.setFocus()
        _app().processEvents()
        _send_key(view._style_combo, Qt.Key.Key_Right)
        assert ln.syllables[1].end == 201
    finally:
        view.close()


def test_standard_view_sticky_toggle_hold_and_gap_closing(monkeypatch):
    from PySide6.QtCore import Qt
    import kbp_editor.ui.wiping_view as wv

    clock = [100.0]
    monkeypatch.setattr(wv.time, "monotonic", lambda: clock[0])

    view, _ = _make_view(sticky_default=True)
    try:
        ln = view.project.pages[0].lines[0]
        view.canvas.select_single(0, 0, 1)  # "lo " 155..200 (gaps of 5 cs on both sides)
        view.canvas.setFocus()

        # Close 5 cs gap to "Hel" (100..150) 1 cs at a time: "Hel" must stay at 150
        for expected in (154, 153, 152, 151, 150):
            _send_key(view.canvas, Qt.Key.Key_Q, "q")
            assert ln.syllables[1].start == expected
            assert ln.syllables[0].end == 150

        # Next Q pushes "Hel" end leftward
        _send_key(view.canvas, Qt.Key.Key_Q, "q")
        assert ln.syllables[1].start == 149
        assert ln.syllables[0].end == 149

        # Hold S to temporarily turn Sticky OFF, nudge W right -> "Hel" stays at 149
        _send_key(view.canvas, Qt.Key.Key_S, "s", press=True)
        assert view.canvas.sticky_borders is False
        _send_key(view.canvas, Qt.Key.Key_W, "w")
        assert ln.syllables[1].start == 150
        assert ln.syllables[0].end == 149
        clock[0] += 0.05
        _send_key(view.canvas, Qt.Key.Key_S, "s", press=False)
        assert view.canvas.sticky_borders is True

        # Word Adjust Mode still works unchanged
        view.enter_word_adjust_mode()
        assert view.is_word_adjust_mode
        _send_key(view.canvas, Qt.Key.Key_Right)
        assert ln.syllables[1].end == 201
        view.exit_word_adjust_mode()
        assert not view.is_word_adjust_mode
    finally:
        view.close()


def test_history_manager_coalescing_rules():
    from kbp_editor.history import HistoryManager

    proj = _make_project()
    hist = HistoryManager(proj)
    assert hist.count == 1

    # Repeated pushes with same coalesce_key collapse into 1 entry
    proj.pages[0].lines[0].syllables[1].start = 154
    hist.push("Nudge 'lo' Start (-1 cs)", proj, coalesce_key="nudge:0:0:1:left")
    proj.pages[0].lines[0].syllables[1].start = 153
    hist.push("Nudge 'lo' Start (-2 cs)", proj, coalesce_key="nudge:0:0:1:left")
    assert hist.count == 2
    assert hist.current_index == 1
    assert hist.undo_label == "Nudge 'lo' Start (-2 cs)"

    # mark_saved breaks coalescing (never overwrites saved snapshot)
    hist.mark_saved()
    assert not hist.is_dirty
    proj.pages[0].lines[0].syllables[1].start = 152
    hist.push("Nudge 'lo' Start (-1 cs)", proj, coalesce_key="nudge:0:0:1:left")
    assert hist.count == 3
    assert hist.is_dirty

    # undo breaks coalescing
    undone = hist.undo()
    assert undone is not None
    assert undone.pages[0].lines[0].syllables[1].start == 153
    assert not hist.is_dirty
    proj.pages[0].lines[0].syllables[1].start = 150
    hist.push("Nudge 'lo' Start (-3 cs)", proj, coalesce_key="nudge:0:0:1:left")
    assert hist.count == 3
    assert hist.current_index == 2
    assert hist.is_dirty


def test_mainwindow_undo_coalescing_end_to_end():
    from PySide6.QtCore import Qt
    from kbp_editor.ui.main_window import MainWindow

    app = _app()
    win = MainWindow()
    try:
        proj = _make_project()
        win.project = proj
        win.history.reset(proj, label="Load")
        win._bind_project_to_views(preserve_view=False)
        win._tabs.setCurrentWidget(win.wiping_view)
        win.resize(1200, 760)
        win.show()
        app.processEvents()

        win.wiping_view.canvas.select_single(0, 0, 1)  # "lo " 155..200
        win.wiping_view.canvas.setFocus()
        app.processEvents()

        start_idx = win.history.current_index

        # Hold Q (1 press + 2 auto-repeats) -> 1 undo step (-3 cs)
        _send_key(win.wiping_view.canvas, Qt.Key.Key_Q, "q")
        _send_key(win.wiping_view.canvas, Qt.Key.Key_Q, "q", auto_repeat=True)
        _send_key(win.wiping_view.canvas, Qt.Key.Key_Q, "q", auto_repeat=True)
        assert win.project.pages[0].lines[0].syllables[1].start == 152
        assert win.history.current_index == start_idx + 1
        assert "(-3 cs)" in win.history.undo_label

        # Hold Right Arrow (1 press + 2 auto-repeats) -> 2nd undo step (+3 cs)
        _send_key(win.wiping_view.canvas, Qt.Key.Key_Right)
        _send_key(win.wiping_view.canvas, Qt.Key.Key_Right, auto_repeat=True)
        _send_key(win.wiping_view.canvas, Qt.Key.Key_Right, auto_repeat=True)
        assert win.project.pages[0].lines[0].syllables[1].end == 203
        assert win.history.current_index == start_idx + 2
        assert "(+3 cs)" in win.history.undo_label

        # 1st Undo reverts Right Arrow hold completely
        win.undo()
        assert win.project.pages[0].lines[0].syllables[1].start == 152
        assert win.project.pages[0].lines[0].syllables[1].end == 200
        assert win.history.current_index == start_idx + 1

        # 2nd Undo reverts Q hold completely back to original
        win.undo()
        assert win.project.pages[0].lines[0].syllables[1].start == 155
        assert win.project.pages[0].lines[0].syllables[1].end == 200
        assert win.history.current_index == start_idx

        # Switching syllables creates a new undo entry even with same key
        win.wiping_view.canvas.select_single(0, 0, 1)
        _send_key(win.wiping_view.canvas, Qt.Key.Key_Q, "q")
        win.wiping_view.canvas.select_single(0, 0, 2)
        _send_key(win.wiping_view.canvas, Qt.Key.Key_Q, "q")
        assert win.history.current_index == start_idx + 2

        # Save (mark_saved) breaks coalescing
        win.history.mark_saved()
        assert not win.history.is_dirty
        _send_key(win.wiping_view.canvas, Qt.Key.Key_Q, "q")
        assert win.history.current_index == start_idx + 3
        assert win.history.is_dirty
    finally:
        win.tap_sync_view.mark_clean()
        win.history.mark_saved()
        win.close()
        app.processEvents()
