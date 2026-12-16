from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
from PySide6.QtCore import Qt, QLineF
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..audio import WaveformData
from ..model import KbpHeader, KbpStyle


VIDEO_LOGICAL_W = 1920.0
VIDEO_LOGICAL_H = 1080.0
VIDEO_CDG_SCALE_X = VIDEO_LOGICAL_W / 300.0
VIDEO_CDG_SCALE_Y = VIDEO_LOGICAL_H / 216.0
VIDEO_CDG_BORDER_X = 6.0
VIDEO_CDG_BORDER_Y = 12.0
VIDEO_CDG_LINE_HEIGHT = 19.0
VIDEO_ASS_SCALE = min(VIDEO_CDG_SCALE_X, VIDEO_CDG_SCALE_Y)
VIDEO_ASS_FONT_FACTOR = 1.4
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
    """Return the usable 16:9 (1920x1080) horizontal safe width matching `kbputils` margins."""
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
    """Return the 1080p ASS Fontsize matching `kbputils.AssConverter.rescale_scalar(..., font=True, border=True)`."""
    return float(style.font_size) * VIDEO_ASS_SCALE * VIDEO_ASS_FONT_FACTOR


def video_ass_outline(style: KbpStyle) -> float:
    """Return the 1080p ASS outline thickness matching `kbputils.AssConverter`."""
    return max(1.0, (sum(style.outline_widths) / 4.0) * VIDEO_ASS_SCALE)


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


def make_video_font(style: KbpStyle, scale: float = 1.0) -> QFont:
    """Build a QFont matching the 1080p ASS rendered height (`kbputils.AssConverter`), scaled by `scale`."""
    ass_h = video_ass_fontsize(style)
    ratio = _font_height_to_em_ratio(style.font_name or "Arial", style.is_bold, style.is_italic)
    em_px_1080 = max(20.0, ass_h / ratio)
    font = QFont(style.font_name or "Arial")
    font.setPixelSize(max(10, int(round(em_px_1080 * scale))))
    font.setBold(style.is_bold)
    font.setItalic(style.is_italic)
    return font


def measure_line_16_9(text: str, header: KbpHeader, style_letter: str = "A") -> Tuple[float, float, KbpStyle]:
    """
    Measure `text` in 1920x1080 16:9 logical pixels using `header`'s style for `style_letter`.
    Returns `(line_width_px, usable_width_px, style)`.
    """
    usable_w = video_usable_width(header)
    style = header.get_style((style_letter or "A").upper())
    font = make_video_font(style, scale=1.0)
    fm = QFontMetricsF(font)
    disp = text.upper() if style.uppercase == "U" else text
    return fm.horizontalAdvance(disp), usable_w, style


def line_vertical_bounds_16_9(
    row_idx: int,
    header: KbpHeader,
    style_letter: str = "A",
    offset_y: int = 0,
) -> Tuple[float, float, bool]:
    """
    Compute `(line_top, line_bottom, is_v_overflow)` in 1920x1080 16:9 logical pixels
    matching `kbputils.AssConverter.get_pos(..., border=True)`.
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
    sec = max(0.0, float(cs)) / 100.0
    mins = int(sec // 60)
    rem = sec % 60
    min_str = f"{mins:02d}" if pad_minutes else f"{mins}"
    if precision <= 0:
        time_str = f"{min_str}:{int(rem):02d}"
    elif precision == 1:
        time_str = f"{min_str}:{rem:04.1f}"
    else:
        time_str = f"{min_str}:{rem:05.2f}"
    if include_cs_suffix:
        return f"{time_str} ({int(round(cs))} cs)"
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
    if wf is None or len(wf.peaks) == 0 or width <= 0 or height <= 0:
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

    def invalidate(self) -> None:
        self._tile_pm = None
        self._tile_key = None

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

        span_cs = width / max(1e-6, px_per_cs)
        margin_cs = 8.0 / max(1e-6, px_per_cs)
        key = (height, round(px_per_cs, 5), id(main_wf), id(vocal_wf), self._step_px)
        need_rebuild = (
            self._tile_pm is None
            or self._tile_pm.width() < width
            or self._tile_key != key
            or (scroll_left_cs - margin_cs) < self._tile_start_cs
            or (scroll_left_cs + span_cs + margin_cs) > (self._tile_start_cs + self._tile_span_cs)
        )
        if need_rebuild:
            tile_w = max(width * 3, 1200)
            tile_start = scroll_left_cs - span_cs * 0.75
            pm = QPixmap(tile_w, height)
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

        if self._tile_pm is not None:
            src_x = max(
                0,
                min(
                    self._tile_pm.width() - width,
                    int(round((scroll_left_cs - self._tile_start_cs) * px_per_cs)),
                ),
            )
            painter.drawPixmap(0, top, self._tile_pm, src_x, 0, width, height)
            return True
        return False
