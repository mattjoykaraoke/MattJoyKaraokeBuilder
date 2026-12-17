from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSettings, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QFontMetricsF,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QPushButton, QWidget

from ..model import KbpProject, Line
from .common import (
    FALLBACK_PREVIEW_WIPES,
    VIDEO_CDG_BORDER_Y,
    VIDEO_CDG_SCALE_X,
    VIDEO_CDG_SCALE_Y,
    VIDEO_LOGICAL_H,
    VIDEO_LOGICAL_W,
    format_time_cs,
    make_video_font,
    video_ass_outline,
    video_row_pitch,
    video_safe_bounds,
    video_vertical_safe_bounds,
)


LOGICAL_W = VIDEO_LOGICAL_W
LOGICAL_H = VIDEO_LOGICAL_H
ASPECT_16_9 = 16.0 / 9.0
RESIZE_MARGIN = 10


def _qcolor(rgb: Tuple[int, int, int]) -> QColor:
    return QColor(rgb[0], rgb[1], rgb[2])


class PreviewCanvas(QWidget):
    """
    16:9 1080p HD live karaoke preview canvas.
    Renders in a 1920x1080 logical coordinate space scaled cleanly to fill the widget.
    """

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._project: Optional[KbpProject] = None
        self._static_project: Optional[KbpProject] = None
        self._static_page_num: Optional[int] = None
        self._static_hud_suffix: str = ""
        self._time_cs: float = 0.0
        self._use_palette_bg: bool = True
        self._show_hud: bool = True
        self._show_border_guides: bool = True
        self._hud_rect_w: QRectF = QRectF()
        # Cache rendered (unwiped_pm, wiped_pm, x_start_widget, syl_widths_widget, is_overflow) per line
        self._line_cache: Dict[Tuple, Tuple[QPixmap, QPixmap, float, List[float], bool]] = {}
        self._line_overflow_flags: Dict[Tuple, Tuple[bool, bool, bool]] = {}
        self._hud_font = QFont("Consolas")
        self._hud_font.setPixelSize(28)
        self.setMinimumSize(320, 180)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    @property
    def show_border_guides(self) -> bool:
        return self._show_border_guides

    def set_show_border_guides(self, enabled: bool) -> None:
        self._show_border_guides = bool(enabled)
        self.update()

    def hud_rect_widget(self) -> QRectF:
        return self._hud_rect_w

    def invalidate_cache(self) -> None:
        self._line_cache.clear()
        self._line_overflow_flags.clear()
        self.update()

    def set_project(self, project: Optional[KbpProject]) -> None:
        self._project = project
        self._line_cache.clear()
        self._line_overflow_flags.clear()
        self.update()

    def set_static_page(
        self,
        project: Optional[KbpProject],
        page_num: Optional[int] = None,
        hud_suffix: str = "",
    ) -> None:
        """Override live time-window lookup to show an entire single page (used by Tap Sync)."""
        self._static_project = project
        self._static_page_num = page_num
        self._static_hud_suffix = hud_suffix
        self.update()

    def resizeEvent(self, event) -> None:
        self._line_cache.clear()
        self._line_overflow_flags.clear()
        super().resizeEvent(event)

    def set_time_cs(self, cs: float) -> None:
        cs_f = max(0.0, float(cs))
        if abs(cs_f - self._time_cs) > 1e-4:
            self._time_cs = cs_f
            self.update()

    def set_use_palette_bg(self, enabled: bool) -> None:
        self._use_palette_bg = enabled
        self.update()

    def _active_lines_at(self, cs: float) -> Tuple[Optional[int], List[Tuple[int, int, Line, bool]]]:
        if self._static_project is not None:
            if not self._static_project.pages:
                return self._static_page_num, []
            page = self._static_project.pages[0]
            n_rows = len(page.lines)
            ignored = bool(page.ignore_border_warnings)
            active = [(r_idx, n_rows, line, ignored) for r_idx, line in enumerate(page.lines) if not line.is_spacer]
            return self._static_page_num, active
        if not self._project:
            return None, []
        active: List[Tuple[int, int, Line, bool]] = []
        primary_page: Optional[int] = None
        for p_idx, page in enumerate(self._project.pages):
            n_rows = len(page.lines)
            ignored = bool(page.ignore_border_warnings)
            for r_idx, line in enumerate(page.lines):
                if line.is_spacer:
                    continue
                if line.display_start <= cs <= line.display_end:
                    active.append((r_idx, n_rows, line, ignored))
                    primary_page = p_idx + 1
        return primary_page, active

    def _get_line_render(
        self,
        line: Line,
        row_idx: int,
        total_rows: int,
        w: float,
        h: float,
        scale: float,
        offset_x: float,
        offset_y: float,
        dpr: float,
    ) -> Tuple[QPixmap, QPixmap, float, List[float], bool]:
        proj = self._static_project if self._static_project is not None else self._project
        assert proj is not None
        header = proj.header
        st_letter = (line.style or "A").upper()
        style = header.get_style(st_letter)
        if st_letter in header.styles:
            # Always respect the KBP file's own defined style colors (or Extended Palette 24-bit overrides)
            text_rgb, outline_rgb, wipe_rgb, wipe_outline_rgb = header.effective_style_colors(st_letter)
        else:
            # Distinct fallback preview colors only for styles not defined in the KBP header
            text_rgb, outline_rgb, wipe_rgb, wipe_outline_rgb = FALLBACK_PREVIEW_WIPES.get(
                st_letter,
                (
                    header.color(style.text_color_idx, (255, 255, 255)),
                    header.color(style.outline_color_idx, (0, 0, 0)),
                    header.color(style.wipe_color_idx, (255, 140, 0)),
                    header.color(style.wipe_outline_color_idx, (120, 40, 0)),
                ),
            )

        outline_wipe_on = bool(getattr(header, "outline_wipe_enabled", False))
        syl_texts = tuple(s.text for s in line.syllables)
        key = (
            syl_texts,
            line.align,
            line.offset_x,
            line.offset_y,
            row_idx,
            header.margins,
            style.font_name,
            style.font_size,
            style.is_bold,
            style.is_italic,
            style.uppercase,
            tuple(style.outline_widths),
            text_rgb,
            outline_rgb,
            wipe_rgb,
            wipe_outline_rgb,
            outline_wipe_on,
            int(w),
            int(h),
            round(dpr, 2),
        )
        cached = self._line_cache.get(key)
        if cached is not None:
            self._last_render_flags = self._line_overflow_flags.get(key, (cached[4], False, False))
            return cached

        if len(self._line_cache) >= 64:
            self._line_cache.clear()
            self._line_overflow_flags.clear()

        margin_l, margin_r, margin_t, _line_spacing = header.margins
        safe_x_left, safe_x_right, usable_w = video_safe_bounds(header)
        _safe_y_top, safe_y_bottom, _usable_h = video_vertical_safe_bounds(header)

        font = make_video_font(style, scale=1.0)
        fm = QFontMetricsF(font)
        full_text = line.full_text.upper() if style.uppercase == "U" else line.full_text
        total_text_w = fm.horizontalAdvance(full_text)

        if line.align == "L":
            x_start = safe_x_left
        elif line.align == "R":
            x_start = safe_x_right - total_text_w
        else:
            x_start = (LOGICAL_W - total_text_w) * 0.5
        x_start += line.offset_x * VIDEO_CDG_SCALE_X
        x_end = x_start + total_text_w
        is_h_overflow = (
            (total_text_w > usable_w)
            or (x_start < safe_x_left - 0.5)
            or (x_end > safe_x_right + 0.5)
        )

        # Match KBS / kbputils top-anchored row grid so pages with different line counts
        # never shift vertically into each other during cross-page transitions.
        row_pitch = video_row_pitch(header)
        top_y = (VIDEO_CDG_BORDER_Y + margin_t + line.offset_y) * VIDEO_CDG_SCALE_Y + row_idx * row_pitch
        baseline_y = top_y + fm.ascent()
        line_bottom = top_y + fm.height()
        cdg_top_border = VIDEO_CDG_BORDER_Y * VIDEO_CDG_SCALE_Y
        is_v_top = top_y < cdg_top_border - 0.5
        is_v_bot = line_bottom > safe_y_bottom + 0.5
        is_overflow = is_h_overflow or is_v_top or is_v_bot

        text_path = QPainterPath()
        text_path.addText(x_start, baseline_y, font, full_text)
        outline_w = video_ass_outline(style)

        phys_w = max(1, int(round(w * dpr)))
        phys_h = max(1, int(round(h * dpr)))

        def _render_pass(fill_c: QColor, out_c: QColor) -> QPixmap:
            pm = QPixmap(phys_w, phys_h)
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.translate(offset_x, offset_y)
            p.scale(scale, scale)
            p.setClipRect(QRectF(0, 0, LOGICAL_W, LOGICAL_H))
            p.setPen(QPen(out_c, outline_w * 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(text_path)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fill_c)
            p.drawPath(text_path)
            p.end()
            return pm

        unwiped_pm = _render_pass(_qcolor(text_rgb), _qcolor(outline_rgb))
        wiped_pm = _render_pass(
            _qcolor(wipe_rgb),
            _qcolor(wipe_outline_rgb if outline_wipe_on else outline_rgb),
        )

        x_start_w = offset_x + x_start * scale
        syl_widths_w: List[float] = []
        for s_txt in syl_texts:
            t_disp = s_txt.upper() if style.uppercase == "U" else s_txt
            syl_widths_w.append(fm.horizontalAdvance(t_disp) * scale)

        result = (unwiped_pm, wiped_pm, x_start_w, syl_widths_w, is_overflow)
        self._line_cache[key] = result
        flags = (is_h_overflow, is_v_top, is_v_bot)
        self._line_overflow_flags[key] = flags
        self._last_render_flags = flags
        return result

    def _format_hud_text(self, page_num: Optional[int], any_overflow: bool) -> Tuple[str, bool]:
        if page_num:
            page_str = f"P{page_num}"
            if self._static_project is not None and self._static_hud_suffix:
                page_str = f"{page_str} {self._static_hud_suffix}"
            elif self._static_project is None and self._project and 1 <= page_num <= len(self._project.pages):
                n_lines = len(self._project.pages[page_num - 1].non_spacer_lines)
                suffix = f"({n_lines} line)" if n_lines == 1 else f"({n_lines} lines)"
                page_str = f"{page_str} {suffix}"
        else:
            page_str = "Idle"
        show_overflow_hud = self._show_border_guides and any_overflow
        hud_text = f"{format_time_cs(int(round(self._time_cs)))}  |  {page_str}"
        if show_overflow_hud:
            hud_text = f"{hud_text}  |  OVERFLOW"
        return hud_text, show_overflow_hud

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        w = float(self.width())
        h = float(self.height())
        if w <= 0 or h <= 0:
            return

        painter.fillRect(self.rect(), QColor(12, 12, 16))

        scale = min(w / LOGICAL_W, h / LOGICAL_H)
        canvas_w = LOGICAL_W * scale
        canvas_h = LOGICAL_H * scale
        offset_x = (w - canvas_w) * 0.5
        offset_y = (h - canvas_h) * 0.5
        dpr = self.devicePixelRatioF()

        active_proj = self._static_project if self._static_project is not None else self._project
        bg_rect = QRectF(offset_x, offset_y, canvas_w, canvas_h)
        if active_proj and self._use_palette_bg:
            bg_rgb = active_proj.header.effective_background_rgb()
            painter.fillRect(bg_rect, _qcolor(bg_rgb))
        else:
            painter.fillRect(bg_rect, QColor(14, 18, 28))

        page_num, active_lines = self._active_lines_at(self._time_cs)
        rendered_lines: List[Tuple[Line, QPixmap, QPixmap, float, List[float], bool, bool]] = []
        any_h_overflow = False
        any_v_overflow_top = False
        any_v_overflow_bottom = False
        if active_proj and active_lines:
            for row_idx, total_rows, line, page_ignored in active_lines:
                unwiped_pm, wiped_pm, x_start_w, syl_widths_w, is_overflow = self._get_line_render(
                    line, row_idx, total_rows, w, h, scale, offset_x, offset_y, dpr
                )
                h_over, v_top, v_bot = getattr(self, "_last_render_flags", (is_overflow, False, False))
                if not page_ignored:
                    if h_over:
                        any_h_overflow = True
                    if v_top:
                        any_v_overflow_top = True
                    if v_bot:
                        any_v_overflow_bottom = True
                rendered_lines.append((line, unwiped_pm, wiped_pm, x_start_w, syl_widths_w, is_overflow, page_ignored))
        any_overflow = any_h_overflow or any_v_overflow_top or any_v_overflow_bottom
        any_v_overflow = any_v_overflow_top or any_v_overflow_bottom

        if self._show_border_guides and active_proj is not None:
            safe_x_left, safe_x_right, _ = video_safe_bounds(active_proj.header)
            safe_y_top, safe_y_bottom, _ = video_vertical_safe_bounds(active_proj.header)
            painter.save()
            painter.translate(offset_x, offset_y)
            painter.scale(scale, scale)
            painter.setClipRect(QRectF(0.0, 0.0, LOGICAL_W, LOGICAL_H))

            danger_c = QColor(239, 68, 68, 36)
            if any_h_overflow:
                painter.fillRect(QRectF(0.0, 0.0, safe_x_left, LOGICAL_H), danger_c)
                painter.fillRect(QRectF(safe_x_right, 0.0, LOGICAL_W - safe_x_right, LOGICAL_H), danger_c)
            if any_v_overflow_top or any_v_overflow_bottom:
                band_x = safe_x_left if any_h_overflow else 0.0
                band_w = (safe_x_right - safe_x_left) if any_h_overflow else LOGICAL_W
                if any_v_overflow_top:
                    painter.fillRect(QRectF(band_x, 0.0, band_w, safe_y_top), danger_c)
                if any_v_overflow_bottom:
                    painter.fillRect(QRectF(band_x, safe_y_bottom, band_w, LOGICAL_H - safe_y_bottom), danger_c)

            h_guide_pen = (
                QPen(QColor(248, 113, 113, 200), 3.0, Qt.PenStyle.DashLine)
                if any_h_overflow
                else QPen(QColor(255, 255, 255, 58), 2.0, Qt.PenStyle.DashLine)
            )
            painter.setPen(h_guide_pen)
            painter.drawLine(int(round(safe_x_left)), 0, int(round(safe_x_left)), int(LOGICAL_H))
            painter.drawLine(int(round(safe_x_right)), 0, int(round(safe_x_right)), int(LOGICAL_H))

            v_guide_pen = (
                QPen(QColor(248, 113, 113, 200), 3.0, Qt.PenStyle.DashLine)
                if any_v_overflow
                else QPen(QColor(255, 255, 255, 58), 2.0, Qt.PenStyle.DashLine)
            )
            painter.setPen(v_guide_pen)
            painter.drawLine(0, int(round(safe_y_top)), int(LOGICAL_W), int(round(safe_y_top)))
            painter.drawLine(0, int(round(safe_y_bottom)), int(LOGICAL_W), int(round(safe_y_bottom)))
            painter.restore()

        for line, unwiped_pm, wiped_pm, x_start_w, syl_widths_w, _is_overflow, _page_ignored in rendered_lines:
            painter.drawPixmap(0, 0, unwiped_pm)

            # Fixed-text lines (lowercase style in KBP) never wipe
            if line.is_fixed:
                continue

            # Compute wipe pixel X in widget space using cached syllable widths
            wipe_x_w = x_start_w
            cur_x_w = x_start_w
            for syl, syl_w in zip(line.syllables, syl_widths_w):
                if self._time_cs >= syl.end:
                    wipe_x_w = cur_x_w + syl_w
                elif self._time_cs > syl.start and syl.end > syl.start:
                    frac = (self._time_cs - syl.start) / float(syl.end - syl.start)
                    wipe_x_w = max(wipe_x_w, cur_x_w + syl_w * frac)
                cur_x_w += syl_w

            if wipe_x_w > x_start_w:
                painter.save()
                painter.setClipRect(QRectF(0.0, 0.0, wipe_x_w, h))
                painter.drawPixmap(0, 0, wiped_pm)
                painter.restore()

        if self._show_hud:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            painter.translate(offset_x, offset_y)
            painter.scale(scale, scale)
            painter.setFont(self._hud_font)
            hud_text, show_overflow_hud = self._format_hud_text(page_num, any_overflow)
            hud_w = max(410.0, QFontMetricsF(self._hud_font).horizontalAdvance(hud_text) + 34.0)
            hud_bg = QColor(127, 29, 29, 215) if show_overflow_hud else QColor(0, 0, 0, 135)
            hud_fg = QColor(254, 202, 202) if show_overflow_hud else QColor(225, 232, 245)
            painter.fillRect(QRectF(20, 18, hud_w, 46), hud_bg)
            painter.setPen(hud_fg)
            painter.drawText(QRectF(34, 18, hud_w - 20.0, 46), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, hud_text)
            painter.restore()
            self._hud_rect_w = QRectF(
                offset_x + 20.0 * scale,
                offset_y + 18.0 * scale,
                hud_w * scale,
                46.0 * scale,
            )
        else:
            self._hud_rect_w = QRectF()

        # Crisp thin outer border + subtle bottom-right resize grip
        painter.setPen(QPen(QColor(255, 255, 255, 70), 1))
        painter.drawRect(0, 0, int(w) - 1, int(h) - 1)
        painter.setPen(QPen(QColor(255, 255, 255, 110), 1.5))
        painter.drawLine(int(w) - 12, int(h) - 3, int(w) - 3, int(h) - 12)
        painter.drawLine(int(w) - 7, int(h) - 3, int(w) - 3, int(h) - 7)


class FloatingPreviewWindow(QWidget):
    """
    Windowless (frameless) 16:9 1080p Live Preview overlay.
    - Drag anywhere to move freely across screens.
    - Drag any edge or corner to resize while locked to 16:9.
    - Hover-only minimal BG & Hide controls in top-right corner.
    """

    kbp_dropped = Signal(str)
    visibility_changed = Signal(bool)
    outline_wipe_toggled = Signal(bool)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        # Frameless Tool window owned by MainWindow: stays above the main editor
        # without using WindowStaysOnTopHint, so dialogs and other apps can rise above it.
        super().__init__(
            parent,
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool,
        )
        self.setWindowTitle("16:9 Live Preview")
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setMinimumSize(320, 180)
        self.resize(512, 288)  # Exact 16:9

        self.canvas = PreviewCanvas(self)
        self.canvas.setGeometry(self.rect())
        self._settings = QSettings("MattJoy", "MattJoyKaraokeBuilder")
        saved_guides = self._settings.value("preview_show_border_guides", True, type=bool)
        self.canvas.set_show_border_guides(saved_guides)

        # Hover-only mini controls
        btn_style = (
            "QPushButton { background-color: rgba(15, 18, 24, 185); color: #e2e8f0; "
            "border: 1px solid rgba(255,255,255,70); border-radius: 3px; font-size: 11px; padding: 2px 6px; }"
            "QPushButton:hover { background-color: rgba(45, 55, 72, 230); }"
            "QPushButton:checked { background-color: rgba(37, 99, 235, 215); "
            "border: 1px solid rgba(147, 197, 253, 180); color: #ffffff; }"
        )
        self._guides_btn = QPushButton("Safe", self)
        self._guides_btn.setCheckable(True)
        self._guides_btn.setChecked(saved_guides)
        self._guides_btn.setStyleSheet(btn_style)
        self._guides_btn.setToolTip("Toggle 16:9 Safety Lines / Overflow HUD (or click the top-left HUD)")
        self._guides_btn.toggled.connect(self._on_guides_toggled)
        self._guides_btn.hide()

        self._bg_btn = QPushButton("BG", self)
        self._bg_btn.setCheckable(True)
        self._bg_btn.setChecked(True)
        self._bg_btn.setStyleSheet(btn_style)
        self._bg_btn.setToolTip("Toggle Palette BG / Dark BG")
        self._bg_btn.toggled.connect(self.canvas.set_use_palette_bg)
        self._bg_btn.hide()

        self._outline_wipe_btn = QPushButton("Outline", self)
        self._outline_wipe_btn.setCheckable(True)
        self._outline_wipe_btn.setChecked(False)
        self._outline_wipe_btn.setStyleSheet(btn_style)
        self._outline_wipe_btn.setToolTip(
            "Toggle Outline Wipe project-wide for both the 16:9 preview and exported .ass / video.\n"
            "All non-fixed styles use their Highlight Outline color from Project Settings.\n"
            "Tip: Match a style's Highlight Outline to its Base Outline to keep it visually static, "
            "or open the .ass in ChromaLyric to toggle Outline Wipe per style."
        )
        self._outline_wipe_btn.toggled.connect(self.outline_wipe_toggled.emit)
        self._outline_wipe_btn.hide()

        self._close_btn = QPushButton("×", self)
        self._close_btn.setStyleSheet(btn_style)
        self._close_btn.setToolTip("Hide 16:9 Preview (View → 16:9 Live Preview or F9 to show)")
        self._close_btn.clicked.connect(self.hide)
        self._close_btn.hide()

        self._drag_mode: Optional[str] = None
        self._drag_origin: QPoint = QPoint()
        self._start_geo: QRect = QRect()
        self._pressed_on_hud: bool = False

    def set_outline_wipe_checked(self, enabled: bool) -> None:
        self._outline_wipe_btn.blockSignals(True)
        self._outline_wipe_btn.setChecked(bool(enabled))
        self._outline_wipe_btn.blockSignals(False)

    def _on_guides_toggled(self, checked: bool) -> None:
        self.canvas.set_show_border_guides(checked)
        self._settings.setValue("preview_show_border_guides", bool(checked))
        self._settings.sync()

    def _layout_children(self) -> None:
        self.canvas.setGeometry(self.rect())
        w = self.width()
        self._close_btn.setGeometry(w - 28, 6, 22, 22)
        self._outline_wipe_btn.setGeometry(w - 84, 6, 52, 22)
        self._bg_btn.setGeometry(w - 120, 6, 32, 22)
        self._guides_btn.setGeometry(w - 166, 6, 42, 22)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout_children()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._layout_children()
        self.visibility_changed.emit(True)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def enterEvent(self, event) -> None:
        self._guides_btn.show()
        self._bg_btn.show()
        self._outline_wipe_btn.show()
        self._close_btn.show()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if self._drag_mode is None:
            self._guides_btn.hide()
            self._bg_btn.hide()
            self._outline_wipe_btn.hide()
            self._close_btn.hide()
        super().leaveEvent(event)

    def _edge_at(self, pos: QPoint) -> str:
        x, y = pos.x(), pos.y()
        w, h = self.width(), self.height()
        left = x <= RESIZE_MARGIN
        right = x >= w - RESIZE_MARGIN
        top = y <= RESIZE_MARGIN
        bottom = y >= h - RESIZE_MARGIN
        if bottom and right:
            return "br"
        if bottom and left:
            return "bl"
        if top and right:
            return "tr"
        if top and left:
            return "tl"
        if right:
            return "r"
        if left:
            return "l"
        if bottom:
            return "b"
        if top:
            return "t"
        return "move"

    def _cursor_for_edge(self, edge: str) -> Qt.CursorShape:
        return {
            "br": Qt.CursorShape.SizeFDiagCursor,
            "tl": Qt.CursorShape.SizeFDiagCursor,
            "bl": Qt.CursorShape.SizeBDiagCursor,
            "tr": Qt.CursorShape.SizeBDiagCursor,
            "l": Qt.CursorShape.SizeHorCursor,
            "r": Qt.CursorShape.SizeHorCursor,
            "t": Qt.CursorShape.SizeVerCursor,
            "b": Qt.CursorShape.SizeVerCursor,
        }.get(edge, Qt.CursorShape.SizeAllCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            self._drag_mode = self._edge_at(pos.toPoint())
            self._drag_origin = event.globalPosition().toPoint()
            self._start_geo = self.geometry()
            self._pressed_on_hud = (
                self._drag_mode == "move"
                and self.canvas.hud_rect_widget().contains(pos)
            )
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_mode is None:
            pos = event.position()
            if self.canvas.hud_rect_widget().contains(pos):
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                self.setCursor(self._cursor_for_edge(self._edge_at(pos.toPoint())))
            return

        delta = event.globalPosition().toPoint() - self._drag_origin
        g = QRect(self._start_geo)

        if self._drag_mode == "move":
            self.move(g.topLeft() + delta)
            return

        # Compute new width locked to strict 16:9 aspect ratio
        if "r" in self._drag_mode:
            new_w = max(320, g.width() + delta.x())
            new_h = max(180, int(round(new_w / ASPECT_16_9)))
            if "t" in self._drag_mode:
                self.setGeometry(g.left(), g.bottom() - new_h + 1, new_w, new_h)
            else:
                self.setGeometry(g.left(), g.top(), new_w, new_h)
        elif "l" in self._drag_mode:
            new_w = max(320, g.width() - delta.x())
            new_h = max(180, int(round(new_w / ASPECT_16_9)))
            new_left = g.right() - new_w + 1
            if "t" in self._drag_mode:
                self.setGeometry(new_left, g.bottom() - new_h + 1, new_w, new_h)
            else:
                self.setGeometry(new_left, g.top(), new_w, new_h)
        elif self._drag_mode == "b":
            new_h = max(180, g.height() + delta.y())
            new_w = max(320, int(round(new_h * ASPECT_16_9)))
            self.setGeometry(g.left(), g.top(), new_w, new_h)
        elif self._drag_mode == "t":
            new_h = max(180, g.height() - delta.y())
            new_w = max(320, int(round(new_h * ASPECT_16_9)))
            self.setGeometry(g.left(), g.bottom() - new_h + 1, new_w, new_h)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if (
            self._pressed_on_hud
            and event.button() == Qt.MouseButton.LeftButton
            and (event.globalPosition().toPoint() - self._drag_origin).manhattanLength() <= 4
            and self.canvas.hud_rect_widget().contains(event.position())
        ):
            self._guides_btn.toggle()
        self._pressed_on_hud = False
        self._drag_mode = None
        if not self.rect().contains(event.position().toPoint()):
            self._guides_btn.hide()
            self._bg_btn.hide()
            self._outline_wipe_btn.hide()
            self._close_btn.hide()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.toLocalFile().lower().endswith(".kbp"):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                local = url.toLocalFile()
                if local.lower().endswith(".kbp"):
                    self.kbp_dropped.emit(local)
                    event.acceptProposedAction()
                    return
        event.ignore()
