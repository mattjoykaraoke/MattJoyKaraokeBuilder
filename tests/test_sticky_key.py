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


def _make_touching_project():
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
                            Syllable(text="Hel", start=100, end=200),
                            Syllable(text="lo", start=200, end=300),
                        ],
                    ),
                    Line(
                        align="C",
                        style="A",
                        display_start=620,
                        display_end=900,
                        syllables=[
                            Syllable(text="World", start=650, end=750),
                        ],
                    ),
                ]
            )
        ],
    )


def _make_view(sticky_default: bool = True):
    from kbp_editor.audio import AudioEngine
    from kbp_editor.ui.wiping_view import LyricsWipingView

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
    view.set_project(_make_touching_project())
    view.resize(960, 520)
    view.show()
    _app().processEvents()
    return view, mem


def _send_s(target, press: bool, *, mods=None, auto_repeat: bool = False) -> bool:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication

    etype = QEvent.Type.KeyPress if press else QEvent.Type.KeyRelease
    ev = QKeyEvent(
        etype,
        Qt.Key.Key_S,
        mods if mods is not None else Qt.KeyboardModifier.NoModifier,
        "s",
        auto_repeat,
    )
    QApplication.sendEvent(target, ev)
    return ev.isAccepted()


def test_quick_tap_s_toggles_and_persists(monkeypatch):
    import kbp_editor.ui.wiping_view as wv

    _app()
    clock = [100.0]
    monkeypatch.setattr(wv.time, "monotonic", lambda: clock[0])

    view, mem = _make_view(sticky_default=True)
    try:
        assert view._sticky_cb.isChecked() is True
        assert view.canvas.sticky_borders is True

        # Tap 1: ON -> OFF (80 ms < 250 ms)
        _send_s(view.canvas, True)
        assert view._sticky_cb.isChecked() is False
        assert view.canvas.sticky_borders is False

        clock[0] += 0.08
        _send_s(view.canvas, False)
        assert view._sticky_cb.isChecked() is False
        assert view.canvas.sticky_borders is False
        assert mem.value("wiping_sticky_borders", type=bool) is False

        # Tap 2: OFF -> ON
        clock[0] += 0.50
        _send_s(view.canvas, True)
        clock[0] += 0.06
        _send_s(view.canvas, False)
        assert view._sticky_cb.isChecked() is True
        assert view.canvas.sticky_borders is True
        assert mem.value("wiping_sticky_borders", type=bool) is True
    finally:
        view.close()


def test_hold_s_by_duration_acts_as_deadman_switch(monkeypatch):
    import kbp_editor.ui.wiping_view as wv

    _app()
    clock = [200.0]
    monkeypatch.setattr(wv.time, "monotonic", lambda: clock[0])

    # Starting ON: hold inverts to OFF, release after >= 250 ms reverts to ON without overwriting QSettings
    view, mem = _make_view(sticky_default=True)
    try:
        _send_s(view.canvas, True)
        assert view._sticky_cb.isChecked() is False
        assert view.canvas.sticky_borders is False

        # Auto-repeat keyPress/keyRelease should be ignored cleanly
        _send_s(view.canvas, True, auto_repeat=True)
        assert view._sticky_cb.isChecked() is False
        _send_s(view.canvas, False, auto_repeat=True)
        assert view._sticky_cb.isChecked() is False

        clock[0] += (wv.STICKY_HOLD_THRESHOLD_MS + 40) / 1000.0
        _send_s(view.canvas, False)
        assert view._sticky_cb.isChecked() is True
        assert view.canvas.sticky_borders is True
        assert mem.value("wiping_sticky_borders", type=bool) is True
    finally:
        view.close()

    # Starting OFF: hold inverts to ON, release after >= 250 ms reverts to OFF
    view2, mem2 = _make_view(sticky_default=False)
    try:
        _send_s(view2.canvas, True)
        assert view2._sticky_cb.isChecked() is True
        assert view2.canvas.sticky_borders is True

        clock[0] += (wv.STICKY_HOLD_THRESHOLD_MS + 50) / 1000.0
        _send_s(view2.canvas, False)
        assert view2._sticky_cb.isChecked() is False
        assert view2.canvas.sticky_borders is False
        assert mem2.value("wiping_sticky_borders", type=bool) is False
    finally:
        view2.close()


def test_short_hold_with_drag_or_nudge_still_reverts(monkeypatch):
    import kbp_editor.ui.wiping_view as wv

    _app()
    clock = [300.0]
    monkeypatch.setattr(wv.time, "monotonic", lambda: clock[0])

    view, mem = _make_view(sticky_default=True)
    try:
        # Press S, drag/nudge happens, release after only 80 ms -> must revert to ON
        _send_s(view.canvas, True)
        assert view.canvas.sticky_borders is False

        view.canvas.timing_drag_activity.emit()
        clock[0] += 0.08
        _send_s(view.canvas, False)
        assert view._sticky_cb.isChecked() is True
        assert view.canvas.sticky_borders is True
        assert mem.value("wiping_sticky_borders", type=bool) is True

        # Press S, nudge word border in Word Adjust Mode, release after 50 ms -> must revert to ON
        view.enter_word_adjust_mode()
        _send_s(view.canvas, True)
        assert view.canvas.sticky_borders is False
        view._nudge_current_word("right", -10)
        clock[0] += 0.05
        _send_s(view.canvas, False)
        assert view._sticky_cb.isChecked() is True
        assert view.canvas.sticky_borders is True
        # Because Sticky Borders was temporarily OFF during the nudge, neighbor "lo" stayed at start=200
        syl_lo = view.project.pages[0].lines[0].syllables[1]
        assert syl_lo.start == 200
    finally:
        view.close()


def test_mid_drag_s_detaches_sticky_neighbor_and_restores_on_release(monkeypatch):
    import kbp_editor.ui.wiping_view as wv
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    _app()
    clock = [400.0]
    monkeypatch.setattr(wv.time, "monotonic", lambda: clock[0])

    view, _ = _make_view(sticky_default=True)
    try:
        view.canvas.repaint()
        _app().processEvents()

        # Find the shared border between syllable 0 ("Hel", 100..200) and syllable 1 ("lo", 200..300)
        rect_hel = next(r for r, p, l, s in view.canvas._rendered_syls if (p, l, s) == (0, 0, 0))
        border_pt = QPointF(rect_hel.right() - 1.0, rect_hel.center().y())

        # Start dragging right edge of "Hel" with Sticky Borders ON -> neighbor 1 is attached
        press_ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            border_pt,
            view.canvas.mapToGlobal(border_pt.toPoint()),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(view.canvas, press_ev)
        assert view.canvas._drag_mode == "right"
        assert view.canvas._drag_sticky_neighbor == 1

        # Press S mid-drag -> Sticky Borders inverts OFF and detaches neighbor
        _send_s(view.canvas, True)
        assert view.canvas.sticky_borders is False
        assert view.canvas._drag_sticky_neighbor is None

        # Drag left by 24 px (~10 cs): "Hel" shrinks, "lo" stays at 200
        move_pt = QPointF(border_pt.x() - 24.0, border_pt.y())
        move_ev = QMouseEvent(
            QMouseEvent.Type.MouseMove,
            move_pt,
            view.canvas.mapToGlobal(move_pt.toPoint()),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(view.canvas, move_ev)

        syl_hel, syl_lo = view.project.pages[0].lines[0].syllables
        assert syl_hel.end < 200
        assert syl_lo.start == 200

        rel_ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            move_pt,
            view.canvas.mapToGlobal(move_pt.toPoint()),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(view.canvas, rel_ev)

        # Release S -> reverts back to Sticky Borders ON
        clock[0] += 0.08
        _send_s(view.canvas, False)
        assert view._sticky_cb.isChecked() is True
        assert view.canvas.sticky_borders is True
    finally:
        view.close()


def test_modifiers_text_inputs_tree_and_focus_loss_guards(monkeypatch):
    import kbp_editor.ui.wiping_view as wv
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtWidgets import QApplication, QLineEdit

    _app()
    clock = [500.0]
    monkeypatch.setattr(wv.time, "monotonic", lambda: clock[0])

    view, _ = _make_view(sticky_default=True)
    edit = QLineEdit(view)
    edit.show()
    try:
        # 1. Ctrl+S is NOT intercepted
        accepted = _send_s(view.canvas, True, mods=Qt.KeyboardModifier.ControlModifier)
        assert accepted is False
        assert view._sticky_cb.isChecked() is True

        # 2. Focused QLineEdit receives 's' normally instead of toggling Sticky Borders
        edit.setFocus()
        _app().processEvents()
        _send_s(edit, True)
        assert edit.text() == "s"
        assert view._sticky_cb.isChecked() is True

        # 3. Focused _line_tree DOES intercept S and does not move tree selection
        view._line_tree.setFocus()
        view.set_selection(0, 0, center=False)
        _app().processEvents()
        accepted_tree = _send_s(view._line_tree, True)
        assert accepted_tree is True
        assert view._sticky_cb.isChecked() is False
        assert view.canvas.line_idx == 0

        # 4. WindowDeactivate cancels active hold back to origin
        QApplication.sendEvent(view.window(), QEvent(QEvent.Type.WindowDeactivate))
        assert view._sticky_key_held is False
        assert view._sticky_cb.isChecked() is True
        assert view.canvas.sticky_borders is True

        # 5. hideEvent cancels active hold back to origin
        _send_s(view.canvas, True)
        assert view._sticky_cb.isChecked() is False
        view.hide()
        assert view._sticky_key_held is False
        assert view._sticky_cb.isChecked() is True
        assert view.canvas.sticky_borders is True
    finally:
        view.close()
