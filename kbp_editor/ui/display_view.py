from __future__ import annotations

from typing import List, Optional, Set, Tuple

from PySide6.QtCore import Qt, QLineF, QRectF, Signal
from PySide6.QtGui import QColor, QFont, QKeyEvent, QMouseEvent, QPainter, QPen, QWheelEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollBar,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..model import (
    DEFAULT_GAP_THRESHOLD_CS,
    DEFAULT_OPTIMIZED_LEAD_IN_CS,
    KbpProject,
    Line,
)
from .common import (
    make_app_settings,
    paint_time_grid_and_ruler,
    repaint_playhead_strip,
    style_label_color,
)


LABEL_COL_W = 240
RULER_H = 28
ROW_H = 26
PAGE_HDR_H = 24
PAGE_GAP = 4
HANDLE_HIT_PX = 8
SNAP_THRESHOLD_PX = 10


DEFAULT_DISPLAY_PX_PER_CS = 0.25


class _DisplayTimelineCanvas(QWidget):
    """Interactive horizontal Display/Remove timeline canvas."""

    playhead_scrubbed = Signal(float)
    scrub_drag_started = Signal()
    scrub_drag_ended = Signal()
    selection_changed = Signal(int, int)      # page_idx, line_idx
    project_mutated = Signal(str)             # undo action description
    viewport_changed = Signal(float, float)   # start_cs, span_cs

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.project: Optional[KbpProject] = None
        self.playhead_cs: float = 0.0
        self._painted_playhead_x: Optional[float] = None
        self.selected_page: int = 0
        self.selected_line: int = 0
        self.selected_lines: Set[Tuple[int, int]] = set()
        self._anchor_line: Optional[Tuple[int, int]] = None

        self.px_per_cs: float = 0.25  # 25 px per second
        self.scroll_x_cs: float = 0.0
        self.scroll_y_px: int = 0

        self.page_display_mode: bool = False
        self.page_removal_mode: bool = False
        self.drag_whole_window_mode: bool = False
        self.snap_gapless_mode: bool = True
        self.gap_threshold_cs: int = DEFAULT_GAP_THRESHOLD_CS

        self._rows: List[Tuple[int, int, int, Line]] = []
        self._page_headers: List[Tuple[int, int]] = []  # (raw_y, page_idx)
        self._content_h: int = 0

        self._drag_mode: Optional[str] = None  # "scrub", "start", "end", "window", "pan", "label_select"
        self._scrub_press_x: float = 0.0
        self._scrub_drag_active: bool = False
        self._drag_button: Optional[Qt.MouseButton] = None
        self._drag_page: int = 0
        self._drag_line: int = 0
        self._drag_start_cs: int = 0
        self._drag_multi: bool = False
        self._drag_collapse_target: Optional[Tuple[int, int]] = None
        self._drag_changed: bool = False
        self._drag_orig_windows: dict[Tuple[int, int], Tuple[int, int]] = {}
        self._snap_guide_cs: Optional[int] = None
        self._pan_start_x: float = 0.0
        self._pan_start_scroll: float = 0.0

        self._font_ruler = QFont("Segoe UI", 8)
        self._font_hdr = QFont("Segoe UI", 9, QFont.Weight.Bold)
        self._font_row = QFont("Segoe UI", 9)
        self._font_badge = QFont("Segoe UI", 8, QFont.Weight.Bold)
        self._pen_divider = QPen(QColor(70, 75, 86), 1)
        self._pen_border_sel = QPen(QColor(255, 255, 255), 1)
        self._pen_border_norm = QPen(QColor(55, 60, 70), 1)
        self._pen_snap = QPen(QColor(52, 211, 153), 1.5, Qt.PenStyle.DashLine)
        self._pen_playhead = QPen(QColor(255, 70, 90), 2.0)

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _max_scroll_y(self) -> int:
        return max(0, self._content_h - self.height() + 40)

    def _clamp_scroll_y(self, y: int) -> int:
        return max(0, min(self._max_scroll_y(), int(y)))

    def _ordered_line_coords(self) -> List[Tuple[int, int]]:
        return [(p_idx, l_idx) for _, p_idx, l_idx, _ in self._rows]

    def _is_valid_coord(self, coord: Tuple[int, int]) -> bool:
        if not self.project:
            return False
        p_idx, l_idx = coord
        return 0 <= p_idx < len(self.project.pages) and 0 <= l_idx < len(self.project.pages[p_idx].lines)

    def effective_selected_lines(self) -> List[Tuple[int, int]]:
        valid = sorted(c for c in self.selected_lines if self._is_valid_coord(c))
        if valid:
            return valid
        primary = (self.selected_page, self.selected_line)
        if self._is_valid_coord(primary):
            return [primary]
        return []

    def select_single(self, page_idx: int, line_idx: int, *, emit: bool = False) -> None:
        self.selected_page = page_idx
        self.selected_line = line_idx
        coord = (page_idx, line_idx)
        if self._is_valid_coord(coord):
            self.selected_lines = {coord}
            self._anchor_line = coord
        else:
            self.selected_lines = set()
            self._anchor_line = None
        if emit:
            self.selection_changed.emit(page_idx, line_idx)

    def toggle_line_selection(self, page_idx: int, line_idx: int, *, emit: bool = False) -> None:
        coord = (page_idx, line_idx)
        if not self._is_valid_coord(coord):
            return
        cur = set(self.effective_selected_lines())
        if coord in cur:
            if len(cur) > 1:
                cur.remove(coord)
                if (self.selected_page, self.selected_line) == coord:
                    nxt = sorted(cur)[0]
                    self.selected_page, self.selected_line = nxt
        else:
            cur.add(coord)
            self.selected_page = page_idx
            self.selected_line = line_idx
            self._anchor_line = coord
        self.selected_lines = cur
        if emit:
            self.selection_changed.emit(self.selected_page, self.selected_line)

    def select_range_to(
        self,
        target: Tuple[int, int],
        *,
        additive: bool = False,
        emit: bool = False,
    ) -> None:
        if not self._is_valid_coord(target):
            return
        ordered = self._ordered_line_coords()
        if not ordered:
            return
        anchor = (
            self._anchor_line
            if (self._anchor_line is not None and self._is_valid_coord(self._anchor_line))
            else (self.selected_page, self.selected_line)
        )
        if anchor not in ordered:
            anchor = target
        i0 = ordered.index(anchor)
        i1 = ordered.index(target)
        span = set(ordered[min(i0, i1) : max(i0, i1) + 1])
        if additive:
            cur = set(self.effective_selected_lines())
            cur.update(span)
            self.selected_lines = cur
        else:
            self.selected_lines = span
        self.selected_page, self.selected_line = target
        if self._anchor_line is None or not self._is_valid_coord(self._anchor_line):
            self._anchor_line = anchor
        if emit:
            self.selection_changed.emit(self.selected_page, self.selected_line)

    def select_page_lines(
        self,
        page_idx: int,
        *,
        additive: bool = False,
        range_extend: bool = False,
        emit: bool = False,
    ) -> None:
        if not self.project or not (0 <= page_idx < len(self.project.pages)):
            return
        page = self.project.pages[page_idx]
        if not page.lines:
            return
        page_coords = [(page_idx, li) for li in range(len(page.lines))]
        if range_extend:
            anchor = (
                self._anchor_line
                if (self._anchor_line is not None and self._is_valid_coord(self._anchor_line))
                else (self.selected_page, self.selected_line)
            )
            target = page_coords[-1] if page_idx >= anchor[0] else page_coords[0]
            self.select_range_to(target, additive=additive, emit=emit)
            return
        if additive:
            cur = set(self.effective_selected_lines())
            if set(page_coords).issubset(cur) and len(cur) > len(page_coords):
                cur.difference_update(page_coords)
                self.selected_page, self.selected_line = sorted(cur)[0]
            else:
                cur.update(page_coords)
                self.selected_page, self.selected_line = page_coords[0]
                self._anchor_line = page_coords[0]
            self.selected_lines = cur
            if emit:
                self.selection_changed.emit(self.selected_page, self.selected_line)
            return
        self.selected_lines = set(page_coords)
        self.selected_page = page_idx
        self.selected_line = 0
        self._anchor_line = (page_idx, 0)
        if emit:
            self.selection_changed.emit(self.selected_page, self.selected_line)

    def select_all_lines(self, *, emit: bool = False) -> None:
        ordered = self._ordered_line_coords()
        if not ordered:
            return
        self.selected_lines = set(ordered)
        if not self._is_valid_coord((self.selected_page, self.selected_line)):
            self.selected_page, self.selected_line = ordered[0]
        if self._anchor_line is None or not self._is_valid_coord(self._anchor_line):
            self._anchor_line = (self.selected_page, self.selected_line)
        if emit:
            self.selection_changed.emit(self.selected_page, self.selected_line)

    def _abort_drag(self, revert: bool = True) -> None:
        if self._drag_mode is None:
            return
        if revert and self._drag_mode in ("start", "end", "window") and self.project and self._drag_orig_windows:
            for (p_idx, l_idx), (orig_s, orig_e) in self._drag_orig_windows.items():
                if 0 <= p_idx < len(self.project.pages):
                    page = self.project.pages[p_idx]
                    if 0 <= l_idx < len(page.lines):
                        page.lines[l_idx].display_start = orig_s
                        page.lines[l_idx].display_end = orig_e
        if self._drag_mode in ("pan", "window"):
            self.setCursor(Qt.CursorShape.ArrowCursor)
        if self._scrub_drag_active:
            self._scrub_drag_active = False
            self.scrub_drag_ended.emit()
        self._drag_mode = None
        self._drag_button = None
        self._drag_multi = False
        self._drag_collapse_target = None
        self._drag_changed = False
        self._drag_orig_windows.clear()
        self._snap_guide_cs = None
        self.update()

    def set_project(self, project: Optional[KbpProject]) -> None:
        self._abort_drag(revert=False)
        self.project = project
        self._rebuild_rows()
        self.scroll_y_px = self._clamp_scroll_y(self.scroll_y_px)
        self.update()

    def _rebuild_rows(self) -> None:
        self._rows.clear()
        self._page_headers.clear()
        if not self.project:
            self._content_h = 0
            return
        y = RULER_H + 2
        for p_idx, page in enumerate(self.project.pages):
            self._page_headers.append((y, p_idx))
            y += PAGE_HDR_H
            for l_idx, line in enumerate(page.lines):
                self._rows.append((y, p_idx, l_idx, line))
                y += ROW_H
            y += PAGE_GAP
        self._content_h = y

    def view_span_cs(self) -> float:
        return max(100.0, (self.width() - LABEL_COL_W) / max(1e-6, self.px_per_cs))

    def _emit_viewport(self) -> None:
        self.viewport_changed.emit(self.scroll_x_cs, self.view_span_cs())

    def set_scroll_x_cs(self, cs: float) -> None:
        self.scroll_x_cs = max(0.0, float(cs))
        self._emit_viewport()
        self.update()

    def center_on_cs(self, cs: float) -> None:
        self.set_scroll_x_cs(cs - self.view_span_cs() * 0.5)

    def scroll_to_row(self, page_idx: int, line_idx: int) -> None:
        for raw_y, p_idx, l_idx, line in self._rows:
            if p_idx == page_idx and l_idx == line_idx:
                if not line.is_spacer:
                    mid_cs = (line.display_start + line.display_end) * 0.5
                    self.center_on_cs(mid_cs)
                # Also ensure vertically visible
                if raw_y - self.scroll_y_px < RULER_H or raw_y - self.scroll_y_px + ROW_H > self.height():
                    self.scroll_y_px = self._clamp_scroll_y(raw_y - RULER_H - 60)
                self.update()
                return

    def cs_to_x(self, cs: float) -> float:
        return LABEL_COL_W + (cs - self.scroll_x_cs) * self.px_per_cs

    def x_to_cs(self, x: float) -> int:
        return max(0, int(round(self.scroll_x_cs + (x - LABEL_COL_W) / max(1e-6, self.px_per_cs))))

    def x_to_cs_float(self, x: float) -> float:
        return max(0.0, self.scroll_x_cs + (x - LABEL_COL_W) / max(1e-6, self.px_per_cs))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._emit_viewport()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        clip = event.rect()
        if not clip.isEmpty():
            painter.setClipRect(clip)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        w = self.width()
        h = self.height()
        painter.fillRect(0, 0, w, h, QColor(24, 26, 31))

        if not self.project:
            painter.setPen(QColor(150, 155, 165))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Drag & drop a .kbp file anywhere to edit Display / Remove windows.")
            return

        clip_top = float(clip.top()) if not clip.isEmpty() else 0.0
        clip_bot = float(clip.bottom()) if not clip.isEmpty() else float(h)
        clip_left = float(clip.left()) if not clip.isEmpty() else None
        clip_right = float(clip.right()) if not clip.isEmpty() else None

        paint_time_grid_and_ruler(
            painter,
            x_offset=LABEL_COL_W,
            width=w,
            ruler_h=RULER_H,
            total_h=h,
            scroll_left_cs=self.scroll_x_cs,
            px_per_cs=self.px_per_cs,
            clip_left=clip_left,
            clip_right=clip_right,
            draw_minor_grid=True,
        )
        self._paint_rows(painter, w, h, clip_top=clip_top, clip_bot=clip_bot)
        self._paint_ruler_header(painter, w, h)
        if self._snap_guide_cs is not None:
            self._paint_snap_guide(painter, h, self._snap_guide_cs)
        self._paint_playhead(painter, h)

    def _paint_ruler_header(self, painter: QPainter, w: int, h: int) -> None:
        painter.fillRect(0, 0, min(w, LABEL_COL_W), RULER_H, QColor(33, 37, 44))
        painter.setPen(self._pen_divider)
        painter.drawLine(0, RULER_H - 1, w, RULER_H - 1)
        painter.drawLine(LABEL_COL_W, 0, LABEL_COL_W, h)

        painter.setFont(self._font_ruler)
        sel_count = len(self.effective_selected_lines())
        if sel_count > 1:
            painter.setPen(QColor(135, 206, 250))
            hdr_text = f"Page / Line ({sel_count} selected)"
        else:
            painter.setPen(QColor(175, 182, 195))
            hdr_text = "Page / Line (click to jump)"
        painter.drawText(8, 0, LABEL_COL_W - 16, RULER_H, Qt.AlignmentFlag.AlignVCenter, hdr_text)

    def _paint_rows(
        self,
        painter: QPainter,
        w: int,
        h: int,
        *,
        clip_top: float = 0.0,
        clip_bot: Optional[float] = None,
    ) -> None:
        vis_top = max(float(RULER_H), clip_top)
        vis_bot = float(h) if clip_bot is None else min(float(h), clip_bot)
        timeline_w = max(0, w - LABEL_COL_W)

        # 1. Paint Page section headers matching the Lyrics Wiping left bar
        painter.setFont(self._font_hdr)
        for raw_y, p_idx in self._page_headers:
            y = raw_y - self.scroll_y_px
            if y + PAGE_HDR_H < vis_top or y > vis_bot:
                continue
            has_lead_in = bool(self.project and self.project.pages[p_idx].starts_with_marker())
            hdr_bg = QColor(34, 58, 48) if has_lead_in else QColor(34, 40, 52)
            hdr_fg = QColor(135, 225, 175) if has_lead_in else QColor(155, 185, 225)
            # Subtle full-row divider bar + rich Page header in left column
            painter.fillRect(0, y, LABEL_COL_W, PAGE_HDR_H, hdr_bg)
            if timeline_w > 0:
                painter.fillRect(LABEL_COL_W + 1, y, timeline_w, PAGE_HDR_H, QColor(hdr_bg.red(), hdr_bg.green(), hdr_bg.blue(), 65))
            painter.setPen(hdr_fg)
            painter.drawText(8, y, LABEL_COL_W - 14, PAGE_HDR_H, Qt.AlignmentFlag.AlignVCenter, f"Page {p_idx + 1}")

        # 2. Paint individual lyric line rows
        painter.setFont(self._font_row)
        fm = painter.fontMetrics()
        sel_set = set(self.effective_selected_lines())
        multi_sel = len(sel_set) > 1

        for raw_y, p_idx, l_idx, line in self._rows:
            y = raw_y - self.scroll_y_px
            if y + ROW_H < vis_top or y > vis_bot:
                continue

            is_primary = (p_idx == self.selected_page and l_idx == self.selected_line)
            is_selected = (p_idx, l_idx) in sel_set
            is_sel_page = (p_idx == self.selected_page)

            if is_primary:
                bg = QColor(43, 91, 132)
                timeline_bg = QColor(50, 128, 196, 125)
            elif is_selected:
                bg = QColor(36, 74, 108)
                timeline_bg = QColor(44, 112, 174, 100)
            elif is_sel_page:
                bg = QColor(28, 32, 40)
                timeline_bg = QColor(30, 35, 44)
            else:
                bg = QColor(25, 28, 34)
                timeline_bg = QColor(25, 28, 34) if p_idx % 2 == 0 else QColor(22, 24, 30)
            painter.fillRect(0, y, LABEL_COL_W, ROW_H - 1, bg)
            if is_selected and multi_sel:
                painter.fillRect(0, y, 3, ROW_H - 1, QColor(100, 195, 255))
            if timeline_w > 0:
                painter.fillRect(LABEL_COL_W + 1, y, timeline_w, ROW_H - 1, timeline_bg)
                if is_selected:
                    rail_color = QColor(105, 185, 250, 130) if is_primary else QColor(90, 165, 230, 95)
                    painter.fillRect(LABEL_COL_W + 1, y, timeline_w, 1, rail_color)
                    painter.fillRect(LABEL_COL_W + 1, y + ROW_H - 2, timeline_w, 1, rail_color)

            painter.save()
            painter.setClipRect(0, y, LABEL_COL_W - 2, ROW_H)
            if line.is_spacer:
                txt = "(blank spacer)"
            else:
                raw_text = line.full_text.strip() or "(empty)"
                zone_arrow = ""
                if self.project and self.project.duet_mode:
                    zone_arrow = "↓" if self.project.line_duet_zone(l_idx, line) == "bottom" else "↑"
                if line.is_fixed:
                    txt = f"[{line.style}{zone_arrow}·Fixed] {raw_text}"
                elif line.style != "A" or zone_arrow:
                    txt = f"[{line.style}{zone_arrow}] {raw_text}"
                else:
                    txt = raw_text
            elided = fm.elidedText(txt, Qt.TextElideMode.ElideRight, LABEL_COL_W - 22)
            if is_selected:
                pen_c = QColor(255, 255, 255)
            elif line.is_spacer:
                pen_c = QColor(105, 112, 126)
            elif line.is_fixed:
                pen_c = QColor(140, 200, 225)
            elif line.style != "A":
                pen_c = style_label_color(line.style)
            else:
                pen_c = QColor(210, 216, 226)
            painter.setPen(pen_c)
            painter.drawText(16, y, LABEL_COL_W - 20, ROW_H - 1, Qt.AlignmentFlag.AlignVCenter, elided)
            painter.restore()

            if line.is_spacer or timeline_w <= 0:
                continue

            painter.save()
            painter.setClipRect(LABEL_COL_W + 1, y, timeline_w, ROW_H)

            x_disp_start = self.cs_to_x(line.display_start)
            x_syl_start = self.cs_to_x(line.first_syl_start)
            x_syl_end = self.cs_to_x(line.last_syl_end)
            x_disp_end = self.cs_to_x(line.display_end)

            bar_y = y + 4
            bar_h = ROW_H - 10

            if line.is_fixed:
                # Fixed-text lines don't wipe; render a solid calm blue-teal window bar
                painter.fillRect(QRectF(x_disp_start, bar_y, max(2.0, x_disp_end - x_disp_start), bar_h), QColor(68, 122, 148))
            else:
                first_timed_idx = self.project.pages[p_idx].first_timed_line_index if self.project else 0
                if x_syl_start > x_disp_start:
                    lead_color = (
                        QColor(85, 130, 105)
                        if (
                            l_idx == first_timed_idx
                            and self.project
                            and self.project.pages[p_idx].starts_with_marker()
                        )
                        else QColor(108, 114, 126)
                    )
                    painter.fillRect(QRectF(x_disp_start, bar_y, x_syl_start - x_disp_start, bar_h), lead_color)

                painter.fillRect(QRectF(x_syl_start, bar_y, max(2.0, x_syl_end - x_syl_start), bar_h), QColor(235, 132, 34))

                if x_disp_end > x_syl_end:
                    painter.fillRect(QRectF(x_syl_end, bar_y, x_disp_end - x_syl_end, bar_h), QColor(108, 114, 126))

            painter.setPen(self._pen_border_sel if is_selected else self._pen_border_norm)
            painter.drawRect(QRectF(x_disp_start, bar_y, max(2.0, x_disp_end - x_disp_start), bar_h))

            painter.fillRect(QRectF(x_disp_start - 2, bar_y - 1, 4, bar_h + 2), QColor(120, 210, 255))
            painter.fillRect(QRectF(x_disp_end - 2, bar_y - 1, 4, bar_h + 2), QColor(255, 190, 110))
            painter.restore()

    def _paint_snap_guide(self, painter: QPainter, h: int, snap_cs: int) -> None:
        x = self.cs_to_x(snap_cs)
        if x < LABEL_COL_W:
            return
        painter.save()
        painter.setPen(self._pen_snap)
        painter.drawLine(QLineF(x, float(RULER_H), x, float(h)))
        badge_rect = QRectF(x + 4.0, float(RULER_H + 4), 52.0, 16.0)
        painter.fillRect(badge_rect, QColor(16, 85, 62, 220))
        painter.setPen(QColor(167, 243, 208))
        painter.setFont(self._font_badge)
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, "Gapless")
        painter.restore()

    def _paint_playhead(self, painter: QPainter, h: int) -> None:
        x = self.cs_to_x(self.playhead_cs)
        self._painted_playhead_x = x
        if x >= LABEL_COL_W:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(self._pen_playhead)
            painter.drawLine(QLineF(x, 0.0, x, float(h)))
            painter.restore()

    def _row_at_y(self, y: float) -> Tuple[Optional[str], int, int]:
        for raw_y, p_idx in self._page_headers:
            ry = raw_y - self.scroll_y_px
            if ry <= y <= ry + PAGE_HDR_H:
                return ("select_page", p_idx, 0)
        for raw_y, p_idx, l_idx, _ in self._rows:
            ry = raw_y - self.scroll_y_px
            if ry <= y <= ry + ROW_H:
                return ("select", p_idx, l_idx)
        return (None, self.selected_page, self.selected_line)

    def _hit_test(self, x: float, y: float) -> Tuple[Optional[str], int, int]:
        if y < RULER_H and x >= LABEL_COL_W:
            return ("scrub", self.selected_page, self.selected_line)
        if x < LABEL_COL_W:
            return self._row_at_y(y)
        for raw_y, p_idx, l_idx, line in self._rows:
            ry = raw_y - self.scroll_y_px
            if ry <= y <= ry + ROW_H:
                if line.is_spacer:
                    return ("select_scrub", p_idx, l_idx)
                x_s = self.cs_to_x(line.display_start)
                x_e = self.cs_to_x(line.display_end)
                d_s = abs(x - x_s)
                d_e = abs(x - x_e)
                if d_s <= HANDLE_HIT_PX or d_e <= HANDLE_HIT_PX:
                    return ("start" if d_s <= d_e else "end", p_idx, l_idx)
                if self.drag_whole_window_mode and x_s < x < x_e:
                    return ("window", p_idx, l_idx)
                return ("select_scrub", p_idx, l_idx)
        return (None, self.selected_page, self.selected_line)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self.project:
            return
        if self._drag_mode is not None:
            return
        pos = event.position()

        if event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            self._drag_mode = "pan"
            self._drag_button = event.button()
            self._pan_start_x = pos.x()
            self._pan_start_scroll = self.scroll_x_cs
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)

        hit, p_idx, l_idx = self._hit_test(pos.x(), pos.y())
        if hit is None:
            return

        if hit == "scrub":
            self._drag_mode = "scrub"
            self._scrub_press_x = pos.x()
            self._scrub_drag_active = False
            self._drag_button = event.button()
            cs = self.x_to_cs_float(pos.x())
            self.playhead_cs = cs
            self.playhead_scrubbed.emit(cs)
            self.update()
            return

        if hit == "select_page":
            if shift:
                self.select_page_lines(p_idx, additive=ctrl, range_extend=True, emit=True)
            elif ctrl:
                self.select_page_lines(p_idx, additive=True, emit=True)
            else:
                self.select_page_lines(p_idx, additive=False, emit=True)
                self.scroll_to_row(p_idx, 0)
                self._drag_mode = "label_select"
                self._drag_button = event.button()
            self.update()
            return

        if (ctrl or shift) and hit in ("select", "select_scrub", "start", "end", "window"):
            if shift:
                self.select_range_to((p_idx, l_idx), additive=ctrl, emit=True)
            elif ctrl:
                self.toggle_line_selection(p_idx, l_idx, emit=True)
            self.update()
            return

        if hit == "select":
            # Clicking the left label immediately jumps the timeline to that line!
            self.select_single(p_idx, l_idx, emit=True)
            self.scroll_to_row(p_idx, l_idx)
            self._drag_mode = "label_select"
            self._drag_button = event.button()
            self.update()
            return

        if hit == "select_scrub":
            self.select_single(p_idx, l_idx, emit=True)
            self._drag_mode = "scrub"
            self._scrub_press_x = pos.x()
            self._scrub_drag_active = False
            self._drag_button = event.button()
            cs = self.x_to_cs_float(pos.x())
            self.playhead_cs = cs
            self.playhead_scrubbed.emit(cs)
            self.update()
            return

        if hit in ("start", "end", "window"):
            cur_sel = self.effective_selected_lines()
            if (p_idx, l_idx) in cur_sel and len(cur_sel) > 1:
                self.selected_page = p_idx
                self.selected_line = l_idx
                self._drag_multi = True
                self._drag_collapse_target = (p_idx, l_idx) if hit == "window" else None
                self.selection_changed.emit(p_idx, l_idx)
            else:
                self.select_single(p_idx, l_idx, emit=True)
                self._drag_multi = False
                self._drag_collapse_target = None

            self._drag_mode = hit
            self._drag_button = event.button()
            self._drag_page = p_idx
            self._drag_line = l_idx
            self._drag_start_cs = self.x_to_cs(pos.x())
            self._drag_changed = False
            self._drag_orig_windows = {}
            if self._drag_multi:
                for sp, sl in self.effective_selected_lines():
                    ln = self.project.pages[sp].lines[sl]
                    if not ln.is_spacer:
                        self._drag_orig_windows[(sp, sl)] = (ln.display_start, ln.display_end)
            elif (hit == "start" and self.page_display_mode) or (hit == "end" and self.page_removal_mode):
                if 0 <= p_idx < len(self.project.pages):
                    page = self.project.pages[p_idx]
                    for li, ln in enumerate(page.lines):
                        if not ln.is_spacer:
                            self._drag_orig_windows[(p_idx, li)] = (ln.display_start, ln.display_end)
            elif self._is_valid_coord((p_idx, l_idx)):
                ln = self.project.pages[p_idx].lines[l_idx]
                if not ln.is_spacer:
                    self._drag_orig_windows[(p_idx, l_idx)] = (ln.display_start, ln.display_end)
            if hit == "window":
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.update()

    def _snap_drag_cs(
        self,
        cs: int,
        mode: str,
        page_idx: int,
        line_idx: int,
        min_cs: int,
        max_cs: Optional[int],
    ) -> Tuple[int, Optional[int]]:
        """Snap a dragged display handle to a gapless adjacent-page boundary when within SNAP_THRESHOLD_PX."""
        if not self.snap_gapless_mode or self.project is None:
            return (cs, None)

        candidates: List[int] = []
        if mode == "start":
            primary = self.project.gapless_page_start(page_idx)
            if primary is not None:
                candidates.append(primary)
            if not self.page_display_mode and page_idx > 0:
                row_clear = self.project._prior_pages_row_clear_constraint(page_idx, line_idx)
                if row_clear > 0 and row_clear not in candidates:
                    candidates.append(row_clear)
        elif mode == "end":
            primary = self.project.gapless_page_end(page_idx)
            if primary is not None:
                candidates.append(primary)

        x_cur = self.cs_to_x(cs)
        best_cand: Optional[int] = None
        best_dist: Optional[float] = None
        for cand in candidates:
            if cand < min_cs:
                continue
            if max_cs is not None and cand > max_cs:
                continue
            dist = abs(self.cs_to_x(cand) - x_cur)
            if dist <= SNAP_THRESHOLD_PX and (best_dist is None or dist < best_dist):
                best_dist = dist
                best_cand = cand

        if best_cand is not None:
            return (best_cand, best_cand)
        return (cs, None)

    def _snap_window_drag_delta(
        self,
        raw_delta: int,
        page_idx: int,
        line_idx: int,
        orig_s: int,
        orig_e: int,
        min_d: int,
        max_d: Optional[int],
    ) -> Tuple[int, Optional[int]]:
        """Snap a dragged whole-window bar so either edge hits a gapless boundary within SNAP_THRESHOLD_PX."""
        if not self.snap_gapless_mode or self.project is None:
            return (raw_delta, None)

        start_candidates: List[int] = []
        primary_s = self.project.gapless_page_start(page_idx)
        if primary_s is not None:
            start_candidates.append(primary_s)
        if page_idx > 0:
            row_clear = self.project._prior_pages_row_clear_constraint(page_idx, line_idx)
            if row_clear > 0 and row_clear not in start_candidates:
                start_candidates.append(row_clear)

        end_candidates: List[int] = []
        primary_e = self.project.gapless_page_end(page_idx)
        if primary_e is not None:
            end_candidates.append(primary_e)

        x_cur_s = self.cs_to_x(orig_s + raw_delta)
        x_cur_e = self.cs_to_x(orig_e + raw_delta)
        best_delta: Optional[int] = None
        best_cand: Optional[int] = None
        best_dist: Optional[float] = None

        for cand in start_candidates:
            d = cand - orig_s
            if d < min_d or (max_d is not None and d > max_d):
                continue
            dist = abs(self.cs_to_x(cand) - x_cur_s)
            if dist <= SNAP_THRESHOLD_PX and (best_dist is None or dist < best_dist):
                best_dist = dist
                best_delta = d
                best_cand = cand

        for cand in end_candidates:
            d = cand - orig_e
            if d < min_d or (max_d is not None and d > max_d):
                continue
            dist = abs(self.cs_to_x(cand) - x_cur_e)
            if dist <= SNAP_THRESHOLD_PX and (best_dist is None or dist < best_dist):
                best_dist = dist
                best_delta = d
                best_cand = cand

        if best_delta is not None:
            return (best_delta, best_cand)
        return (raw_delta, None)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self.project:
            return
        pos = event.position()

        if self._drag_mode is None:
            hit, _, _ = self._hit_test(pos.x(), pos.y())
            if hit in ("start", "end"):
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            elif hit == "window":
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            elif hit in ("select", "select_page"):
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            return

        if self._drag_mode == "pan":
            dx = pos.x() - self._pan_start_x
            self.set_scroll_x_cs(self._pan_start_scroll - dx / max(1e-6, self.px_per_cs))
            return

        if self._drag_mode == "label_select":
            kind, p_idx, l_idx = self._row_at_y(pos.y())
            if kind is None:
                return
            prev_sel = set(self.selected_lines)
            prev_primary = (self.selected_page, self.selected_line)
            if kind == "select_page":
                self.select_page_lines(p_idx, additive=False, range_extend=True, emit=False)
            else:
                self.select_range_to((p_idx, l_idx), additive=False, emit=False)
            if self.selected_lines != prev_sel or (self.selected_page, self.selected_line) != prev_primary:
                self.selection_changed.emit(self.selected_page, self.selected_line)
                self.update()
            return

        if self._drag_mode == "scrub":
            if not self._scrub_drag_active:
                if abs(pos.x() - self._scrub_press_x) < 4.0:
                    return
                self._scrub_drag_active = True
                self.scrub_drag_started.emit()
            cs = self.x_to_cs_float(pos.x())
            self.playhead_cs = cs
            self.playhead_scrubbed.emit(cs)
            self.update()
            return

        if not self._drag_orig_windows:
            return
        cs = self.x_to_cs(pos.x())
        page = self.project.pages[self._drag_page]
        line = page.lines[self._drag_line]

        if self._drag_mode == "start":
            if self._drag_multi:
                orig_as, orig_ae = self._drag_orig_windows[(self._drag_page, self._drag_line)]
                anchor_cap = orig_ae if line.is_fixed else line.first_syl_start
                snapped_cs, self._snap_guide_cs = self._snap_drag_cs(
                    cs, "start", self._drag_page, self._drag_line, 0, anchor_cap
                )
                delta = snapped_cs - orig_as
                for (p, l), (orig_s, orig_e) in self._drag_orig_windows.items():
                    ln = self.project.pages[p].lines[l]
                    cap = orig_e if ln.is_fixed else ln.first_syl_start
                    ln.display_start = max(0, min(orig_s + delta, cap))
                self._drag_changed = any(
                    (self.project.pages[p].lines[l].display_start, self.project.pages[p].lines[l].display_end) != orig
                    for (p, l), orig in self._drag_orig_windows.items()
                )
                self.update()
                return
            cap_cs = (
                page.first_syl_start
                if self.page_display_mode
                else (line.display_end if line.is_fixed else line.first_syl_start)
            )
            cs, self._snap_guide_cs = self._snap_drag_cs(cs, "start", self._drag_page, self._drag_line, 0, cap_cs)
            if self.page_display_mode:
                clamped = min(cs, page.first_syl_start)
                for ln in page.lines:
                    if ln.is_spacer:
                        continue
                    cap = ln.display_end if ln.is_fixed else ln.first_syl_start
                    ln.display_start = max(0, min(clamped, cap))
            elif not line.is_spacer:
                cap = line.display_end if line.is_fixed else line.first_syl_start
                line.display_start = max(0, min(cs, cap))
            self._drag_changed = True
            self.update()
        elif self._drag_mode == "end":
            if self._drag_multi:
                orig_as, orig_ae = self._drag_orig_windows[(self._drag_page, self._drag_line)]
                anchor_floor = orig_as if line.is_fixed else line.last_syl_end
                snapped_cs, self._snap_guide_cs = self._snap_drag_cs(
                    cs, "end", self._drag_page, self._drag_line, anchor_floor, None
                )
                delta = snapped_cs - orig_ae
                for (p, l), (orig_s, orig_e) in self._drag_orig_windows.items():
                    ln = self.project.pages[p].lines[l]
                    floor_cs = orig_s if ln.is_fixed else ln.last_syl_end
                    ln.display_end = max(floor_cs, orig_e + delta)
                self._drag_changed = any(
                    (self.project.pages[p].lines[l].display_start, self.project.pages[p].lines[l].display_end) != orig
                    for (p, l), orig in self._drag_orig_windows.items()
                )
                self.update()
                return
            floor_target = (
                page.last_syl_end
                if self.page_removal_mode
                else (line.display_start if line.is_fixed else line.last_syl_end)
            )
            cs, self._snap_guide_cs = self._snap_drag_cs(cs, "end", self._drag_page, self._drag_line, floor_target, None)
            if self.page_removal_mode:
                clamped = max(cs, page.last_syl_end)
                for ln in page.lines:
                    if ln.is_spacer:
                        continue
                    floor_cs = ln.display_start if ln.is_fixed else ln.last_syl_end
                    ln.display_end = max(clamped, floor_cs)
            elif not line.is_spacer:
                floor_cs = line.display_start if line.is_fixed else line.last_syl_end
                line.display_end = max(cs, floor_cs)
            self._drag_changed = True
            self.update()
        elif self._drag_mode == "window":
            raw_delta = cs - self._drag_start_cs
            orig_as, orig_ae = self._drag_orig_windows[(self._drag_page, self._drag_line)]
            if line.is_fixed:
                a_min_d, a_max_d = -orig_as, None
            else:
                a_min_d = max(-orig_as, line.last_syl_end - orig_ae)
                a_max_d = line.first_syl_start - orig_as
            delta, self._snap_guide_cs = self._snap_window_drag_delta(
                raw_delta, self._drag_page, self._drag_line, orig_as, orig_ae, a_min_d, a_max_d
            )
            for (p, l), (orig_s, orig_e) in self._drag_orig_windows.items():
                ln = self.project.pages[p].lines[l]
                if ln.is_fixed:
                    eff_d = max(-orig_s, delta)
                    ln.display_start = orig_s + eff_d
                    ln.display_end = orig_e + eff_d
                else:
                    min_d = max(-orig_s, ln.last_syl_end - orig_e)
                    max_d = ln.first_syl_start - orig_s
                    if min_d <= max_d:
                        eff_d = max(min_d, min(max_d, delta))
                        ln.display_start = orig_s + eff_d
                        ln.display_end = orig_e + eff_d
                    else:
                        ln.display_start = max(0, min(orig_s + delta, ln.first_syl_start))
                        ln.display_end = max(ln.display_start, max(ln.last_syl_end, orig_e + delta))
            self._drag_changed = any(
                (self.project.pages[p].lines[l].display_start, self.project.pages[p].lines[l].display_end) != orig
                for (p, l), orig in self._drag_orig_windows.items()
            )
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag_mode is None:
            return
        if self._drag_button is not None and event.button() != self._drag_button:
            return
        drag_mode = self._drag_mode
        had_snap_guide = self._snap_guide_cs is not None
        self._snap_guide_cs = None
        if drag_mode in ("pan", "window"):
            self.setCursor(Qt.CursorShape.ArrowCursor)
        actually_changed = False
        if drag_mode in ("start", "end", "window") and self.project and self._drag_orig_windows:
            actually_changed = any(
                (self.project.pages[p].lines[l].display_start, self.project.pages[p].lines[l].display_end) != orig
                for (p, l), orig in self._drag_orig_windows.items()
            )
            if actually_changed:
                if drag_mode == "window":
                    scope = (
                        f"{len(self._drag_orig_windows)} Lines"
                        if self._drag_multi
                        else f"P{self._drag_page + 1} L{self._drag_line + 1}"
                    )
                    self.project_mutated.emit(f"Adjust Display Window ({scope})")
                else:
                    kind = "Display Start" if drag_mode == "start" else "Display End"
                    if self._drag_multi:
                        scope = f"{len(self._drag_orig_windows)} Lines"
                    elif (drag_mode == "start" and self.page_display_mode) or (
                        drag_mode == "end" and self.page_removal_mode
                    ):
                        scope = f"Page {self._drag_page + 1}"
                    else:
                        scope = f"P{self._drag_page + 1} L{self._drag_line + 1}"
                    self.project_mutated.emit(f"Adjust {kind} ({scope})")
        if drag_mode == "window" and not actually_changed and self._drag_collapse_target is not None:
            self.select_single(*self._drag_collapse_target, emit=True)
            self.update()
        elif had_snap_guide:
            self.update()
        if self._scrub_drag_active:
            self._scrub_drag_active = False
            self.scrub_drag_ended.emit()
        self._drag_mode = None
        self._drag_button = None
        self._drag_multi = False
        self._drag_collapse_target = None
        self._drag_changed = False
        self._drag_orig_windows.clear()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            if self._drag_mode is not None:
                self._abort_drag(revert=True)
                event.accept()
                return
            if len(self.effective_selected_lines()) > 1:
                self.select_single(self.selected_page, self.selected_line, emit=True)
                self.update()
                event.accept()
                return
        if event.key() == Qt.Key.Key_A and (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.select_all_lines(emit=True)
            self.update()
            event.accept()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event) -> None:
        self._abort_drag(revert=True)
        super().focusOutEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor = 1.2 if delta > 0 else 1.0 / 1.2
            anchor_x = max(float(LABEL_COL_W), event.position().x())
            mouse_cs = self.x_to_cs_float(anchor_x)
            self.px_per_cs = max(0.03, min(4.0, self.px_per_cs * factor))
            self.set_scroll_x_cs(mouse_cs - (anchor_x - LABEL_COL_W) / self.px_per_cs)
        elif event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            step = -delta / max(0.05, self.px_per_cs) * 0.4
            self.set_scroll_x_cs(self.scroll_x_cs + step)
        else:
            self.scroll_y_px = self._clamp_scroll_y(self.scroll_y_px - int(delta * 0.5))
            self.update()


class DisplayRemoveView(QWidget):
    """Display / Remove Window tab with Reset to Default & Optimized Windows controls."""

    playhead_scrubbed = Signal(float)
    scrub_drag_started = Signal()
    scrub_drag_ended = Signal()
    selection_changed = Signal(int, int)
    project_mutated = Signal(str)
    viewport_changed = Signal(float, float)
    auto_reset_display_changed = Signal(bool)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.project: Optional[KbpProject] = None
        self._settings = make_app_settings()

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        bar1 = QHBoxLayout()
        self._page_disp_cb = QCheckBox("Page Display")
        self._page_disp_cb.setChecked(self._settings.value("display_page_display", False, type=bool))
        self._page_disp_cb.setToolTip("Drag one left handle to move display_start for the entire page")
        self._page_disp_cb.toggled.connect(self._on_modes_changed)
        bar1.addWidget(self._page_disp_cb)

        self._page_rem_cb = QCheckBox("Page Removal")
        self._page_rem_cb.setChecked(self._settings.value("display_page_removal", False, type=bool))
        self._page_rem_cb.setToolTip("Drag one right handle to move display_end for the entire page")
        self._page_rem_cb.toggled.connect(self._on_modes_changed)
        bar1.addWidget(self._page_rem_cb)

        self._drag_window_cb = QCheckBox("Drag Whole Window")
        self._drag_window_cb.setChecked(False)
        self._drag_window_cb.setToolTip(
            "Drag the body of a display bar to move both display_start and display_end together around the "
            "stationary syllable wipe bar (supports multi-selected lines). Off by default to prevent accidental shifts."
        )
        self._drag_window_cb.toggled.connect(self._on_modes_changed)
        bar1.addWidget(self._drag_window_cb)

        self._snap_gapless_cb = QCheckBox("Snap Gapless")
        self._snap_gapless_cb.setChecked(self._settings.value("display_snap_gapless", True, type=bool))
        self._snap_gapless_cb.setToolTip(
            "When dragging Display Start or Display End handles, magnetically snap to 1 cs after the previous page "
            "finishes (or 1 cs before the next page starts) for gapless transitions with zero overlap."
        )
        self._snap_gapless_cb.toggled.connect(self._on_modes_changed)
        bar1.addWidget(self._snap_gapless_cb)

        self._follow_cb = QCheckBox("Follow Playhead")
        self._follow_cb.setChecked(self._settings.value("display_follow_playhead", True, type=bool))
        self._follow_cb.toggled.connect(self._on_display_prefs_changed)
        bar1.addWidget(self._follow_cb)

        self._auto_reset_cb = QCheckBox("Auto Reset Display")
        self._auto_reset_cb.setChecked(True)
        self._auto_reset_cb.setToolTip(
            "When ON: automatically resets display windows & applies ➣➣➣ optimizations on every edit.\n"
            "When OFF: manual Display/Remove window control (and shows DISP/REM lines in Lyrics Wiping)."
        )
        self._auto_reset_cb.toggled.connect(self.auto_reset_display_changed.emit)
        bar1.addWidget(self._auto_reset_cb)

        bar1.addSpacing(12)
        btn_snap_s = QPushButton("Snap Start → Playhead")
        btn_snap_s.clicked.connect(self._snap_start_to_playhead)
        bar1.addWidget(btn_snap_s)

        btn_snap_e = QPushButton("Snap End → Playhead")
        btn_snap_e.clicked.connect(self._snap_end_to_playhead)
        bar1.addWidget(btn_snap_e)

        bar1.addSpacing(12)
        self._fixed_cb = QCheckBox("Fixed Text (No Wipe)")
        self._fixed_cb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._fixed_cb.setToolTip(
            "Toggle KBP Fixed Text mode (lowercase style letter) for the selected line(s).\n"
            "Fixed text stays visible across the page without wiping (e.g. singer labels)."
        )
        self._fixed_cb.toggled.connect(self._on_fixed_toggled)
        bar1.addWidget(self._fixed_cb)

        bar1.addSpacing(12)
        self._duet_mode_cb = QCheckBox("🎭 Duet Zones")
        self._duet_mode_cb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._duet_mode_cb.setToolTip(
            "Enable Split-Screen Duet Layout & Call-and-Response Windows:\n"
            "• Reserves Top Half (Rows 1–3) for [A] Singer 1 and Bottom Half (Rows 4–6) for [B] Singer 2\n"
            "• Places [C] Together in whichever zone is free (or full page when alone)\n"
            "• Auto-splits overloaded >3-line blocks and syncs Call & Response lead-ins together."
        )
        self._duet_mode_cb.toggled.connect(self._on_duet_mode_toggled)
        bar1.addWidget(self._duet_mode_cb)

        self._btn_duet_resplit = QPushButton("Re-Split && Align Zones")
        self._btn_duet_resplit.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_duet_resplit.setToolTip("Split any >3-line singer blocks across pages and re-apply Top/Bottom Duet zones")
        self._btn_duet_resplit.setStyleSheet("background-color: #5b21b6; color: #ffffff; font-weight: bold; padding: 2px 8px;")
        self._btn_duet_resplit.clicked.connect(self._reapply_duet_zones)
        self._btn_duet_resplit.setVisible(False)
        bar1.addWidget(self._btn_duet_resplit)
        bar1.addStretch()

        bar2 = QHBoxLayout()
        btn_reset_page = QPushButton("Reset Page to Default")
        btn_reset_page.clicked.connect(lambda: self._reset_windows(all_pages=False))
        bar2.addWidget(btn_reset_page)

        btn_reset_all = QPushButton("Reset All to Default")
        btn_reset_all.clicked.connect(lambda: self._reset_windows(all_pages=True))
        bar2.addWidget(btn_reset_all)

        bar2.addSpacing(14)
        bar2.addWidget(QLabel("➣➣➣ Lead-in (cs):"))
        self._opt_lead_spin = QSpinBox()
        self._opt_lead_spin.setRange(0, 300)
        self._opt_lead_spin.setValue(self._settings.value("display_opt_lead_in_cs", DEFAULT_OPTIMIZED_LEAD_IN_CS, type=int))
        self._opt_lead_spin.setFixedWidth(64)
        self._opt_lead_spin.valueChanged.connect(self._on_display_prefs_changed)
        bar2.addWidget(self._opt_lead_spin)

        bar2.addWidget(QLabel("Gap ≥ (cs):"))
        self._gap_spin = QSpinBox()
        self._gap_spin.setRange(50, 6000)
        self._gap_spin.setSingleStep(50)
        self._gap_spin.setValue(self._settings.value("display_gap_threshold_v2_cs", DEFAULT_GAP_THRESHOLD_CS, type=int))
        self._gap_spin.setFixedWidth(70)
        self._gap_spin.setToolTip(
            "Audio gap threshold (default 1000 cs = 10.0s).\n"
            "• Gaps < threshold: Optimized Windows displays the next page immediately after the previous page finishes "
            "(even if it starts with a glyph), leaving no blank background.\n"
            "• Gaps ≥ threshold: uses the shorter ➣➣➣ Lead-in (or standard 300 cs lead-in when no glyph)."
        )
        self._gap_spin.valueChanged.connect(self._on_display_prefs_changed)
        bar2.addWidget(self._gap_spin)

        btn_opt_page = QPushButton("Optimize Page")
        btn_opt_page.clicked.connect(lambda: self._optimize_windows(all_pages=False))
        bar2.addWidget(btn_opt_page)

        btn_opt_all = QPushButton("Optimized Windows (All)")
        btn_opt_all.setStyleSheet("background-color: #2d6a4f; color: white; font-weight: bold; padding: 4px 10px;")
        btn_opt_all.clicked.connect(lambda: self._optimize_windows(all_pages=True))
        bar2.addWidget(btn_opt_all)
        bar2.addStretch()

        self.canvas = _DisplayTimelineCanvas(self)
        self.canvas.page_display_mode = self._page_disp_cb.isChecked()
        self.canvas.page_removal_mode = self._page_rem_cb.isChecked()
        self.canvas.drag_whole_window_mode = self._drag_window_cb.isChecked()
        self.canvas.snap_gapless_mode = self._snap_gapless_cb.isChecked()
        self.canvas.gap_threshold_cs = self._gap_spin.value()
        self.canvas.playhead_scrubbed.connect(self.playhead_scrubbed.emit)
        self.canvas.scrub_drag_started.connect(self.scrub_drag_started.emit)
        self.canvas.scrub_drag_ended.connect(self.scrub_drag_ended.emit)
        self.canvas.selection_changed.connect(self._on_canvas_selection_changed)
        self.canvas.project_mutated.connect(self.project_mutated.emit)
        self.canvas.viewport_changed.connect(self._on_canvas_viewport)

        self._hscroll = QScrollBar(Qt.Orientation.Horizontal, self)
        self._hscroll.valueChanged.connect(self._on_hscroll)

        root.addLayout(bar1)
        root.addLayout(bar2)
        root.addWidget(self.canvas, 1)
        root.addWidget(self._hscroll)

    @property
    def optimized_lead_in_cs(self) -> int:
        return self._opt_lead_spin.value()

    @property
    def gap_threshold_cs(self) -> int:
        return self._gap_spin.value()

    def set_auto_reset_display(self, enabled: bool) -> None:
        self._auto_reset_cb.blockSignals(True)
        self._auto_reset_cb.setChecked(bool(enabled))
        self._auto_reset_cb.blockSignals(False)

    def set_project(self, project: Optional[KbpProject], preserve_view: bool = False) -> None:
        old_page = self.canvas.selected_page
        old_line = self.canvas.selected_line
        old_selected = set(self.canvas.selected_lines)
        old_anchor = self.canvas._anchor_line
        old_sx = self.canvas.scroll_x_cs
        old_sy = self.canvas.scroll_y_px

        self.project = project
        self.canvas.set_project(project)
        if project:
            max_cs = max(1000, project.total_duration_cs + 500)
            self._hscroll.blockSignals(True)
            self._hscroll.setRange(0, max_cs)
            self._hscroll.setPageStep(int(self.canvas.view_span_cs()))
            if preserve_view:
                p_idx = min(old_page, max(0, len(project.pages) - 1))
                l_idx = min(old_line, max(0, len(project.pages[p_idx].lines) - 1)) if project.pages else 0
                valid_sel = {c for c in old_selected if self.canvas._is_valid_coord(c)}
                if valid_sel:
                    self.canvas.selected_lines = valid_sel
                    if (p_idx, l_idx) not in valid_sel:
                        p_idx, l_idx = sorted(valid_sel)[0]
                    self.canvas.selected_page = p_idx
                    self.canvas.selected_line = l_idx
                    self.canvas._anchor_line = (
                        old_anchor
                        if (old_anchor is not None and self.canvas._is_valid_coord(old_anchor))
                        else (p_idx, l_idx)
                    )
                else:
                    self.canvas.select_single(p_idx, l_idx, emit=False)
                self.canvas.scroll_y_px = self.canvas._clamp_scroll_y(old_sy)
                self.canvas.set_scroll_x_cs(old_sx)
                self._hscroll.setValue(int(old_sx))
            else:
                if project.pages and project.pages[0].lines:
                    self.canvas.select_single(0, 0, emit=False)
                else:
                    self.canvas.selected_page = 0
                    self.canvas.selected_line = 0
                    self.canvas.selected_lines = set()
                    self.canvas._anchor_line = None
                self.canvas.scroll_y_px = 0
                self.canvas.set_scroll_x_cs(0.0)
                self._hscroll.setValue(0)
            self._hscroll.blockSignals(False)
        else:
            self.canvas.selected_lines = set()
            self.canvas._anchor_line = None
        self._sync_fixed_checkbox()
        self._sync_duet_controls()

    def set_playhead_cs(self, cs: float, follow_if_playing: bool = False) -> None:
        self.canvas.playhead_cs = cs
        if follow_if_playing and self._follow_cb.isChecked():
            span = self.canvas.view_span_cs()
            if cs > self.canvas.scroll_x_cs + span * 0.85 or cs < self.canvas.scroll_x_cs:
                self.canvas.set_scroll_x_cs(cs - span * 0.15)
                return
        new_x = self.canvas.cs_to_x(cs)
        old_x = self.canvas._painted_playhead_x
        if old_x is None:
            self.canvas.update()
            return
        repaint_playhead_strip(self.canvas, old_x, new_x, min_x=float(LABEL_COL_W), pad=6)

    def set_selection(self, page_idx: int, line_idx: int, scroll_to: bool = False) -> None:
        self.canvas.select_single(page_idx, line_idx, emit=False)
        self._sync_fixed_checkbox()
        self._sync_duet_controls()
        if scroll_to:
            self.canvas.scroll_to_row(page_idx, line_idx)
        else:
            self.canvas.update()

    def _on_canvas_selection_changed(self, page_idx: int, line_idx: int) -> None:
        self._sync_fixed_checkbox()
        self._sync_duet_controls()
        self.selection_changed.emit(page_idx, line_idx)

    def _selected_non_spacer_lines(self) -> List[Tuple[int, int, Line]]:
        if not self.project:
            return []
        out: List[Tuple[int, int, Line]] = []
        for p_idx, l_idx in self.canvas.effective_selected_lines():
            ln = self.project.pages[p_idx].lines[l_idx]
            if not ln.is_spacer:
                out.append((p_idx, l_idx, ln))
        return out

    def _sync_fixed_checkbox(self) -> None:
        self._fixed_cb.blockSignals(True)
        non_spacers = self._selected_non_spacer_lines()
        if non_spacers:
            self._fixed_cb.setEnabled(True)
            self._fixed_cb.setChecked(all(ln.is_fixed for _, _, ln in non_spacers))
        else:
            self._fixed_cb.setEnabled(False)
            self._fixed_cb.setChecked(False)
        self._fixed_cb.blockSignals(False)

    def _on_fixed_toggled(self, checked: bool) -> None:
        non_spacers = self._selected_non_spacer_lines()
        if not non_spacers:
            return
        changed = [
            (p_idx, l_idx, ln)
            for p_idx, l_idx, ln in non_spacers
            if ln.is_fixed != checked
        ]
        if not changed:
            return
        for _, _, ln in changed:
            ln.set_fixed(checked)
        self.canvas.update()
        state = "ON" if checked else "OFF"
        if len(non_spacers) > 1:
            self.project_mutated.emit(f"Fixed Text {state} ({len(changed)} lines)")
        else:
            p_idx, l_idx, _ = changed[0]
            self.project_mutated.emit(f"Fixed Text {state} (P{p_idx + 1} L{l_idx + 1})")

    def _sync_duet_controls(self) -> None:
        is_duet = bool(self.project and self.project.duet_mode)
        self._duet_mode_cb.blockSignals(True)
        self._duet_mode_cb.setEnabled(self.project is not None)
        self._duet_mode_cb.setChecked(is_duet)
        self._duet_mode_cb.blockSignals(False)
        self._btn_duet_resplit.setVisible(is_duet)

    def _on_duet_mode_toggled(self, checked: bool) -> None:
        if not self.project:
            return
        if checked:
            self.project.apply_duet_layout(split_overflow_pages=True)
            self.set_project(self.project, preserve_view=True)
            self.project_mutated.emit("Enable Duet Split-Zone Layout")
        else:
            self.project.clear_duet_layout()
            self.set_project(self.project, preserve_view=True)
            self.project_mutated.emit("Disable Duet Split-Zone Layout")

    def _reapply_duet_zones(self) -> None:
        if not self.project or not self.project.pages:
            return
        self.project.apply_duet_layout(split_overflow_pages=True)
        self.set_project(self.project, preserve_view=True)
        self.project_mutated.emit("Re-Split & Align Duet Zones")

    def jump_to_cs(self, cs: float) -> None:
        self.canvas.center_on_cs(cs)

    def zoom(self, factor: float) -> None:
        center_cs = self.canvas.scroll_x_cs + self.canvas.view_span_cs() * 0.5
        self.canvas.px_per_cs = max(0.03, min(4.0, self.canvas.px_per_cs * factor))
        self.canvas.center_on_cs(center_cs)

    def reset_zoom(self) -> None:
        center_cs = self.canvas.scroll_x_cs + self.canvas.view_span_cs() * 0.5
        self.canvas.px_per_cs = DEFAULT_DISPLAY_PX_PER_CS
        self.canvas.center_on_cs(center_cs)

    def _on_canvas_viewport(self, start_cs: float, span_cs: float) -> None:
        self._hscroll.blockSignals(True)
        if int(start_cs) > self._hscroll.maximum():
            self._hscroll.setMaximum(int(start_cs))
        self._hscroll.setPageStep(max(100, int(span_cs)))
        self._hscroll.setValue(int(start_cs))
        self._hscroll.blockSignals(False)
        self.viewport_changed.emit(start_cs, span_cs)

    def _on_modes_changed(self) -> None:
        self.canvas.page_display_mode = self._page_disp_cb.isChecked()
        self.canvas.page_removal_mode = self._page_rem_cb.isChecked()
        self.canvas.drag_whole_window_mode = self._drag_window_cb.isChecked()
        self.canvas.snap_gapless_mode = self._snap_gapless_cb.isChecked()
        self._settings.setValue("display_page_display", self.canvas.page_display_mode)
        self._settings.setValue("display_page_removal", self.canvas.page_removal_mode)
        self._settings.setValue("display_snap_gapless", self.canvas.snap_gapless_mode)
        self._settings.sync()

    def _on_display_prefs_changed(self) -> None:
        self.canvas.gap_threshold_cs = self._gap_spin.value()
        self._settings.setValue("display_follow_playhead", self._follow_cb.isChecked())
        self._settings.setValue("display_opt_lead_in_cs", self._opt_lead_spin.value())
        self._settings.setValue("display_gap_threshold_v2_cs", self._gap_spin.value())
        self._settings.sync()
        self.canvas.update()

    def _on_hscroll(self, value: int) -> None:
        self.canvas.set_scroll_x_cs(float(value))

    def _snap_start_to_playhead(self) -> None:
        if not self.project or not (0 <= self.canvas.selected_page < len(self.project.pages)):
            return
        sel = self.canvas.effective_selected_lines()
        cs = int(round(self.canvas.playhead_cs))
        if len(sel) > 1:
            changed = 0
            for p_idx, l_idx in sel:
                ln = self.project.pages[p_idx].lines[l_idx]
                if ln.is_spacer:
                    continue
                cap = ln.display_end if ln.is_fixed else ln.first_syl_start
                ln.display_start = max(0, min(cs, cap))
                changed += 1
            if changed:
                self.project_mutated.emit(f"Snap {changed} Lines Display Start")
            self.canvas.update()
            return
        page = self.project.pages[self.canvas.selected_page]
        if self._page_disp_cb.isChecked():
            for ln in page.lines:
                if ln.is_spacer:
                    continue
                cap = ln.display_end if ln.is_fixed else ln.first_syl_start
                ln.display_start = max(0, min(cs, cap))
            self.project_mutated.emit(f"Snap Page {self.canvas.selected_page + 1} Display Start")
        elif 0 <= self.canvas.selected_line < len(page.lines):
            ln = page.lines[self.canvas.selected_line]
            if not ln.is_spacer:
                cap = ln.display_end if ln.is_fixed else ln.first_syl_start
                ln.display_start = max(0, min(cs, cap))
                self.project_mutated.emit(f"Snap P{self.canvas.selected_page + 1} L{self.canvas.selected_line + 1} Display Start")
        self.canvas.update()

    def _snap_end_to_playhead(self) -> None:
        if not self.project or not (0 <= self.canvas.selected_page < len(self.project.pages)):
            return
        sel = self.canvas.effective_selected_lines()
        cs = int(round(self.canvas.playhead_cs))
        if len(sel) > 1:
            changed = 0
            for p_idx, l_idx in sel:
                ln = self.project.pages[p_idx].lines[l_idx]
                if ln.is_spacer:
                    continue
                floor_cs = ln.display_start if ln.is_fixed else ln.last_syl_end
                ln.display_end = max(cs, floor_cs)
                changed += 1
            if changed:
                self.project_mutated.emit(f"Snap {changed} Lines Display End")
            self.canvas.update()
            return
        page = self.project.pages[self.canvas.selected_page]
        if self._page_rem_cb.isChecked():
            for ln in page.lines:
                if ln.is_spacer:
                    continue
                floor_cs = ln.display_start if ln.is_fixed else ln.last_syl_end
                ln.display_end = max(cs, floor_cs)
            self.project_mutated.emit(f"Snap Page {self.canvas.selected_page + 1} Display End")
        elif 0 <= self.canvas.selected_line < len(page.lines):
            ln = page.lines[self.canvas.selected_line]
            if not ln.is_spacer:
                floor_cs = ln.display_start if ln.is_fixed else ln.last_syl_end
                ln.display_end = max(cs, floor_cs)
                self.project_mutated.emit(f"Snap P{self.canvas.selected_page + 1} L{self.canvas.selected_line + 1} Display End")
        self.canvas.update()

    def _reset_windows(self, all_pages: bool) -> None:
        if not self.project or not self.project.pages:
            return
        if all_pages:
            self.project.reset_windows()
            self.project_mutated.emit("Reset All Windows to Default")
        else:
            sel_pages = sorted({p for p, _ in self.canvas.effective_selected_lines()}) or [self.canvas.selected_page]
            self.project.reset_windows(page_indices=sel_pages)
            if len(sel_pages) == 1:
                self.project_mutated.emit(f"Reset Page {sel_pages[0] + 1} Windows to Default")
            else:
                self.project_mutated.emit(f"Reset {len(sel_pages)} Pages Windows to Default")
        self.canvas.update()

    def _optimize_windows(self, all_pages: bool) -> None:
        if not self.project or not self.project.pages:
            return
        opt_lead = self._opt_lead_spin.value()
        gap_thr = self._gap_spin.value()
        if all_pages:
            self.project.optimize_windows(
                optimized_lead_in_cs=opt_lead,
                gap_threshold_cs=gap_thr,
            )
            self.project_mutated.emit("Apply Optimized Windows (All)")
        else:
            sel_pages = sorted({p for p, _ in self.canvas.effective_selected_lines()}) or [self.canvas.selected_page]
            self.project.optimize_windows(
                page_indices=sel_pages,
                optimized_lead_in_cs=opt_lead,
                gap_threshold_cs=gap_thr,
            )
            if len(sel_pages) == 1:
                self.project_mutated.emit(f"Apply Optimized Windows (Page {sel_pages[0] + 1})")
            else:
                self.project_mutated.emit(f"Apply Optimized Windows ({len(sel_pages)} Pages)")
        self.canvas.update()
