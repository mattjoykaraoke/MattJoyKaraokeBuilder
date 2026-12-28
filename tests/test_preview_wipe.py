from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _make_wipe_project(syllables, *, outline_wipe: bool = False):
    from kbp_editor.model import (
        KbpExtendedPalette,
        KbpHeader,
        KbpProject,
        KbpStyleExtendedColors,
        Line,
        Page,
    )
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES

    header = KbpHeader.parse(DEFAULT_KBP_HEADER_LINES)
    header.extended_palette = KbpExtendedPalette(
        enabled=True,
        background_rgb=(0, 64, 64),
        styles={
            "A": KbpStyleExtendedColors(
                text_rgb=(255, 255, 255),
                outline_rgb=(0, 0, 0),
                wipe_rgb=(255, 140, 0),
                wipe_outline_rgb=(255, 0, 128),
            )
        },
    )
    header.outline_wipe_enabled = outline_wipe
    line = Line(
        align="C",
        style="A",
        display_start=18000,
        display_end=19000,
        syllables=syllables,
    )
    return KbpProject(header=header, pages=[Page(lines=[line])])


def _is_wiped_pixel(rgb: tuple[int, int, int]) -> bool:
    r, g, b = rgb
    # Matches orange wipe fill (255, 140, 0) or magenta wipe outline (255, 0, 128), even anti-aliased
    is_orange = r > 180 and g < 210 and b < 80 and (r - b) > 120
    is_magenta = r > 180 and g < 80 and b > 80 and (r - g) > 120
    return is_orange or is_magenta


def _render_canvas(proj, time_cs: float, width: int = 1280, height: int = 720):
    from PySide6.QtGui import QImage
    from kbp_editor.ui.preview_widget import PreviewCanvas

    canvas = PreviewCanvas()
    canvas.resize(width, height)
    canvas.set_show_border_guides(False)
    canvas.set_project(proj)
    canvas.set_time_cs(time_cs)
    img = QImage(width, height, QImage.Format.Format_ARGB32)
    img.fill(0)
    canvas.render(img)
    return canvas, img


def _count_wiped_pixels(img, x_start: int, x_end: int, y_start: int, y_end: int) -> int:
    x0 = max(0, x_start)
    x1 = min(img.width(), x_end)
    y0 = max(0, y_start)
    y1 = min(img.height(), y_end)
    count = 0
    for y in range(y0, y1):
        for x in range(x0, x1):
            if _is_wiped_pixel(img.pixelColor(x, y).getRgb()[:3]):
                count += 1
    return count


@pytest.mark.parametrize("outline_wipe", [False, True])
def test_preview_wipe_does_not_bleed_into_next_word_during_gap(outline_wipe: bool) -> None:
    _app()
    from kbp_editor.model import Syllable

    syllables = [
        Syllable(text="Woman ", start=18100, end=18200),
        Syllable(text="I'm ", start=18200, end=18300),
        Syllable(text="blind, ", start=18300, end=18400),
        Syllable(text="ve", start=18476, end=18517),
        Syllable(text="ry, ", start=18517, end=18558),
        Syllable(text="ve", start=18558, end=18592),
        Syllable(text="ry ", start=18592, end=18626),
        Syllable(text="blind", start=18626, end=18688),
    ]
    proj = _make_wipe_project(syllables, outline_wipe=outline_wipe)
    canvas, img = _render_canvas(proj, time_cs=18418.0)

    w, h = float(canvas.width()), float(canvas.height())
    scale = w / 1920.0
    _pm_u, _pm_w, _dx, _dy, x_start_w, end_xs_w, _pad = canvas._get_line_render(
        proj.pages[0].lines[0], 0, w, h, scale, 0.0, 0.0, 1.0
    )
    # "blind, " ends at index 2; end_xs_w[2] is the exact left edge of "v" in "very,"
    v_left_x = int(end_xs_w[2])
    blind_start_x = int(end_xs_w[1])
    y_top, y_bot = 0, img.height()

    assert _count_wiped_pixels(img, blind_start_x, v_left_x, y_top, y_bot) > 50
    assert _count_wiped_pixels(img, v_left_x, img.width(), y_top, y_bot) == 0


def test_preview_wipe_does_not_bleed_across_mid_word_boundary() -> None:
    _app()
    from kbp_editor.model import Syllable

    syllables = [
        Syllable(text="Woman ", start=18100, end=18200),
        Syllable(text="I'm ", start=18200, end=18300),
        Syllable(text="blind, ", start=18300, end=18400),
        Syllable(text="ve", start=18476, end=18517),
        Syllable(text="ry, ", start=18550, end=18590),
    ]
    proj = _make_wipe_project(syllables, outline_wipe=True)
    canvas, img = _render_canvas(proj, time_cs=18530.0)

    w, h = float(canvas.width()), float(canvas.height())
    scale = w / 1920.0
    _pm_u, _pm_w, _dx, _dy, _xs, end_xs_w, _pad = canvas._get_line_render(
        proj.pages[0].lines[0], 0, w, h, scale, 0.0, 0.0, 1.0
    )
    # "ve" ends at index 3; end_xs_w[3] is the left edge of "r" in "ry,"
    ve_start_x = int(end_xs_w[2])
    r_left_x = int(end_xs_w[3])

    assert _count_wiped_pixels(img, ve_start_x, r_left_x, 0, img.height()) > 20
    assert _count_wiped_pixels(img, r_left_x, img.width(), 0, img.height()) == 0


def test_preview_wipe_completes_final_syllable_and_right_outline() -> None:
    _app()
    from kbp_editor.model import Syllable

    syllables = [
        Syllable(text="Woman ", start=18100, end=18200),
        Syllable(text="blind", start=18200, end=18300),
    ]
    proj = _make_wipe_project(syllables, outline_wipe=True)
    canvas, img = _render_canvas(proj, time_cs=18300.0)

    w, h = float(canvas.width()), float(canvas.height())
    scale = w / 1920.0
    _pm_u, _pm_w, _dx, _dy, _xs, end_xs_w, _pad = canvas._get_line_render(
        proj.pages[0].lines[0], 0, w, h, scale, 0.0, 0.0, 1.0
    )
    last_end_x = int(end_xs_w[-1])

    # Right outline overhang past end_xs_w[-1] must be wiped when line is finished
    assert _count_wiped_pixels(img, last_end_x, img.width(), 0, img.height()) > 0

    # And no white unwiped text fill pixels should remain anywhere
    unwiped_white = 0
    for y in range(60, img.height()):
        for x in range(img.width()):
            r, g, b = img.pixelColor(x, y).getRgb()[:3]
            if r > 220 and g > 220 and b > 220:
                unwiped_white += 1
    assert unwiped_white == 0
