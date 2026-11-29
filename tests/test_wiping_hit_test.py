from __future__ import annotations

from types import SimpleNamespace
from PySide6.QtCore import QPointF, QRectF, Qt

from kbp_editor.ui.wiping_view import HANDLE_PX, RULER_H, WORD_DOUBLE_CLICK_MS, _WipingTimelineCanvas


def _make_canvas(rects, *, selected_syls=None, primary=(0, 0, -1)):
    p_idx, l_idx, s_idx = primary
    return SimpleNamespace(
        _rendered_page_badges=[],
        _rendered_line_headers=[],
        _rendered_syls=rects,
        selected_syls=set(selected_syls or ()),
        page_idx=p_idx,
        line_idx=l_idx,
        selected_syl=s_idx,
    )


def _hit(canvas, x: float, y: float):
    return _WipingTimelineCanvas._hit_test(canvas, x, y)


def test_selected_left_word_takes_shared_handle_priority():
    y = float(RULER_H + 50)
    loud = (QRectF(100.0, y - 20.0, 100.0, 40.0), 0, 2, 5)   # 100..200
    my = (QRectF(200.0, y - 20.0, 60.0, 40.0), 0, 3, 0)      # 200..260

    canvas = _make_canvas(
        [loud, my],
        selected_syls={(0, 2, 5)},
        primary=(0, 2, 5),
    )

    # Exact shared border, slightly left, and slightly right (within HANDLE_PX)
    assert _hit(canvas, 200.0, y) == ("right", 0, 2, 5)
    assert _hit(canvas, 200.0 - 3.0, y) == ("right", 0, 2, 5)
    assert _hit(canvas, 200.0 + 3.0, y) == ("right", 0, 2, 5)

    # Clicking clearly inside the second word's body still hits "move" on the second word
    assert _hit(canvas, 200.0 + HANDLE_PX + 5.0, y) == ("move", 0, 3, 0)


def test_selected_right_word_takes_shared_handle_priority():
    y = float(RULER_H + 50)
    loud = (QRectF(100.0, y - 20.0, 100.0, 40.0), 0, 2, 5)
    my = (QRectF(200.0, y - 20.0, 60.0, 40.0), 0, 3, 0)

    canvas = _make_canvas(
        [loud, my],
        selected_syls={(0, 3, 0)},
        primary=(0, 3, 0),
    )

    assert _hit(canvas, 200.0, y) == ("left", 0, 3, 0)
    assert _hit(canvas, 200.0 - 3.0, y) == ("left", 0, 3, 0)
    assert _hit(canvas, 200.0 + 3.0, y) == ("left", 0, 3, 0)


def test_unselected_shared_border_prefers_cursor_side():
    y = float(RULER_H + 50)
    loud = (QRectF(100.0, y - 20.0, 100.0, 40.0), 0, 2, 5)
    my = (QRectF(200.0, y - 20.0, 60.0, 40.0), 0, 3, 0)

    canvas = _make_canvas([loud, my], selected_syls=set(), primary=(0, 0, -1))

    assert _hit(canvas, 197.0, y) == ("right", 0, 2, 5)
    assert _hit(canvas, 203.0, y) == ("left", 0, 3, 0)


def test_multi_selection_primary_breaks_shared_handle_tie():
    y = float(RULER_H + 50)
    loud = (QRectF(100.0, y - 20.0, 100.0, 40.0), 0, 2, 5)
    my = (QRectF(200.0, y - 20.0, 60.0, 40.0), 0, 3, 0)

    canvas = _make_canvas(
        [loud, my],
        selected_syls={(0, 2, 5), (0, 3, 0)},
        primary=(0, 2, 5),
    )

    assert _hit(canvas, 200.0, y) == ("right", 0, 2, 5)


def test_narrow_syllable_picks_closer_edge():
    y = float(RULER_H + 50)
    narrow = (QRectF(100.0, y - 20.0, 10.0, 40.0), 0, 0, 0)  # width 10 <= 2 * HANDLE_PX

    canvas = _make_canvas([narrow], selected_syls={(0, 0, 0)}, primary=(0, 0, 0))

    assert _hit(canvas, 102.0, y) == ("left", 0, 0, 0)
    assert _hit(canvas, 108.0, y) == ("right", 0, 0, 0)


def test_word_double_click_respects_lower_ms_threshold(monkeypatch):
    import kbp_editor.ui.wiping_view as wv

    y = float(RULER_H + 50)
    word_rect = (QRectF(100.0, y - 20.0, 100.0, 40.0), 0, 0, 0)
    events = {"edit": 0, "press": 0, "accepted": 0}

    canvas = _make_canvas([word_rect], selected_syls={(0, 0, 0)}, primary=(0, 0, 0))
    canvas._last_left_press_time = 10.0
    canvas._last_left_press_coord = (0, 0, 0)
    canvas._last_left_dragged = False
    canvas._hit_test = lambda x, yy: _WipingTimelineCanvas._hit_test(canvas, x, yy)
    canvas.select_single = lambda p, l, s: None
    canvas.line_clicked = SimpleNamespace(emit=lambda p, l: None)
    canvas.edit_syllable_requested = SimpleNamespace(emit=lambda: events.__setitem__("edit", events["edit"] + 1))
    canvas.mousePressEvent = lambda ev: events.__setitem__("press", events["press"] + 1)

    ev = SimpleNamespace(
        button=lambda: Qt.MouseButton.LeftButton,
        position=lambda: QPointF(150.0, y),
        accept=lambda: events.__setitem__("accepted", events["accepted"] + 1),
    )

    # Slow second click (> WORD_DOUBLE_CLICK_MS) -> falls back to normal single press, does NOT open editor
    monkeypatch.setattr(wv.time, "monotonic", lambda: 10.0 + (WORD_DOUBLE_CLICK_MS + 50) / 1000.0)
    _WipingTimelineCanvas.mouseDoubleClickEvent(canvas, ev)
    assert events["edit"] == 0
    assert events["press"] == 1

    # Fast second click (<= WORD_DOUBLE_CLICK_MS) -> opens word editor
    canvas._last_left_press_time = 20.0
    canvas._last_left_press_coord = (0, 0, 0)
    canvas._last_left_dragged = False
    monkeypatch.setattr(wv.time, "monotonic", lambda: 20.0 + (WORD_DOUBLE_CLICK_MS - 40) / 1000.0)
    _WipingTimelineCanvas.mouseDoubleClickEvent(canvas, ev)
    assert events["edit"] == 1
    assert events["press"] == 1

    # Fast click after a drag -> does NOT open word editor
    canvas._last_left_press_time = 30.0
    canvas._last_left_press_coord = (0, 0, 0)
    canvas._last_left_dragged = True
    monkeypatch.setattr(wv.time, "monotonic", lambda: 30.0 + 0.10)
    _WipingTimelineCanvas.mouseDoubleClickEvent(canvas, ev)
    assert events["edit"] == 1
    assert events["press"] == 2
