from __future__ import annotations

from copy import deepcopy
import time
from typing import Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QEvent, QObject, QPointF, QTimer, Qt, QLineF, QPoint, QRectF, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QFont, QKeyEvent, QMouseEvent, QPainter, QPen, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollBar,
    QSlider,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..audio import AudioEngine
from ..model import (
    DEFAULT_GAP_THRESHOLD_CS,
    KbpHeader,
    KbpProject,
    Line,
    Syllable,
    normalize_syllable_underscores,
    parse_line_to_syllables,
)
from .common import (
    BORDER_NEAR_RATIO,
    BORDER_OVERFLOW_RATIO,
    VIDEO_CDG_SCALE_X,
    WaveformTileCache,
    line_vertical_bounds_16_9,
    make_app_settings,
    make_ribbon_divider,
    make_ribbon_section,
    measure_line_16_9,
    paint_time_grid_and_ruler,
    repaint_playhead_strip,
    style_palette,
    video_safe_bounds,
)
from .project_settings_dialog import ProjectSettingsDialog


RULER_H = 26
HANDLE_PX = 7
WORD_DOUBLE_CLICK_MS = 250
STICKY_HOLD_THRESHOLD_MS = 250
SNAP_PLAYHEAD_PX = 10.0
EDGE_SCROLL_MARGIN_PX = 48.0
EDGE_SCROLL_INTERVAL_MS = 16
EDGE_SCROLL_MIN_PX_PER_SEC = 140.0
EDGE_SCROLL_EDGE_PX_PER_SEC = 420.0
EDGE_SCROLL_MAX_PX_PER_SEC = 1400.0
EDGE_SCROLL_OUTSIDE_RAMP_PX = 120.0
DEFAULT_WIPING_PX_PER_CS = 2.4
MAX_WIPING_PX_PER_CS = 24.0


class AddWordDialog(QDialog):
    """Dialog to insert one or more words/syllables into an already-synced line."""

    def __init__(self, playhead_cs: float, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Word / Syllable")
        self.setMinimumWidth(380)
        self._playhead_cs = int(round(playhead_cs))

        layout = QVBoxLayout(self)
        hint = QLabel(
            "Enter words (use <b>/</b> to split syllables and <b>_</b> to join words into one chunk, "
            "e.g. <code>to/mor/row night</code> or <code>he/llo_there</code>):"
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._text_edit = QLineEdit()
        self._text_edit.setPlaceholderText("e.g. yeah  or  to/mor/row night")
        self._pos_combo = QComboBox()
        self._pos_combo.addItems([
            "After Selected Syllable",
            "Before Selected Syllable",
            "At Start of Line",
            "At End of Line",
            f"At Playhead ({self._playhead_cs} cs)",
        ])
        self._dur_spin = QSpinBox()
        self._dur_spin.setRange(5, 300)
        self._dur_spin.setValue(30)
        self._dur_spin.setSuffix(" cs / syl")

        form = QFormLayout()
        form.addRow("Word(s) / Syllables:", self._text_edit)
        form.addRow("Insert Position:", self._pos_combo)
        form.addRow("Default Duration:", self._dur_spin)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._text_edit.setFocus()

    @property
    def syllables_to_insert(self) -> List[str]:
        return parse_line_to_syllables(self._text_edit.text())

    @property
    def position_mode(self) -> int:
        return self._pos_combo.currentIndex()

    @property
    def duration_cs(self) -> int:
        return self._dur_spin.value()


class EditSyllableDialog(QDialog):
    """Dialog to edit a syllable's text while preserving or toggling its trailing word space."""

    def __init__(self, syl: Syllable, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Syllable Text")
        self.setMinimumWidth(340)

        stripped = syl.text.rstrip(" ")
        has_space = syl.text.endswith(" ")

        layout = QVBoxLayout(self)
        self._text_edit = QLineEdit(stripped)
        self._text_edit.selectAll()
        self._space_cb = QCheckBox("Trailing space (end of word)")
        self._space_cb.setChecked(has_space)

        form = QFormLayout()
        form.addRow("Syllable Text:", self._text_edit)
        form.addRow("", self._space_cb)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._text_edit.setFocus()

    @property
    def new_text(self) -> str:
        base = normalize_syllable_underscores(self._text_edit.text().rstrip(" "))
        return base + (" " if self._space_cb.isChecked() else "")


def _populate_dialog_style_combo(
    combo: QComboBox,
    header: Optional[KbpHeader],
    base_letters: Tuple[str, ...],
) -> None:
    letters = list(base_letters)
    if header is not None:
        for k in sorted(header.styles.keys()):
            ku = k.upper()
            if ku not in letters:
                letters.append(ku)
    for lt in letters:
        name = ""
        if header is not None and lt in header.styles:
            name = header.styles[lt].name.strip()
        label = f"[{lt}] {name}" if name else lt
        combo.addItem(label, lt)


class AddLineDialog(QDialog):
    """Dialog to insert a new synced line onto the current page."""

    def __init__(
        self,
        playhead_cs: float,
        parent: Optional[QWidget] = None,
        *,
        header: Optional[KbpHeader] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Line")
        self.setMinimumWidth(400)
        self._playhead_cs = int(round(playhead_cs))

        layout = QVBoxLayout(self)
        hint = QLabel(
            "Enter line lyrics (use <b>/</b> to split syllables and <b>_</b> to join words, "
            "e.g. <code>to/mor/row night</code> or <code>he/llo_there</code>):"
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._text_edit = QLineEdit()
        self._text_edit.setPlaceholderText("e.g. Sing a/long to/night")
        self._pos_combo = QComboBox()
        self._pos_combo.addItems([
            "After Selected Line",
            "Before Selected Line",
        ])
        self._where_combo = QComboBox()
        self._where_combo.addItems([
            "Right After Selected Line",
            f"At Playhead ({self._playhead_cs} cs)",
        ])
        self._style_combo = QComboBox()
        _populate_dialog_style_combo(self._style_combo, header, ("A", "B", "C", "D", "E", "F"))
        self._fixed_cb = QCheckBox("Fixed Text (No Wipe)")
        self._fixed_cb.setToolTip("Creates a KBP Fixed Text line (lowercase style letter) that stays on screen without wiping")
        self._blank_cb = QCheckBox("Blank Spacer Line (vertical gap)")
        self._blank_cb.setToolTip(
            "Insert an empty 0/0 KBS spacer row for vertical spacing (e.g., top padding or gap between duet singers)"
        )
        self._blank_cb.toggled.connect(self._on_blank_toggled)
        self._dur_spin = QSpinBox()
        self._dur_spin.setRange(5, 300)
        self._dur_spin.setValue(30)
        self._dur_spin.setSuffix(" cs / syl")

        form = QFormLayout()
        form.addRow("", self._blank_cb)
        form.addRow("Position:", self._pos_combo)
        form.addRow("Line Lyrics:", self._text_edit)
        form.addRow("Start Time:", self._where_combo)
        form.addRow("Track Style:", self._style_combo)
        form.addRow("", self._fixed_cb)
        form.addRow("Syllable Duration:", self._dur_spin)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._text_edit.setFocus()

    def _on_blank_toggled(self, checked: bool) -> None:
        enabled = not checked
        self._text_edit.setEnabled(enabled)
        self._where_combo.setEnabled(enabled)
        self._style_combo.setEnabled(enabled)
        self._fixed_cb.setEnabled(enabled)
        self._dur_spin.setEnabled(enabled)

    @property
    def is_blank_spacer(self) -> bool:
        return self._blank_cb.isChecked()

    @property
    def insert_before(self) -> bool:
        return self._pos_combo.currentIndex() == 1

    @property
    def syllables(self) -> List[str]:
        if self._blank_cb.isChecked():
            return []
        if self._fixed_cb.isChecked():
            txt = self._text_edit.text().strip()
            return [txt] if txt else []
        return parse_line_to_syllables(self._text_edit.text())

    @property
    def use_playhead(self) -> bool:
        return self._where_combo.currentIndex() == 1

    @property
    def style_letter(self) -> str:
        letter = str(self._style_combo.currentData() or self._style_combo.currentText())
        return letter.lower() if self._fixed_cb.isChecked() else letter.upper()

    @property
    def duration_cs(self) -> int:
        return self._dur_spin.value()


class AddPageDialog(QDialog):
    """Dialog to insert a new page with one or more lines of lyrics."""

    def __init__(
        self,
        playhead_cs: float,
        parent: Optional[QWidget] = None,
        *,
        header: Optional[KbpHeader] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Page")
        self.setMinimumWidth(420)
        self._playhead_cs = int(round(playhead_cs))

        layout = QVBoxLayout(self)
        hint = QLabel("Enter one lyric line per row (use <b>/</b> to split syllables and <b>_</b> to join words):")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._lines_edit = QPlainTextEdit()
        self._lines_edit.setPlaceholderText("Line 1 lyrics here\nLine 2 lyrics here")
        self._lines_edit.setFixedHeight(100)
        layout.addWidget(self._lines_edit)

        self._where_combo = QComboBox()
        self._where_combo.addItems([
            "Right After Current Page",
            f"At Playhead ({self._playhead_cs} cs)",
        ])
        self._style_combo = QComboBox()
        _populate_dialog_style_combo(self._style_combo, header, ("A", "B", "C", "D", "E", "F"))
        self._dur_spin = QSpinBox()
        self._dur_spin.setRange(5, 300)
        self._dur_spin.setValue(30)
        self._dur_spin.setSuffix(" cs / syl")

        form = QFormLayout()
        form.addRow("Start Time:", self._where_combo)
        form.addRow("Track Style:", self._style_combo)
        form.addRow("Syllable Duration:", self._dur_spin)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._lines_edit.setFocus()

    @property
    def lines_syllables(self) -> List[List[str]]:
        out: List[List[str]] = []
        for raw_line in self._lines_edit.toPlainText().splitlines():
            syls = parse_line_to_syllables(raw_line)
            if syls:
                out.append(syls)
        return out

    @property
    def use_playhead(self) -> bool:
        return self._where_combo.currentIndex() == 1

    @property
    def style_letter(self) -> str:
        return str(self._style_combo.currentData() or self._style_combo.currentText())

    @property
    def duration_cs(self) -> int:
        return self._dur_spin.value()


class SplitSyllableDialog(QDialog):
    """Interactive dialog letting the user pick the exact text split point and time split point."""

    def __init__(
        self,
        syl: Syllable,
        playhead_cs: float,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Split Syllable")
        self.setMinimumWidth(420)
        self._stripped = syl.text.rstrip(" ")
        self._trailing = syl.text[len(self._stripped) :]

        layout = QVBoxLayout(self)

        info = QLabel(f"Splitting syllable: <b>{syl.text.strip() or '(space)'}</b>  ({syl.start} – {syl.end} cs)")
        layout.addWidget(info)

        char_len = len(self._stripped)
        self._char_slider = QSlider(Qt.Orientation.Horizontal)
        self._char_slider.setRange(1, max(1, char_len - 1))
        self._char_slider.setValue(max(1, char_len // 2))
        self._char_slider.setEnabled(char_len >= 2)
        self._char_slider.valueChanged.connect(self._on_char_slider)

        self._preview_lbl = QLabel()
        self._preview_lbl.setStyleSheet("font-size: 16px; font-weight: bold; color: #fbbf24; padding: 4px;")
        self._preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._left_edit = QLineEdit()
        self._right_edit = QLineEdit()

        default_time = int(round(playhead_cs)) if (syl.start < playhead_cs < syl.end) else (syl.start + syl.end) // 2
        default_time = max(syl.start + 1, min(syl.end - 1, default_time))

        self._time_slider = QSlider(Qt.Orientation.Horizontal)
        self._time_slider.setRange(syl.start + 1, max(syl.start + 1, syl.end - 1))
        self._time_slider.setValue(default_time)

        self._time_spin = QSpinBox()
        self._time_spin.setRange(syl.start + 1, max(syl.start + 1, syl.end - 1))
        self._time_spin.setValue(default_time)
        self._time_spin.setSuffix(" cs")

        self._time_slider.valueChanged.connect(self._time_spin.setValue)
        self._time_spin.valueChanged.connect(self._time_slider.setValue)

        time_row = QHBoxLayout()
        time_row.addWidget(self._time_slider, 1)
        time_row.addWidget(self._time_spin)
        if syl.start < playhead_cs < syl.end:
            btn_ph = QPushButton("At Playhead")
            btn_ph.clicked.connect(lambda: self._time_spin.setValue(max(syl.start + 1, min(syl.end - 1, int(round(playhead_cs))))))
            time_row.addWidget(btn_ph)

        form = QFormLayout()
        form.addRow("Text Split Position:", self._char_slider)
        form.addRow("Preview:", self._preview_lbl)
        form.addRow("Left Syllable Text:", self._left_edit)
        form.addRow("Right Syllable Text:", self._right_edit)
        form.addRow("Split Time:", time_row)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._on_char_slider(self._char_slider.value())

    def _on_char_slider(self, cut: int) -> None:
        if len(self._stripped) >= 2:
            left = self._stripped[:cut]
            right = self._stripped[cut:] + self._trailing
        else:
            left = self._stripped
            right = self._trailing or self._stripped
        self._left_edit.setText(left)
        self._right_edit.setText(right)
        self._preview_lbl.setText(f"{left}  |  {right.strip()}")

    @property
    def split_time_cs(self) -> int:
        return self._time_spin.value()

    @property
    def left_text(self) -> str:
        return self._left_edit.text()

    @property
    def right_text(self) -> str:
        return self._right_edit.text()


class _WipingTimelineCanvas(QWidget):
    """
    Continuous full-song waveform + draggable syllable blocks for manual alignment.
    Displays ALL lines across the entire song (auto-stacking overlapping harmony lines into lanes)
    so scrolling or playing anywhere immediately shows and lets you edit every syllable.
    """

    playhead_scrubbed = Signal(float)
    scrub_drag_started = Signal()
    scrub_drag_ended = Signal()
    line_clicked = Signal(int, int)          # page_idx, line_idx
    syllable_selected = Signal(int)
    delete_requested = Signal()
    edit_syllable_requested = Signal()
    context_menu_requested = Signal(str, int, int, int, QPoint)  # kind ("word"|"line"|"page"), p_idx, l_idx, s_idx, global_pos
    styles_changed = Signal()
    project_mutated = Signal(str)
    viewport_changed = Signal(float, float)  # start_cs, span_cs
    word_adjust_toggle_requested = Signal()
    word_adjust_exit_requested = Signal()
    word_nudge_requested = Signal(str, int)  # edge ("left"|"right"), delta_cs
    syllable_timing_changed = Signal()
    timing_drag_activity = Signal()

    def __init__(self, audio: AudioEngine, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.audio = audio
        self.project: Optional[KbpProject] = None
        self.page_idx: int = 0
        self.line_idx: int = 0
        self.selected_syl: int = 0
        self.selected_syls: Set[Tuple[int, int, int]] = set()
        self._anchor_syl: Optional[Tuple[int, int, int]] = None
        self.playhead_cs: float = 0.0
        self._painted_playhead_x: Optional[float] = None

        self.sticky_borders: bool = True
        self.snap_to_playhead: bool = True
        self.show_display_windows: bool = False
        self.word_adjust_mode: bool = False
        self._snapped_to_playhead: bool = False
        self._snapped_border_cs: Optional[int] = None
        self.px_per_cs: float = DEFAULT_WIPING_PX_PER_CS
        self.scroll_x_cs: float = 0.0

        # Cached rendered rects for accurate hit testing
        self._rendered_syls: List[Tuple[QRectF, int, int, int]] = []
        self._rendered_line_headers: List[Tuple[QRectF, int, int]] = []
        self._rendered_page_badges: List[Tuple[QRectF, int]] = []
        self._rendered_style_bands: List[Tuple[float, float, str]] = []  # (y_top, y_bot, style_letter)
        self._wave_tile = WaveformTileCache(step_px=2)
        self._sublane_cache: Optional[Tuple[List[str], Dict[str, List[Tuple[int, int, int, Line]]]]] = None
        self._sublane_cache_proj_id: int = 0

        self._drag_mode: Optional[str] = None  # "scrub", "left", "right", "move", "group_move", "pan"
        self._scrub_press_x: float = 0.0
        self._scrub_drag_active: bool = False
        self._drag_button: Optional[Qt.MouseButton] = None
        self._drag_page_idx: int = 0
        self._drag_line_idx: int = 0
        self._drag_syl_idx: int = -1
        self._drag_offset_cs: int = 0
        self._drag_start_cs: int = 0
        self._drag_orig_syls: Dict[Tuple[int, int, int], Tuple[int, int]] = {}
        self._drag_orig_lines: Dict[Tuple[int, int], Tuple[int, int]] = {}
        self._drag_orig_styles: Dict[Tuple[int, int], str] = {}
        self._drag_style_changed: bool = False
        self._drag_hover_style: Optional[str] = None
        self._drag_collapse_target: Optional[Tuple[int, int, int]] = None
        self._drag_label: str = ""
        self._drag_changed: bool = False
        self._drag_sticky_neighbor: Optional[int] = None
        self._drag_sticky_left: Optional[int] = None
        self._drag_sticky_right: Optional[int] = None
        self._drag_orig_prev_end: Optional[int] = None
        self._drag_orig_next_start: Optional[int] = None
        self._pan_start_x: float = 0.0
        self._pan_start_scroll: float = 0.0
        self._right_press_pos: Optional[QPoint] = None
        self._right_panned: bool = False
        self._last_left_press_time: float = 0.0
        self._last_left_press_coord: Optional[Tuple[int, int, int]] = None
        self._last_left_dragged: bool = False
        self._drag_last_pos: Optional[QPointF] = None
        self._edge_scroll_last_ts: float = 0.0
        self._edge_scroll_timer = QTimer(self)
        self._edge_scroll_timer.setInterval(EDGE_SCROLL_INTERVAL_MS)
        self._edge_scroll_timer.timeout.connect(self._on_edge_scroll_tick)

        self._font_badge = QFont("Segoe UI", 7, QFont.Weight.Bold)
        self._font_line_norm = QFont("Segoe UI", 8)
        self._font_line_bold = QFont("Segoe UI", 8, QFont.Weight.Bold)
        self._font_syl = QFont("Segoe UI", 9, QFont.Weight.Bold)
        self._font_syl_time = QFont("Consolas", 7)
        self._pen_band_sep = QPen(QColor(58, 65, 80), 1)
        self._pen_page_dash = QPen(QColor(75, 135, 110, 160), 1, Qt.PenStyle.DashLine)
        self._pen_badge_border = QPen(QColor(110, 190, 150), 1)
        self._pen_playhead = QPen(QColor(255, 70, 90), 2.0)
        self._pen_playhead_snap = QPen(QColor(255, 220, 60), 2.5)
        self._pen_border_snap = QPen(QColor(56, 232, 255), 2.5)
        self._color_handle = QColor(255, 255, 255, 170)

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _abort_drag(self, revert: bool = True) -> None:
        self._stop_edge_scroll()
        if self._drag_mode is None:
            return
        if revert and self.project is not None:
            for (p_i, l_i, s_i), (orig_s, orig_e) in self._drag_orig_syls.items():
                ln = self.get_line(p_i, l_i)
                if ln and 0 <= s_i < len(ln.syllables):
                    ln.syllables[s_i].start = orig_s
                    ln.syllables[s_i].end = orig_e
            for (p_i, l_i), (orig_ds, orig_de) in self._drag_orig_lines.items():
                ln = self.get_line(p_i, l_i)
                if ln:
                    ln.display_start = orig_ds
                    ln.display_end = orig_de
            for (p_i, l_i), orig_st in self._drag_orig_styles.items():
                ln = self.get_line(p_i, l_i)
                if ln:
                    ln.style = orig_st
            if self._drag_orig_syls or self._drag_orig_lines or self._drag_orig_styles:
                self.invalidate_layout_cache()
        if self._drag_mode == "pan":
            self.setCursor(Qt.CursorShape.ArrowCursor)
        if self._scrub_drag_active:
            self._scrub_drag_active = False
            self.scrub_drag_ended.emit()
        self._drag_mode = None
        self._drag_button = None
        self._drag_last_pos = None
        self._drag_changed = False
        self._drag_style_changed = False
        self._drag_hover_style = None
        self._drag_sticky_neighbor = None
        self._drag_sticky_left = None
        self._drag_sticky_right = None
        self._drag_orig_prev_end = None
        self._drag_orig_next_start = None
        self._drag_collapse_target = None
        self._drag_orig_syls.clear()
        self._drag_orig_lines.clear()
        self._drag_orig_styles.clear()
        self._snapped_to_playhead = False
        self._snapped_border_cs = None
        self._right_press_pos = None
        self._right_panned = False
        self.update()

    def invalidate_wave_cache(self) -> None:
        self._wave_tile.invalidate()

    def invalidate_layout_cache(self) -> None:
        self._sublane_cache = None

    def _ensure_sublane_layout(self) -> Tuple[List[str], Dict[str, List[Tuple[int, int, int, Line]]]]:
        """
        Compute and cache the global scroll-invariant sublane assignments per style track.
        Recomputed only when syllable timings, line styles, or the project change.
        """
        if not self.project:
            return [], {}
        pid = id(self.project)
        if self._sublane_cache is not None and self._sublane_cache_proj_id == pid:
            return self._sublane_cache

        all_lines: List[Tuple[int, int, Line]] = []
        used_styles: Set[str] = {"A", "B", "C"}
        for p_idx, page in enumerate(self.project.pages):
            for l_idx, line in enumerate(page.lines):
                if line.is_spacer or not line.syllables:
                    continue
                if line.style:
                    used_styles.add(line.style.upper())
                all_lines.append((p_idx, l_idx, line))

        highest = max(used_styles)
        if "A" <= highest < "F":
            used_styles.add(chr(ord(highest) + 1))
        style_order = sorted(used_styles)

        global_sublanes: Dict[str, List[Tuple[int, int, int, Line]]] = {st: [] for st in style_order}
        for st in style_order:
            st_lines = sorted(
                ((p, l, ln) for p, l, ln in all_lines if (ln.style or "A").upper() == st),
                key=lambda item: (item[2].first_syl_start, item[0], item[1]),
            )
            sub_ends: List[int] = []
            for p_idx, l_idx, line in st_lines:
                assigned = -1
                for sub_i, end_cs in enumerate(sub_ends):
                    if line.first_syl_start >= end_cs - 1:
                        assigned = sub_i
                        sub_ends[sub_i] = line.last_syl_end
                        break
                if assigned == -1:
                    assigned = len(sub_ends)
                    sub_ends.append(line.last_syl_end)
                global_sublanes[st].append((assigned, p_idx, l_idx, line))

        self._sublane_cache = (style_order, global_sublanes)
        self._sublane_cache_proj_id = pid
        return self._sublane_cache

    def _flat_syllable_coords(self) -> List[Tuple[int, int, int]]:
        if not self.project:
            return []
        out: List[Tuple[int, int, int]] = []
        for p_i, page in enumerate(self.project.pages):
            for l_i, line in enumerate(page.lines):
                for s_i in range(len(line.syllables)):
                    out.append((p_i, l_i, s_i))
        return out

    def clear_selection(self) -> None:
        if self.selected_syls or self.selected_syl != -1:
            self.selected_syls.clear()
            self.selected_syl = -1
            self._anchor_syl = None
            self.update()

    def has_single_syllable_selected(self) -> bool:
        if len(self.selected_syls) != 1:
            return False
        p_idx, l_idx, s_idx = next(iter(self.selected_syls))
        line = self.get_line(p_idx, l_idx)
        return (
            line is not None
            and not line.is_spacer
            and 0 <= s_idx < len(line.syllables)
        )

    def select_single(self, p_idx: int, l_idx: int, s_idx: int) -> None:
        self.page_idx = p_idx
        self.line_idx = l_idx
        self.selected_syl = s_idx
        self.selected_syls = {(p_idx, l_idx, s_idx)}
        self._anchor_syl = (p_idx, l_idx, s_idx)
        self.update()

    def select_whole_line(self, p_idx: int, l_idx: int, center: bool = False) -> None:
        line = self.get_line(p_idx, l_idx)
        if not line or line.is_spacer or not line.syllables:
            return
        self.page_idx = p_idx
        self.line_idx = l_idx
        self.selected_syl = 0
        self.selected_syls = {(p_idx, l_idx, s_i) for s_i in range(len(line.syllables))}
        self._anchor_syl = (p_idx, l_idx, 0)
        if center:
            mid = (line.first_syl_start + line.last_syl_end) * 0.5
            self.center_on_cs(mid)
            return
        self.update()

    def select_whole_page(self, p_idx: int, center: bool = False) -> None:
        if not self.project or not (0 <= p_idx < len(self.project.pages)):
            return
        page = self.project.pages[p_idx]
        coords: Set[Tuple[int, int, int]] = set()
        first_line_idx: Optional[int] = None
        for l_i, line in enumerate(page.lines):
            if line.is_spacer or not line.syllables:
                continue
            if first_line_idx is None:
                first_line_idx = l_i
            for s_i in range(len(line.syllables)):
                coords.add((p_idx, l_i, s_i))
        if not coords or first_line_idx is None:
            return
        self.page_idx = p_idx
        self.line_idx = first_line_idx
        self.selected_syl = 0
        self.selected_syls = coords
        self._anchor_syl = (p_idx, first_line_idx, 0)
        if center:
            mid = (page.first_syl_start + page.last_syl_end) * 0.5
            self.center_on_cs(mid)
            return
        self.update()

    def select_lines(
        self,
        coords: List[Tuple[int, int]],
        *,
        primary: Optional[Tuple[int, int]] = None,
        center: bool = False,
    ) -> None:
        if not self.project or not coords:
            return
        syls: Set[Tuple[int, int, int]] = set()
        first_valid: Optional[Tuple[int, int]] = None
        for p_i, l_i in coords:
            line = self.get_line(p_i, l_i)
            if line is None:
                continue
            if first_valid is None:
                first_valid = (p_i, l_i)
            for s_i in range(len(line.syllables)):
                syls.add((p_i, l_i, s_i))
        if first_valid is None:
            return
        anchor_coord = primary if (primary in coords and self.get_line(*primary) is not None) else first_valid
        self.page_idx, self.line_idx = anchor_coord
        self.selected_syl = 0
        self.selected_syls = syls
        self._anchor_syl = (self.page_idx, self.line_idx, 0) if syls else None
        anchor_line = self.current_line()
        if center and anchor_line and not anchor_line.is_spacer:
            mid = (anchor_line.first_syl_start + anchor_line.last_syl_end) * 0.5
            self.center_on_cs(mid)
            return
        self.update()

    def _select_range_to(self, target: Tuple[int, int, int]) -> None:
        flat = self._flat_syllable_coords()
        if not flat or target not in flat:
            self.selected_syls = {target}
            return
        anchor = self._anchor_syl if self._anchor_syl in flat else (self.page_idx, self.line_idx, self.selected_syl)
        if anchor not in flat:
            self.selected_syls = {target}
            return
        i0 = flat.index(anchor)
        i1 = flat.index(target)
        lo, hi = (i0, i1) if i0 <= i1 else (i1, i0)
        self.selected_syls = set(flat[lo : hi + 1])

    def _begin_group_drag(self, start_cs: int, label: str) -> None:
        self._drag_mode = "group_move"
        self._drag_start_cs = start_cs
        self._drag_label = label
        self._drag_changed = False
        self._drag_orig_syls.clear()
        self._drag_orig_lines.clear()
        self._drag_orig_styles.clear()
        self._drag_style_changed = False
        self._drag_hover_style = None
        if not self.project:
            return
        # Track how many syllables per line are selected so full-line/page drags also shift display windows & style track
        by_line: Dict[Tuple[int, int], int] = {}
        for p_i, l_i, s_i in self.selected_syls:
            line = self.get_line(p_i, l_i)
            if line and 0 <= s_i < len(line.syllables):
                syl = line.syllables[s_i]
                self._drag_orig_syls[(p_i, l_i, s_i)] = (syl.start, syl.end)
                by_line[(p_i, l_i)] = by_line.get((p_i, l_i), 0) + 1
        for (p_i, l_i), cnt in by_line.items():
            line = self.get_line(p_i, l_i)
            if line and cnt == len(line.syllables):
                self._drag_orig_lines[(p_i, l_i)] = (line.display_start, line.display_end)
                self._drag_orig_styles[(p_i, l_i)] = line.style
        self.timing_drag_activity.emit()

    def _sync_drag_sticky_neighbors(self) -> None:
        self._drag_sticky_neighbor = None
        self._drag_sticky_left = None
        self._drag_sticky_right = None
        if not self.sticky_borders:
            return
        line = self.get_line(self._drag_page_idx, self._drag_line_idx)
        s_idx = self._drag_syl_idx
        if not line or not (0 <= s_idx < len(line.syllables)):
            return
        syl = line.syllables[s_idx]
        if self._drag_mode == "move":
            if s_idx > 0:
                prev_syl = line.syllables[s_idx - 1]
                if self._drag_orig_prev_end is None:
                    self._drag_orig_prev_end = prev_syl.end
                if abs(prev_syl.end - syl.start) <= 2:
                    self._drag_sticky_left = s_idx - 1
            if s_idx + 1 < len(line.syllables):
                next_syl = line.syllables[s_idx + 1]
                if self._drag_orig_next_start is None:
                    self._drag_orig_next_start = next_syl.start
                if abs(next_syl.start - syl.end) <= 2:
                    self._drag_sticky_right = s_idx + 1
        elif self._drag_mode == "left" and s_idx > 0:
            prev_syl = line.syllables[s_idx - 1]
            if abs(prev_syl.end - syl.start) <= 2:
                self._drag_sticky_neighbor = s_idx - 1
        elif self._drag_mode == "right" and s_idx + 1 < len(line.syllables):
            next_syl = line.syllables[s_idx + 1]
            if abs(next_syl.start - syl.end) <= 2:
                self._drag_sticky_neighbor = s_idx + 1

    def set_sticky_borders(self, enabled: bool) -> None:
        self.sticky_borders = bool(enabled)
        if not self.sticky_borders:
            self._snapped_border_cs = None
        if self._drag_mode in ("left", "right", "move"):
            self._sync_drag_sticky_neighbors()
        self.update()

    def get_line(self, page_idx: int, line_idx: int) -> Optional[Line]:
        if not self.project:
            return None
        if 0 <= page_idx < len(self.project.pages):
            page = self.project.pages[page_idx]
            if 0 <= line_idx < len(page.lines):
                return page.lines[line_idx]
        return None

    def current_line(self) -> Optional[Line]:
        return self.get_line(self.page_idx, self.line_idx)

    def view_span_cs(self) -> float:
        return max(50.0, self.width() / max(1e-6, self.px_per_cs))

    def _emit_viewport(self) -> None:
        self.viewport_changed.emit(self.scroll_x_cs, self.view_span_cs())

    def set_scroll_x_cs(self, cs: float) -> None:
        self.scroll_x_cs = max(0.0, float(cs))
        self._emit_viewport()
        self.update()

    def center_on_cs(self, cs: float) -> None:
        self.set_scroll_x_cs(cs - self.view_span_cs() * 0.5)

    def set_line(self, page_idx: int, line_idx: int, center: bool = True) -> None:
        self.page_idx = page_idx
        self.line_idx = line_idx
        line = self.current_line()
        if line:
            self.selected_syl = min(self.selected_syl, max(0, len(line.syllables) - 1))
            has_this_line = any(p == page_idx and l == line_idx for p, l, _ in self.selected_syls)
            has_other_line = any(p != page_idx or l != line_idx for p, l, _ in self.selected_syls)
            if not has_this_line or has_other_line:
                self.selected_syls = {(page_idx, line_idx, self.selected_syl)}
                self._anchor_syl = (page_idx, line_idx, self.selected_syl)
            if center and not line.is_spacer:
                mid = (line.first_syl_start + line.last_syl_end) * 0.5
                self.center_on_cs(mid)
                return
        self.update()

    def cs_to_x(self, cs: float) -> float:
        return (cs - self.scroll_x_cs) * self.px_per_cs

    def x_to_cs(self, x: float) -> int:
        return max(0, int(round(self.scroll_x_cs + x / max(1e-6, self.px_per_cs))))

    def x_to_cs_float(self, x: float) -> float:
        return max(0.0, self.scroll_x_cs + x / max(1e-6, self.px_per_cs))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._emit_viewport()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        w = self.width()
        h = self.height()
        painter.fillRect(0, 0, w, h, QColor(20, 22, 27))

        if not self.project:
            painter.setPen(QColor(150, 155, 165))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Drag & drop a .kbp file anywhere (or File → Open) to begin.")
            return

        wave_top = RULER_H + 4
        wave_h = int((h - RULER_H) * 0.46)
        syl_top = wave_top + wave_h + 10
        syl_h = max(80, h - syl_top - 10)

        self._paint_grid(painter, w, h)
        self._paint_waveform(painter, w, wave_top, wave_h)
        if self.word_adjust_mode:
            self._paint_word_adjust_guides(painter, w, h, wave_top, wave_h)
        self._paint_all_visible_syllables(painter, w, syl_top, syl_h)
        if self.show_display_windows:
            self._paint_active_display_window(painter, w, h)
        self._paint_ruler(painter, w)
        self._paint_playhead(painter, h)

    def _paint_word_adjust_guides(self, painter: QPainter, w: int, h: int, wave_top: int, wave_h: int) -> None:
        """Highlight the focused word's waveform region and draw crisp start/end border guides."""
        line = self.current_line()
        if not line or not (0 <= self.selected_syl < len(line.syllables)):
            return
        syl = line.syllables[self.selected_syl]
        x0 = self.cs_to_x(syl.start)
        x1 = self.cs_to_x(syl.end)

        painter.save()
        # Subtle highlighted band across the waveform for the active word's duration
        band_left = max(0.0, x0)
        band_right = min(float(w), x1)
        if band_right > band_left:
            painter.fillRect(
                QRectF(band_left, float(wave_top), band_right - band_left, float(wave_h)),
                QColor(245, 158, 11, 32),
            )

        # Left border guide (cyan, Q/W)
        if -4 <= x0 <= w + 4:
            painter.setPen(QPen(QColor(56, 189, 248, 220), 1.5, Qt.PenStyle.DashLine))
            painter.drawLine(QLineF(x0, float(RULER_H), x0, float(h)))

        # Right border guide (amber, Left/Right arrows)
        if -4 <= x1 <= w + 4:
            painter.setPen(QPen(QColor(251, 191, 36, 220), 1.5, Qt.PenStyle.DashLine))
            painter.drawLine(QLineF(x1, float(RULER_H), x1, float(h)))
        painter.restore()

    def _paint_active_display_window(self, painter: QPainter, w: int, h: int) -> None:
        """Draw thin delineation lines for the active page's display/remove window when Auto Reset Display is off."""
        if not self.project or not (0 <= self.page_idx < len(self.project.pages)):
            return
        page = self.project.pages[self.page_idx]
        if not page.lines:
            return

        def _draw_marker(cs: float, color: QColor, label: str, y_flag: int, width: float = 1.5) -> None:
            x = self.cs_to_x(cs)
            if -60 <= x <= w + 60:
                painter.save()
                pen = QPen(color, width, Qt.PenStyle.DashDotLine)
                painter.setPen(pen)
                painter.drawLine(QLineF(x, float(RULER_H), x, float(h)))
                # Small flag pill at top just below ruler
                flag_rect = QRectF(x + 2.0, float(y_flag), 56.0, 15.0)
                bg = QColor(color)
                bg.setAlpha(45)
                painter.fillRect(flag_rect, bg)
                painter.setPen(QPen(color, 1))
                painter.drawRect(flag_rect)
                painter.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
                painter.drawText(flag_rect, Qt.AlignmentFlag.AlignCenter, label)
                painter.restore()

        p_num = self.page_idx + 1
        _draw_marker(page.display_start, QColor(56, 189, 248), f"P{p_num} DISP", RULER_H + 4)
        _draw_marker(page.display_end, QColor(244, 114, 182), f"P{p_num} REM", RULER_H + 4)

        # If the active line's own remove time differs from the page's remove time, show it too
        cur_line = self.current_line()
        if cur_line is not None and not cur_line.is_spacer and abs(cur_line.display_end - page.display_end) > 5:
            _draw_marker(cur_line.display_end, QColor(251, 146, 60), f"L{self.line_idx + 1} REM", RULER_H + 22, width=1.2)

    def _paint_grid(self, painter: QPainter, w: int, h: int) -> None:
        clip = painter.clipBoundingRect()
        clip_left = max(0.0, clip.left() - 2.0) if not clip.isEmpty() else None
        clip_right = min(float(w), clip.right() + 2.0) if not clip.isEmpty() else None
        paint_time_grid_and_ruler(
            painter,
            x_offset=0,
            width=w,
            ruler_h=RULER_H,
            total_h=h,
            scroll_left_cs=self.scroll_x_cs,
            px_per_cs=self.px_per_cs,
            clip_left=clip_left,
            clip_right=clip_right,
            draw_minor_grid=True,
        )

    def _paint_ruler(self, painter: QPainter, w: int) -> None:
        clip = painter.clipBoundingRect()
        if not clip.isEmpty() and clip.top() > RULER_H:
            return
        paint_time_grid_and_ruler(
            painter,
            x_offset=0,
            width=w,
            ruler_h=RULER_H,
            total_h=RULER_H,
            scroll_left_cs=self.scroll_x_cs,
            px_per_cs=self.px_per_cs,
            clip_left=max(0.0, clip.left() - 80.0) if not clip.isEmpty() else None,
            clip_right=min(float(w), clip.right() + 8.0) if not clip.isEmpty() else None,
            draw_minor_grid=False,
        )

    def _paint_waveform(self, painter: QPainter, w: int, top: int, height: int) -> None:
        if w <= 0 or height <= 0:
            return
        if not self._wave_tile.paint(
            painter,
            w,
            top,
            height,
            self.scroll_x_cs,
            self.px_per_cs,
            self.audio.main_waveform,
            self.audio.vocal_waveform,
        ):
            painter.fillRect(0, top, w, height, QColor(15, 17, 22))
            painter.setPen(QColor(45, 50, 60))
            painter.drawLine(0, top + int(height * 0.5), w, top + int(height * 0.5))
            painter.setPen(QColor(120, 128, 140))
            painter.drawText(
                QRectF(0, top, w, height),
                Qt.AlignmentFlag.AlignCenter,
                "No audio waveform loaded (click 'Load Main Audio…' or 'Load Vocal Stem…' below)",
            )

    def _paint_all_visible_syllables(self, painter: QPainter, w: int, top: int, height: int) -> None:
        self._rendered_syls.clear()
        self._rendered_line_headers.clear()
        self._rendered_page_badges.clear()
        self._rendered_style_bands.clear()
        if not self.project:
            return

        vis_start = self.scroll_x_cs - 60.0
        vis_end = self.scroll_x_cs + self.view_span_cs() + 60.0
        clip = painter.clipBoundingRect()
        clip_left = max(0.0, clip.left()) if not clip.isEmpty() else 0.0
        clip_right = min(float(w), clip.right()) if not clip.isEmpty() else float(w)

        # Subtle vertical page marker + draggable Page badge (P1, P2, ...) at visible page starts
        for p_idx, page in enumerate(self.project.pages):
            if any(not ln.is_spacer and ln.syllables for ln in page.lines):
                px = self.cs_to_x(page.first_syl_start)
                if clip_left - 40 <= px <= clip_right + 40:
                    painter.setPen(self._pen_page_dash)
                    painter.drawLine(int(px), top - 6, int(px), top + height)
                    badge_rect = QRectF(max(2.0, px - 2.0), top - 16.0, 34.0, 15.0)
                    page_all_sel = bool(self.selected_syls) and all(
                        (p_idx, li, si) in self.selected_syls
                        for li, ln in enumerate(page.lines)
                        if not ln.is_spacer
                        for si in range(len(ln.syllables))
                    ) and any(not ln.is_spacer and ln.syllables for ln in page.lines)
                    badge_bg = QColor(235, 140, 35) if page_all_sel else QColor(42, 68, 58)
                    badge_fg = QColor(15, 18, 24) if page_all_sel else QColor(170, 235, 200)
                    painter.fillRect(badge_rect, badge_bg)
                    painter.setPen(self._pen_badge_border)
                    painter.drawRect(badge_rect)
                    painter.setFont(self._font_badge)
                    painter.setPen(badge_fg)
                    painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, f"P{p_idx + 1}")
                    self._rendered_page_badges.append((badge_rect, p_idx))

        style_order, global_sublanes = self._ensure_sublane_layout()
        track_sublanes: Dict[str, List[Tuple[int, int, int, Line]]] = {}
        track_sublane_counts: Dict[str, int] = {}
        for st in style_order:
            vis_list = [
                (sub_i, p_idx, l_idx, line)
                for sub_i, p_idx, l_idx, line in global_sublanes.get(st, ())
                if line.last_syl_end >= vis_start and line.first_syl_start <= vis_end
            ]
            track_sublanes[st] = vis_list
            track_sublane_counts[st] = max((sub_i + 1 for sub_i, _, _, _ in vis_list), default=1)

        total_sublanes = sum(track_sublane_counts.values())
        base_lane_h = min(82.0, max(54.0, (height - 8.0) / max(1, len(style_order))))
        if total_sublanes * base_lane_h > max(1.0, height - 8.0):
            lane_h = max(46.0, (height - 8.0) / max(1, total_sublanes))
        else:
            lane_h = base_lane_h
        label_h = 16.0
        block_h = max(28.0, min(56.0, lane_h - label_h - 8.0))

        # Paint dedicated track bands ([A], [B], [C], ...) with drag-drop hover highlight
        cur_y = float(top + 4)
        for idx_st, st in enumerate(style_order):
            band_h = track_sublane_counts[st] * lane_h
            y_top = cur_y
            y_bot = cur_y + band_h
            self._rendered_style_bands.append((y_top, y_bot, st))

            fill_c, border_c, lbl_c = style_palette(st)
            is_hover = (self._drag_mode == "group_move" and self._drag_hover_style == st)
            band_bg = QColor(fill_c.red(), fill_c.green(), fill_c.blue(), 42 if is_hover else (14 if idx_st % 2 == 1 else 6))
            painter.fillRect(QRectF(0.0, y_top, float(w), band_h), band_bg)
            if idx_st > 0:
                painter.setPen(self._pen_band_sep)
                painter.drawLine(0, int(y_top), w, int(y_top))

            # Left-edge track indicator badge ([A], [B], [C]...)
            st_badge = QRectF(3.0, y_top + 3.0, 24.0, 16.0)
            painter.fillRect(st_badge, QColor(fill_c.red(), fill_c.green(), fill_c.blue(), 170))
            painter.setPen(QPen(border_c, 1))
            painter.drawRect(st_badge)
            painter.setFont(self._font_badge)
            painter.setPen(QColor(245, 248, 255))
            painter.drawText(st_badge, Qt.AlignmentFlag.AlignCenter, f"[{st}]")

            if not track_sublanes[st]:
                st_obj = self.project.header.styles.get(st) if self.project else None
                st_name = st_obj.name.strip() if st_obj else ""
                st_disp = f"[{st}] {st_name}" if st_name else f"[{st}]"
                hint_txt = (
                    f"Drag any line down here to move it to {st_disp} (concurrent track/second style)"
                    if st == "B"
                    else f"{st_disp} track"
                )
                painter.setFont(self._font_line_norm)
                painter.setPen(QColor(lbl_c.red(), lbl_c.green(), lbl_c.blue(), 95))
                painter.drawText(QRectF(34.0, y_top, float(w - 40), band_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, hint_txt)

            for sub_i, p_idx, l_idx, line in track_sublanes[st]:
                lane_top = y_top + sub_i * lane_h
                block_y = lane_top + label_h
                is_sel_line = (p_idx == self.page_idx and l_idx == self.line_idx)
                line_all_sel = bool(line.syllables) and all((p_idx, l_idx, si) in self.selected_syls for si in range(len(line.syllables)))

                if is_sel_line or line_all_sel:
                    x_ls = self.cs_to_x(line.first_syl_start)
                    x_le = self.cs_to_x(line.last_syl_end)
                    painter.fillRect(
                        QRectF(x_ls - 3, lane_top, max(8.0, x_le - x_ls + 6), label_h + block_h + 4),
                        QColor(251, 191, 36, 26) if line_all_sel else QColor(255, 255, 255, 16),
                    )

                lbl_x = max(32.0, self.cs_to_x(line.first_syl_start))
                lbl_w = max(160.0, self.cs_to_x(line.last_syl_end) - lbl_x + 40.0)
                hdr_rect = QRectF(lbl_x, lane_top, lbl_w, label_h)
                self._rendered_line_headers.append((hdr_rect, p_idx, l_idx))
                painter.setFont(self._font_line_bold if (is_sel_line or line_all_sel) else self._font_line_norm)
                painter.setPen(QColor(251, 191, 36) if (line_all_sel or is_sel_line) else lbl_c)
                line_tag = f"P{p_idx + 1} L{l_idx + 1} [{line.style}] {line.full_text.strip()}"
                painter.drawText(hdr_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, line_tag)

                for s_idx, syl in enumerate(line.syllables):
                    x0 = self.cs_to_x(syl.start)
                    x1 = self.cs_to_x(syl.end)
                    if x1 < clip_left - 20 or x0 > clip_right + 20:
                        continue
                    bw = max(6.0, x1 - x0)

                    is_sel = (p_idx, l_idx, s_idx) in self.selected_syls
                    is_primary = is_sel and is_sel_line and (s_idx == self.selected_syl)
                    if is_sel:
                        fill = QColor(245, 152, 42) if is_primary else QColor(222, 132, 34)
                        border = QColor(255, 255, 255)
                    elif syl.is_glyph:
                        fill = QColor(56, 132, 98) if is_sel_line else QColor(45, 106, 79)
                        border = QColor(135, 225, 175) if is_sel_line else QColor(95, 175, 135)
                    elif is_sel_line and st == "A":
                        fill = QColor(58, 126, 192)
                        border = QColor(150, 200, 245)
                    else:
                        fill, border, _ = style_palette(st)

                    rect = QRectF(x0, block_y, bw, block_h)
                    self._rendered_syls.append((rect, p_idx, l_idx, s_idx))

                    painter.fillRect(rect, fill)
                    painter.setPen(QPen(border, 2 if is_sel else 1))
                    painter.drawRect(rect)

                    painter.fillRect(QRectF(x0, block_y, 3, block_h), self._color_handle)
                    painter.fillRect(QRectF(x0 + bw - 3, block_y, 3, block_h), self._color_handle)

                    painter.setFont(self._font_syl)
                    painter.setPen(QColor(15, 18, 24) if is_sel else QColor(240, 245, 252))
                    painter.drawText(rect.adjusted(3, 2, -3, -16), Qt.AlignmentFlag.AlignCenter, syl.text.strip() or "␣")

                    if bw >= 42:
                        painter.setFont(self._font_syl_time)
                        painter.drawText(rect.adjusted(2, block_h - 16, -2, -2), Qt.AlignmentFlag.AlignCenter, f"{syl.start}-{syl.end}")

            cur_y = y_bot

    def _paint_playhead(self, painter: QPainter, h: int) -> None:
        if self._snapped_border_cs is not None:
            bx = self.cs_to_x(self._snapped_border_cs)
            if -4 <= bx <= self.width() + 4:
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setPen(self._pen_border_snap)
                painter.drawLine(QLineF(bx, float(RULER_H), bx, float(h)))
                painter.restore()
        x = self.cs_to_x(self.playhead_cs)
        self._painted_playhead_x = x
        if -4 <= x <= self.width() + 4:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(self._pen_playhead_snap if self._snapped_to_playhead else self._pen_playhead)
            painter.drawLine(QLineF(x, 0.0, x, float(h)))
            painter.restore()

    def _hit_test(self, x: float, y: float) -> Tuple[str, int, int, int]:
        if y < RULER_H:
            return ("scrub", -1, -1, -1)
        for rect, p_idx in reversed(self._rendered_page_badges):
            if rect.contains(x, y):
                return ("page_badge", p_idx, 0, 0)
        for rect, p_idx, l_idx in reversed(self._rendered_line_headers):
            if rect.contains(x, y):
                return ("line_header", p_idx, l_idx, 0)

        primary = (self.page_idx, self.line_idx, self.selected_syl)
        handle_hits: List[Tuple[Tuple[int, int, float, int, int], str, int, int, int]] = []
        move_hits: List[Tuple[Tuple[int, int, int], int, int, int]] = []

        for order_idx, (rect, p_idx, l_idx, s_idx) in enumerate(self._rendered_syls):
            if not (rect.top() - 4 <= y <= rect.bottom() + 4):
                continue
            coord = (p_idx, l_idx, s_idx)
            is_sel = coord in self.selected_syls
            is_primary = is_sel and (coord == primary)

            d_left = abs(x - rect.left())
            d_right = abs(x - rect.right())
            min_d = min(d_left, d_right)
            hit_px = min(HANDLE_PX, max(2.0, rect.width() * 0.25)) if rect.width() <= HANDLE_PX * 2 else HANDLE_PX
            if min_d <= hit_px:
                edge_mode = "left" if d_left <= d_right else "right"
                inside = rect.left() <= x <= rect.right()
                rank = (
                    0 if is_sel else 1,
                    0 if is_primary else 1,
                    round(min_d, 4),
                    0 if inside else 1,
                    -order_idx,
                )
                handle_hits.append((rank, edge_mode, p_idx, l_idx, s_idx))
            elif rect.left() < x < rect.right():
                rank_m = (
                    0 if is_sel else 1,
                    0 if is_primary else 1,
                    -order_idx,
                )
                move_hits.append((rank_m, p_idx, l_idx, s_idx))

        if handle_hits:
            _, mode, p_idx, l_idx, s_idx = min(handle_hits, key=lambda h: h[0])
            return (mode, p_idx, l_idx, s_idx)
        if move_hits:
            _, p_idx, l_idx, s_idx = min(move_hits, key=lambda h: h[0])
            return ("move", p_idx, l_idx, s_idx)
        return ("scrub", -1, -1, -1)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self.project:
            return
        if self._drag_mode is not None:
            return
        pos = event.position()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)

        if event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            self._drag_mode = "pan"
            self._drag_button = event.button()
            self._pan_start_x = pos.x()
            self._pan_start_scroll = self.scroll_x_cs
            if event.button() == Qt.MouseButton.RightButton:
                self._right_press_pos = pos.toPoint()
                self._right_panned = False
            else:
                self._right_press_pos = None
                self._right_panned = True
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        self._drag_button = Qt.MouseButton.LeftButton
        self._last_left_press_time = time.monotonic()
        self._last_left_press_coord = None
        self._last_left_dragged = False

        mode, p_idx, l_idx, s_idx = self._hit_test(pos.x(), pos.y())

        # Clicking/dragging a Page badge selects & slides the entire page
        if mode == "page_badge":
            self.select_whole_page(p_idx, center=False)
            self.line_clicked.emit(p_idx, 0)
            self._begin_group_drag(self.x_to_cs(pos.x()), f"Slide Page {p_idx + 1}")
            self._drag_collapse_target = None
            self._drag_last_pos = QPointF(pos)
            self._update_edge_scroll_timer()
            return

        # Clicking/dragging a Line header selects & slides the entire line (supports Ctrl/Shift!)
        if mode == "line_header":
            line = self.get_line(p_idx, l_idx)
            if not line or not line.syllables:
                return
            line_coords = {(p_idx, l_idx, i) for i in range(len(line.syllables))}
            if ctrl:
                if line_coords.issubset(self.selected_syls) and len(self.selected_syls) > len(line_coords):
                    self.selected_syls -= line_coords
                else:
                    self.selected_syls |= line_coords
                self._anchor_syl = (p_idx, l_idx, 0)
            elif shift:
                self._select_range_to((p_idx, l_idx, len(line.syllables) - 1))
                self.selected_syls |= line_coords
            else:
                if not line_coords.issubset(self.selected_syls):
                    self.selected_syls = set(line_coords)
                self._anchor_syl = (p_idx, l_idx, 0)
            self.page_idx = p_idx
            self.line_idx = l_idx
            self.selected_syl = 0
            self.line_clicked.emit(p_idx, l_idx)
            self._begin_group_drag(self.x_to_cs(pos.x()), f"Slide Line (P{p_idx + 1} L{l_idx + 1})")
            self._drag_collapse_target = None
            self._drag_last_pos = QPointF(pos)
            self._update_edge_scroll_timer()
            self.update()
            return

        line = self.get_line(p_idx, l_idx) if p_idx >= 0 else None

        if mode == "scrub" or not line or s_idx < 0:
            self._drag_mode = "scrub"
            self._scrub_press_x = pos.x()
            self._scrub_drag_active = False
            self._drag_last_pos = QPointF(pos)
            self._update_edge_scroll_timer()
            cs = self.x_to_cs_float(pos.x())
            self.playhead_cs = cs
            self.playhead_scrubbed.emit(cs)
            self.update()
            return

        coord = (p_idx, l_idx, s_idx)
        self._last_left_press_coord = coord
        self._drag_collapse_target = None

        if mode == "move" and ctrl:
            if coord in self.selected_syls:
                self.selected_syls.discard(coord)
                # Move primary cursor to another still-selected syllable (or clear if none)
                if self.selected_syls:
                    nxt = next(iter(self.selected_syls))
                    self.page_idx, self.line_idx, self.selected_syl = nxt
                    self._anchor_syl = nxt
                    self.line_clicked.emit(self.page_idx, self.line_idx)
                else:
                    self.selected_syl = -1
                    self._anchor_syl = None
            else:
                self.selected_syls.add(coord)
                self.page_idx, self.line_idx, self.selected_syl = coord
                self._anchor_syl = coord
                self.line_clicked.emit(p_idx, l_idx)
                self.syllable_selected.emit(s_idx)
            self.update()
            return

        prev_lines = {(p, l) for p, l, _ in self.selected_syls}
        line_changed = (p_idx, l_idx) != (self.page_idx, self.line_idx)
        self.page_idx = p_idx
        self.line_idx = l_idx
        self.selected_syl = s_idx

        if mode == "move":
            if shift:
                self._select_range_to(coord)
                if line_changed or {(p, l) for p, l, _ in self.selected_syls} != prev_lines:
                    self.line_clicked.emit(p_idx, l_idx)
                self.syllable_selected.emit(s_idx)
                self.update()
                return
            if coord in self.selected_syls and len(self.selected_syls) > 1:
                # Keep multi-selection active so user can drag the entire highlighted group
                self._drag_collapse_target = coord
                self._begin_group_drag(self.x_to_cs(pos.x()), f"Move {len(self.selected_syls)} Syllables")
                self._drag_last_pos = QPointF(pos)
                self._update_edge_scroll_timer()
                if line_changed:
                    self.line_clicked.emit(p_idx, l_idx)
                self.syllable_selected.emit(s_idx)
                self.update()
                return
            self.selected_syls = {coord}
            self._anchor_syl = coord
        else:
            self.selected_syls = {coord}
            self._anchor_syl = coord

        if line_changed or {(p, l) for p, l, _ in self.selected_syls} != prev_lines:
            self.line_clicked.emit(p_idx, l_idx)
        self.syllable_selected.emit(s_idx)

        self._drag_mode = mode
        self._drag_page_idx = p_idx
        self._drag_line_idx = l_idx
        self._drag_syl_idx = s_idx
        self._drag_changed = False
        self._drag_sticky_neighbor = None
        self._drag_sticky_left = None
        self._drag_sticky_right = None
        self._drag_orig_prev_end = None
        self._drag_orig_next_start = None

        syl = line.syllables[s_idx]
        self._drag_orig_syls = {(p_idx, l_idx, s_idx): (syl.start, syl.end)}
        if s_idx > 0:
            self._drag_orig_syls[(p_idx, l_idx, s_idx - 1)] = (
                line.syllables[s_idx - 1].start,
                line.syllables[s_idx - 1].end,
            )
        if s_idx + 1 < len(line.syllables):
            self._drag_orig_syls[(p_idx, l_idx, s_idx + 1)] = (
                line.syllables[s_idx + 1].start,
                line.syllables[s_idx + 1].end,
            )
        if mode == "move":
            self._drag_offset_cs = self.x_to_cs(pos.x()) - syl.start
            if s_idx > 0:
                self._drag_orig_prev_end = line.syllables[s_idx - 1].end
            if s_idx + 1 < len(line.syllables):
                self._drag_orig_next_start = line.syllables[s_idx + 1].start
        self._sync_drag_sticky_neighbors()
        self._drag_last_pos = QPointF(pos)
        self._update_edge_scroll_timer()
        self.timing_drag_activity.emit()
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        if self._drag_mode is None:
            mode, _, _, _ = self._hit_test(pos.x(), pos.y())
            if mode in ("left", "right"):
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            elif mode in ("move", "line_header", "page_badge"):
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            return

        if self._drag_mode == "pan":
            dx = pos.x() - self._pan_start_x
            if not self._right_panned and self._right_press_pos is not None:
                if abs(pos.x() - self._right_press_pos.x()) <= 4 and abs(pos.y() - self._right_press_pos.y()) <= 4:
                    return
                self._right_panned = True
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.set_scroll_x_cs(self._pan_start_scroll - dx / max(1e-6, self.px_per_cs))
            return

        self._drag_last_pos = QPointF(pos)
        self._apply_drag_at(pos)
        self._update_edge_scroll_timer()

    def _apply_drag_at(self, pos: QPointF) -> None:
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

        self._snapped_to_playhead = False
        self._snapped_border_cs = None
        ph_cs = int(round(self.playhead_cs))
        snap_tol_cs = SNAP_PLAYHEAD_PX / max(1e-6, self.px_per_cs)

        if self._drag_mode == "group_move":
            if not self._drag_orig_syls:
                return
            cs = self.x_to_cs(pos.x())
            raw_delta = cs - self._drag_start_cs
            min_start = min(st for st, _ in self._drag_orig_syls.values())
            max_end = max(en for _, en in self._drag_orig_syls.values())

            # When Sticky Borders is ON, prevent partial-line selections from crossing unselected neighbors
            min_delta = -min_start
            max_delta: Optional[int] = None
            left_snap_border: Optional[Tuple[int, int]] = None   # (delta_to_snap, border_cs)
            right_snap_border: Optional[Tuple[int, int]] = None  # (delta_to_snap, border_cs)
            if self.sticky_borders:
                for (p_i, l_i, s_i), (orig_s, orig_e) in self._drag_orig_syls.items():
                    ln = self.get_line(p_i, l_i)
                    if not ln:
                        continue
                    if s_i > 0 and (p_i, l_i, s_i - 1) not in self._drag_orig_syls:
                        prev_end = ln.syllables[s_i - 1].end
                        bound_d = prev_end - orig_s
                        if bound_d <= 0 and bound_d > min_delta:
                            min_delta = bound_d
                            left_snap_border = (bound_d, prev_end)
                    if s_i + 1 < len(ln.syllables) and (p_i, l_i, s_i + 1) not in self._drag_orig_syls:
                        next_start = ln.syllables[s_i + 1].start
                        bound_d = next_start - orig_e
                        if bound_d >= 0 and (max_delta is None or bound_d < max_delta):
                            max_delta = bound_d
                            right_snap_border = (bound_d, next_start)

            delta = max(min_delta, raw_delta)
            if max_delta is not None:
                delta = min(max_delta, delta)

            best_dist = snap_tol_cs + 1.0
            best_delta = delta
            best_kind: Optional[str] = None
            best_border: Optional[int] = None

            if self.snap_to_playhead:
                d_left = abs((min_start + delta) - ph_cs)
                cand_l = ph_cs - min_start
                if d_left <= snap_tol_cs and d_left < best_dist and cand_l >= min_delta and (max_delta is None or cand_l <= max_delta):
                    best_dist, best_delta, best_kind, best_border = d_left, cand_l, "playhead", None
                d_right = abs((max_end + delta) - ph_cs)
                cand_r = ph_cs - max_end
                if d_right <= snap_tol_cs and d_right < best_dist and cand_r >= min_delta and (max_delta is None or cand_r <= max_delta):
                    best_dist, best_delta, best_kind, best_border = d_right, cand_r, "playhead", None

            if self.sticky_borders:
                if left_snap_border is not None:
                    cand_d, b_cs = left_snap_border
                    dist = abs(delta - cand_d)
                    if dist <= snap_tol_cs and dist < best_dist:
                        best_dist, best_delta, best_kind, best_border = dist, cand_d, "border", b_cs
                if right_snap_border is not None:
                    cand_d, b_cs = right_snap_border
                    dist = abs(delta - cand_d)
                    if dist <= snap_tol_cs and dist < best_dist:
                        best_dist, best_delta, best_kind, best_border = dist, cand_d, "border", b_cs

            if best_kind == "playhead":
                delta = best_delta
                self._snapped_to_playhead = True
            elif best_kind == "border":
                delta = best_delta
                self._snapped_border_cs = best_border

            # Vertical track-switching: dragging full line(s) into [A], [B], [C]...[F] band reassigns style live
            hover_style: Optional[str] = None
            if self._drag_orig_lines and self._rendered_style_bands:
                py = pos.y()
                for y_top, y_bot, st_letter in self._rendered_style_bands:
                    if y_top <= py <= y_bot:
                        hover_style = st_letter
                        break
                if hover_style is None and py > self._rendered_style_bands[-1][1]:
                    hover_style = self._rendered_style_bands[-1][2]
                self._drag_hover_style = hover_style
                if hover_style is not None:
                    for (p_i, l_i) in self._drag_orig_lines:
                        line = self.get_line(p_i, l_i)
                        if line and not line.is_spacer:
                            target_st = hover_style.lower() if line.is_fixed else hover_style.upper()
                            if line.style != target_st:
                                line.style = target_st
                    self._drag_style_changed = any(
                        (ln := self.get_line(p_i, l_i)) is not None and ln.style != self._drag_orig_styles.get((p_i, l_i))
                        for p_i, l_i in self._drag_orig_lines
                    )

            if delta != 0 or self._drag_changed or self._drag_style_changed:
                for (p_i, l_i, s_i), (orig_s, orig_e) in self._drag_orig_syls.items():
                    line = self.get_line(p_i, l_i)
                    if line and 0 <= s_i < len(line.syllables):
                        line.syllables[s_i].start = orig_s + delta
                        line.syllables[s_i].end = orig_e + delta
                for (p_i, l_i), (orig_ds, orig_de) in self._drag_orig_lines.items():
                    line = self.get_line(p_i, l_i)
                    if line:
                        line.display_start = max(0, orig_ds + delta)
                        line.display_end = max(line.display_start, orig_de + delta)
                self._drag_changed = (delta != 0)
                self.invalidate_layout_cache()
                self.update()
            return

        cs = self.x_to_cs(pos.x())
        line = self.get_line(self._drag_page_idx, self._drag_line_idx)
        if not line or not (0 <= self._drag_syl_idx < len(line.syllables)):
            return
        syl = line.syllables[self._drag_syl_idx]

        if self._drag_mode == "left":
            min_cs = 0
            if self._drag_sticky_neighbor is not None:
                min_cs = line.syllables[self._drag_sticky_neighbor].start + 1
            elif self._drag_syl_idx > 0:
                min_cs = line.syllables[self._drag_syl_idx - 1].end
            target_cs = cs
            best_dist = snap_tol_cs + 1.0
            if self.snap_to_playhead and abs(cs - ph_cs) <= snap_tol_cs:
                best_dist = abs(cs - ph_cs)
                target_cs = ph_cs
                self._snapped_to_playhead = True
            if self.sticky_borders and self._drag_sticky_neighbor is None and self._drag_syl_idx > 0:
                prev_end = line.syllables[self._drag_syl_idx - 1].end
                d_prev = abs(cs - prev_end)
                if d_prev <= snap_tol_cs and d_prev < best_dist:
                    target_cs = prev_end
                    self._snapped_to_playhead = False
                    self._snapped_border_cs = prev_end
            new_start = max(min_cs, min(target_cs, syl.end - 1))
            syl.start = new_start
            if self._drag_sticky_neighbor is not None:
                line.syllables[self._drag_sticky_neighbor].end = new_start
            self._drag_changed = True
        elif self._drag_mode == "right":
            max_cs = 10_000_000
            if self._drag_sticky_neighbor is not None:
                max_cs = line.syllables[self._drag_sticky_neighbor].end - 1
            elif self._drag_syl_idx + 1 < len(line.syllables):
                max_cs = line.syllables[self._drag_syl_idx + 1].start
            target_cs = cs
            best_dist = snap_tol_cs + 1.0
            if self.snap_to_playhead and abs(cs - ph_cs) <= snap_tol_cs:
                best_dist = abs(cs - ph_cs)
                target_cs = ph_cs
                self._snapped_to_playhead = True
            if self.sticky_borders and self._drag_sticky_neighbor is None and self._drag_syl_idx + 1 < len(line.syllables):
                next_start = line.syllables[self._drag_syl_idx + 1].start
                d_next = abs(cs - next_start)
                if d_next <= snap_tol_cs and d_next < best_dist:
                    target_cs = next_start
                    self._snapped_to_playhead = False
                    self._snapped_border_cs = next_start
            new_end = min(max_cs, max(target_cs, syl.start + 1))
            syl.end = new_end
            if self._drag_sticky_neighbor is not None:
                line.syllables[self._drag_sticky_neighbor].start = new_end
            self._drag_changed = True
        elif self._drag_mode == "move":
            dur = syl.end - syl.start
            if not self.sticky_borders:
                # Sticky Borders OFF: completely free placement (no neighbor clamping or push/pull)
                new_start = max(0, cs - self._drag_offset_cs)
                if self.snap_to_playhead:
                    d_left = abs(new_start - ph_cs)
                    d_right = abs((new_start + dur) - ph_cs)
                    if d_left <= snap_tol_cs and d_left <= d_right:
                        new_start = max(0, ph_cs)
                        self._snapped_to_playhead = True
                    elif d_right <= snap_tol_cs:
                        new_start = max(0, ph_cs - dur)
                        self._snapped_to_playhead = True
                syl.start = new_start
                syl.end = new_start + dur
                self._drag_changed = True
            else:
                # Sticky Borders ON:
                # - Clamped so subject word never passes under neighbors (neighbors keep >= 1 cs)
                # - Colliding into a neighbor shrinks it; pulling away from a sticky neighbor stretches it
                prev_syl = line.syllables[self._drag_syl_idx - 1] if self._drag_syl_idx > 0 else None
                next_syl = line.syllables[self._drag_syl_idx + 1] if self._drag_syl_idx + 1 < len(line.syllables) else None
                orig_prev_end = self._drag_orig_prev_end if self._drag_orig_prev_end is not None else (prev_syl.end if prev_syl else 0)
                orig_next_start = self._drag_orig_next_start if self._drag_orig_next_start is not None else (next_syl.start if next_syl else 10_000_000)

                min_start = max(0, prev_syl.start + 1) if prev_syl is not None else 0
                max_start = (next_syl.end - 1) - dur if next_syl is not None else 10_000_000
                if min_start > max_start:
                    min_start = min(syl.start, min_start)
                    max_start = max(syl.start, max_start)

                raw_start = max(min_start, min(max_start, cs - self._drag_offset_cs))
                new_start = raw_start
                best_dist = snap_tol_cs + 1.0
                best_kind: Optional[str] = None
                best_border: Optional[int] = None

                if self.snap_to_playhead:
                    d_left = abs(raw_start - ph_cs)
                    if d_left <= snap_tol_cs and d_left < best_dist and min_start <= ph_cs <= max_start:
                        best_dist, new_start, best_kind, best_border = d_left, ph_cs, "playhead", None
                    d_right = abs((raw_start + dur) - ph_cs)
                    cand_r = ph_cs - dur
                    if d_right <= snap_tol_cs and d_right < best_dist and min_start <= cand_r <= max_start:
                        best_dist, new_start, best_kind, best_border = d_right, cand_r, "playhead", None

                # Magnetic snap to non-sticky neighbor borders before colliding into them
                if prev_syl is not None and self._drag_sticky_left is None:
                    d_prev = abs(raw_start - orig_prev_end)
                    if d_prev <= snap_tol_cs and d_prev < best_dist and min_start <= orig_prev_end <= max_start:
                        best_dist, new_start, best_kind, best_border = d_prev, orig_prev_end, "border", orig_prev_end
                if next_syl is not None and self._drag_sticky_right is None:
                    d_next = abs((raw_start + dur) - orig_next_start)
                    cand_n = orig_next_start - dur
                    if d_next <= snap_tol_cs and d_next < best_dist and min_start <= cand_n <= max_start:
                        best_dist, new_start, best_kind, best_border = d_next, cand_n, "border", orig_next_start

                if best_kind == "playhead":
                    self._snapped_to_playhead = True
                elif best_kind == "border":
                    self._snapped_border_cs = best_border

                new_end = new_start + dur
                syl.start = new_start
                syl.end = new_end
                if prev_syl is not None:
                    if self._drag_sticky_left is not None:
                        prev_syl.end = max(prev_syl.start + 1, new_start)
                    else:
                        prev_syl.end = max(prev_syl.start + 1, min(orig_prev_end, new_start))
                if next_syl is not None:
                    if self._drag_sticky_right is not None:
                        next_syl.start = min(next_syl.end - 1, new_end)
                    else:
                        next_syl.start = min(next_syl.end - 1, max(orig_next_start, new_end))
                self._drag_changed = True

        if self._drag_changed:
            self.invalidate_layout_cache()
            self.syllable_timing_changed.emit()
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag_mode is None:
            return
        if self._drag_button is not None and event.button() != self._drag_button:
            return
        self._stop_edge_scroll()
        self._drag_last_pos = None
        was_snapped = self._snapped_to_playhead or (self._snapped_border_cs is not None)
        self._snapped_to_playhead = False
        self._snapped_border_cs = None
        if self._drag_mode == "pan":
            self.setCursor(Qt.CursorShape.ArrowCursor)
            if event.button() == Qt.MouseButton.RightButton and not self._right_panned:
                pos = event.position()
                mode, p_idx, l_idx, s_idx = self._hit_test(pos.x(), pos.y())
                gpos = event.globalPosition().toPoint()
                if mode in ("move", "left", "right") and p_idx >= 0 and s_idx >= 0:
                    coord = (p_idx, l_idx, s_idx)
                    if coord not in self.selected_syls:
                        self.select_single(p_idx, l_idx, s_idx)
                    else:
                        self.page_idx, self.line_idx, self.selected_syl = coord
                    self.line_clicked.emit(p_idx, l_idx)
                    self.context_menu_requested.emit("word", p_idx, l_idx, s_idx, gpos)
                elif mode == "line_header" and p_idx >= 0:
                    self.page_idx, self.line_idx = p_idx, l_idx
                    self.line_clicked.emit(p_idx, l_idx)
                    self.context_menu_requested.emit("line", p_idx, l_idx, 0, gpos)
                elif mode == "page_badge" and p_idx >= 0:
                    self.page_idx, self.line_idx = p_idx, 0
                    self.line_clicked.emit(p_idx, 0)
                    self.context_menu_requested.emit("page", p_idx, 0, 0, gpos)
            self._right_press_pos = None
            self._right_panned = False
        elif self._drag_mode == "group_move":
            if self._drag_changed or self._drag_style_changed:
                lbl = self._drag_label or "Move Selection"
                if self._drag_style_changed and self._drag_hover_style:
                    lbl = f"{lbl} → [{self._drag_hover_style}]"
                if self._drag_style_changed:
                    self.styles_changed.emit()
                self.project_mutated.emit(lbl)
            elif self._drag_collapse_target is not None:
                # Plain click on an already-selected syllable without dragging collapses selection to it
                self.selected_syls = {self._drag_collapse_target}
                self._anchor_syl = self._drag_collapse_target
                self.line_clicked.emit(self.page_idx, self.line_idx)
                self.update()
        elif self._drag_mode in ("left", "right", "move") and self._drag_changed:
            line = self.get_line(self._drag_page_idx, self._drag_line_idx)
            txt = line.syllables[self._drag_syl_idx].text.strip() if line and 0 <= self._drag_syl_idx < len(line.syllables) else ""
            self.project_mutated.emit(f"Align Syllable '{txt}' (P{self._drag_page_idx + 1} L{self._drag_line_idx + 1})")
        if was_snapped or self._drag_hover_style is not None:
            self._drag_hover_style = None
            self.update()
        if self._drag_changed or self._drag_style_changed:
            self._last_left_dragged = True
        if self._scrub_drag_active:
            self._scrub_drag_active = False
            self.scrub_drag_ended.emit()
        self._drag_mode = None
        self._drag_button = None
        self._drag_changed = False
        self._drag_style_changed = False
        self._drag_sticky_neighbor = None
        self._drag_sticky_left = None
        self._drag_sticky_right = None
        self._drag_orig_prev_end = None
        self._drag_orig_next_start = None
        self._drag_collapse_target = None
        self._drag_orig_syls.clear()
        self._drag_orig_lines.clear()
        self._drag_orig_styles.clear()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            mode, p_idx, l_idx, s_idx = self._hit_test(pos.x(), pos.y())
            if mode == "scrub":
                self.clear_selection()
                event.accept()
                return
            if mode in ("move", "left", "right") and p_idx >= 0 and s_idx >= 0:
                coord = (p_idx, l_idx, s_idx)
                elapsed_ms = (time.monotonic() - self._last_left_press_time) * 1000.0
                if (
                    not self._last_left_dragged
                    and self._last_left_press_coord == coord
                    and elapsed_ms <= WORD_DOUBLE_CLICK_MS
                ):
                    self._last_left_press_time = 0.0
                    self._last_left_press_coord = None
                    self.select_single(p_idx, l_idx, s_idx)
                    self.line_clicked.emit(p_idx, l_idx)
                    self.edit_syllable_requested.emit()
                    event.accept()
                    return
                # Slower than WORD_DOUBLE_CLICK_MS (or preceded by a drag):
                # treat as a normal single press/drag start instead of opening the editor.
                self.mousePressEvent(event)
                return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.word_adjust_toggle_requested.emit()
            event.accept()
            return
        if key == Qt.Key.Key_Escape:
            if self._drag_mode is not None:
                self._abort_drag(revert=True)
            elif self.word_adjust_mode:
                self.word_adjust_exit_requested.emit()
            else:
                self.clear_selection()
            event.accept()
            return
        if self.word_adjust_mode or (self._drag_mode is None and self.has_single_syllable_selected()):
            mods = event.modifiers()
            if not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier)):
                step = 5 if (mods & Qt.KeyboardModifier.ShiftModifier) else 1
                if key == Qt.Key.Key_Q:
                    self.word_nudge_requested.emit("left", -step)
                    event.accept()
                    return
                if key == Qt.Key.Key_W:
                    self.word_nudge_requested.emit("left", step)
                    event.accept()
                    return
                if key == Qt.Key.Key_Left:
                    self.word_nudge_requested.emit("right", -step)
                    event.accept()
                    return
                if key == Qt.Key.Key_Right:
                    self.word_nudge_requested.emit("right", step)
                    event.accept()
                    return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor = 1.25 if delta > 0 else 1.0 / 1.25
            mouse_cs = self.x_to_cs_float(event.position().x())
            self.px_per_cs = max(0.2, min(MAX_WIPING_PX_PER_CS, self.px_per_cs * factor))
            self.set_scroll_x_cs(mouse_cs - event.position().x() / self.px_per_cs)
        else:
            step = -delta / max(0.1, self.px_per_cs) * 0.5
            self.set_scroll_x_cs(self.scroll_x_cs + step)

    def _max_auto_scroll_cs(self) -> float:
        proj_end = float(self.project.total_duration_cs) if self.project else 0.0
        aud_end = float(self.audio.duration_cs) if self.audio and self.audio.duration_cs else 0.0
        song_end = max(1000.0, proj_end + 500.0, aud_end + 300.0)
        return max(0.0, song_end - self.view_span_cs() * 0.25)

    def _edge_scroll_velocity_px_per_sec(self, x: float) -> float:
        w = float(self.width())
        if w <= 0.0:
            return 0.0
        margin = min(EDGE_SCROLL_MARGIN_PX, w * 0.25)
        if margin <= 0.0:
            return 0.0

        def _speed(penetration: float) -> float:
            if penetration <= margin:
                t = penetration / margin
                return EDGE_SCROLL_MIN_PX_PER_SEC + (EDGE_SCROLL_EDGE_PX_PER_SEC - EDGE_SCROLL_MIN_PX_PER_SEC) * (t * t)
            extra = min(1.0, (penetration - margin) / EDGE_SCROLL_OUTSIDE_RAMP_PX)
            return EDGE_SCROLL_EDGE_PX_PER_SEC + (EDGE_SCROLL_MAX_PX_PER_SEC - EDGE_SCROLL_EDGE_PX_PER_SEC) * extra

        if x < margin:
            return -_speed(margin - x)
        if x > w - margin:
            return _speed(x - (w - margin))
        return 0.0

    def _stop_edge_scroll(self) -> None:
        if self._edge_scroll_timer.isActive():
            self._edge_scroll_timer.stop()

    def _update_edge_scroll_timer(self) -> None:
        if self._drag_mode not in ("scrub", "group_move", "left", "right", "move") or self._drag_last_pos is None:
            self._stop_edge_scroll()
            return
        vel = self._edge_scroll_velocity_px_per_sec(self._drag_last_pos.x())
        can_scroll = (vel < 0.0 and self.scroll_x_cs > 0.0) or (
            vel > 0.0 and self.scroll_x_cs < self._max_auto_scroll_cs()
        )
        if vel != 0.0 and can_scroll:
            if not self._edge_scroll_timer.isActive():
                self._edge_scroll_last_ts = time.monotonic()
                self._edge_scroll_timer.start()
        else:
            self._stop_edge_scroll()

    def _on_edge_scroll_tick(self, dt_override: Optional[float] = None) -> None:
        if self._drag_mode not in ("scrub", "group_move", "left", "right", "move") or self._drag_last_pos is None:
            self._stop_edge_scroll()
            return
        now = time.monotonic()
        dt = float(dt_override) if dt_override is not None else min(0.05, max(0.001, now - self._edge_scroll_last_ts))
        self._edge_scroll_last_ts = now
        vel = self._edge_scroll_velocity_px_per_sec(self._drag_last_pos.x())
        if vel == 0.0:
            self._stop_edge_scroll()
            return
        delta_cs = (vel * dt) / max(1e-6, self.px_per_cs)
        if delta_cs < 0.0:
            new_scroll = max(0.0, self.scroll_x_cs + delta_cs)
        else:
            limit = max(self._max_auto_scroll_cs(), self.scroll_x_cs)
            new_scroll = min(limit, self.scroll_x_cs + delta_cs)
        if abs(new_scroll - self.scroll_x_cs) < 1e-6:
            self._stop_edge_scroll()
            return
        self.set_scroll_x_cs(new_scroll)
        self._apply_drag_at(self._drag_last_pos)

    def focusOutEvent(self, event) -> None:
        self._abort_drag(revert=True)
        super().focusOutEvent(event)

    def hideEvent(self, event) -> None:
        self._abort_drag(revert=True)
        super().hideEvent(event)


class _PageHeaderWidget(QWidget):
    """Tree header row for a page with overflowing lines and a clickable 'over border' pill."""

    def __init__(
        self,
        page_idx: int,
        over_count: int,
        text_color: QColor,
        on_select,
        on_context_menu,
        on_ignore_click,
        on_double_click=None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._page_idx = page_idx
        self._on_select = on_select
        self._on_context_menu = on_context_menu
        self._on_double_click = on_double_click
        self.setStyleSheet("background: transparent;")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(6)

        lbl = QLabel(f"Page {page_idx + 1}", self)
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl.setStyleSheet(f"color: {text_color.name()}; background: transparent;")
        lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(lbl)
        layout.addStretch(1)

        self.overflow_btn = QPushButton(f"{over_count} over border", self)
        self.overflow_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.overflow_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.overflow_btn.setToolTip("Click to ignore border warnings for this page")
        self.overflow_btn.setStyleSheet(
            "QPushButton { background-color: rgba(153, 27, 27, 210); color: #fecaca; "
            "border: 1px solid #f87171; border-radius: 3px; font-size: 10px; font-weight: bold; padding: 1px 6px; }"
            "QPushButton:hover { background-color: rgba(185, 28, 28, 235); }"
        )
        self.overflow_btn.clicked.connect(lambda: on_ignore_click(self._page_idx, self.overflow_btn))
        layout.addWidget(self.overflow_btn)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_select(self._page_idx)
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._on_context_menu(self._page_idx, event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._on_double_click is not None:
            self._on_double_click(self._page_idx)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class LyricsWipingView(QWidget):
    """Manual Alignment ('Lyrics Wiping') tab with page-grouped lyrics panel, waveform, and syllable/line controls."""

    playhead_scrubbed = Signal(float)
    scrub_drag_started = Signal()
    scrub_drag_ended = Signal()
    selection_changed = Signal(int, int)
    project_mutated = Signal(str)
    play_line_requested = Signal(int, int)
    play_word_requested = Signal(int, int)
    word_adjust_mode_changed = Signal(bool)
    viewport_changed = Signal(float, float)
    auto_reset_display_changed = Signal(bool)
    border_warnings_changed = Signal()
    margins_preview_changed = Signal()

    def __init__(self, audio: AudioEngine, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.audio = audio
        self.project: Optional[KbpProject] = None
        self._item_by_coord: dict[Tuple[int, int], QTreeWidgetItem] = {}
        self._page_item_by_idx: dict[int, QTreeWidgetItem] = {}
        self._word_adjust_active: bool = False
        self._saved_px_per_cs: float = DEFAULT_WIPING_PX_PER_CS
        self._saved_scroll_x_cs: float = 0.0
        self._settings = make_app_settings()
        self._tree_fresh_for_mutation: bool = False
        self._sticky_key_held: bool = False
        self._sticky_key_origin: bool = True
        self._sticky_key_press_time: float = 0.0
        self._sticky_key_acted_while_held: bool = False
        self._pending_nudge_coalesce: Optional[Tuple[str, str, str, int, int, int]] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # Organized ribbon-style toolbar with titled sections & vertical dividers
        ribbon = QFrame(self)
        ribbon.setStyleSheet(
            "QFrame#wipingRibbon { background-color: #20242c; border: 1px solid #323846; border-radius: 4px; }"
            "QLabel.secTitle { color: #cbd5e1; font-size: 11px; font-weight: bold; padding-bottom: 1px; }"
            "QPushButton { padding: 2px 8px; font-size: 11px; }"
            "QCheckBox { font-size: 11px; }"
        )
        ribbon.setObjectName("wipingRibbon")
        ribbon_layout = QHBoxLayout(ribbon)
        ribbon_layout.setContentsMargins(8, 5, 8, 5)
        ribbon_layout.setSpacing(10)

        def _make_divider() -> QFrame:
            return make_ribbon_divider(ribbon)

        def _make_section(title: str) -> Tuple[QVBoxLayout, QHBoxLayout, QHBoxLayout]:
            return make_ribbon_section(ribbon, title)

        def _add_btn(target: QHBoxLayout, label: str, tip: str, fn) -> QPushButton:
            btn = QPushButton(label, ribbon)
            btn.setToolTip(tip)
            btn.clicked.connect(fn)
            target.addWidget(btn)
            return btn

        # Section 1: Sync & Display
        sec_sync, sync_r1, sync_r2 = _make_section("Sync & Display")
        self._sticky_cb = QCheckBox("Sticky Borders (S)", ribbon)
        self._sticky_cb.setChecked(self._settings.value("wiping_sticky_borders", True, type=bool))
        self._sticky_cb.setToolTip(
            "Keep adjacent syllable borders joined while dragging.\n"
            "Shortcut: tap S to toggle, or hold S to temporarily invert while dragging."
        )
        self._sticky_cb.toggled.connect(self._on_sticky)
        sync_r1.addWidget(self._sticky_cb)

        self._follow_cb = QCheckBox("Follow Playhead", ribbon)
        self._follow_cb.setChecked(self._settings.value("wiping_follow_playhead", True, type=bool))
        self._follow_cb.toggled.connect(self._on_follow)
        sync_r1.addWidget(self._follow_cb)

        self._snap_ph_cb = QCheckBox("Snap to Playhead", ribbon)
        self._snap_ph_cb.setChecked(self._settings.value("wiping_snap_to_playhead", True, type=bool))
        self._snap_ph_cb.setToolTip("Magnetically snap syllable/line/page edges to the playhead while dragging")
        self._snap_ph_cb.toggled.connect(self._on_snap_playhead)
        sync_r1.addWidget(self._snap_ph_cb)

        self._auto_reset_cb = QCheckBox("Auto Reset Display", ribbon)
        self._auto_reset_cb.setChecked(True)
        self._auto_reset_cb.setToolTip(
            "When ON: automatically resets display windows & applies ➣➣➣ optimizations on every edit.\n"
            "When OFF: shows the active page's DISP / REM window delineation lines on the timeline."
        )
        self._auto_reset_cb.toggled.connect(self._on_auto_reset_toggled)
        sync_r2.addWidget(self._auto_reset_cb)

        _add_btn(sync_r2, "Reset Displays", "Reset all Display/Remove windows & apply ➣➣➣ optimizations", self._reset_displays)
        ribbon_layout.addLayout(sec_sync)
        ribbon_layout.addWidget(_make_divider())

        # Section 2: Words / Syllables
        sec_words, w_r1, w_r2 = _make_section("Words")
        _add_btn(w_r1, "Add…", "Insert word(s) or syllables into the selected synced line", self._add_word)
        _add_btn(w_r1, "Edit…", "Edit the text of the selected syllable (or double-click a syllable)", self._edit_syl)
        _add_btn(w_r1, "Split…", "Split selected syllable (choose text & time)", self._split_syl)
        _add_btn(w_r1, "Join", "Join selected syllable with next syllable", self._join_syl)
        _add_btn(w_r1, "Delete", "Delete selected syllable(s) (Del)", self._delete_syl)
        _add_btn(w_r2, "Snap Start", "Snap selected syllable's start to previous lyric's end", self._snap_start)
        _add_btn(w_r2, "Snap End", "Snap selected syllable's end to next lyric's start", self._snap_end)
        _add_btn(w_r2, "Snap Both", "Snap both start & end to adjacent lyrics", self._snap_both)
        self._word_adjust_btn = QPushButton("Adjust Word", ribbon)
        self._word_adjust_btn.setCheckable(True)
        self._word_adjust_btn.setToolTip("Enter/Exit Word Adjust Mode (Enter) — zoom in on word & nudge start/end borders")
        self._word_adjust_btn.toggled.connect(self._on_word_adjust_btn_toggled)
        w_r2.addWidget(self._word_adjust_btn)
        _add_btn(w_r2, "▶ Play Word", "Play the selected word/syllable and stop right at its end", self.play_current_word)
        ribbon_layout.addLayout(sec_words)
        ribbon_layout.addWidget(_make_divider())

        # Section 3: Lines
        sec_lines, l_r1, l_r2 = _make_section("Lines")
        _add_btn(l_r1, "Add…", "Add a new line to the current page", self._add_line)
        self._add_blank_btn = _add_btn(
            l_r1,
            "+ Blank",
            "Insert a blank spacer line immediately before the current line",
            self._add_blank_line_before,
        )
        _add_btn(l_r1, "Split", "Split current line into two lines at the selected syllable", self._split_line)
        _add_btn(l_r1, "Join", "Join current line with the next line", self._join_line)
        _add_btn(l_r1, "Delete", "Delete the selected line", self._delete_line)
        _add_btn(
            l_r1,
            "↑",
            "Move selected line up one slot (Alt+Up) — crosses to previous page at top",
            lambda: self._move_selected_line(-1),
        ).setFixedWidth(28)
        _add_btn(
            l_r1,
            "↓",
            "Move selected line down one slot (Alt+Down) — crosses to next page at bottom",
            lambda: self._move_selected_line(1),
        ).setFixedWidth(28)
        _add_btn(l_r2, "Select", "Highlight all syllables in the current line to slide it (or drag into [B])", self._select_current_line)
        _add_btn(l_r2, "Duplicate", "Duplicate selected line right below it (keeps the same style)", self._duplicate_selected_line)
        self._style_combo = QComboBox(ribbon)
        self._style_combo.setFixedWidth(92)
        self._style_combo.view().setMinimumWidth(180)
        self._style_combo.setPlaceholderText("Mixed")
        self._style_combo.setToolTip("Set style ([A]–[F]) for selected line(s)")
        for letter in ("A", "B", "C", "D", "E", "F"):
            self._style_combo.addItem(f"Style [{letter}]", letter)
        self._style_combo.activated.connect(self._on_style_combo_changed)
        l_r2.addWidget(self._style_combo)
        self._fixed_btn = QPushButton("Fixed", ribbon)
        self._fixed_btn.setCheckable(True)
        self._fixed_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._fixed_btn.setFixedWidth(48)
        self._fixed_btn.setToolTip("Toggle KBP Fixed Text mode (no wipe, lowercase style letter) for selected line(s)")
        self._fixed_btn.setStyleSheet(
            "QPushButton:checked { background-color: #2b6cb0; color: #ffffff; font-weight: bold; }"
        )
        self._fixed_btn.toggled.connect(self._on_fixed_btn_toggled)
        l_r2.addWidget(self._fixed_btn)
        _add_btn(l_r2, "▶ Play Line", "Play the selected line and stop right at its end", self._play_current_line)
        ribbon_layout.addLayout(sec_lines)
        ribbon_layout.addWidget(_make_divider())

        # Section 4: Pages
        sec_pages, p_r1, p_r2 = _make_section("Pages")
        _add_btn(p_r1, "Add…", "Add a new page after the current page", self._add_page)
        _add_btn(p_r1, "Split", "Split current page into two pages at the selected line", self._split_page)
        _add_btn(p_r1, "Join", "Merge current page with the next page", self._join_page)
        _add_btn(p_r1, "Delete", "Delete the current page", self._delete_page)
        _add_btn(p_r2, "Select", "Highlight all syllables on the current page to slide it", self._select_current_page)
        _add_btn(p_r2, "Duplicate", "Duplicate current page in place (keeps original styles)", self._duplicate_selected_page)
        ribbon_layout.addLayout(sec_pages)
        ribbon_layout.addWidget(_make_divider())

        # Section 5: Append Glyphs (matches MJKCS timings: ➣➣➣ = 135 cs, •• = 68 cs)
        sec_glyphs, g_r1, g_r2 = _make_section("Append Glyphs")
        _add_btn(
            g_r1,
            "➣➣➣",
            "Insert ➣➣➣ lead-in glyph (135 cs) immediately before the selected syllable",
            lambda: self._prepend_glyph("➣➣➣", 135),
        )
        _add_btn(
            g_r2,
            "••",
            "Insert •• lead-in glyph (68 cs) immediately before the selected syllable",
            lambda: self._prepend_glyph("••", 68),
        )
        ribbon_layout.addLayout(sec_glyphs)
        ribbon_layout.addWidget(_make_divider())

        # Section 6: Settings (extensible project settings pop-up)
        sec_settings = QVBoxLayout()
        sec_settings.setContentsMargins(0, 0, 0, 0)
        sec_settings.setSpacing(3)
        settings_title = QLabel("Settings", ribbon)
        settings_title.setProperty("class", "secTitle")
        settings_title.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: bold;")
        settings_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sec_settings.addWidget(settings_title)

        settings_btn_row = QHBoxLayout()
        settings_btn_row.setContentsMargins(0, 0, 0, 0)
        settings_btn_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._settings_btn = QPushButton("⚙", ribbon)
        self._settings_btn.setFixedSize(40, 40)
        self._settings_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._settings_btn.setStyleSheet("QPushButton { font-size: 16px; padding: 0px; }")
        self._settings_btn.setToolTip("Project Settings (Margins, Style Names, Fonts & Colors…)")
        self._settings_btn.setEnabled(False)
        self._settings_btn.clicked.connect(self._open_project_settings)
        settings_btn_row.addWidget(self._settings_btn)
        sec_settings.addLayout(settings_btn_row, 1)
        ribbon_layout.addLayout(sec_settings)
        ribbon_layout.addStretch()

        splitter = QSplitter(Qt.Orientation.Horizontal, self)

        # Clean visual Page-grouped lyrics tree (each Page is its own section; each child is a lyric line)
        self._line_tree = QTreeWidget(splitter)
        self._line_tree.setHeaderHidden(True)
        self._line_tree.setRootIsDecorated(False)
        self._line_tree.setIndentation(10)
        self._line_tree.setMinimumWidth(220)
        self._line_tree.setMaximumWidth(360)
        self._line_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._line_tree.setStyleSheet(
            "QTreeWidget { background-color: #191c22; border: 1px solid #2e3440; font-size: 12px; }"
            "QTreeWidget::item { padding: 3px 4px; }"
            "QTreeWidget::item:selected { background-color: #2b5b84; color: #ffffff; }"
        )
        self._line_tree.itemSelectionChanged.connect(self._on_tree_selection_changed)
        self._line_tree.itemClicked.connect(self._on_tree_item_clicked)
        self._line_tree.itemDoubleClicked.connect(self._on_tree_double_clicked)
        self._line_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._line_tree.customContextMenuRequested.connect(self._on_tree_context_menu)

        right_box = QWidget(splitter)
        right_layout = QVBoxLayout(right_box)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(2)

        self._word_adjust_bar = self._build_word_adjust_bar(right_box)
        self._word_adjust_bar.setVisible(False)

        self.canvas = _WipingTimelineCanvas(audio, right_box)
        self.canvas.sticky_borders = self._sticky_cb.isChecked()
        self.canvas.snap_to_playhead = self._snap_ph_cb.isChecked()
        self.canvas.playhead_scrubbed.connect(self.playhead_scrubbed.emit)
        self.canvas.scrub_drag_started.connect(self.scrub_drag_started.emit)
        self.canvas.scrub_drag_ended.connect(self.scrub_drag_ended.emit)
        self.canvas.line_clicked.connect(self._on_canvas_line_clicked)
        self.canvas.syllable_selected.connect(self._on_canvas_syllable_selected)
        self.canvas.delete_requested.connect(self._delete_syl)
        self.canvas.edit_syllable_requested.connect(self._edit_syl)
        self.canvas.context_menu_requested.connect(self._on_canvas_context_menu)
        self.canvas.styles_changed.connect(self._on_canvas_styles_changed)
        self.canvas.project_mutated.connect(self.project_mutated.emit)
        self.canvas.viewport_changed.connect(self._on_canvas_viewport)
        self.canvas.word_adjust_toggle_requested.connect(self.toggle_word_adjust_mode)
        self.canvas.word_adjust_exit_requested.connect(self.exit_word_adjust_mode)
        self.canvas.word_nudge_requested.connect(self._nudge_current_word)
        self.canvas.syllable_timing_changed.connect(self._refresh_word_adjust_bar)
        self.canvas.syllable_timing_changed.connect(self._mark_sticky_key_acted)
        self.canvas.timing_drag_activity.connect(self._mark_sticky_key_acted)
        self.project_mutated.connect(lambda _lbl: self._refresh_word_adjust_bar())

        self._hscroll = QScrollBar(Qt.Orientation.Horizontal, right_box)
        self._hscroll.valueChanged.connect(self._on_hscroll)

        right_layout.addWidget(self._word_adjust_bar)
        right_layout.addWidget(self.canvas, 1)
        right_layout.addWidget(self._hscroll)

        splitter.addWidget(self._line_tree)
        splitter.addWidget(right_box)
        splitter.setStretchFactor(1, 1)

        root.addWidget(ribbon)
        root.addWidget(splitter, 1)

        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            self.destroyed.connect(self._on_destroyed_remove_filter)

    @staticmethod
    def _on_destroyed_remove_filter(obj=None) -> None:
        if obj is None:
            return
        cur = QApplication.instance()
        if cur is not None:
            try:
                cur.removeEventFilter(obj)
            except RuntimeError:
                pass

    @property
    def auto_reset_display_enabled(self) -> bool:
        return self._auto_reset_cb.isChecked()

    def set_auto_reset_display(self, enabled: bool) -> None:
        self._auto_reset_cb.blockSignals(True)
        self._auto_reset_cb.setChecked(bool(enabled))
        self._auto_reset_cb.blockSignals(False)
        self.canvas.show_display_windows = not bool(enabled)
        self.canvas.update()

    def _on_auto_reset_toggled(self, checked: bool) -> None:
        self.canvas.show_display_windows = not checked
        self.canvas.update()
        self.auto_reset_display_changed.emit(checked)

    def set_project(self, project: Optional[KbpProject], preserve_view: bool = False) -> None:
        self.canvas._abort_drag(revert=False)
        if not preserve_view and self._word_adjust_active:
            self.exit_word_adjust_mode(restore_view=False)

        old_page = self.canvas.page_idx
        old_line = self.canvas.line_idx
        old_syl = self.canvas.selected_syl
        old_scroll = self.canvas.scroll_x_cs
        old_selected_lines = self._selected_tree_line_coords() if preserve_view else []
        old_tree_scroll = self._line_tree.verticalScrollBar().value() if preserve_view else 0

        self.project = project
        self._settings_btn.setEnabled(project is not None)
        self.canvas.project = project
        self.canvas.invalidate_layout_cache()
        self._rebuild_tree(
            preserve_view=preserve_view,
            target_page=old_page,
            target_line=old_line,
            selected_lines=old_selected_lines,
            tree_scroll=old_tree_scroll,
        )
        self._refresh_style_combo_items()

        if project:
            aud_cs = int(self.audio.duration_cs) + 300 if self.audio and self.audio.duration_cs else 0
            max_cs = max(1000, project.total_duration_cs + 500, aud_cs)
            self._hscroll.blockSignals(True)
            self._hscroll.setRange(0, max_cs)
            self._hscroll.setPageStep(int(self.canvas.view_span_cs()))
            if preserve_view:
                if len(old_selected_lines) <= 1:
                    self.canvas.selected_syl = old_syl
                self.canvas.set_scroll_x_cs(old_scroll)
                self._hscroll.setValue(int(old_scroll))
            else:
                self.canvas.set_scroll_x_cs(0.0)
                self._hscroll.setValue(0)
            self._hscroll.blockSignals(False)
        if self._word_adjust_active:
            line = self.canvas.current_line()
            if not line or not (0 <= self.canvas.selected_syl < len(line.syllables)):
                self.exit_word_adjust_mode(restore_view=False)
            else:
                self._refresh_word_adjust_bar()
        self.canvas.update()

    def _rebuild_tree(
        self,
        preserve_view: bool = False,
        target_page: int = 0,
        target_line: int = 0,
        selected_lines: Optional[List[Tuple[int, int]]] = None,
        tree_scroll: Optional[int] = None,
    ) -> None:
        self._line_tree.blockSignals(True)
        self._line_tree.clear()
        self._item_by_coord.clear()
        self._page_item_by_idx.clear()

        header_font = QFont("Segoe UI", 9, QFont.Weight.Bold)
        if self.project:
            for p_idx, page in enumerate(self.project.pages):
                page_item = QTreeWidgetItem([f"Page {p_idx + 1}"])
                page_item.setFont(0, header_font)
                page_item.setFlags(Qt.ItemFlag.ItemIsEnabled)  # section header, not selectable as a line
                page_item.setData(0, Qt.ItemDataRole.UserRole, (p_idx, -1))
                self._line_tree.addTopLevelItem(page_item)
                self._page_item_by_idx[p_idx] = page_item

                for l_idx, line in enumerate(page.lines):
                    child = QTreeWidgetItem([self._format_line_item_text(line)])
                    child.setData(0, Qt.ItemDataRole.UserRole, (p_idx, l_idx))
                    self._apply_line_item_presentation(
                        child,
                        line,
                        ignored=bool(page.ignore_border_warnings),
                        row_idx=l_idx,
                    )
                    page_item.addChild(child)
                    self._item_by_coord[(p_idx, l_idx)] = child

                page_item.setExpanded(True)
                self._refresh_page_header_item(page_item, p_idx)

        self._line_tree.blockSignals(False)
        if not self._item_by_coord:
            return
        if preserve_view:
            coord = (target_page, target_line)
            if coord not in self._item_by_coord:
                # Pick nearest valid line
                coords = list(self._item_by_coord.keys())
                coord = coords[min(len(coords) - 1, max(0, target_page))]
            valid_selected = [c for c in (selected_lines or []) if c in self._item_by_coord]
            if len(valid_selected) > 1:
                primary = coord if coord in valid_selected else valid_selected[0]
                self._line_tree.blockSignals(True)
                self._line_tree.clearSelection()
                self._line_tree.setCurrentItem(self._item_by_coord[primary])
                for c in valid_selected:
                    self._item_by_coord[c].setSelected(True)
                if tree_scroll is not None:
                    self._line_tree.verticalScrollBar().setValue(tree_scroll)
                self._line_tree.blockSignals(False)
                self.canvas.select_lines(valid_selected, primary=primary, center=False)
            else:
                item = self._item_by_coord[coord]
                self._line_tree.blockSignals(True)
                self._line_tree.clearSelection()
                self._line_tree.setCurrentItem(item)
                if tree_scroll is not None:
                    self._line_tree.verticalScrollBar().setValue(tree_scroll)
                self._line_tree.blockSignals(False)
                self.canvas.set_line(coord[0], coord[1], center=False)
        else:
            self.set_selection(0, 0, center=False)
            self._line_tree.verticalScrollBar().setValue(0)

    @staticmethod
    def _format_line_item_text(line: Line) -> str:
        if line.is_spacer:
            return "(blank spacer)"
        raw_text = line.full_text.strip() or "(empty)"
        if line.is_fixed:
            return f"[{line.style}·Fixed] {raw_text}"
        return f"[{line.style}] {raw_text}" if line.style != "A" else raw_text

    @staticmethod
    def _style_line_item(item: QTreeWidgetItem, line: Line) -> None:
        if line.is_spacer:
            item.setForeground(0, QBrush(QColor(105, 112, 126)))
        elif line.is_fixed:
            item.setForeground(0, QBrush(QColor(140, 200, 225)))
        elif line.style != "A":
            _, _, lbl_c = style_palette(line.style)
            item.setForeground(0, QBrush(lbl_c))
        else:
            item.setForeground(0, QBrush(QColor(232, 236, 244)))

    def _emit_fresh_mutation(self, label: str) -> None:
        self._tree_fresh_for_mutation = True
        try:
            self.project_mutated.emit(label)
        finally:
            self._tree_fresh_for_mutation = False

    def _line_border_details(
        self, line: Line, ignored: bool = False, row_idx: Optional[int] = None
    ) -> Tuple[str, int, str, bool, bool]:
        if line.is_spacer or not self.project:
            return "ok", 0, "", False, False
        safe_x_left, safe_x_right, usable_w = video_safe_bounds(self.project.header)
        line_w, _, style_used = measure_line_16_9(line.full_text, self.project.header, line.style)
        ratio = line_w / usable_w if usable_w > 0 else 0.0
        pct = int(round(ratio * 100))
        font_desc = f"{style_used.font_name} {style_used.font_size}pt"
        shift_px = float(line.offset_x or 0) * VIDEO_CDG_SCALE_X
        align_u = (line.align or "C").upper()
        if align_u == "L":
            left_x = safe_x_left + shift_px
            right_x = left_x + line_w
        elif align_u == "R":
            right_x = safe_x_right + shift_px
            left_x = right_x - line_w
        else:
            left_x = (safe_x_left + safe_x_right - line_w) * 0.5 + shift_px
            right_x = left_x + line_w
        is_h_over = (ratio > BORDER_OVERFLOW_RATIO) or (left_x < safe_x_left - 0.5) or (right_x > safe_x_right + 0.5)
        is_v_over = False
        if row_idx is not None:
            _, _, is_v_over = line_vertical_bounds_16_9(
                row_idx, self.project.header, line.style, offset_y=line.offset_y
            )
        if ignored:
            status = "ignored"
        elif is_h_over or is_v_over:
            status = "over"
        elif ratio >= BORDER_NEAR_RATIO:
            status = "near"
        else:
            status = "ok"
        return status, pct, font_desc, is_h_over, is_v_over

    def _line_border_info(
        self, line: Line, ignored: bool = False, row_idx: Optional[int] = None
    ) -> Tuple[str, int, str]:
        status, pct, font_desc, _is_h_over, _is_v_over = self._line_border_details(
            line, ignored=ignored, row_idx=row_idx
        )
        return status, pct, font_desc

    def _apply_line_item_presentation(
        self,
        item: QTreeWidgetItem,
        line: Line,
        ignored: bool = False,
        row_idx: Optional[int] = None,
    ) -> None:
        base_text = self._format_line_item_text(line)
        status, pct, font_desc, is_h_over, is_v_over = self._line_border_details(
            line, ignored=ignored, row_idx=row_idx
        )
        is_style_a = (line.style or "A").upper() == "A"

        if status == "over":
            item.setText(0, f"✕ {base_text}")
            item.setBackground(0, QBrush(QColor(127, 29, 29, 108)))
            if is_style_a and not line.is_fixed and not line.is_spacer:
                item.setForeground(0, QBrush(QColor(254, 202, 202)))
            else:
                self._style_line_item(item, line)
            if is_h_over and is_v_over and row_idx is not None:
                tip = (
                    f"16:9 width: {pct}% ({font_desc}) — Exceeds 16:9 horizontal & vertical border "
                    f"(line {row_idx + 1} outside safe height)!"
                )
            elif is_v_over and not is_h_over and row_idx is not None:
                tip = (
                    f"16:9 width: {pct}% ({font_desc}) — Exceeds 16:9 vertical border "
                    f"(line {row_idx + 1} outside safe height)!"
                )
            else:
                tip = f"16:9 width: {pct}% ({font_desc}) — Exceeds 16:9 border!"
            item.setToolTip(0, tip)
        elif status == "near":
            item.setText(0, f"⚠ {base_text}")
            item.setBackground(0, QBrush(QColor(120, 53, 15, 92)))
            if is_style_a and not line.is_fixed and not line.is_spacer:
                item.setForeground(0, QBrush(QColor(253, 230, 138)))
            else:
                self._style_line_item(item, line)
            item.setToolTip(0, f"16:9 width: {pct}% ({font_desc}) — Close to 16:9 border")
        else:
            item.setText(0, base_text)
            item.setBackground(0, QBrush())
            self._style_line_item(item, line)
            if line.is_spacer:
                item.setToolTip(0, "")
            elif status == "ignored" and (pct >= int(round(BORDER_NEAR_RATIO * 100)) or is_v_over):
                item.setToolTip(
                    0,
                    f"16:9 width: {pct}% ({font_desc}) — Border warnings ignored for this page (right-click page header to restore)",
                )
            else:
                item.setToolTip(0, f"16:9 width: {pct}% ({font_desc})")

    def _refresh_page_header_item(self, page_item: QTreeWidgetItem, p_idx: int) -> None:
        if not self.project or not (0 <= p_idx < len(self.project.pages)):
            return
        page = self.project.pages[p_idx]
        has_lead_in = page.starts_with_marker()
        is_opt = self.project.is_optimized_lead_in_page(p_idx)
        bg_c = QColor(34, 58, 48) if has_lead_in else QColor(34, 40, 52)
        fg_c = QColor(135, 225, 175) if has_lead_in else QColor(155, 185, 225)
        page_item.setBackground(0, QBrush(bg_c))
        page_item.setForeground(0, QBrush(fg_c))

        over_count = sum(
            1
            for idx, ln in enumerate(page.lines)
            if not ln.is_spacer and self._line_border_info(ln, ignored=False, row_idx=idx)[0] == "over"
        )
        tips: List[str] = []
        if is_opt:
            tips.append(
                f"Lead-in page (starts with a lead-in glyph after ≥{DEFAULT_GAP_THRESHOLD_CS / 100.0:.1f}s instrumental gap — short intro)"
            )
        elif has_lead_in:
            tips.append(
                f"Lead-in page (starts with a lead-in glyph — gapless transition for <{DEFAULT_GAP_THRESHOLD_CS / 100.0:.1f}s gap)"
            )

        if over_count > 0 and not page.ignore_border_warnings:
            page_item.setText(0, "")
            hdr_w = _PageHeaderWidget(
                p_idx,
                over_count,
                fg_c,
                on_select=self._on_page_header_clicked,
                on_context_menu=self._on_page_header_context_menu,
                on_ignore_click=self._on_page_overflow_tag_clicked,
                on_double_click=self._snap_playhead_to_page,
                parent=self._line_tree,
            )
            self._line_tree.setItemWidget(page_item, 0, hdr_w)
            tips.append(
                f"{over_count} line{'s' if over_count != 1 else ''} exceed 16:9 border — click the tag to ignore warnings for Page {p_idx + 1}"
            )
        else:
            self._line_tree.removeItemWidget(page_item, 0)
            page_item.setText(0, f"Page {p_idx + 1}")
            if page.ignore_border_warnings:
                tips.append("Border warnings ignored for this page (right-click to restore)")

        page_item.setToolTip(0, "\n".join(tips))

    def _on_page_header_clicked(self, p_idx: int) -> None:
        if not self.project or not (0 <= p_idx < len(self.project.pages)):
            return
        self.canvas.select_whole_page(p_idx, center=False)
        self._sync_tree_from_canvas(scroll_to_current=False)
        self._sync_style_combo()
        self.selection_changed.emit(p_idx, 0)

    def _on_page_header_context_menu(self, p_idx: int, global_pos: QPoint) -> None:
        if not self.project or not (0 <= p_idx < len(self.project.pages)):
            return
        self.set_selection(p_idx, 0, center=False)
        menu = QMenu(self)
        self._populate_page_menu(menu, p_idx, center_on_select=False)
        menu.exec(global_pos)

    def _on_page_overflow_tag_clicked(self, p_idx: int, btn: QPushButton) -> None:
        if not self.project or not (0 <= p_idx < len(self.project.pages)):
            return
        menu = QMenu(self)
        act_ignore = QAction(f"Ignore Warning for Page {p_idx + 1}", self)
        act_ignore.triggered.connect(lambda: self._set_page_ignore_border_warnings(p_idx, True))
        menu.addAction(act_ignore)
        menu.exec(btn.mapToGlobal(QPoint(0, btn.height())))

    def _set_page_ignore_border_warnings(self, p_idx: int, ignored: bool) -> None:
        if not self.project or not (0 <= p_idx < len(self.project.pages)):
            return
        page = self.project.pages[p_idx]
        page.ignore_border_warnings = bool(ignored)
        page_item = self._page_item_by_idx.get(p_idx)
        if page_item is not None:
            self._refresh_page_header_item(page_item, p_idx)
        for l_idx, line in enumerate(page.lines):
            item = self._item_by_coord.get((p_idx, l_idx))
            if item is not None:
                self._apply_line_item_presentation(
                    item,
                    line,
                    ignored=bool(page.ignore_border_warnings),
                    row_idx=l_idx,
                )
        self.border_warnings_changed.emit()

    def _update_tree_line(self, p_idx: int, l_idx: int) -> None:
        """Update a single line item in the left tree without destroying/recreating all tree nodes."""
        if not self.project or not (0 <= p_idx < len(self.project.pages)):
            return
        page = self.project.pages[p_idx]
        if not (0 <= l_idx < len(page.lines)):
            return
        item = self._item_by_coord.get((p_idx, l_idx))
        if item is None:
            self._rebuild_tree(preserve_view=True, target_page=p_idx, target_line=l_idx)
            return
        line = page.lines[l_idx]
        self._apply_line_item_presentation(
            item,
            line,
            ignored=bool(page.ignore_border_warnings),
            row_idx=l_idx,
        )
        parent = item.parent() or self._page_item_by_idx.get(p_idx)
        if parent is not None:
            self._refresh_page_header_item(parent, p_idx)

    def _refresh_style_combo_items(self) -> None:
        self._style_combo.blockSignals(True)
        self._style_combo.clear()
        letters = ["A", "B", "C", "D", "E", "F"]
        if self.project:
            for k in sorted(self.project.header.styles.keys()):
                if k not in letters:
                    letters.append(k)
        for letter in letters:
            name = ""
            if self.project and letter in self.project.header.styles:
                name = self.project.header.styles[letter].name.strip()
            label = f"[{letter}] {name}" if name else f"Style [{letter}]"
            self._style_combo.addItem(label, letter)
        self._style_combo.blockSignals(False)
        self._sync_style_combo()

    def _selected_tree_line_coords(self) -> List[Tuple[int, int]]:
        coords: Set[Tuple[int, int]] = set()
        for item in self._line_tree.selectedItems():
            data = item.data(0, Qt.ItemDataRole.UserRole)
            if data and data[1] >= 0:
                coords.add((int(data[0]), int(data[1])))
        return sorted(coords)

    def _target_line_coords(self) -> Set[Tuple[int, int]]:
        tree_coords = set(self._selected_tree_line_coords())
        canvas_coords = {(p, l) for p, l, _ in self.canvas.selected_syls}
        if len(tree_coords) > 1:
            return tree_coords
        if len(canvas_coords) > 1:
            return canvas_coords
        if tree_coords:
            return tree_coords
        if canvas_coords:
            return canvas_coords
        if self.canvas.current_line() is not None:
            return {(self.canvas.page_idx, self.canvas.line_idx)}
        return set()

    def _sync_tree_from_canvas(self, scroll_to_current: bool = True) -> None:
        canvas_lines = {(p, l) for p, l, _ in self.canvas.selected_syls}
        primary_coord = (self.canvas.page_idx, self.canvas.line_idx)
        if not canvas_lines and primary_coord in self._item_by_coord:
            canvas_lines = {primary_coord}
        primary_item = self._item_by_coord.get(primary_coord)
        if primary_item is None and canvas_lines:
            for c in sorted(canvas_lines):
                if c in self._item_by_coord:
                    primary_item = self._item_by_coord[c]
                    break
        self._line_tree.blockSignals(True)
        self._line_tree.clearSelection()
        if primary_item is not None:
            self._line_tree.setCurrentItem(primary_item)
        for c in sorted(canvas_lines):
            item = self._item_by_coord.get(c)
            if item is not None:
                item.setSelected(True)
        if scroll_to_current and primary_item is not None:
            self._line_tree.scrollToItem(primary_item)
        self._line_tree.blockSignals(False)

    def _sync_style_combo(self) -> None:
        target_lines = sorted(self._target_line_coords())
        lines = [
            ln
            for p_i, l_i in target_lines
            if (ln := self.canvas.get_line(p_i, l_i)) is not None
        ]
        if not lines:
            self._fixed_btn.blockSignals(True)
            self._fixed_btn.setEnabled(False)
            self._fixed_btn.setChecked(False)
            self._fixed_btn.blockSignals(False)
            return
        non_spacers = [ln for ln in lines if not ln.is_spacer]
        style_source = non_spacers or lines
        styles = {(ln.style or "A").upper() for ln in style_source}
        self._style_combo.blockSignals(True)
        if len(styles) == 1:
            idx = self._style_combo.findData(next(iter(styles)))
            if idx >= 0:
                self._style_combo.setCurrentIndex(idx)
        else:
            self._style_combo.setCurrentIndex(-1)
        self._style_combo.blockSignals(False)
        self._fixed_btn.blockSignals(True)
        self._fixed_btn.setEnabled(bool(non_spacers))
        self._fixed_btn.setChecked(bool(non_spacers) and all(ln.is_fixed for ln in non_spacers))
        self._fixed_btn.blockSignals(False)

    def _on_fixed_btn_toggled(self, checked: bool) -> None:
        if not self.project:
            return
        target_lines = sorted(self._target_line_coords())
        if not target_lines:
            return
        eligible_coords: List[Tuple[int, int]] = []
        changed = False
        for p_i, l_i in target_lines:
            ln = self.canvas.get_line(p_i, l_i)
            if ln and not ln.is_spacer:
                eligible_coords.append((p_i, l_i))
                if ln.is_fixed != checked:
                    ln.set_fixed(checked)
                    changed = True
        if changed:
            for p_i, l_i in eligible_coords:
                self._update_tree_line(p_i, l_i)
            self._sync_style_combo()
            self.canvas.invalidate_layout_cache()
            self.canvas.update()
            state = "ON" if checked else "OFF"
            if len(eligible_coords) > 1:
                lbl = f"Fixed Text {state} ({len(eligible_coords)} lines)"
            else:
                p0, l0 = eligible_coords[0]
                lbl = f"Fixed Text {state} (P{p0 + 1} L{l0 + 1})"
            self.project_mutated.emit(lbl)

    def _on_style_combo_changed(self, idx: int) -> None:
        if not self.project or idx < 0:
            return
        letter = self._style_combo.itemData(idx)
        if not letter:
            return
        self._set_selected_lines_style(str(letter))

    def _set_selected_lines_style(self, letter: str) -> None:
        if not self.project:
            return
        letter = letter.upper()
        target_lines = sorted(self._target_line_coords())
        if not target_lines:
            return
        styled_coords: List[Tuple[int, int]] = []
        changed = False
        for p_i, l_i in target_lines:
            ln = self.canvas.get_line(p_i, l_i)
            if not ln or ln.is_spacer:
                continue
            styled_coords.append((p_i, l_i))
            target_style = letter.lower() if ln.is_fixed else letter
            if ln.style != target_style:
                ln.style = target_style
                changed = True
        if changed:
            for p_i, l_i in styled_coords:
                self._update_tree_line(p_i, l_i)
            self._sync_style_combo()
            self.canvas.invalidate_layout_cache()
            self.canvas.update()
            if len(styled_coords) > 1:
                lbl = f"Set {len(styled_coords)} Lines to Style [{letter}]"
            else:
                p0, l0 = styled_coords[0]
                lbl = f"Set Line Style → [{letter}] (P{p0 + 1} L{l0 + 1})"
            self.project_mutated.emit(lbl)

    def _on_canvas_styles_changed(self) -> None:
        for p_i, l_i in list(self._item_by_coord.keys()):
            self._update_tree_line(p_i, l_i)
        self._sync_style_combo()

    def _on_canvas_line_clicked(self, page_idx: int, line_idx: int) -> None:
        self._sync_tree_from_canvas(scroll_to_current=True)
        self._sync_style_combo()
        self._refresh_word_adjust_bar()
        self.selection_changed.emit(page_idx, line_idx)

    def set_selection(self, page_idx: int, line_idx: int, center: bool = True) -> None:
        item = self._item_by_coord.get((page_idx, line_idx))
        if item is not None:
            self._line_tree.blockSignals(True)
            self._line_tree.clearSelection()
            self._line_tree.setCurrentItem(item)
            if page_idx == 0 and line_idx == 0:
                self._line_tree.verticalScrollBar().setValue(0)
            else:
                if line_idx == 0 and page_idx in self._page_item_by_idx:
                    self._line_tree.scrollToItem(self._page_item_by_idx[page_idx])
                self._line_tree.scrollToItem(item)
            self._line_tree.blockSignals(False)
        self.canvas.set_line(page_idx, line_idx, center=center)
        self._sync_style_combo()
        self._refresh_word_adjust_bar()

    def set_playhead_cs(self, cs: float, follow_if_playing: bool = False) -> None:
        self.canvas.playhead_cs = cs
        if follow_if_playing and self._follow_cb.isChecked() and not self._word_adjust_active:
            span = self.canvas.view_span_cs()
            if cs > self.canvas.scroll_x_cs + span * 0.82 or cs < self.canvas.scroll_x_cs:
                self.canvas.set_scroll_x_cs(cs - span * 0.2)
                return
        new_x = self.canvas.cs_to_x(cs)
        old_x = self.canvas._painted_playhead_x
        if old_x is None:
            self.canvas.update()
            return
        repaint_playhead_strip(self.canvas, old_x, new_x, min_x=0.0, pad=6)

    def jump_to_cs(self, cs: float) -> None:
        self.canvas.center_on_cs(cs)

    def zoom(self, factor: float) -> None:
        center_cs = self.canvas.scroll_x_cs + self.canvas.view_span_cs() * 0.5
        self.canvas.px_per_cs = max(0.2, min(MAX_WIPING_PX_PER_CS, self.canvas.px_per_cs * factor))
        self.canvas.center_on_cs(center_cs)

    def reset_zoom(self) -> None:
        center_cs = self.canvas.scroll_x_cs + self.canvas.view_span_cs() * 0.5
        self.canvas.px_per_cs = DEFAULT_WIPING_PX_PER_CS
        self.canvas.center_on_cs(center_cs)

    def _on_canvas_viewport(self, start_cs: float, span_cs: float) -> None:
        self._hscroll.blockSignals(True)
        if int(start_cs) > self._hscroll.maximum():
            self._hscroll.setMaximum(int(start_cs))
        self._hscroll.setPageStep(max(50, int(span_cs)))
        self._hscroll.setValue(int(start_cs))
        self._hscroll.blockSignals(False)
        self.viewport_changed.emit(start_cs, span_cs)

    def _on_hscroll(self, value: int) -> None:
        self.canvas.set_scroll_x_cs(float(value))

    def _on_tree_selection_changed(self) -> None:
        selected_coords = self._selected_tree_line_coords()
        if not selected_coords:
            self._sync_style_combo()
            return
        if len(selected_coords) == 1:
            p_idx, l_idx = selected_coords[0]
            self.canvas.set_line(p_idx, l_idx, center=False)
            self._sync_style_combo()
            self._refresh_word_adjust_bar()
            self.selection_changed.emit(p_idx, l_idx)
            return
        cur = self._line_tree.currentItem()
        cur_data = cur.data(0, Qt.ItemDataRole.UserRole) if cur is not None else None
        primary: Optional[Tuple[int, int]] = None
        if cur_data and cur_data[1] >= 0 and (int(cur_data[0]), int(cur_data[1])) in selected_coords:
            primary = (int(cur_data[0]), int(cur_data[1]))
        self.canvas.select_lines(selected_coords, primary=primary, center=False)
        self._sync_style_combo()
        self._refresh_word_adjust_bar()
        self.selection_changed.emit(self.canvas.page_idx, self.canvas.line_idx)

    def _on_tree_item_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return
        p_idx, l_idx = data
        if l_idx < 0:
            # Clicking a Page header selects the entire page without moving the viewport
            self.canvas.select_whole_page(p_idx, center=False)
            self._sync_tree_from_canvas(scroll_to_current=False)
            self._sync_style_combo()
            self.selection_changed.emit(p_idx, 0)

    def _ensure_cs_visible(self, cs: float, lead_fraction: float = 0.25) -> None:
        span = self.canvas.view_span_cs()
        vis_lo = self.canvas.scroll_x_cs + span * 0.05
        vis_hi = self.canvas.scroll_x_cs + span * 0.90
        if cs < vis_lo or cs > vis_hi:
            self.canvas.set_scroll_x_cs(cs - span * lead_fraction)

    def _snap_playhead_to_cs(self, cs: float) -> None:
        target_cs = max(0.0, float(cs))
        self.canvas.playhead_cs = target_cs
        self._ensure_cs_visible(target_cs)
        self.playhead_scrubbed.emit(target_cs)
        self.canvas.update()

    def _snap_playhead_to_page(self, p_idx: int) -> None:
        if not self.project or not (0 <= p_idx < len(self.project.pages)):
            return
        timed = [ln for ln in self.project.pages[p_idx].lines if not ln.is_spacer and ln.syllables]
        if not timed:
            return
        self._snap_playhead_to_cs(float(min(ln.first_syl_start for ln in timed)))

    def _on_tree_double_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return
        p_idx, l_idx = data
        if l_idx < 0:
            self._snap_playhead_to_page(p_idx)
            return
        line = self.canvas.get_line(p_idx, l_idx)
        if line is not None and not line.is_spacer and line.syllables:
            self._snap_playhead_to_cs(float(line.first_syl_start))

    def _add_style_submenu(self, menu: QMenu, cur_ln: Optional[Line]) -> None:
        lines = [
            ln
            for p_i, l_i in sorted(self._target_line_coords())
            if (ln := self.canvas.get_line(p_i, l_i)) is not None and not ln.is_spacer
        ]
        if not lines and cur_ln is not None and not cur_ln.is_spacer:
            lines = [cur_ln]
        styles = {(ln.style or "A").upper() for ln in lines}
        cur_st = next(iter(styles)) if len(styles) == 1 else ""
        menu_title = f"Set Line Style ({len(lines)} Lines)" if len(lines) > 1 else "Set Line Style"
        style_menu = menu.addMenu(menu_title)
        for i in range(self._style_combo.count()):
            st_letter = str(self._style_combo.itemData(i))
            st_label = self._style_combo.itemText(i).replace("&", "&&")
            act_st = QAction(st_label, self)
            act_st.setCheckable(True)
            act_st.setChecked(st_letter == cur_st)
            act_st.triggered.connect(lambda _chk=False, lt=st_letter: self._set_selected_lines_style(lt))
            style_menu.addAction(act_st)

        fixed_title = (
            f"Fixed Text (No Wipe) ({len(lines)} Lines)"
            if len(lines) > 1
            else "Fixed Text (No Wipe)"
        )
        act_fixed = QAction(fixed_title, self)
        act_fixed.setCheckable(True)
        act_fixed.setEnabled(bool(lines))
        act_fixed.setChecked(bool(lines) and all(ln.is_fixed for ln in lines))
        act_fixed.triggered.connect(lambda chk=False: self._on_fixed_btn_toggled(bool(chk)))
        menu.addAction(act_fixed)

    def _populate_multi_line_menu(self, menu: QMenu, coords: List[Tuple[int, int]]) -> None:
        sorted_coords = sorted(coords)
        timed_coords = [
            (p_i, l_i)
            for p_i, l_i in sorted_coords
            if (ln := self.canvas.get_line(p_i, l_i)) is not None and not ln.is_spacer and ln.syllables
        ]
        n = len(timed_coords)
        act_move_ph = QAction(f"Move {n} Lines to Playhead" if n > 0 else "Move Lines to Playhead", self)
        act_move_ph.setEnabled(n > 0)
        act_move_ph.triggered.connect(lambda _chk=False, cs=list(sorted_coords): self._move_lines_to_playhead(cs))
        menu.addAction(act_move_ph)

        has_prev = n > 0 and self._previous_timed_line(*timed_coords[0]) is not None
        act_snap_prev = QAction(
            f"Snap {n} Lines After Previous Line" if n > 0 else "Snap Lines After Previous Line",
            self,
        )
        act_snap_prev.setEnabled(has_prev)
        act_snap_prev.triggered.connect(lambda _chk=False, cs=list(sorted_coords): self._snap_lines_after_previous(cs))
        menu.addAction(act_snap_prev)

        menu.addSeparator()
        first_ln = self.canvas.get_line(*sorted_coords[0]) if sorted_coords else None
        self._add_style_submenu(menu, first_ln)

    def _populate_line_menu(self, menu: QMenu, p_idx: int, l_idx: int) -> None:
        act_play = QAction("▶ Play Line", self)
        act_play.triggered.connect(self._play_current_line)
        menu.addAction(act_play)

        act_sel = QAction("Select Whole Line", self)
        act_sel.triggered.connect(lambda: self.canvas.select_whole_line(p_idx, l_idx, center=False))
        menu.addAction(act_sel)

        cur_ln = self.canvas.get_line(p_idx, l_idx)
        is_timed = cur_ln is not None and not cur_ln.is_spacer and bool(cur_ln.syllables)
        has_prev = is_timed and self._previous_timed_line(p_idx, l_idx) is not None

        menu.addSeparator()
        act_move_ph = QAction("Move Line to Playhead", self)
        act_move_ph.setEnabled(is_timed)
        act_move_ph.triggered.connect(lambda _chk=False, p=p_idx, l=l_idx: self._move_line_to_playhead(p, l))
        menu.addAction(act_move_ph)

        act_snap_prev = QAction("Snap Line After Previous Line", self)
        act_snap_prev.setEnabled(has_prev)
        act_snap_prev.triggered.connect(lambda _chk=False, p=p_idx, l=l_idx: self._snap_line_after_previous(p, l))
        menu.addAction(act_snap_prev)

        menu.addSeparator()
        for label, fn in [
            ("Add Line…", self._add_line),
            ("Add Blank Line Before", self._add_blank_line_before),
            ("Duplicate Line", self._duplicate_selected_line),
            ("Join with Next Line", self._join_line),
            ("Split Page Here", self._split_page),
            ("Delete Line", self._delete_line),
        ]:
            act = QAction(label, self)
            act.triggered.connect(fn)
            menu.addAction(act)

        menu.addSeparator()
        can_up = self.project is not None and (l_idx > 0 or p_idx > 0)
        can_down = (
            self.project is not None
            and 0 <= p_idx < len(self.project.pages)
            and (l_idx + 1 < len(self.project.pages[p_idx].lines) or p_idx + 1 < len(self.project.pages))
        )
        act_up = QAction("Move Line Up (Alt+Up)", self)
        act_up.setEnabled(can_up)
        act_up.triggered.connect(lambda: self._move_selected_line(-1))
        menu.addAction(act_up)

        act_down = QAction("Move Line Down (Alt+Down)", self)
        act_down.setEnabled(can_down)
        act_down.triggered.connect(lambda: self._move_selected_line(1))
        menu.addAction(act_down)

        menu.addSeparator()
        self._add_style_submenu(menu, self.canvas.get_line(p_idx, l_idx))

    def _populate_page_menu(self, menu: QMenu, p_idx: int, center_on_select: bool = False) -> None:
        act_sel = QAction(f"Select Whole Page {p_idx + 1}", self)
        act_sel.triggered.connect(lambda: self.canvas.select_whole_page(p_idx, center=center_on_select))
        menu.addAction(act_sel)

        has_timed = bool(
            self.project
            and 0 <= p_idx < len(self.project.pages)
            and any(not ln.is_spacer and ln.syllables for ln in self.project.pages[p_idx].lines)
        )
        act_move_ph = QAction(f"Move Page {p_idx + 1} to Playhead", self)
        act_move_ph.setEnabled(has_timed)
        act_move_ph.triggered.connect(lambda _chk=False, p=p_idx: self._move_page_to_playhead(p))
        menu.addAction(act_move_ph)

        menu.addSeparator()
        for label, fn in [
            ("Add Page…", self._add_page),
            (f"Duplicate Page {p_idx + 1}", lambda: self._duplicate_page_idx(p_idx)),
            ("Join with Next Page", self._join_page),
            ("Delete Page", self._delete_page),
        ]:
            act = QAction(label, self)
            act.triggered.connect(fn)
            menu.addAction(act)

        menu.addSeparator()
        act_reset = QAction(f"Reset Page {p_idx + 1} Display Windows", self)
        act_reset.triggered.connect(lambda: self._reset_page_displays(p_idx))
        menu.addAction(act_reset)

        if self.project and 0 <= p_idx < len(self.project.pages):
            page = self.project.pages[p_idx]
            if page.ignore_border_warnings:
                menu.addSeparator()
                act_restore = QAction(f"Restore Border Warnings for Page {p_idx + 1}", self)
                act_restore.triggered.connect(lambda: self._set_page_ignore_border_warnings(p_idx, False))
                menu.addAction(act_restore)
            elif any(
                not ln.is_spacer and self._line_border_info(ln, ignored=False, row_idx=idx)[0] in ("over", "near")
                for idx, ln in enumerate(page.lines)
            ):
                menu.addSeparator()
                act_ignore = QAction(f"Ignore Border Warnings for Page {p_idx + 1}", self)
                act_ignore.triggered.connect(lambda: self._set_page_ignore_border_warnings(p_idx, True))
                menu.addAction(act_ignore)

    def _on_canvas_context_menu(self, kind: str, p_idx: int, l_idx: int, s_idx: int, global_pos: QPoint) -> None:
        if not self.project:
            return
        menu = QMenu(self)

        if kind == "word":
            act_play_w = QAction("▶ Play Word", self)
            act_play_w.triggered.connect(self.play_current_word)
            menu.addAction(act_play_w)

            adjust_lbl = (
                "Exit Word Adjust Mode (Enter / Esc)"
                if self._word_adjust_active
                else "Word Adjust Mode (Enter)"
            )
            act_adjust = QAction(adjust_lbl, self)
            act_adjust.triggered.connect(self.toggle_word_adjust_mode)
            menu.addAction(act_adjust)

            menu.addSeparator()
            for label, fn in [
                ("Edit Syllable Text…", self._edit_syl),
                ("Add Word / Syllable…", self._add_word),
                ("Split Syllable…", self._split_syl),
                ("Join with Next Syllable", self._join_syl),
                ("Delete Syllable(s)", self._delete_syl),
            ]:
                act = QAction(label, self)
                act.triggered.connect(fn)
                menu.addAction(act)

            menu.addSeparator()
            for label, fn in [
                ("Snap Start", self._snap_start),
                ("Snap End", self._snap_end),
                ("Snap Both", self._snap_both),
            ]:
                act = QAction(label, self)
                act.triggered.connect(fn)
                menu.addAction(act)

            menu.addSeparator()
            act_arr = QAction("Append ➣➣➣ (135 cs)", self)
            act_arr.triggered.connect(lambda: self._prepend_glyph("➣➣➣", 135))
            menu.addAction(act_arr)
            act_dot = QAction("Append •• (68 cs)", self)
            act_dot.triggered.connect(lambda: self._prepend_glyph("••", 68))
            menu.addAction(act_dot)

            menu.addSeparator()
            act_split_line = QAction("Split Line at This Syllable", self)
            act_split_line.triggered.connect(self._split_line)
            menu.addAction(act_split_line)
            self._add_style_submenu(menu, self.canvas.get_line(p_idx, l_idx))

        elif kind == "line":
            self._populate_line_menu(menu, p_idx, l_idx)

        elif kind == "page":
            self._populate_page_menu(menu, p_idx, center_on_select=False)
        else:
            return

        menu.exec(global_pos)

    def _on_tree_context_menu(self, pos: QPoint) -> None:
        item = self._line_tree.itemAt(pos)
        if item is None:
            return
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return
        p_idx, l_idx = data
        menu = QMenu(self)

        if l_idx < 0:
            self.set_selection(p_idx, 0, center=False)
            self._populate_page_menu(menu, p_idx, center_on_select=False)
            menu.exec(self._line_tree.viewport().mapToGlobal(pos))
            return

        selected_coords = self._selected_tree_line_coords()
        if (p_idx, l_idx) in selected_coords and len(selected_coords) > 1:
            self._populate_multi_line_menu(menu, selected_coords)
            menu.exec(self._line_tree.viewport().mapToGlobal(pos))
            return

        self.set_selection(p_idx, l_idx, center=False)
        self._populate_line_menu(menu, p_idx, l_idx)
        menu.exec(self._line_tree.viewport().mapToGlobal(pos))

    def _apply_sticky_state(self, enabled: bool, *, persist: bool) -> None:
        self._sticky_cb.blockSignals(True)
        self._sticky_cb.setChecked(bool(enabled))
        self._sticky_cb.blockSignals(False)
        self.canvas.set_sticky_borders(bool(enabled))
        if persist:
            self._settings.setValue("wiping_sticky_borders", bool(enabled))
            self._settings.sync()

    def _mark_sticky_key_acted(self) -> None:
        if self._sticky_key_held:
            self._sticky_key_acted_while_held = True

    def _cancel_sticky_key_hold(self) -> None:
        if not self._sticky_key_held:
            return
        origin = self._sticky_key_origin
        self._sticky_key_held = False
        self._sticky_key_acted_while_held = False
        self._apply_sticky_state(origin, persist=False)

    @staticmethod
    def _is_text_input_widget(widget: Optional[QObject]) -> bool:
        if isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)):
            return True
        if isinstance(widget, QComboBox) and widget.isEditable():
            return True
        return False

    @staticmethod
    def _is_nudge_key_blocked_widget(widget: Optional[QObject]) -> bool:
        return LyricsWipingView._is_text_input_widget(widget) or isinstance(
            widget, (QComboBox, QSlider)
        )

    def _handle_sticky_key_press(self, event: QKeyEvent) -> bool:
        if event.key() != Qt.Key.Key_S:
            return False
        mods = event.modifiers()
        if mods & (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier
        ):
            return False
        if event.isAutoRepeat():
            if self._sticky_key_held:
                event.accept()
                return True
            return False
        if self._sticky_key_held:
            event.accept()
            return True
        self._sticky_key_held = True
        self._sticky_key_origin = self._sticky_cb.isChecked()
        self._sticky_key_press_time = time.monotonic()
        self._sticky_key_acted_while_held = self.canvas._drag_mode in (
            "left",
            "right",
            "move",
            "group_move",
        )
        self._apply_sticky_state(not self._sticky_key_origin, persist=False)
        event.accept()
        return True

    def _handle_sticky_key_release(self, event: QKeyEvent) -> bool:
        if event.key() != Qt.Key.Key_S or not self._sticky_key_held:
            return False
        if event.isAutoRepeat():
            event.accept()
            return True
        held_ms = (time.monotonic() - self._sticky_key_press_time) * 1000.0
        was_hold = self._sticky_key_acted_while_held or (held_ms >= STICKY_HOLD_THRESHOLD_MS)
        origin = self._sticky_key_origin
        self._sticky_key_held = False
        self._sticky_key_acted_while_held = False
        if was_hold:
            self._apply_sticky_state(origin, persist=False)
        else:
            self._apply_sticky_state(not origin, persist=True)
        event.accept()
        return True

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        etype = event.type()
        if etype == QEvent.Type.WindowDeactivate:
            if self._sticky_key_held and watched is self.window():
                self._cancel_sticky_key_hold()
            return False
        if etype in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and isinstance(event, QKeyEvent):
            # Always release held Sticky S even if a popup menu or modal dialog opened mid-hold
            if etype == QEvent.Type.KeyRelease and event.key() == Qt.Key.Key_S and self._sticky_key_held:
                return self._handle_sticky_key_release(event)
            if (
                etype == QEvent.Type.KeyPress
                and self._word_adjust_active
                and watched is self._line_tree
                and self.isVisible()
                and QApplication.activeModalWidget() is None
                and QApplication.activePopupWidget() is None
            ):
                mods = event.modifiers()
                if not (
                    mods
                    & (
                        Qt.KeyboardModifier.ControlModifier
                        | Qt.KeyboardModifier.AltModifier
                        | Qt.KeyboardModifier.MetaModifier
                    )
                ):
                    key = event.key()
                    step = 5 if (mods & Qt.KeyboardModifier.ShiftModifier) else 1
                    if key == Qt.Key.Key_Q:
                        self._nudge_current_word("left", -step)
                        event.accept()
                        return True
                    if key == Qt.Key.Key_W:
                        self._nudge_current_word("left", step)
                        event.accept()
                        return True
                    if key == Qt.Key.Key_Left:
                        self._nudge_current_word("right", -step)
                        event.accept()
                        return True
                    if key == Qt.Key.Key_Right:
                        self._nudge_current_word("right", step)
                        event.accept()
                        return True
            if (
                etype == QEvent.Type.KeyPress
                and not self._word_adjust_active
                and self.isVisible()
                and QApplication.activeModalWidget() is None
                and QApplication.activePopupWidget() is None
                and self.canvas._drag_mode is None
                and self.canvas.has_single_syllable_selected()
                and isinstance(watched, QWidget)
                and watched.window() is self.window()
                and watched is not self.canvas
                and (watched is self or self.isAncestorOf(watched))
                and not self._is_nudge_key_blocked_widget(watched)
                and not self._is_nudge_key_blocked_widget(QApplication.focusWidget())
            ):
                mods = event.modifiers()
                if not (
                    mods
                    & (
                        Qt.KeyboardModifier.ControlModifier
                        | Qt.KeyboardModifier.AltModifier
                        | Qt.KeyboardModifier.MetaModifier
                    )
                ):
                    key = event.key()
                    step = 5 if (mods & Qt.KeyboardModifier.ShiftModifier) else 1
                    if key == Qt.Key.Key_Q:
                        self._nudge_current_word("left", -step)
                        event.accept()
                        return True
                    if key == Qt.Key.Key_W:
                        self._nudge_current_word("left", step)
                        event.accept()
                        return True
                    if key == Qt.Key.Key_Left:
                        self._nudge_current_word("right", -step)
                        event.accept()
                        return True
                    if key == Qt.Key.Key_Right:
                        self._nudge_current_word("right", step)
                        event.accept()
                        return True
            if event.key() == Qt.Key.Key_S and isinstance(watched, QWidget) and self.isVisible():
                if watched.window() is self.window():
                    if QApplication.activeModalWidget() is None and QApplication.activePopupWidget() is None:
                        if etype == QEvent.Type.KeyPress:
                            if self._is_text_input_widget(watched) or self._is_text_input_widget(
                                QApplication.focusWidget()
                            ):
                                return False
                            return self._handle_sticky_key_press(event)
                        return self._handle_sticky_key_release(event)
        return super().eventFilter(watched, event)

    def _on_sticky(self, checked: bool) -> None:
        self._sticky_key_held = False
        self._sticky_key_acted_while_held = False
        self.canvas.set_sticky_borders(checked)
        self._settings.setValue("wiping_sticky_borders", bool(checked))
        self._settings.sync()

    def _on_follow(self, checked: bool) -> None:
        self._settings.setValue("wiping_follow_playhead", bool(checked))
        self._settings.sync()

    def _on_snap_playhead(self, checked: bool) -> None:
        self.canvas.snap_to_playhead = checked
        self._settings.setValue("wiping_snap_to_playhead", bool(checked))
        self._settings.sync()

    def _snap_start(self) -> None:
        if not self.project:
            return
        if self.project.snap_syllable_start(self.canvas.page_idx, self.canvas.line_idx, self.canvas.selected_syl):
            self.canvas.update()
            self.project_mutated.emit(f"Snap Start to Previous Lyric (P{self.canvas.page_idx + 1} L{self.canvas.line_idx + 1})")

    def _snap_end(self) -> None:
        if not self.project:
            return
        if self.project.snap_syllable_end(self.canvas.page_idx, self.canvas.line_idx, self.canvas.selected_syl):
            self.canvas.update()
            self.project_mutated.emit(f"Snap End to Next Lyric (P{self.canvas.page_idx + 1} L{self.canvas.line_idx + 1})")

    def _snap_both(self) -> None:
        if not self.project:
            return
        if self.project.snap_syllable_both(self.canvas.page_idx, self.canvas.line_idx, self.canvas.selected_syl):
            self.canvas.update()
            self.project_mutated.emit(f"Snap Both Edges to Adjacent Lyrics (P{self.canvas.page_idx + 1} L{self.canvas.line_idx + 1})")

    def _edit_syl(self) -> None:
        line = self.canvas.current_line()
        if not line or line.is_spacer:
            return
        idx = self.canvas.selected_syl
        if not (0 <= idx < len(line.syllables)):
            return
        syl = line.syllables[idx]
        dlg = EditSyllableDialog(syl, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            updated = dlg.new_text
            if updated and updated != syl.text:
                old = syl.text.strip()
                syl.text = updated
                if idx == 0:
                    line.refresh_leading_glyph()
                self._update_tree_line(self.canvas.page_idx, self.canvas.line_idx)
                self.canvas.update()
                self.project_mutated.emit(f"Edit Syllable '{old}' → '{updated.strip()}' (P{self.canvas.page_idx + 1} L{self.canvas.line_idx + 1})")
        if self._word_adjust_active:
            self.canvas.setFocus()

    def _split_syl(self) -> None:
        line = self.canvas.current_line()
        if not line:
            return
        idx = self.canvas.selected_syl
        if not (0 <= idx < len(line.syllables)):
            return
        syl = line.syllables[idx]
        if syl.end - syl.start < 2:
            return
        dlg = SplitSyllableDialog(syl, self.canvas.playhead_cs, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if line.split_syllable(
                idx,
                at_cs=dlg.split_time_cs,
                left_text=dlg.left_text,
                right_text=dlg.right_text,
            ):
                self._update_tree_line(self.canvas.page_idx, self.canvas.line_idx)
                self.canvas.update()
                self.project_mutated.emit(f"Split Syllable '{syl.text.strip()}' (P{self.canvas.page_idx + 1} L{self.canvas.line_idx + 1})")

    def _join_syl(self) -> None:
        line = self.canvas.current_line()
        if not line:
            return
        if line.join_syllables(self.canvas.selected_syl):
            self._update_tree_line(self.canvas.page_idx, self.canvas.line_idx)
            self.canvas.update()
            self.project_mutated.emit(f"Join Syllables (P{self.canvas.page_idx + 1} L{self.canvas.line_idx + 1})")

    def _prepend_glyph(self, glyph_str: str, duration_cs: int) -> None:
        line = self.canvas.current_line()
        if not line or line.is_spacer or not line.syllables:
            return
        idx = self.canvas.selected_syl
        if not (0 <= idx < len(line.syllables)):
            idx = 0
        if line.prepend_glyph(idx, glyph_str, duration_cs):
            self.canvas.select_single(self.canvas.page_idx, self.canvas.line_idx, idx)
            self._update_tree_line(self.canvas.page_idx, self.canvas.line_idx)
            self.canvas.invalidate_layout_cache()
            self.canvas.update()
            self.project_mutated.emit(f"Append Glyph '{glyph_str}' (P{self.canvas.page_idx + 1} L{self.canvas.line_idx + 1})")

    def _add_word(self) -> None:
        line = self.canvas.current_line()
        if not line or line.is_spacer:
            return
        dlg = AddWordDialog(self.canvas.playhead_cs, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        syls = dlg.syllables_to_insert
        if not syls:
            return
        mode = dlg.position_mode
        start_cs: Optional[int] = None
        if mode == 0:  # After selected
            ins_idx = min(len(line.syllables), self.canvas.selected_syl + 1)
        elif mode == 1:  # Before selected
            ins_idx = max(0, self.canvas.selected_syl)
        elif mode == 2:  # Start of line
            ins_idx = 0
        elif mode == 3:  # End of line
            ins_idx = len(line.syllables)
        else:  # At playhead
            start_cs = int(round(self.canvas.playhead_cs))
            ins_idx = len(line.syllables)
            for i, s in enumerate(line.syllables):
                if s.start >= start_cs:
                    ins_idx = i
                    break

        if line.insert_syllables(ins_idx, syls, start_cs=start_cs, duration_cs=dlg.duration_cs):
            self.canvas.select_single(self.canvas.page_idx, self.canvas.line_idx, ins_idx)
            self._update_tree_line(self.canvas.page_idx, self.canvas.line_idx)
            self.canvas.invalidate_layout_cache()
            self.canvas.update()
            self.project_mutated.emit(f"Add Word '{''.join(syls).strip()}' (P{self.canvas.page_idx + 1} L{self.canvas.line_idx + 1})")

    def _delete_syl(self) -> None:
        if not self.project:
            return
        # Support deleting all multi-selected syllables across one or more lines
        by_line: Dict[Tuple[int, int], List[int]] = {}
        if self.canvas.selected_syls:
            for p_i, l_i, s_i in self.canvas.selected_syls:
                by_line.setdefault((p_i, l_i), []).append(s_i)
        else:
            by_line[(self.canvas.page_idx, self.canvas.line_idx)] = [self.canvas.selected_syl]

        changed = False
        total_deleted = 0
        for (p_i, l_i), indices in by_line.items():
            line = self.canvas.get_line(p_i, l_i)
            if not line:
                continue
            before = len(line.syllables)
            if line.delete_syllables(indices):
                changed = True
                total_deleted += before - len(line.syllables)

        if changed:
            cur_line = self.canvas.current_line()
            new_s = max(0, min(self.canvas.selected_syl, len(cur_line.syllables) - 1)) if cur_line else 0
            self.canvas.select_single(self.canvas.page_idx, self.canvas.line_idx, new_s)
            for p_i, l_i in by_line:
                self._update_tree_line(p_i, l_i)
            self.canvas.invalidate_layout_cache()
            self.canvas.update()
            lbl = f"Delete {total_deleted} Syllables" if total_deleted > 1 else f"Delete Syllable (P{self.canvas.page_idx + 1} L{self.canvas.line_idx + 1})"
            self.project_mutated.emit(lbl)

    def _select_current_line(self) -> None:
        self.canvas.select_whole_line(self.canvas.page_idx, self.canvas.line_idx, center=False)
        self._sync_tree_from_canvas(scroll_to_current=False)
        self._sync_style_combo()

    def _select_current_page(self) -> None:
        self.canvas.select_whole_page(self.canvas.page_idx, center=False)
        self._sync_tree_from_canvas(scroll_to_current=False)
        self._sync_style_combo()

    def _duplicate_selected_line(self) -> None:
        if not self.project:
            return
        p_idx, l_idx = self.canvas.page_idx, self.canvas.line_idx
        new_line = self.project.duplicate_line(p_idx, l_idx)
        if new_line is not None:
            new_l_idx = l_idx + 1
            self._rebuild_tree(preserve_view=True, target_page=p_idx, target_line=new_l_idx)
            self.canvas.select_whole_line(p_idx, new_l_idx, center=False)
            self._emit_fresh_mutation(f"Duplicate Line (P{p_idx + 1} L{l_idx + 1})")

    def _move_selected_line(self, delta: int) -> None:
        if not self.project:
            return
        p_idx, l_idx = self.canvas.page_idx, self.canvas.line_idx
        moved = self.project.move_line(p_idx, l_idx, delta)
        if moved is None:
            return
        new_p, new_l = moved
        self._rebuild_tree(preserve_view=True, target_page=new_p, target_line=new_l)
        self.canvas.select_whole_line(new_p, new_l, center=False)
        direction = "Up" if delta < 0 else "Down"
        self._emit_fresh_mutation(f"Move Line {direction} (P{new_p + 1} L{new_l + 1})")

    def _previous_timed_line(self, p_idx: int, l_idx: int) -> Optional[Line]:
        if not self.project or not (0 <= p_idx < len(self.project.pages)):
            return None
        for cur_p in range(p_idx, -1, -1):
            lines = self.project.pages[cur_p].lines
            start_l = (l_idx - 1) if cur_p == p_idx else (len(lines) - 1)
            for cur_l in range(start_l, -1, -1):
                ln = lines[cur_l]
                if not ln.is_spacer and ln.syllables:
                    return ln
        return None

    def _shift_lines_to_start_cs(
        self,
        coords: List[Tuple[int, int]],
        target_cs: int,
        label: str,
        *,
        select_page: Optional[int] = None,
    ) -> bool:
        if not self.project or not coords:
            return False
        seen: Set[Tuple[int, int]] = set()
        valid: List[Tuple[int, int, Line]] = []
        for p_i, l_i in sorted(coords):
            if (p_i, l_i) in seen:
                continue
            seen.add((p_i, l_i))
            ln = self.canvas.get_line(p_i, l_i)
            if ln is not None and not ln.is_spacer and ln.syllables:
                valid.append((p_i, l_i, ln))
        if not valid:
            return False
        target = max(0, int(round(target_cs)))
        min_start = min(ln.first_syl_start for _, _, ln in valid)
        delta = target - min_start
        if delta != 0:
            for p_i, l_i, ln in valid:
                ln.shift(delta)
                self._update_tree_line(p_i, l_i)
        self.canvas.invalidate_layout_cache()
        if select_page is not None:
            self.canvas.select_whole_page(select_page, center=False)
        elif len(valid) == 1:
            self.canvas.select_whole_line(valid[0][0], valid[0][1], center=False)
        else:
            self.canvas.select_lines(
                [(p_i, l_i) for p_i, l_i, _ in valid],
                primary=(valid[0][0], valid[0][1]),
                center=False,
            )
        self._ensure_cs_visible(float(target))
        self.canvas.update()
        if delta != 0:
            self.project_mutated.emit(label)
            return True
        return False

    def _move_line_to_playhead(self, p_idx: int, l_idx: int) -> None:
        self._shift_lines_to_start_cs(
            [(p_idx, l_idx)],
            int(round(self.canvas.playhead_cs)),
            f"Move Line to Playhead (P{p_idx + 1} L{l_idx + 1})",
        )

    def _move_lines_to_playhead(self, coords: List[Tuple[int, int]]) -> None:
        timed_cnt = sum(
            1
            for p_i, l_i in set(coords)
            if (ln := self.canvas.get_line(p_i, l_i)) is not None and not ln.is_spacer and ln.syllables
        )
        if timed_cnt == 0:
            return
        self._shift_lines_to_start_cs(
            coords,
            int(round(self.canvas.playhead_cs)),
            f"Move {timed_cnt} Lines to Playhead",
        )

    def _move_page_to_playhead(self, p_idx: int) -> None:
        if not self.project or not (0 <= p_idx < len(self.project.pages)):
            return
        coords = [(p_idx, l_i) for l_i in range(len(self.project.pages[p_idx].lines))]
        self._shift_lines_to_start_cs(
            coords,
            int(round(self.canvas.playhead_cs)),
            f"Move Page {p_idx + 1} to Playhead",
            select_page=p_idx,
        )

    def _snap_line_after_previous(self, p_idx: int, l_idx: int) -> None:
        prev_ln = self._previous_timed_line(p_idx, l_idx)
        if prev_ln is None:
            return
        self._shift_lines_to_start_cs(
            [(p_idx, l_idx)],
            prev_ln.last_syl_end,
            f"Move Line After Previous (P{p_idx + 1} L{l_idx + 1})",
        )

    def _snap_lines_after_previous(self, coords: List[Tuple[int, int]]) -> None:
        sorted_coords = sorted(set(coords))
        timed_coords = [
            (p_i, l_i)
            for p_i, l_i in sorted_coords
            if (ln := self.canvas.get_line(p_i, l_i)) is not None and not ln.is_spacer and ln.syllables
        ]
        if not timed_coords:
            return
        prev_ln = self._previous_timed_line(*timed_coords[0])
        if prev_ln is None:
            return
        self._shift_lines_to_start_cs(
            sorted_coords,
            prev_ln.last_syl_end,
            f"Move {len(timed_coords)} Lines After Previous",
        )

    def _duplicate_selected_page(self) -> None:
        self._duplicate_page_idx(self.canvas.page_idx)

    def _duplicate_page_idx(self, p_idx: int) -> None:
        if not self.project or not (0 <= p_idx < len(self.project.pages)):
            return
        self.project.duplicate_page(page_number=p_idx + 1, in_place=True)
        new_p_idx = p_idx + 1
        self._rebuild_tree(preserve_view=True, target_page=new_p_idx, target_line=0)
        self.canvas.select_whole_page(new_p_idx, center=False)
        self._emit_fresh_mutation(f"Duplicate Page {p_idx + 1} (in place)")

    def _insert_blank_line_at(self, p_idx: int, insert_idx: int) -> None:
        if not self.project or not self.project.pages:
            return
        if self.project.add_blank_line(p_idx, insert_idx):
            self.canvas.select_single(p_idx, insert_idx, 0)
            self._rebuild_tree(preserve_view=True, target_page=p_idx, target_line=insert_idx)
            self._sync_style_combo()
            self.canvas.update()
            self._emit_fresh_mutation(f"Add Blank Spacer Line (P{p_idx + 1} L{insert_idx + 1})")

    def _add_blank_line_before(self) -> None:
        if not self.project or not self.project.pages:
            return
        self._insert_blank_line_at(self.canvas.page_idx, self.canvas.line_idx)

    def _add_line(self) -> None:
        if not self.project or not self.project.pages:
            return
        dlg = AddLineDialog(self.canvas.playhead_cs, self, header=self.project.header)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        p_idx, l_idx = self.canvas.page_idx, self.canvas.line_idx
        insert_idx = l_idx if dlg.insert_before else l_idx + 1

        if dlg.is_blank_spacer:
            self._insert_blank_line_at(p_idx, insert_idx)
            return

        syls = dlg.syllables
        if not syls:
            return
        start_cs = int(round(self.canvas.playhead_cs)) if dlg.use_playhead else None
        if self.project.add_line(
            p_idx,
            insert_idx - 1,
            syls,
            start_cs=start_cs,
            duration_cs=dlg.duration_cs,
            style=dlg.style_letter,
        ):
            self._rebuild_tree(preserve_view=True, target_page=p_idx, target_line=insert_idx)
            self.canvas.select_whole_line(p_idx, insert_idx, center=False)
            self._emit_fresh_mutation(f"Add Line (P{p_idx + 1} L{insert_idx + 1})")

    def _delete_line(self) -> None:
        if not self.project:
            return
        p_idx, l_idx = self.canvas.page_idx, self.canvas.line_idx
        if self.project.delete_line(p_idx, l_idx):
            new_p = min(p_idx, max(0, len(self.project.pages) - 1))
            new_l = min(l_idx, max(0, len(self.project.pages[new_p].lines) - 1))
            self._rebuild_tree(preserve_view=True, target_page=new_p, target_line=new_l)
            self.canvas.update()
            self._emit_fresh_mutation(f"Delete Line (P{p_idx + 1} L{l_idx + 1})")

    def _add_page(self) -> None:
        if not self.project:
            return
        dlg = AddPageDialog(self.canvas.playhead_cs, self, header=self.project.header)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        p_idx = self.canvas.page_idx
        start_cs = int(round(self.canvas.playhead_cs)) if dlg.use_playhead else None
        self.project.add_page(
            p_idx,
            dlg.lines_syllables,
            start_cs=start_cs,
            duration_cs=dlg.duration_cs,
            style=dlg.style_letter,
        )
        new_p = min(p_idx + 1, len(self.project.pages) - 1)
        self._rebuild_tree(preserve_view=True, target_page=new_p, target_line=0)
        self.canvas.select_whole_page(new_p, center=True)
        self._emit_fresh_mutation(f"Add Page {new_p + 1}")

    def _split_page(self) -> None:
        if not self.project:
            return
        p_idx, l_idx = self.canvas.page_idx, self.canvas.line_idx
        if self.project.split_page(p_idx, l_idx):
            self._rebuild_tree(preserve_view=True, target_page=p_idx + 1, target_line=0)
            self.canvas.update()
            self._emit_fresh_mutation(f"Split Page {p_idx + 1}")

    def _join_page(self) -> None:
        if not self.project:
            return
        p_idx = self.canvas.page_idx
        if self.project.join_pages(p_idx):
            self._rebuild_tree(preserve_view=True, target_page=p_idx, target_line=0)
            self.canvas.update()
            self._emit_fresh_mutation(f"Join Page {p_idx + 1} & {p_idx + 2}")

    def _delete_page(self) -> None:
        if not self.project:
            return
        p_idx = self.canvas.page_idx
        if self.project.delete_page(p_idx):
            new_p = min(p_idx, max(0, len(self.project.pages) - 1))
            self._rebuild_tree(preserve_view=True, target_page=new_p, target_line=0)
            self.canvas.update()
            self._emit_fresh_mutation(f"Delete Page {p_idx + 1}")

    def _reset_page_displays(self, p_idx: int) -> None:
        if not self.project:
            return
        self.project.optimize_windows(page_indices=[p_idx])
        self.canvas.update()
        self.project_mutated.emit(f"Reset Page {p_idx + 1} Display Windows")

    def _split_line(self) -> None:
        if not self.project:
            return
        p_idx, l_idx, s_idx = self.canvas.page_idx, self.canvas.line_idx, self.canvas.selected_syl
        if self.project.split_line(p_idx, l_idx, s_idx):
            self.project.reset_windows(page_indices=[p_idx])
            self._rebuild_tree(preserve_view=True, target_page=p_idx, target_line=l_idx)
            self.canvas.update()
            self._emit_fresh_mutation(f"Split Line (P{p_idx + 1} L{l_idx + 1})")

    def _join_line(self) -> None:
        if not self.project:
            return
        p_idx, l_idx = self.canvas.page_idx, self.canvas.line_idx
        if self.project.join_lines(p_idx, l_idx):
            self.project.reset_windows()
            self._rebuild_tree(preserve_view=True, target_page=p_idx, target_line=l_idx)
            self.canvas.update()
            self._emit_fresh_mutation(f"Join Line (P{p_idx + 1} L{l_idx + 1})")

    def _reset_displays(self) -> None:
        if not self.project:
            return
        self.project.optimize_windows()
        self.canvas.update()
        self.project_mutated.emit("Reset All Display Windows (with ➣➣➣ Optimization)")

    def _play_current_line(self) -> None:
        line = self.canvas.current_line()
        if line and not line.is_spacer and line.syllables:
            self.play_line_requested.emit(max(0, line.first_syl_start - 15), line.last_syl_end)

    def _current_syllable(self) -> Optional[Tuple[int, int, int, Line, Syllable]]:
        line = self.canvas.current_line()
        if not line or line.is_spacer or not line.syllables:
            return None
        s_idx = self.canvas.selected_syl
        if not (0 <= s_idx < len(line.syllables)):
            s_idx = 0
        return (self.canvas.page_idx, self.canvas.line_idx, s_idx, line, line.syllables[s_idx])

    def play_current_word(self) -> None:
        cur = self._current_syllable()
        if cur is None:
            return
        _, _, _, _, syl = cur
        self.play_word_requested.emit(max(0, syl.start), max(syl.start + 1, syl.end))
        if self._word_adjust_active:
            self.canvas.setFocus()

    @property
    def is_word_adjust_mode(self) -> bool:
        return self._word_adjust_active

    def _build_word_adjust_bar(self, parent: QWidget) -> QFrame:
        bar = QFrame(parent)
        bar.setObjectName("wordAdjustBar")
        bar.setStyleSheet(
            "QFrame#wordAdjustBar { background-color: #252218; border: 1px solid #d97706; border-radius: 4px; }"
            "QLabel { color: #e2e8f0; font-size: 11px; }"
            "QPushButton { padding: 2px 6px; font-size: 11px; }"
        )
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(6)

        self._wa_title_lbl = QLabel("Word Adjust", bar)
        self._wa_title_lbl.setStyleSheet("color: #fbbf24; font-weight: bold; font-size: 11px;")
        layout.addWidget(self._wa_title_lbl)

        btn_prev_w = QPushButton("◀ Prev", bar)
        btn_prev_w.setToolTip("Focus previous word/syllable")
        btn_prev_w.clicked.connect(lambda: self._step_word_adjust_target(-1))
        layout.addWidget(btn_prev_w)

        btn_next_w = QPushButton("Next ▶", bar)
        btn_next_w.setToolTip("Focus next word/syllable")
        btn_next_w.clicked.connect(lambda: self._step_word_adjust_target(1))
        layout.addWidget(btn_next_w)

        def _sep() -> QFrame:
            f = QFrame(bar)
            f.setFrameShape(QFrame.Shape.VLine)
            f.setStyleSheet("color: #4b4532;")
            return f

        layout.addWidget(_sep())

        # Left border (Start) mouse & Q/W controls
        lbl_l = QLabel("Start (Q/W):", bar)
        lbl_l.setStyleSheet("color: #38bdf8; font-weight: bold;")
        layout.addWidget(lbl_l)

        for txt, delta in [("−5", -5), ("−1", -1), ("+1", 1), ("+5", 5)]:
            b = QPushButton(txt, bar)
            b.setFixedWidth(30)
            b.setToolTip(f"Nudge left border by {delta:+d} cs (Q/W, Shift = ±5 cs)")
            b.clicked.connect(lambda _chk=False, d=delta: self._nudge_current_word("left", d))
            layout.addWidget(b)

        self._wa_start_lbl = QLabel("0 cs", bar)
        self._wa_start_lbl.setStyleSheet("font-family: Consolas; color: #7dd3fc; min-width: 52px;")
        layout.addWidget(self._wa_start_lbl)

        layout.addWidget(_sep())

        btn_play_w = QPushButton("▶ Play Word", bar)
        btn_play_w.setStyleSheet("background-color: #2563eb; color: white; font-weight: bold; padding: 2px 10px;")
        btn_play_w.setToolTip("Play selected word (Space)")
        btn_play_w.clicked.connect(self.play_current_word)
        layout.addWidget(btn_play_w)

        self._wa_dur_lbl = QLabel("0 cs", bar)
        self._wa_dur_lbl.setStyleSheet("font-family: Consolas; color: #cbd5e1;")
        layout.addWidget(self._wa_dur_lbl)

        layout.addWidget(_sep())

        # Right border (End) mouse & Left/Right Arrow controls
        lbl_r = QLabel("End (←/→):", bar)
        lbl_r.setStyleSheet("color: #fbbf24; font-weight: bold;")
        layout.addWidget(lbl_r)

        self._wa_end_lbl = QLabel("0 cs", bar)
        self._wa_end_lbl.setStyleSheet("font-family: Consolas; color: #fde68a; min-width: 52px;")
        layout.addWidget(self._wa_end_lbl)

        for txt, delta in [("−5", -5), ("−1", -1), ("+1", 1), ("+5", 5)]:
            b = QPushButton(txt, bar)
            b.setFixedWidth(30)
            b.setToolTip(f"Nudge right border by {delta:+d} cs (←/→, Shift = ±5 cs)")
            b.clicked.connect(lambda _chk=False, d=delta: self._nudge_current_word("right", d))
            layout.addWidget(b)

        layout.addStretch()

        hint = QLabel("Shift = ±5 cs", bar)
        hint.setStyleSheet("color: #94a3b8; font-size: 10px;")
        layout.addWidget(hint)

        btn_done = QPushButton("✓ Done (Enter / Esc)", bar)
        btn_done.setStyleSheet("background-color: #b45309; color: white; font-weight: bold; padding: 2px 10px;")
        btn_done.setToolTip("Exit Word Adjust Mode and restore previous zoom")
        btn_done.clicked.connect(self.exit_word_adjust_mode)
        layout.addWidget(btn_done)

        for btn in bar.findChildren(QPushButton):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        return bar

    def _on_word_adjust_btn_toggled(self, checked: bool) -> None:
        if checked:
            self.enter_word_adjust_mode()
        else:
            self.exit_word_adjust_mode()

    def _on_canvas_syllable_selected(self, _s_idx: int) -> None:
        if self._word_adjust_active:
            self._refresh_word_adjust_bar()

    def _focus_word_in_viewport(self, syl: Syllable) -> None:
        dur = max(10, syl.end - syl.start)
        canvas_w = max(320, self.canvas.width())
        target_px = (canvas_w * 0.36) / dur
        self.canvas.px_per_cs = max(4.5, min(MAX_WIPING_PX_PER_CS, target_px))
        self.canvas.center_on_cs((syl.start + syl.end) * 0.5)

    def _refresh_word_adjust_bar(self) -> None:
        if not self._word_adjust_active:
            return
        cur = self._current_syllable()
        if cur is None:
            return
        p_idx, l_idx, s_idx, _, syl = cur
        txt = syl.text.strip() or "␣"
        self._wa_title_lbl.setText(f"Word Adjust: \"{txt}\" (P{p_idx + 1} L{l_idx + 1} #{s_idx + 1})")
        self._wa_start_lbl.setText(f"{syl.start} cs")
        self._wa_end_lbl.setText(f"{syl.end} cs")
        self._wa_dur_lbl.setText(f"({syl.duration} cs)")

    def enter_word_adjust_mode(self) -> None:
        cur = self._current_syllable()
        if cur is None:
            self._word_adjust_btn.blockSignals(True)
            self._word_adjust_btn.setChecked(False)
            self._word_adjust_btn.blockSignals(False)
            return
        p_idx, l_idx, s_idx, _, syl = cur
        if not self._word_adjust_active:
            self._saved_px_per_cs = self.canvas.px_per_cs
            self._saved_scroll_x_cs = self.canvas.scroll_x_cs
        self._word_adjust_active = True
        self.canvas.word_adjust_mode = True
        self.canvas.select_single(p_idx, l_idx, s_idx)
        self._focus_word_in_viewport(syl)
        self._word_adjust_bar.setVisible(True)
        self._word_adjust_btn.blockSignals(True)
        self._word_adjust_btn.setChecked(True)
        self._word_adjust_btn.setStyleSheet("background-color: #d97706; color: white; font-weight: bold;")
        self._word_adjust_btn.blockSignals(False)
        self._refresh_word_adjust_bar()
        self.canvas.setFocus()
        self.canvas.update()
        self.word_adjust_mode_changed.emit(True)

    def exit_word_adjust_mode(self, restore_view: bool = True) -> None:
        if not self._word_adjust_active:
            self._word_adjust_btn.blockSignals(True)
            self._word_adjust_btn.setChecked(False)
            self._word_adjust_btn.setStyleSheet("")
            self._word_adjust_btn.blockSignals(False)
            return
        self._word_adjust_active = False
        self.canvas.word_adjust_mode = False
        self._word_adjust_bar.setVisible(False)
        self._word_adjust_btn.blockSignals(True)
        self._word_adjust_btn.setChecked(False)
        self._word_adjust_btn.setStyleSheet("")
        self._word_adjust_btn.blockSignals(False)
        if restore_view:
            self.canvas.px_per_cs = self._saved_px_per_cs
            self.canvas.set_scroll_x_cs(self._saved_scroll_x_cs)
        self.canvas.update()
        self.word_adjust_mode_changed.emit(False)

    def toggle_word_adjust_mode(self) -> None:
        if self._word_adjust_active:
            self.exit_word_adjust_mode()
        else:
            self.enter_word_adjust_mode()

    def _step_word_adjust_target(self, direction: int) -> None:
        if not self.project:
            return
        flat = self.canvas._flat_syllable_coords()
        if not flat:
            return
        cur = (self.canvas.page_idx, self.canvas.line_idx, self.canvas.selected_syl)
        idx = flat.index(cur) if cur in flat else 0
        nxt_idx = max(0, min(len(flat) - 1, idx + direction))
        p_idx, l_idx, s_idx = flat[nxt_idx]
        self.set_selection(p_idx, l_idx, center=False)
        self.canvas.select_single(p_idx, l_idx, s_idx)
        self.selection_changed.emit(p_idx, l_idx)
        line = self.canvas.get_line(p_idx, l_idx)
        if line and 0 <= s_idx < len(line.syllables):
            self._focus_word_in_viewport(line.syllables[s_idx])
        self._refresh_word_adjust_bar()
        self.canvas.setFocus()

    def _open_project_settings(self) -> None:
        if not self.project:
            return
        orig_header = deepcopy(self.project.header)
        orig_margins = orig_header.margins

        def _on_live_margins(new_m: Tuple[int, int, int, int]) -> None:
            if not self.project:
                return
            self.project.header.set_margins(*new_m)
            self.margins_preview_changed.emit()

        def _on_live_header(live_hdr: KbpHeader) -> None:
            if not self.project:
                return
            self.project.header = deepcopy(live_hdr)
            self.margins_preview_changed.emit()

        style_line_counts: Dict[str, int] = {}
        for pg in self.project.pages:
            for ln in pg.lines:
                if ln.is_spacer or not ln.style:
                    continue
                st_u = ln.style.strip().upper()
                style_line_counts[st_u] = style_line_counts.get(st_u, 0) + 1

        dlg = ProjectSettingsDialog(
            orig_header,
            parent=self,
            on_live_margins_changed=_on_live_margins,
            duet_mode=bool(self.project.duet_mode),
            used_styles=style_line_counts.keys(),
            style_line_counts=style_line_counts,
            on_live_header_changed=_on_live_header,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.project.header = deepcopy(orig_header)
            new_m = dlg.margins()
            margins_changed = new_m != orig_margins
            if margins_changed:
                self.project.header.set_margins(*new_m)

            removed, reassigned_count = self.project.remove_styles(dlg.removed_styles())
            renamed = self.project.header.set_style_names(dlg.style_names(), create_if_missing=True)
            appearance_changed = dlg.apply_appearance_to(self.project.header)

            any_style_change = bool(removed or renamed or appearance_changed)
            rebuilt_tree = False
            if margins_changed or any_style_change:
                if margins_changed or reassigned_count > 0 or appearance_changed:
                    self._rebuild_tree(preserve_view=True)
                    self.canvas.invalidate_layout_cache()
                    rebuilt_tree = True
                self._refresh_style_combo_items()
                self.canvas.update()
                self.margins_preview_changed.emit()
            else:
                self.margins_preview_changed.emit()

            emit_fn = self._emit_fresh_mutation if rebuilt_tree else self.project_mutated.emit
            if margins_changed and any_style_change:
                emit_fn("Update Project Settings (Margins, Styles)")
            elif margins_changed:
                emit_fn(
                    f"Update Margins (Top {new_m[2]}, Spacing {new_m[3]})"
                )
            elif (renamed and removed) or ((renamed or removed) and appearance_changed):
                emit_fn("Update Project Settings (Styles)")
            elif removed:
                if len(removed) == 1:
                    lbl = f"Remove Style [{removed[0]}]"
                else:
                    lbl = f"Remove Styles ({', '.join(f'[{lt}]' for lt in removed)})"
                emit_fn(lbl)
            elif renamed:
                if len(renamed) == 1:
                    lbl = f"Rename Style [{renamed[0]}]"
                else:
                    lbl = f"Rename Styles ({', '.join(f'[{lt}]' for lt in renamed)})"
                emit_fn(lbl)
            elif appearance_changed:
                emit_fn("Update Style Appearance")
        else:
            self.project.header = orig_header
            self.margins_preview_changed.emit()

    def _nudge_current_word(self, edge: str, delta_cs: int) -> None:
        if self._word_adjust_active:
            cur = self._current_syllable()
            if cur is None:
                return
            p_idx, l_idx, s_idx, line, syl = cur
        else:
            if not self.canvas.has_single_syllable_selected():
                return
            p_idx, l_idx, s_idx = next(iter(self.canvas.selected_syls))
            line = self.canvas.get_line(p_idx, l_idx)
            if line is None or line.is_spacer or not (0 <= s_idx < len(line.syllables)):
                return
            syl = line.syllables[s_idx]
        old_val = syl.start if edge == "left" else syl.end
        if line.nudge_syllable_border(s_idx, edge, delta_cs, sticky=self.canvas.sticky_borders):
            actual_delta = (syl.start - old_val) if edge == "left" else (syl.end - old_val)
            self._mark_sticky_key_acted()
            self.canvas.invalidate_layout_cache()
            self.canvas.update()
            self._refresh_word_adjust_bar()
            edge_lbl = "Start" if edge == "left" else "End"
            txt = syl.text.strip() or "␣"
            coalesce_key = f"nudge:{p_idx}:{l_idx}:{s_idx}:{edge}"
            self._pending_nudge_coalesce = (
                coalesce_key,
                txt,
                edge_lbl,
                p_idx,
                l_idx,
                actual_delta,
            )
            try:
                self.project_mutated.emit(
                    f"Nudge '{txt}' {edge_lbl} ({actual_delta:+d} cs) (P{p_idx + 1} L{l_idx + 1})"
                )
            finally:
                self._pending_nudge_coalesce = None
            if self._word_adjust_active:
                self.canvas.setFocus()

    def hideEvent(self, event) -> None:
        self._cancel_sticky_key_hold()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:
        self._cancel_sticky_key_hold()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        super().closeEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._handle_sticky_key_press(event):
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.toggle_word_adjust_mode()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self._word_adjust_active:
            self.exit_word_adjust_mode()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if self._handle_sticky_key_release(event):
            return
        super().keyReleaseEvent(event)
