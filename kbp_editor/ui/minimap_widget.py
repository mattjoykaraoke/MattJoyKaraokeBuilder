from __future__ import annotations

import weakref
from typing import Optional, Tuple

from PySide6.QtCore import QLineF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from ..audio import AudioEngine, WaveformData
from ..model import KbpProject
from .common import draw_waveform_layer


class SongMinimapWidget(QWidget):
    """
    Full-song overview scrubber showing waveform, labeled Page blocks (P1..PN),
    current visible viewport highlight, and red playhead.
    Click or drag anywhere to jump rapidly to any part of the song.
    """

    jump_requested = Signal(float)   # centiseconds (centers view & optionally scrubs)
    scrub_drag_started = Signal()
    scrub_drag_ended = Signal()

    def __init__(self, audio: AudioEngine, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.audio = audio
        self.project: Optional[KbpProject] = None
        self.playhead_cs: float = 0.0
        self._painted_playhead_px: Optional[float] = None
        self.view_start_cs: float = 0.0
        self.view_span_cs: float = 1500.0
        self.selected_page: int = 0
        self._dragging: bool = False
        self._scrub_press_x: float = 0.0
        self._scrub_drag_active: bool = False
        self._bg_cache: Optional[QPixmap] = None
        self._bg_cache_key: Optional[Tuple] = None
        self._last_main_ref: Optional[weakref.ref[WaveformData]] = None
        self._last_vocal_ref: Optional[weakref.ref[WaveformData]] = None
        self._cache_rev: int = 0
        self._vp_fill = QColor(255, 255, 255, 28)
        self._vp_pen = QPen(QColor(255, 255, 255, 180), 1.5)
        self._playhead_pen = QPen(QColor(255, 70, 90), 2.0)

        self.setFixedHeight(46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Song Overview Minimap — click or drag to jump anywhere in the song")

    def invalidate_cache(self) -> None:
        self._cache_rev += 1
        self._bg_cache = None
        self._bg_cache_key = None
        self._last_main_ref = None
        self._last_vocal_ref = None
        self.update()

    @property
    def total_cs(self) -> float:
        proj_end = float(self.project.total_duration_cs) if self.project else 0.0
        aud_end = float(self.audio.duration_cs) if self.audio.duration_cs else 0.0
        return max(1000.0, proj_end + 300.0, aud_end)

    def set_project(self, project: Optional[KbpProject]) -> None:
        self.project = project
        self.invalidate_cache()

    def set_playhead_cs(self, cs: float) -> None:
        if abs(cs - self.playhead_cs) > 1e-3:
            self.playhead_cs = cs
            new_px = self.cs_to_x(cs)
            old_px = self._painted_playhead_px
            if old_px is None:
                self.update()
                return
            if abs(new_px - old_px) < 0.5:
                return
            w = self.width()
            h = self.height()
            for px in (old_px, new_px):
                left = max(0, int(px) - 4)
                if left < w:
                    self.update(QRect(left, 0, min(10, w - left), h))

    def set_viewport(self, start_cs: float, span_cs: float) -> None:
        new_start = max(0.0, start_cs)
        new_span = max(50.0, span_cs)
        if abs(new_start - self.view_start_cs) > 1e-3 or abs(new_span - self.view_span_cs) > 1e-3:
            self.view_start_cs = new_start
            self.view_span_cs = new_span
            self.update()

    def set_selected_page(self, page_idx: int) -> None:
        if page_idx != self.selected_page:
            self.selected_page = page_idx
            self.invalidate_cache()

    def cs_to_x(self, cs: float) -> float:
        return (cs / self.total_cs) * self.width()

    def x_to_cs(self, x: float) -> float:
        w = max(1, self.width())
        return max(0.0, min(self.total_cs, (x / w) * self.total_cs))

    def _rebuild_bg_cache(self, w: int, h: int, dpr: float) -> QPixmap:
        pm = QPixmap(max(1, int(round(w * dpr))), max(1, int(round(h * dpr))))
        pm.setDevicePixelRatio(dpr)
        pm.fill(QColor(18, 20, 26))
        painter = QPainter(pm)
        painter.setPen(QColor(50, 56, 68))
        painter.drawRect(0, 0, w - 1, h - 1)

        # Full-song main waveform (blue) + vocal stem overlay (bright teal) so vocal entrances stand out immediately
        px_per_cs = max(1, w) / self.total_cs
        draw_waveform_layer(
            painter,
            self.audio.main_waveform,
            w,
            0,
            h,
            0.0,
            px_per_cs,
            QColor(72, 108, 155, 130),
            step_px=2,
            mid_ratio=0.56,
            half_ratio=0.36,
        )
        draw_waveform_layer(
            painter,
            self.audio.vocal_waveform,
            w,
            0,
            h,
            0.0,
            px_per_cs,
            QColor(65, 225, 200, 200),
            step_px=2,
            mid_ratio=0.56,
            half_ratio=0.36,
        )

        # Page blocks (P1 .. PN)
        if self.project:
            painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            for p_idx, page in enumerate(self.project.pages):
                if not page.non_spacer_lines:
                    continue
                x0 = self.cs_to_x(page.display_start)
                x1 = self.cs_to_x(page.display_end)
                bw = max(6.0, x1 - x0)
                is_sel = (p_idx == self.selected_page)
                has_lead_in = page.starts_with_marker()
                if is_sel:
                    fill = QColor(235, 132, 34, 150)
                    border = QColor(255, 210, 120)
                elif has_lead_in:
                    fill = QColor(45, 135, 95, 115)
                    border = QColor(90, 200, 145)
                else:
                    fill = QColor(65, 115, 175, 105)
                    border = QColor(115, 165, 220)

                rect = QRectF(x0, 4, bw, h - 8)
                painter.fillRect(rect, fill)
                painter.setPen(QPen(border, 1))
                painter.drawRect(rect)

                if bw >= 18:
                    painter.setPen(QColor(245, 248, 255))
                    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, f"P{p_idx + 1}")

        painter.end()
        return pm

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        w = self.width()
        h = self.height()
        if w <= 0 or h <= 0:
            return

        dpr = max(1.0, float(self.devicePixelRatioF()))
        main_wf = self.audio.main_waveform
        vocal_wf = self.audio.vocal_waveform
        main_same = (main_wf is None and self._last_main_ref is None) or (
            main_wf is not None and self._last_main_ref is not None and self._last_main_ref() is main_wf
        )
        vocal_same = (vocal_wf is None and self._last_vocal_ref is None) or (
            vocal_wf is not None and self._last_vocal_ref is not None and self._last_vocal_ref() is vocal_wf
        )
        cache_key = (w, h, round(dpr, 2), self.selected_page, self._cache_rev)
        if self._bg_cache is None or self._bg_cache_key != cache_key or not main_same or not vocal_same:
            self._bg_cache = self._rebuild_bg_cache(w, h, dpr)
            self._bg_cache_key = cache_key
            self._last_main_ref = weakref.ref(main_wf) if main_wf is not None else None
            self._last_vocal_ref = weakref.ref(vocal_wf) if vocal_wf is not None else None

        painter.drawPixmap(0, 0, self._bg_cache)

        # Visible viewport rectangle
        vx0 = self.cs_to_x(self.view_start_cs)
        vx1 = self.cs_to_x(self.view_start_cs + self.view_span_cs)
        vrect = QRectF(vx0, 1, max(8.0, vx1 - vx0), h - 2)
        painter.fillRect(vrect, self._vp_fill)
        painter.setPen(self._vp_pen)
        painter.drawRect(vrect)

        # Red playhead (sub-pixel smooth)
        px = self.cs_to_x(self.playhead_cs)
        self._painted_playhead_px = px
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(self._playhead_pen)
        painter.drawLine(QLineF(px, 0.0, px, float(h)))

    def _handle_pointer(self, x: float) -> None:
        cs = self.x_to_cs(x)
        self.jump_requested.emit(cs)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._scrub_press_x = event.position().x()
            self._scrub_drag_active = False
            self._handle_pointer(event.position().x())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            x = event.position().x()
            if not self._scrub_drag_active:
                if abs(x - self._scrub_press_x) < 4.0:
                    return
                self._scrub_drag_active = True
                self.scrub_drag_started.emit()
            self._handle_pointer(x)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            if self._scrub_drag_active:
                self._scrub_drag_active = False
                self.scrub_drag_ended.emit()

    def focusOutEvent(self, event) -> None:
        self._dragging = False
        if self._scrub_drag_active:
            self._scrub_drag_active = False
            self.scrub_drag_ended.emit()
        super().focusOutEvent(event)
