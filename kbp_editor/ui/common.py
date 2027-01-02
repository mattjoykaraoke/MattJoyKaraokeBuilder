from __future__ import annotations

import sys
import weakref
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
from PySide6.QtCore import QLineF, QRectF, QSettings, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .. import APP_SETTINGS_APP, APP_SETTINGS_ORG
from ..ass_converter import (
    ASS_FONT_HEIGHT_FACTOR,
    CDG_BORDER_X,
    CDG_BORDER_Y,
    CDG_DEFAULT_LINE_HEIGHT,
    CDG_RES_WITH_BORDER,
    rescale_scalar,
)
from ..audio import WaveformData
from ..model import KbpHeader, KbpStyle


def make_app_settings() -> QSettings:
    """Return the canonical QSettings instance for Matt Joy Karaoke Builder."""
    return QSettings(APP_SETTINGS_ORG, APP_SETTINGS_APP)


def escape_qt_mnemonic(text: str) -> str:
    """Escape literal ampersands for Qt widgets/actions that interpret '&' as a mnemonic."""
    return str(text).replace("&", "&&")


def nice_time_step_cs(px_per_cs: float) -> int:
    """Choose a readable major time-ruler tick interval (in centiseconds) for `px_per_cs`."""
    candidates = [10, 25, 50, 100, 200, 500, 1000, 1500, 3000, 6000]
    for c in candidates:
        if c * px_per_cs >= 70:
            return c
    return 6000


def paint_time_grid_and_ruler(
    painter: QPainter,
    *,
    x_offset: int,
    width: int,
    ruler_h: int,
    total_h: int,
    scroll_left_cs: float,
    px_per_cs: float,
    clip_left: Optional[float] = None,
    clip_right: Optional[float] = None,
    draw_minor_grid: bool = False,
) -> None:
    """Shared time-ruler and vertical grid-line renderer used by timeline canvases."""
    view_w = max(0, width - x_offset)
    if view_w <= 0 or px_per_cs <= 0:
        return
    step_cs = nice_time_step_cs(px_per_cs)
    end_cs = scroll_left_cs + view_w / px_per_cs

    left_cs = scroll_left_cs
    right_cs = end_cs
    if clip_left is not None and clip_right is not None:
        left_cs = max(scroll_left_cs, scroll_left_cs + (clip_left - x_offset) / px_per_cs - step_cs)
        right_cs = min(end_cs, scroll_left_cs + (clip_right - x_offset) / px_per_cs + step_cs)

    painter.save()
    painter.setClipRect(x_offset, 0, view_w, total_h)
    painter.setFont(QFont("Segoe UI", 8))
    painter.fillRect(x_offset, 0, view_w, ruler_h, QColor(24, 28, 35))
    painter.setPen(QColor(52, 59, 72))
    painter.drawLine(x_offset, ruler_h - 1, width, ruler_h - 1)

    first_tick = max(0, int(left_cs // step_cs) * step_cs)
    minor_step = step_cs // 2 if (draw_minor_grid and step_cs >= 50) else 0
    if minor_step > 0:
        painter.setPen(QPen(QColor(34, 38, 46), 1))
        mt = max(0, int(left_cs // minor_step) * minor_step)
        while mt <= right_cs + minor_step:
            mx = x_offset + (mt - scroll_left_cs) * px_per_cs
            if mx >= x_offset - 1 and mx <= width + 1:
                painter.drawLine(QLineF(mx, ruler_h, mx, total_h))
            mt += minor_step

    grid_pen = QPen(QColor(42, 47, 57), 1)
    tick_pen = QPen(QColor(150, 162, 180), 1)
    t = first_tick
    while t <= right_cs + step_cs:
        x = x_offset + (t - scroll_left_cs) * px_per_cs
        if x >= x_offset - 60 and x <= width + 60:
            painter.setPen(grid_pen)
            painter.drawLine(QLineF(x, ruler_h, x, total_h))
            painter.setPen(tick_pen)
            painter.drawLine(QLineF(x, ruler_h - 6, x, ruler_h))
            painter.drawText(QRectF(x + 3, 2, 72, ruler_h - 4), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, format_time_cs(t, pad_minutes=True, precision=0 if step_cs >= 100 else 1))
        t += step_cs
    painter.restore()


def repaint_playhead_strip(
    widget: QWidget,
    old_x: float,
    new_x: float,
    *,
    min_x: float = 0.0,
    pad: int = 8,
) -> None:
    """Repaint only narrow vertical strips around old/new playhead X positions."""
    if abs(new_x - old_x) < 0.25:
        return
    w = widget.width()
    h = widget.height()
    if w <= 0 or h <= 0:
        return
    if old_x >= min_x - pad and old_x <= w + pad:
        ox = max(0, int(old_x) - pad)
        widget.update(ox, 0, min(w - ox, pad * 2 + 2), h)
    if new_x >= min_x - pad and new_x <= w + pad:
        nx = max(0, int(new_x) - pad)
        widget.update(nx, 0, min(w - nx, pad * 2 + 2), h)


VIDEO_LOGICAL_W = 1920.0
VIDEO_LOGICAL_H = 1080.0
VIDEO_CDG_SCALE_X = VIDEO_LOGICAL_W / CDG_RES_WITH_BORDER[0]
VIDEO_CDG_SCALE_Y = VIDEO_LOGICAL_H / CDG_RES_WITH_BORDER[1]
VIDEO_CDG_BORDER_X = float(CDG_BORDER_X)
VIDEO_CDG_BORDER_Y = float(CDG_BORDER_Y)
VIDEO_CDG_LINE_HEIGHT = float(CDG_DEFAULT_LINE_HEIGHT)
VIDEO_ASS_SCALE = min(VIDEO_CDG_SCALE_X, VIDEO_CDG_SCALE_Y)
VIDEO_ASS_FONT_FACTOR = ASS_FONT_HEIGHT_FACTOR
BORDER_NEAR_RATIO = 0.95
BORDER_OVERFLOW_RATIO = 1.00

_FONT_HEIGHT_RATIO_CACHE: Dict[Tuple[str, bool, bool], float] = {}


def video_safe_bounds(header: KbpHeader) -> Tuple[float, float, float]:
    """Return `(safe_x_left, safe_x_right, usable_w)` in 1920x1080 16:9 logical coordinates."""
    margin_l, margin_r, _margin_t, _line_spacing = header.margins
    safe_x_left = (VIDEO_CDG_BORDER_X + margin_l) * VIDEO_CDG_SCALE_X
    safe_x_right = VIDEO_LOGICAL_W - (VIDEO_CDG_BORDER_X + margin_r) * VIDEO_CDG_SCALE_X
    usable_w = max(200.0, safe_x_right - safe_x_left)
    return safe_x_left, safe_x_right, usable_w


def video_usable_width(header: KbpHeader) -> float:
    """Return the usable 16:9 (1920x1080) horizontal safe width matching `ass_converter` margins."""
    return video_safe_bounds(header)[2]


def video_vertical_safe_bounds(header: KbpHeader) -> Tuple[float, float, float]:
    """Return `(safe_y_top, safe_y_bottom, usable_h)` in 1920x1080 16:9 logical coordinates."""
    _margin_l, _margin_r, margin_t, _line_spacing = header.margins
    safe_y_top = (VIDEO_CDG_BORDER_Y + margin_t) * VIDEO_CDG_SCALE_Y
    safe_y_bottom = VIDEO_LOGICAL_H - VIDEO_CDG_BORDER_Y * VIDEO_CDG_SCALE_Y
    usable_h = max(0.0, safe_y_bottom - safe_y_top)
    return safe_y_top, safe_y_bottom, usable_h


def video_row_pitch(header: KbpHeader) -> float:
    """Return vertical distance between consecutive rows in 1920x1080 logical pixels."""
    _margin_l, _margin_r, _margin_t, line_spacing = header.margins
    return (line_spacing + VIDEO_CDG_LINE_HEIGHT) * VIDEO_CDG_SCALE_Y


def video_ass_fontsize(style: KbpStyle) -> float:
    """Return the 1080p ASS Fontsize matching `ass_converter.rescale_scalar(..., font=True, border=True)`."""
    return float(
        rescale_scalar(
            float(style.font_size),
            int(VIDEO_LOGICAL_W),
            int(VIDEO_LOGICAL_H),
            allow_float=True,
            border=True,
            font=True,
        )
    )


def video_ass_outline(style: KbpStyle) -> float:
    """Return the 1080p ASS outline thickness matching `ass_converter`."""
    return max(
        1.0,
        float(
            rescale_scalar(
                sum(style.outline_widths),
                int(VIDEO_LOGICAL_W),
                int(VIDEO_LOGICAL_H),
                allow_float=True,
                border=True,
                font=False,
            )
        )
        / 4.0,
    )


def _font_height_to_em_ratio(font_name: str, is_bold: bool, is_italic: bool) -> float:
    key = (font_name, bool(is_bold), bool(is_italic))
    cached = _FONT_HEIGHT_RATIO_CACHE.get(key)
    if cached is not None:
        return cached
    ref = QFont(font_name or "Arial")
    ref.setPixelSize(100)
    ref.setBold(is_bold)
    ref.setItalic(is_italic)
    h = QFontMetricsF(ref).height()
    ratio = h / 100.0 if h > 0 else 1.117
    ratio = max(0.8, min(2.0, ratio))
    _FONT_HEIGHT_RATIO_CACHE[key] = ratio
    return ratio


def make_video_font(
    style: KbpStyle,
    scale: float = 1.0,
    *,
    ass_fontsize_1080: Optional[float] = None,
    letter_spacing_1080: float = 0.0,
    underline: bool = False,
    strikeout: bool = False,
) -> QFont:
    """Build a QFont matching the 1080p ASS rendered height (`ass_converter`), scaled by `scale`."""
    ass_h = (
        float(ass_fontsize_1080)
        if (ass_fontsize_1080 is not None and ass_fontsize_1080 > 0)
        else video_ass_fontsize(style)
    )
    ratio = _font_height_to_em_ratio(style.font_name or "Arial", style.is_bold, style.is_italic)
    em_px_1080 = max(20.0, ass_h / ratio)
    font = QFont(style.font_name or "Arial")
    font.setPixelSize(max(10, int(round(em_px_1080 * scale))))
    font.setBold(style.is_bold)
    font.setItalic(style.is_italic)
    if abs(letter_spacing_1080) > 1e-6:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, float(letter_spacing_1080) * scale)
    if underline:
        font.setUnderline(True)
    if strikeout:
        font.setStrikeOut(True)
    return font


def measure_line_16_9(text: str, header: KbpHeader, style_letter: str = "A") -> Tuple[float, float, KbpStyle]:
    """
    Measure `text` in 1920x1080 16:9 logical pixels using `header`'s style for `style_letter`.
    Returns `(line_width_px, usable_width_px, style)`.
    """
    from ..ass_style_recall import resolve_snapshot_spacing_1080

    usable_w = video_usable_width(header)
    st_letter = (style_letter or "A").upper()
    style = header.get_style(st_letter)
    sp_1080 = resolve_snapshot_spacing_1080(
        header.ass_style_snapshot, st_letter, style.name, header.styles
    )
    font = make_video_font(style, scale=1.0, letter_spacing_1080=sp_1080)
    fm = QFontMetricsF(font)
    disp = text.upper() if style.uppercase == "U" else text
    adv = fm.horizontalAdvance(disp)
    if sp_1080 < 0 and disp:
        from PySide6.QtGui import QPainterPath

        lp = QPainterPath()
        lp.addText(0.0, 0.0, font, disp)
        width = max(adv, lp.boundingRect().width())
    else:
        width = adv
    return width, usable_w, style


def line_vertical_bounds_16_9(
    row_idx: int,
    header: KbpHeader,
    style_letter: str = "A",
    offset_y: int = 0,
) -> Tuple[float, float, bool]:
    """
    Compute `(line_top, line_bottom, is_v_overflow)` in 1920x1080 16:9 logical pixels
    matching `ass_converter` vertical grid positioning (`border=True`).
    """
    _margin_l, _margin_r, margin_t, _line_spacing = header.margins
    _safe_y_top, safe_y_bottom, _usable_h = video_vertical_safe_bounds(header)
    row_pitch = video_row_pitch(header)
    style = header.get_style((style_letter or "A").upper())
    font = make_video_font(style, scale=1.0)
    line_h = QFontMetricsF(font).height()
    line_top = (VIDEO_CDG_BORDER_Y + margin_t + offset_y) * VIDEO_CDG_SCALE_Y + row_idx * row_pitch
    line_bottom = line_top + line_h
    cdg_top_border = VIDEO_CDG_BORDER_Y * VIDEO_CDG_SCALE_Y
    is_v_overflow = (line_top < cdg_top_border - 0.5) or (line_bottom > safe_y_bottom + 0.5)
    return line_top, line_bottom, is_v_overflow


def max_lines_per_page_16_9(header: KbpHeader, style_letter: str = "A") -> int:
    """Return the maximum number of lines (`offset_y=0`) that fit vertically in the 16:9 safe box."""
    safe_y_top, safe_y_bottom, _usable_h = video_vertical_safe_bounds(header)
    cdg_top_border = VIDEO_CDG_BORDER_Y * VIDEO_CDG_SCALE_Y
    style = header.get_style((style_letter or "A").upper())
    line_h = QFontMetricsF(make_video_font(style, scale=1.0)).height()
    if safe_y_top < cdg_top_border - 0.5 or (safe_y_top + line_h) > (safe_y_bottom + 0.5):
        return 0
    row_pitch = video_row_pitch(header)
    if row_pitch <= 0:
        return 1
    return max(0, 1 + int((safe_y_bottom + 0.5 - (safe_y_top + line_h)) // row_pitch))


def repo_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent.parent


def load_app_icon() -> QIcon:
    """Load the application icon from assets/app_icon.ico or assets/logo.png."""
    root = repo_root()
    for rel in ("assets/app_icon.ico", "assets/logo.png"):
        p = root / rel
        if p.is_file():
            ico = QIcon(str(p))
            if not ico.isNull():
                return ico
    return QIcon()


def format_time_cs(
    cs: float,
    *,
    include_cs_suffix: bool = False,
    pad_minutes: bool = True,
    precision: int = 2,
) -> str:
    """Format centiseconds into MM:SS.xx (with optional '(N cs)' suffix)."""
    clamped = max(0.0, float(cs))
    if precision <= 0:
        total_units = int(round(clamped / 100.0))
        mins, secs = divmod(total_units, 60)
        min_str = f"{mins:02d}" if pad_minutes else f"{mins}"
        time_str = f"{min_str}:{secs:02d}"
    elif precision == 1:
        total_tenths = int(round(clamped / 10.0))
        mins, rem_tenths = divmod(total_tenths, 600)
        secs, tenths = divmod(rem_tenths, 10)
        min_str = f"{mins:02d}" if pad_minutes else f"{mins}"
        time_str = f"{min_str}:{secs:02d}.{tenths}"
    else:
        total_cs = int(round(clamped))
        mins, rem_cs = divmod(total_cs, 6000)
        secs, frac = divmod(rem_cs, 100)
        min_str = f"{mins:02d}" if pad_minutes else f"{mins}"
        time_str = f"{min_str}:{secs:02d}.{frac:02d}"
    if include_cs_suffix:
        return f"{time_str} ({int(round(clamped))} cs)"
    return time_str


# Distinct per-style color palette (for [A]..[F] lanes, tree items, and Display view labels)
STYLE_COLORS: Dict[str, Tuple[Tuple[int, int, int], Tuple[int, int, int], Tuple[int, int, int]]] = {
    # style: (fill_rgb, border_rgb, label_rgb)
    "A": ((42, 86, 134), (95, 138, 185), (155, 185, 225)),
    "B": ((115, 76, 155), (180, 145, 220), (210, 175, 245)),
    "C": ((42, 126, 118), (115, 210, 200), (125, 225, 210)),
    "D": ((156, 66, 102), (235, 140, 180), (244, 150, 190)),
    "E": ((88, 128, 52), (165, 215, 115), (175, 225, 130)),
    "F": ((145, 102, 42), (230, 180, 95), (240, 195, 115)),
}

# Distinct fallback preview colors for styles B..F when not explicitly defined in the KBP header
FALLBACK_PREVIEW_WIPES: Dict[
    str,
    Tuple[Tuple[int, int, int], Tuple[int, int, int], Tuple[int, int, int], Tuple[int, int, int]],
] = {
    "B": ((255, 255, 255), (0, 0, 0), (195, 130, 255), (75, 35, 120)),
    "C": ((255, 255, 255), (0, 0, 0), (70, 230, 210), (20, 95, 90)),
    "D": ((255, 255, 255), (0, 0, 0), (255, 120, 175), (115, 30, 65)),
    "E": ((255, 255, 255), (0, 0, 0), (150, 235, 95), (45, 95, 20)),
    "F": ((255, 255, 255), (0, 0, 0), (255, 205, 80), (120, 75, 15)),
}


def style_palette(letter: str) -> Tuple[QColor, QColor, QColor]:
    fill_rgb, border_rgb, lbl_rgb = STYLE_COLORS.get(letter.upper(), STYLE_COLORS["B"])
    return QColor(*fill_rgb), QColor(*border_rgb), QColor(*lbl_rgb)


def style_label_color(letter: str) -> QColor:
    _, _, lbl_rgb = STYLE_COLORS.get(letter.upper(), STYLE_COLORS["B"])
    return QColor(*lbl_rgb)


def make_ribbon_divider(parent: QWidget) -> QFrame:
    f = QFrame(parent)
    f.setFrameShape(QFrame.Shape.VLine)
    f.setFrameShadow(QFrame.Shadow.Plain)
    f.setStyleSheet("color: #3a4150;")
    return f


def make_ribbon_section(
    parent: QWidget, title: str, *, row_spacing: int = 4
) -> Tuple[QVBoxLayout, QHBoxLayout, QHBoxLayout]:
    sec = QVBoxLayout()
    sec.setContentsMargins(0, 0, 0, 0)
    sec.setSpacing(3)
    lbl = QLabel(title, parent)
    lbl.setProperty("class", "secTitle")
    lbl.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: bold;")
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    r1 = QHBoxLayout()
    r1.setContentsMargins(0, 0, 0, 0)
    r1.setSpacing(row_spacing)
    r2 = QHBoxLayout()
    r2.setContentsMargins(0, 0, 0, 0)
    r2.setSpacing(row_spacing)
    sec.addWidget(lbl)
    sec.addLayout(r1)
    sec.addLayout(r2)
    return sec, r1, r2


def draw_waveform_layer(
    painter: QPainter,
    wf: Optional[WaveformData],
    width: int,
    top: int,
    height: int,
    scroll_left_cs: float,
    px_per_cs: float,
    color: QColor,
    *,
    step_px: int = 1,
    mid_ratio: float = 0.5,
    half_ratio: float = 0.45,
) -> None:
    """Vectorized NumPy peak-envelope bar renderer shared across all timeline and minimap widgets."""
    if wf is None or len(wf.peaks) == 0 or wf.buckets_per_sec <= 0 or width <= 0 or height <= 0:
        return
    peaks = wf.peaks
    n = len(peaks)
    mid_y = top + height * mid_ratio
    half_h = height * half_ratio
    inv_px = 1.0 / max(1e-6, px_per_cs)
    scale_b = wf.buckets_per_sec / 100.0

    max_cs = n / scale_b
    px_arr = np.arange(0, width, step_px, dtype=np.float64)
    t_start = scroll_left_cs + px_arr * inv_px
    t_end = scroll_left_cs + (px_arr + float(step_px)) * inv_px
    valid = (t_end > 0.0) & (t_start < max_cs)
    if not np.any(valid):
        return
    px_v = px_arr[valid]
    i0 = np.clip(np.floor(t_start[valid] * scale_b).astype(np.int64), 0, n - 1)
    i1 = np.clip(np.ceil(t_end[valid] * scale_b).astype(np.int64), i0 + 1, n)

    amps = np.maximum.reduceat(peaks, i0)
    amps[-1] = float(peaks[int(i0[-1]) : int(i1[-1])].max())
    small = (i1 - i0) <= 1
    if np.any(small):
        amps[small] = peaks[i0[small]]

    bars = amps * half_h
    lines = [
        QLineF(px, y0, px, y1)
        for px, y0, y1 in zip(px_v.tolist(), (mid_y - bars).tolist(), (mid_y + bars).tolist())
    ]
    painter.setPen(QPen(color, 1))
    painter.drawLines(lines)


class WaveformTileCache:
    """
    3-screen-wide cached waveform QPixmap tile so 60 fps scrolling and playhead following
    are a single fast drawPixmap sub-rect blit with zero per-frame NumPy work.
    """

    def __init__(self, *, step_px: int = 1) -> None:
        self._step_px = step_px
        self._tile_pm: Optional[QPixmap] = None
        self._tile_start_cs: float = 0.0
        self._tile_span_cs: float = 0.0
        self._tile_key: Optional[Tuple] = None
        self._last_main_ref: Optional[weakref.ref[WaveformData]] = None
        self._last_vocal_ref: Optional[weakref.ref[WaveformData]] = None

    def invalidate(self) -> None:
        self._tile_pm = None
        self._tile_key = None
        self._last_main_ref = None
        self._last_vocal_ref = None

    def paint(
        self,
        painter: QPainter,
        width: int,
        top: int,
        height: int,
        scroll_left_cs: float,
        px_per_cs: float,
        main_wf: Optional[WaveformData],
        vocal_wf: Optional[WaveformData],
    ) -> bool:
        """
        Blit the visible waveform slice at (0, top, width, height).
        Returns True if a waveform was drawn, or False if no waveform is loaded.
        """
        if width <= 0 or height <= 0 or (main_wf is None and vocal_wf is None):
            return False

        dev = painter.device()
        dpr = max(1.0, float(dev.devicePixelRatioF())) if dev is not None and hasattr(dev, "devicePixelRatioF") else 1.0
        span_cs = width / max(1e-6, px_per_cs)
        margin_cs = 8.0 / max(1e-6, px_per_cs)
        main_same = (main_wf is None and self._last_main_ref is None) or (
            main_wf is not None and self._last_main_ref is not None and self._last_main_ref() is main_wf
        )
        vocal_same = (vocal_wf is None and self._last_vocal_ref is None) or (
            vocal_wf is not None and self._last_vocal_ref is not None and self._last_vocal_ref() is vocal_wf
        )
        key = (height, round(px_per_cs, 5), round(dpr, 2), self._step_px)
        need_rebuild = (
            self._tile_pm is None
            or not main_same
            or not vocal_same
            or int(round(self._tile_pm.width() / max(1.0, self._tile_pm.devicePixelRatio()))) < width
            or self._tile_key != key
            or (scroll_left_cs - margin_cs) < self._tile_start_cs
            or (scroll_left_cs + span_cs + margin_cs) > (self._tile_start_cs + self._tile_span_cs)
        )
        if need_rebuild:
            tile_w = min(max(width * 3, 1200), max(width, 6000))
            max_left_px = max(0.0, float(tile_w - width) * 0.5)
            left_pad_px = min(float(width) * 0.75, max_left_px)
            tile_start = scroll_left_cs - left_pad_px / max(1e-6, px_per_cs)
            pm = QPixmap(max(1, int(round(tile_w * dpr))), max(1, int(round(height * dpr))))
            pm.setDevicePixelRatio(dpr)
            pm.fill(QColor(15, 17, 22))
            p = QPainter(pm)
            p.setPen(QColor(45, 50, 60))
            p.drawLine(0, int(height * 0.5), tile_w, int(height * 0.5))
            if main_wf is not None:
                draw_waveform_layer(
                    p,
                    main_wf,
                    tile_w,
                    0,
                    height,
                    tile_start,
                    px_per_cs,
                    QColor(85, 130, 195, 165),
                    step_px=self._step_px,
                )
            if vocal_wf is not None:
                draw_waveform_layer(
                    p,
                    vocal_wf,
                    tile_w,
                    0,
                    height,
                    tile_start,
                    px_per_cs,
                    QColor(65, 225, 200, 210),
                    step_px=self._step_px,
                )
            p.end()
            self._tile_pm = pm
            self._tile_start_cs = tile_start
            self._tile_span_cs = tile_w / max(1e-6, px_per_cs)
            self._tile_key = key
            self._last_main_ref = weakref.ref(main_wf) if main_wf is not None else None
            self._last_vocal_ref = weakref.ref(vocal_wf) if vocal_wf is not None else None

        if self._tile_pm is not None:
            pm_logical_w = int(round(self._tile_pm.width() / max(1.0, self._tile_pm.devicePixelRatio())))
            src_x = max(
                0,
                min(
                    pm_logical_w - width,
                    int(round((scroll_left_cs - self._tile_start_cs) * px_per_cs)),
                ),
            )
            painter.drawPixmap(QRectF(0, top, width, height), self._tile_pm, QRectF(src_x * dpr, 0, width * dpr, height * dpr))
            return True
        return False
