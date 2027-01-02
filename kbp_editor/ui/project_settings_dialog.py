from __future__ import annotations

from copy import deepcopy
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

from PySide6.QtCore import QRectF, QRegularExpression, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
    QRegularExpressionValidator,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFontComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..ass_style_recall import sync_kbp_header_into_snapshot
from ..model import (
    DEFAULT_KBP_MARGINS,
    DEFAULT_KBP_STYLE_NAMES,
    DUET_KBP_STYLE_NAMES,
    MAX_KBP_STYLES,
    KbpHeader,
    KbpStyle,
    kbs12_to_rgb,
    next_available_style_up,
    rgb_to_12bit_hex,
    rgb_to_12bit_tuple,
    rgb_to_hex24,
    sanitize_style_name,
    style_index_to_letter,
    style_letter_to_index,
)
from ..themes import (
    ProjectTheme,
    ThemeStore,
    apply_theme_to_header,
    theme_from_header,
)
from .common import (
    FALLBACK_PREVIEW_WIPES,
    make_video_font,
    max_lines_per_page_16_9,
    style_palette,
    video_ass_outline,
)


_KBS_SWATCH_CODES: Tuple[str, ...] = (
    "000", "444", "888", "CCC", "FFF", "055", "036", "005",
    "F00", "E70", "FC0", "FF0", "0C0", "0DD", "38F", "B4F",
    "F33", "940", "611", "137", "077", "F3F", "818", "303",
    "FCC", "CEF", "ECF", "FCF", "CFF", "CFC", "FFC", "F9C",
)


def _qcolor(rgb: Tuple[int, int, int]) -> QColor:
    return QColor(int(rgb[0]), int(rgb[1]), int(rgb[2]))


class KbsColorPickerDialog(QDialog):
    """KBS-safe 12-bit RGB (0–15 per channel) color picker with swatches and snap-to-KBS wheel."""

    def __init__(
        self,
        initial_rgb: Tuple[int, int, int],
        title: str = "Select KBS Color (12-bit)",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(360)

        r4, g4, b4 = rgb_to_12bit_tuple(initial_rgb)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Preview header
        prev_row = QHBoxLayout()
        self._preview_swatch = QFrame(self)
        self._preview_swatch.setFixedSize(56, 36)
        prev_row.addWidget(self._preview_swatch)
        self._hex_lbl = QLabel("", self)
        self._hex_lbl.setStyleSheet("font-size: 12px; font-weight: bold; color: #f1f5f9;")
        prev_row.addWidget(self._hex_lbl, 1)
        wheel_btn = QPushButton("Color Wheel (Snaps to KBS)…", self)
        wheel_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        wheel_btn.clicked.connect(self._open_wheel)
        prev_row.addWidget(wheel_btn)
        root.addLayout(prev_row)

        # Sliders + Spinboxes (0..15)
        sliders_grid = QGridLayout()
        sliders_grid.setHorizontalSpacing(8)
        sliders_grid.setVerticalSpacing(6)
        self._sliders: List[QSlider] = []
        self._spins: List[QSpinBox] = []
        for idx, (ch_name, ch_val) in enumerate((("R", r4), ("G", g4), ("B", b4))):
            lbl = QLabel(f"{ch_name} (0–15):", self)
            slider = QSlider(Qt.Orientation.Horizontal, self)
            slider.setRange(0, 15)
            slider.setValue(ch_val)
            spin = QSpinBox(self)
            spin.setRange(0, 15)
            spin.setValue(ch_val)
            spin.setFixedWidth(54)

            slider.valueChanged.connect(spin.setValue)
            spin.valueChanged.connect(slider.setValue)
            spin.valueChanged.connect(lambda _v: self._update_preview())

            sliders_grid.addWidget(lbl, idx, 0)
            sliders_grid.addWidget(slider, idx, 1)
            sliders_grid.addWidget(spin, idx, 2)
            self._sliders.append(slider)
            self._spins.append(spin)
        sliders_grid.setColumnStretch(1, 1)
        root.addLayout(sliders_grid)

        # Preset KBS-safe swatch grid
        sw_lbl = QLabel("Quick KBS-Safe Swatches:", self)
        sw_lbl.setStyleSheet("font-size: 11px; color: #94a3b8;")
        root.addWidget(sw_lbl)

        sw_grid = QGridLayout()
        sw_grid.setSpacing(4)
        for i, code in enumerate(_KBS_SWATCH_CODES):
            rgb = kbs12_to_rgb(int(code[0], 16), int(code[1], 16), int(code[2], 16))
            btn = QPushButton("", self)
            btn.setFixedSize(34, 22)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setToolTip(f"KBS #{code}  ({rgb_to_hex24(rgb)})")
            btn.setStyleSheet(
                f"QPushButton {{ background-color: rgb({rgb[0]}, {rgb[1]}, {rgb[2]}); "
                f"border: 1px solid #475569; border-radius: 3px; }}"
                f"QPushButton:hover {{ border: 2px solid #f8fafc; }}"
            )
            btn.clicked.connect(lambda _chk=False, c=rgb: self._set_from_rgb(c))
            sw_grid.addWidget(btn, i // 8, i % 8)
        root.addLayout(sw_grid)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._update_preview()

    def _set_from_rgb(self, rgb: Tuple[int, int, int]) -> None:
        r4, g4, b4 = rgb_to_12bit_tuple(rgb)
        for spin, val in zip(self._spins, (r4, g4, b4)):
            spin.blockSignals(True)
            spin.setValue(val)
            spin.blockSignals(False)
        for slider, val in zip(self._sliders, (r4, g4, b4)):
            slider.blockSignals(True)
            slider.setValue(val)
            slider.blockSignals(False)
        self._update_preview()

    def _open_wheel(self) -> None:
        cur = self.selected_rgb()
        chosen = QColorDialog.getColor(_qcolor(cur), self, "Pick Color (Snaps to Nearest KBS 12-bit)")
        if chosen.isValid():
            self._set_from_rgb((chosen.red(), chosen.green(), chosen.blue()))

    def _update_preview(self) -> None:
        r4, g4, b4 = self.selected_12bit()
        rgb = kbs12_to_rgb(r4, g4, b4)
        self._preview_swatch.setStyleSheet(
            f"background-color: rgb({rgb[0]}, {rgb[1]}, {rgb[2]}); border: 1px solid #94a3b8; border-radius: 4px;"
        )
        self._hex_lbl.setText(
            f"KBS ({r4}, {g4}, {b4})  •  #{rgb_to_12bit_hex(rgb)}  ({rgb_to_hex24(rgb)})"
        )

    def selected_12bit(self) -> Tuple[int, int, int]:
        return (int(self._spins[0].value()), int(self._spins[1].value()), int(self._spins[2].value()))

    def selected_rgb(self) -> Tuple[int, int, int]:
        return kbs12_to_rgb(*self.selected_12bit())


class _DualColorSwatchButton(QPushButton):
    """Compact dual color square button showing Base (left) and Highlight (right) with outlines."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__("", parent)
        self.setFixedSize(46, 22)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._base_rgb: Tuple[int, int, int] = (255, 255, 255)
        self._base_out_rgb: Tuple[int, int, int] = (0, 0, 0)
        self._wipe_rgb: Tuple[int, int, int] = (238, 119, 0)
        self._wipe_out_rgb: Tuple[int, int, int] = (153, 68, 0)
        self._defined: bool = True

    def set_colors(
        self,
        base_rgb: Tuple[int, int, int],
        base_out_rgb: Tuple[int, int, int],
        wipe_rgb: Tuple[int, int, int],
        wipe_out_rgb: Tuple[int, int, int],
        *,
        defined: bool = True,
    ) -> None:
        self._base_rgb = base_rgb
        self._base_out_rgb = base_out_rgb
        self._wipe_rgb = wipe_rgb
        self._wipe_out_rgb = wipe_out_rgb
        self._defined = bool(defined)
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(46, 22)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1.0, 1.0, float(self.width() - 2), float(self.height() - 2))
        painter.setPen(QPen(QColor(82, 92, 112) if self.underMouse() else QColor(50, 56, 70), 1.0))
        painter.setBrush(QColor(22, 26, 34))
        painter.drawRoundedRect(rect, 4.0, 4.0)

        half_w = (rect.width() - 6.0) / 2.0
        left_r = QRectF(rect.left() + 2.5, rect.top() + 2.5, half_w, rect.height() - 5.0)
        right_r = QRectF(left_r.right() + 2.0, rect.top() + 2.5, half_w, rect.height() - 5.0)

        pen_style = Qt.PenStyle.SolidLine if self._defined else Qt.PenStyle.DashLine
        painter.setPen(QPen(_qcolor(self._base_out_rgb), 1.5, pen_style))
        painter.setBrush(_qcolor(self._base_rgb))
        painter.drawRoundedRect(left_r, 2.0, 2.0)

        painter.setPen(QPen(_qcolor(self._wipe_out_rgb), 1.5, pen_style))
        painter.setBrush(_qcolor(self._wipe_rgb))
        painter.drawRoundedRect(right_r, 2.0, 2.0)


class _StyleSampleBanner(QWidget):
    """Live miniature lyric preview splitting Highlight (left) and Base (right) over Background."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(78)
        self._bg_rgb: Tuple[int, int, int] = (0, 85, 85)
        self._style = KbpStyle(index=0, name="Default")
        self._text_rgb: Tuple[int, int, int] = (255, 255, 255)
        self._outline_rgb: Tuple[int, int, int] = (0, 0, 0)
        self._wipe_rgb: Tuple[int, int, int] = (238, 119, 0)
        self._wipe_outline_rgb: Tuple[int, int, int] = (153, 68, 0)
        self._letter_spacing_1080: float = 0.0

    def set_state(
        self,
        bg_rgb: Tuple[int, int, int],
        style: KbpStyle,
        text_rgb: Tuple[int, int, int],
        outline_rgb: Tuple[int, int, int],
        wipe_rgb: Tuple[int, int, int],
        wipe_outline_rgb: Tuple[int, int, int],
        letter_spacing_1080: float = 0.0,
    ) -> None:
        self._bg_rgb = bg_rgb
        self._style = deepcopy(style)
        self._text_rgb = text_rgb
        self._outline_rgb = outline_rgb
        self._wipe_rgb = wipe_rgb
        self._wipe_outline_rgb = wipe_outline_rgb
        self._letter_spacing_1080 = float(letter_spacing_1080)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        painter.fillRect(self.rect(), _qcolor(self._bg_rgb))
        painter.setPen(QPen(QColor(60, 68, 84), 1.0))
        painter.drawRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0))

        sample = "Sample Lyric"
        if self._style.uppercase == "U":
            sample = sample.upper()

        scale = min(0.45, max(0.24, (h - 24.0) / 110.0))
        font = make_video_font(self._style, scale=scale, letter_spacing_1080=self._letter_spacing_1080)
        fm = QFontMetricsF(font)
        max_w = max(40.0, w - 32.0)
        adv = fm.horizontalAdvance(sample)
        if adv > max_w and adv > 0:
            font.setPixelSize(max(10, int(round(font.pixelSize() * (max_w / adv)))))
            fm = QFontMetricsF(font)
            adv = fm.horizontalAdvance(sample)

        x = (w - adv) * 0.5
        baseline_y = (h + fm.ascent() - fm.descent()) * 0.5 + 3.0
        path = QPainterPath()
        path.addText(x, baseline_y, font, sample)
        out_w = max(1.0, video_ass_outline(self._style) * scale)

        split_x = w * 0.5
        for clip_rect, fill_c, out_c in (
            (QRectF(0.0, 0.0, split_x, h), _qcolor(self._wipe_rgb), _qcolor(self._wipe_outline_rgb)),
            (QRectF(split_x, 0.0, w - split_x, h), _qcolor(self._text_rgb), _qcolor(self._outline_rgb)),
        ):
            painter.save()
            painter.setClipRect(clip_rect)
            painter.setPen(
                QPen(out_c, out_w * 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill_c)
            painter.drawPath(path)
            painter.restore()

        painter.setPen(QPen(QColor(255, 255, 255, 75), 1.0, Qt.PenStyle.DashLine))
        painter.drawLine(int(round(split_x)), 4, int(round(split_x)), int(h - 4))

        painter.setFont(QFont("Segoe UI", 8))
        painter.setPen(QColor(226, 232, 240, 210))
        painter.drawText(QRectF(6.0, 3.0, split_x - 10.0, 14.0), Qt.AlignmentFlag.AlignLeft, "Highlight (Wiped)")
        painter.drawText(QRectF(split_x + 4.0, 3.0, split_x - 10.0, 14.0), Qt.AlignmentFlag.AlignRight, "Base (Unwiped)")


class StyleEditorDialog(QDialog):
    """Per-style font and color editor opened by clicking a style letter, swatch, or font tag."""

    def __init__(
        self,
        letter: str,
        style: KbpStyle,
        header: KbpHeader,
        *,
        extended_palette: bool,
        parent: Optional[QWidget] = None,
        on_live_changed: Optional[
            Callable[
                [
                    str,
                    int,
                    str,
                    str,
                    Tuple[int, int, int],
                    Tuple[int, int, int],
                    Tuple[int, int, int],
                    Tuple[int, int, int],
                ],
                None,
            ]
        ] = None,
    ) -> None:
        super().__init__(parent)
        self._letter = letter.upper()
        self._header_ref = deepcopy(header)
        self._extended = bool(extended_palette)
        self._on_live_changed = on_live_changed
        self.apply_font_to_all_requested: bool = False

        self.setWindowTitle(f"Edit Style [{self._letter}] — {style.name or f'Style {self._letter}'}")
        self.setMinimumWidth(440)

        t_rgb, o_rgb, w_rgb, wo_rgb = header.effective_style_colors(self._letter)
        if self._letter not in header.styles:
            t_rgb, o_rgb, w_rgb, wo_rgb = header.effective_style_colors("A")
        self._text_rgb = t_rgb
        self._outline_rgb = o_rgb
        self._wipe_rgb = w_rgb
        self._wipe_outline_rgb = wo_rgb
        self._bg_rgb = header.effective_background_rgb()

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        self._banner = _StyleSampleBanner(self)
        root.addWidget(self._banner)

        # Font section
        font_box = QFrame(self)
        font_box.setObjectName("settingsSectionCard")
        font_box.setStyleSheet(
            "QFrame#settingsSectionCard { background-color: #1b2029; border: 1px solid #323846; border-radius: 6px; }"
        )
        font_layout = QVBoxLayout(font_box)
        font_layout.setContentsMargins(12, 10, 12, 10)
        font_layout.setSpacing(8)

        ft_hdr = QHBoxLayout()
        ft_title = QLabel("<b>Typeface &amp; Size</b>", font_box)
        ft_title.setStyleSheet("color: #f1f5f9; background: transparent; border: none;")
        ft_hdr.addWidget(ft_title)
        ft_hdr.addStretch(1)
        self._apply_all_btn = QPushButton("Apply Font to All Styles", font_box)
        self._apply_all_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._apply_all_btn.setToolTip("Copy this typeface, size, bold/italic, and caps setting to all styles")
        self._apply_all_btn.clicked.connect(self._mark_apply_all)
        ft_hdr.addWidget(self._apply_all_btn)
        font_layout.addLayout(ft_hdr)

        form = QFormLayout()
        form.setSpacing(6)
        self._font_combo = QFontComboBox(font_box)
        self._font_combo.setCurrentFont(QFont(style.font_name or "Arial"))
        self._size_spin = QSpinBox(font_box)
        self._size_spin.setRange(6, 72)
        self._size_spin.setValue(int(style.font_size))
        self._size_spin.setSuffix(" pt (CDG)")
        self._size_spin.setFixedWidth(110)

        flags_row = QHBoxLayout()
        flags_row.setSpacing(12)
        self._bold_cb = QCheckBox("Bold", font_box)
        self._bold_cb.setChecked(style.is_bold)
        self._italic_cb = QCheckBox("Italic", font_box)
        self._italic_cb.setChecked(style.is_italic)
        self._caps_cb = QCheckBox("ALL CAPS", font_box)
        self._caps_cb.setChecked(style.uppercase == "U")
        flags_row.addWidget(self._bold_cb)
        flags_row.addWidget(self._italic_cb)
        flags_row.addWidget(self._caps_cb)
        flags_row.addStretch(1)

        form.addRow("Font:", self._font_combo)
        form.addRow("Size:", self._size_spin)
        form.addRow("Style:", flags_row)
        font_layout.addLayout(form)

        self._fit_lbl = QLabel("", font_box)
        self._fit_lbl.setStyleSheet("font-size: 11px; color: #86efac; background: transparent; border: none;")
        font_layout.addWidget(self._fit_lbl)
        root.addWidget(font_box)

        # Colors section
        color_box = QFrame(self)
        color_box.setObjectName("settingsSectionCard")
        color_box.setStyleSheet(
            "QFrame#settingsSectionCard { background-color: #1b2029; border: 1px solid #323846; border-radius: 6px; }"
        )
        c_layout = QVBoxLayout(color_box)
        c_layout.setContentsMargins(12, 10, 12, 10)
        c_layout.setSpacing(8)

        mode_txt = "24-bit Extended Palette" if self._extended else "KBS 12-bit Safe (0–15 per channel)"
        c_title = QLabel(f"<b>Colors</b> <span style='color:#94a3b8; font-weight:normal;'>({mode_txt})</span>", color_box)
        c_title.setStyleSheet("color: #f1f5f9; background: transparent; border: none;")
        c_layout.addWidget(c_title)

        c_grid = QGridLayout()
        c_grid.setHorizontalSpacing(10)
        c_grid.setVerticalSpacing(6)

        self._color_btns: Dict[str, QPushButton] = {}
        self._color_hex_lbls: Dict[str, QLabel] = {}
        roles = (
            ("text", "Base Color (Unwiped):"),
            ("wipe", "Highlight Color (Wiped):"),
            ("outline", "Base Outline:"),
            ("wipe_outline", "Highlight Outline:"),
        )
        for r_idx, (role_key, role_label) in enumerate(roles):
            lbl = QLabel(role_label, color_box)
            lbl.setStyleSheet("color: #cbd5e1; background: transparent; border: none;")
            btn = QPushButton("", color_box)
            btn.setFixedSize(48, 22)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if role_key == "wipe_outline":
                wo_tip = (
                    "Outline color shown after a syllable wipes when Outline Wipe is enabled "
                    "(via the 16:9 Preview Outline button or Finishing tab).\n"
                    "Tip: Match this to Base Outline to make a single style look like Outline Wipe is off, "
                    "or toggle Outline Wipe per style in ChromaLyric."
                )
                lbl.setToolTip(wo_tip)
                btn.setToolTip(wo_tip)
            btn.clicked.connect(lambda _chk=False, rk=role_key, rl=role_label: self._pick_role_color(rk, rl))
            hex_lbl = QLabel("", color_box)
            hex_lbl.setStyleSheet("font-family: Consolas; font-size: 11px; color: #94a3b8; background: transparent; border: none;")
            c_grid.addWidget(lbl, r_idx, 0)
            c_grid.addWidget(btn, r_idx, 1)
            c_grid.addWidget(hex_lbl, r_idx, 2)
            self._color_btns[role_key] = btn
            self._color_hex_lbls[role_key] = hex_lbl
        c_grid.setColumnStretch(2, 1)
        c_layout.addLayout(c_grid)
        root.addWidget(color_box)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._font_combo.currentFontChanged.connect(lambda _f: self._on_state_changed())
        self._size_spin.valueChanged.connect(lambda _v: self._on_state_changed())
        self._bold_cb.toggled.connect(lambda _b: self._on_state_changed())
        self._italic_cb.toggled.connect(lambda _b: self._on_state_changed())
        self._caps_cb.toggled.connect(lambda _b: self._on_state_changed())

        self._refresh_ui(notify=False)

    def _mark_apply_all(self) -> None:
        self.apply_font_to_all_requested = True
        self.accept()

    def font_name(self) -> str:
        return sanitize_style_name(self._font_combo.currentFont().family()) or "Arial"

    def font_size(self) -> int:
        return int(self._size_spin.value())

    def font_style(self) -> str:
        b = self._bold_cb.isChecked()
        i = self._italic_cb.isChecked()
        if b and i:
            return "BI"
        if b:
            return "B"
        if i:
            return "I"
        return "R"

    def uppercase(self) -> str:
        return "U" if self._caps_cb.isChecked() else "L"

    def text_rgb(self) -> Tuple[int, int, int]:
        return self._text_rgb

    def outline_rgb(self) -> Tuple[int, int, int]:
        return self._outline_rgb

    def wipe_rgb(self) -> Tuple[int, int, int]:
        return self._wipe_rgb

    def wipe_outline_rgb(self) -> Tuple[int, int, int]:
        return self._wipe_outline_rgb

    def _pick_role_color(self, role_key: str, role_label: str) -> None:
        cur_map = {
            "text": self._text_rgb,
            "outline": self._outline_rgb,
            "wipe": self._wipe_rgb,
            "wipe_outline": self._wipe_outline_rgb,
        }
        cur_rgb = cur_map[role_key]
        chosen_rgb: Optional[Tuple[int, int, int]] = None
        if self._extended:
            chosen = QColorDialog.getColor(_qcolor(cur_rgb), self, f"Select {role_label.rstrip(':')}")
            if chosen.isValid():
                chosen_rgb = (chosen.red(), chosen.green(), chosen.blue())
        else:
            dlg = KbsColorPickerDialog(cur_rgb, title=f"Select {role_label.rstrip(':')}", parent=self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                chosen_rgb = dlg.selected_rgb()
        if chosen_rgb is None:
            return
        if role_key == "text":
            self._text_rgb = chosen_rgb
        elif role_key == "outline":
            self._outline_rgb = chosen_rgb
        elif role_key == "wipe":
            self._wipe_rgb = chosen_rgb
        elif role_key == "wipe_outline":
            self._wipe_outline_rgb = chosen_rgb
        self._refresh_ui(notify=True)

    def _on_state_changed(self) -> None:
        self._refresh_ui(notify=True)

    def _refresh_ui(self, *, notify: bool) -> None:
        cur_map = {
            "text": self._text_rgb,
            "wipe": self._wipe_rgb,
            "outline": self._outline_rgb,
            "wipe_outline": self._wipe_outline_rgb,
        }
        for role_key, rgb in cur_map.items():
            self._color_btns[role_key].setStyleSheet(
                f"QPushButton {{ background-color: rgb({rgb[0]}, {rgb[1]}, {rgb[2]}); "
                f"border: 1px solid #94a3b8; border-radius: 3px; }}"
                f"QPushButton:hover {{ border: 2px solid #f8fafc; }}"
            )
            if self._extended:
                self._color_hex_lbls[role_key].setText(f"{rgb_to_hex24(rgb)}  (KBS #{rgb_to_12bit_hex(rgb)})")
            else:
                r4, g4, b4 = rgb_to_12bit_tuple(rgb)
                self._color_hex_lbls[role_key].setText(f"#{rgb_to_12bit_hex(rgb)} ({r4},{g4},{b4})  •  {rgb_to_hex24(rgb)}")

        scratch = deepcopy(self._header_ref)
        scratch.set_style_name(self._letter, f"Style {self._letter}", create_if_missing=True)
        scratch.set_style_font(
            self._letter,
            font_name=self.font_name(),
            font_size=self.font_size(),
            font_style=self.font_style(),
            uppercase=self.uppercase(),
        )
        cur_st = scratch.get_style(self._letter)
        from ..ass_style_recall import resolve_snapshot_spacing_1080
        sp_1080 = resolve_snapshot_spacing_1080(
            self._header_ref.ass_style_snapshot,
            self._letter,
            cur_st.name,
            self._header_ref.styles,
        )
        self._banner.set_state(
            self._bg_rgb,
            cur_st,
            self._text_rgb,
            self._outline_rgb,
            self._wipe_rgb,
            self._wipe_outline_rgb,
            letter_spacing_1080=sp_1080,
        )

        max_fit = max_lines_per_page_16_9(scratch, self._letter)
        if max_fit <= 0:
            self._fit_lbl.setStyleSheet("font-size: 11px; color: #fca5a5; font-weight: bold; background: transparent; border: none;")
            self._fit_lbl.setText(f"16:9 Vertical Fit: 0 lines fit ({cur_st.font_name} {cur_st.font_size}pt)")
        else:
            line_word = "line" if max_fit == 1 else "lines"
            self._fit_lbl.setStyleSheet("font-size: 11px; color: #86efac; background: transparent; border: none;")
            self._fit_lbl.setText(f"16:9 Vertical Fit: up to {max_fit} {line_word}/page ({cur_st.font_name} {cur_st.font_size}pt)")

        if notify and self._on_live_changed is not None:
            self._on_live_changed(
                self.font_name(),
                self.font_size(),
                self.font_style(),
                self.uppercase(),
                self._text_rgb,
                self._outline_rgb,
                self._wipe_rgb,
                self._wipe_outline_rgb,
            )


class ProjectSettingsDialog(QDialog):
    """
    Modular Project Settings dialog for KBP project-level parameters.
    Supports margins, style renaming/creation/removal, per-style fonts & colors
    (KBS 12-bit Compatibility Mode & 24-bit Extended Palette Mode), background color,
    and saved Themes.
    """

    def __init__(
        self,
        header: KbpHeader,
        parent: Optional[QWidget] = None,
        on_live_margins_changed: Optional[Callable[[Tuple[int, int, int, int]], None]] = None,
        *,
        duet_mode: bool = False,
        used_styles: Optional[Iterable[str]] = None,
        style_line_counts: Optional[Dict[str, int]] = None,
        on_live_header_changed: Optional[Callable[[KbpHeader], None]] = None,
        theme_store: Optional[ThemeStore] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Project Settings")
        self.setMinimumWidth(520)
        self._orig_header = deepcopy(header)
        self._header = deepcopy(header)
        self._on_live_margins_changed = on_live_margins_changed
        self._on_live_header_changed = on_live_header_changed
        self._theme_store = theme_store if theme_store is not None else ThemeStore()
        self._duet_mode = bool(duet_mode)
        self._style_line_counts: Dict[str, int] = {
            str(k).strip().upper(): int(v)
            for k, v in (style_line_counts or {}).items()
            if int(v) > 0 and len(str(k).strip()) == 1 and "A" <= str(k).strip().upper() <= "T"
        }
        self._used_styles: Set[str] = {
            str(s).strip().upper()
            for s in (used_styles or ())
            if len(str(s).strip()) == 1 and "A" <= str(s).strip().upper() <= "T"
        } | set(self._style_line_counts.keys())
        self._removed_styles: Set[str] = set()
        self._style_row_widgets: Dict[str, QWidget] = {}
        self._style_letter_btns: Dict[str, QPushButton] = {}
        self._style_swatch_btns: Dict[str, _DualColorSwatchButton] = {}
        self._style_font_btns: Dict[str, QPushButton] = {}
        self._style_remove_btns: Dict[str, QPushButton] = {}
        self._default_style_names: Dict[str, str] = (
            DUET_KBP_STYLE_NAMES if self._duet_mode else DEFAULT_KBP_STYLE_NAMES
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        self._sections_layout = QVBoxLayout()
        self._sections_layout.setContentsMargins(0, 0, 0, 0)
        self._sections_layout.setSpacing(10)
        root.addLayout(self._sections_layout)

        self._sections_layout.addWidget(self._build_margins_section())
        self._sections_layout.addWidget(self._build_styles_section())
        self._sections_layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self._ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)

        self._update_margins_state(notify_live=False)
        self._refresh_theme_combo()
        self._refresh_palette_controls()
        self._update_styles_state()
        self._update_styles_scroll_height()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._update_styles_scroll_height()

    def _make_section_card(self, title_html: str, subtitle: str) -> Tuple[QFrame, QVBoxLayout]:
        card = QFrame(self)
        card.setObjectName("settingsSectionCard")
        card.setStyleSheet(
            "QFrame#settingsSectionCard { background-color: #1b2029; border: 1px solid #323846; border-radius: 6px; }"
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        title_lbl = QLabel(title_html, card)
        title_lbl.setStyleSheet("font-size: 13px; color: #f1f5f9; background: transparent; border: none;")
        layout.addWidget(title_lbl)

        if subtitle:
            sub_lbl = QLabel(subtitle, card)
            sub_lbl.setWordWrap(True)
            sub_lbl.setStyleSheet("font-size: 11px; color: #94a3b8; background: transparent; border: none;")
            layout.addWidget(sub_lbl)

        return card, layout

    @staticmethod
    def _make_margin_spinbox(value: int, min_val: int, max_val: int, parent: QWidget) -> QSpinBox:
        spin = QSpinBox(parent)
        low = min(min_val, int(value))
        high = max(max_val, int(value))
        spin.setRange(low, high)
        spin.setValue(int(value))
        spin.setFixedWidth(84)
        return spin

    def _build_margins_section(self) -> QFrame:
        card, layout = self._make_section_card(
            "<b>Top Margin &amp; Line Spacing</b>",
            "Adjust vertical Top margin and Line Spacing (CDG units). Reflected live in the 16:9 preview and exported to .ass via kbputils.",
        )

        m = self._header.margins if len(self._header.margins) >= 4 else DEFAULT_KBP_MARGINS
        self._preserved_lr: Tuple[int, int] = (int(m[0]), int(m[1]))
        self._top_spin = self._make_margin_spinbox(m[2], 0, 180, card)
        self._spacing_spin = self._make_margin_spinbox(m[3], 0, 100, card)

        self._top_spin.setToolTip("Top margin in CDG units (default: 7)")
        self._spacing_spin.setToolTip("Extra vertical spacing between lyric lines in CDG units (default: 12)")

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)

        lbl_t = QLabel("Top:", card)
        lbl_s = QLabel("Line Spacing:", card)
        for lbl in (lbl_t, lbl_s):
            lbl.setStyleSheet("color: #cbd5e1; background: transparent; border: none;")

        grid.addWidget(lbl_t, 0, 0)
        grid.addWidget(self._top_spin, 0, 1)
        grid.addWidget(lbl_s, 0, 2)
        grid.addWidget(self._spacing_spin, 0, 3)
        grid.setColumnStretch(4, 1)
        layout.addLayout(grid)

        self._margins_summary_lbl = QLabel("", card)
        self._margins_summary_lbl.setWordWrap(True)
        self._margins_summary_lbl.setStyleSheet("font-size: 11px; color: #86efac; background: transparent; border: none;")
        layout.addWidget(self._margins_summary_lbl)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 2, 0, 0)
        default_lbl = QLabel(
            f"Defaults: Top {DEFAULT_KBP_MARGINS[2]}, Line Spacing {DEFAULT_KBP_MARGINS[3]}",
            card,
        )
        default_lbl.setStyleSheet("font-size: 11px; color: #64748b; background: transparent; border: none;")
        footer.addWidget(default_lbl)
        footer.addStretch(1)

        self._reset_margins_btn = QPushButton("Reset Defaults", card)
        self._reset_margins_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._reset_margins_btn.setToolTip(
            f"Restore default Top ({DEFAULT_KBP_MARGINS[2]}) and Line Spacing ({DEFAULT_KBP_MARGINS[3]})"
        )
        self._reset_margins_btn.clicked.connect(self._reset_margins_to_default)
        footer.addWidget(self._reset_margins_btn)
        layout.addLayout(footer)

        for spin in (self._top_spin, self._spacing_spin):
            spin.valueChanged.connect(lambda _v: self._update_margins_state(notify_live=True))

        return card

    def margins(self) -> Tuple[int, int, int, int]:
        return (
            self._preserved_lr[0],
            self._preserved_lr[1],
            int(self._top_spin.value()),
            int(self._spacing_spin.value()),
        )

    def _reset_margins_to_default(self) -> None:
        spins = (self._top_spin, self._spacing_spin)
        for spin, val in zip(spins, DEFAULT_KBP_MARGINS[2:]):
            spin.blockSignals(True)
            spin.setValue(val)
            spin.blockSignals(False)
        self._update_margins_state(notify_live=True)

    def _notify_live_header(self) -> None:
        if isinstance(self._header.ass_style_snapshot, dict):
            sync_kbp_header_into_snapshot(self._header)
        if self._on_live_header_changed is not None:
            self._on_live_header_changed(self._header)

    def _update_margins_state(self, *, notify_live: bool) -> None:
        cur = self.margins()
        self._reset_margins_btn.setEnabled(cur[2:] != DEFAULT_KBP_MARGINS[2:])
        self._header.margins = cur

        scratch = deepcopy(self._header)
        scratch.margins = cur
        style_a = scratch.get_style("A")
        max_fit = max_lines_per_page_16_9(scratch, "A")
        font_desc = f"{style_a.font_name} {style_a.font_size}pt"

        if max_fit <= 0:
            self._margins_summary_lbl.setStyleSheet(
                "font-size: 11px; color: #fca5a5; font-weight: bold; background: transparent; border: none;"
            )
            self._margins_summary_lbl.setText(
                f"16:9 Vertical Fit: 0 lines fit vertically ({font_desc}) — reduce Top margin"
            )
        else:
            line_word = "line" if max_fit == 1 else "lines"
            self._margins_summary_lbl.setStyleSheet(
                "font-size: 11px; color: #86efac; background: transparent; border: none;"
            )
            self._margins_summary_lbl.setText(
                f"16:9 Vertical Fit: up to {max_fit} {line_word}/page ({font_desc})"
            )

        if notify_live:
            if self._on_live_margins_changed is not None:
                self._on_live_margins_changed(cur)
            self._notify_live_header()

    def _build_styles_section(self) -> QFrame:
        card, layout = self._make_section_card(
            "<b>Style Names &amp; Colors</b>",
            "Click a style's [Letter], Base/Highlight square, or font to customize typeface and colors. Saved in .kbp, .mjkp, 16:9 preview, and .ass.",
        )
        self._styles_card = card
        self._style_name_edits: Dict[str, QLineEdit] = {}

        # Row 1: Saved Themes bar
        theme_row = QHBoxLayout()
        theme_row.setSpacing(6)
        t_lbl = QLabel("Theme:", card)
        t_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px; background: transparent; border: none;")
        theme_row.addWidget(t_lbl)

        self._theme_combo = QComboBox(card)
        self._theme_combo.setToolTip("Select a built-in or saved theme (★ marks the default theme for new projects)")
        self._theme_combo.activated.connect(self._on_theme_selected)
        theme_row.addWidget(self._theme_combo, 1)

        self._save_theme_btn = QPushButton("Save…", card)
        self._save_theme_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._save_theme_btn.setToolTip("Save current style names, fonts, colors, and background as a reusable theme")
        self._save_theme_btn.clicked.connect(self._on_save_theme_clicked)
        theme_row.addWidget(self._save_theme_btn)

        self._set_default_theme_btn = QPushButton("Set Default", card)
        self._set_default_theme_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._set_default_theme_btn.setToolTip("Set the selected theme as the default for new projects")
        self._set_default_theme_btn.clicked.connect(self._on_set_default_theme_clicked)
        theme_row.addWidget(self._set_default_theme_btn)

        self._delete_theme_btn = QPushButton("Delete", card)
        self._delete_theme_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._delete_theme_btn.setToolTip("Delete the selected custom theme")
        self._delete_theme_btn.clicked.connect(self._on_delete_theme_clicked)
        theme_row.addWidget(self._delete_theme_btn)
        layout.addLayout(theme_row)

        # Row 2: Background color & Compatibility / Extended Palette toggle
        bg_row = QHBoxLayout()
        bg_row.setSpacing(8)
        bg_lbl = QLabel("Background:", card)
        bg_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px; background: transparent; border: none;")
        bg_row.addWidget(bg_lbl)

        self._bg_color_btn = QPushButton("", card)
        self._bg_color_btn.setFixedSize(42, 22)
        self._bg_color_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._bg_color_btn.setToolTip("Click to change the 16:9 background color (exported via kbputils_background_1.0)")
        self._bg_color_btn.clicked.connect(self._on_pick_background_color)
        bg_row.addWidget(self._bg_color_btn)

        self._bg_hex_lbl = QLabel("", card)
        self._bg_hex_lbl.setStyleSheet("font-family: Consolas; font-size: 11px; color: #94a3b8; background: transparent; border: none;")
        bg_row.addWidget(self._bg_hex_lbl)
        bg_row.addStretch(1)

        self._extended_palette_cb = QCheckBox("Extended Palette (24-bit)", card)
        self._extended_palette_cb.setChecked(bool(self._header.extended_palette.enabled))
        self._extended_palette_cb.setToolTip(
            "Off = KBS Compatibility Mode (12-bit 0–15 RGB).\n"
            "On = Full 24-bit RGB saved in .mjkp & exported verbatim to .ass (closest 12-bit saved in .kbp)."
        )
        self._extended_palette_cb.toggled.connect(self._on_extended_palette_toggled)
        bg_row.addWidget(self._extended_palette_cb)
        layout.addLayout(bg_row)

        self._palette_mode_lbl = QLabel("", card)
        self._palette_mode_lbl.setWordWrap(True)
        self._palette_mode_lbl.setStyleSheet("font-size: 10px; color: #94a3b8; background: transparent; border: none;")
        layout.addWidget(self._palette_mode_lbl)

        # Compact column header so Base vs Highlight is clear at a glance
        hdr_row = QHBoxLayout()
        hdr_row.setContentsMargins(0, 2, 30, 0)
        hdr_row.setSpacing(8)
        for text, fixed_w in (("Style", 34), ("Base|Hi", 46)):
            hl = QLabel(text, card)
            hl.setFixedWidth(fixed_w)
            hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hl.setStyleSheet("font-size: 10px; color: #64748b; background: transparent; border: none;")
            hdr_row.addWidget(hl)
        name_hl = QLabel("Name", card)
        name_hl.setStyleSheet("font-size: 10px; color: #64748b; background: transparent; border: none;")
        hdr_row.addWidget(name_hl, 1)
        font_hl = QLabel("Typeface", card)
        font_hl.setFixedWidth(98)
        font_hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font_hl.setStyleSheet("font-size: 10px; color: #64748b; background: transparent; border: none;")
        hdr_row.addWidget(font_hl)
        layout.addLayout(hdr_row)

        self._styles_grid_container = QWidget(card)
        self._styles_grid_container.setStyleSheet("background: transparent; border: none;")
        self._styles_rows_layout = QVBoxLayout(self._styles_grid_container)
        self._styles_rows_layout.setContentsMargins(0, 0, 6, 0)
        self._styles_rows_layout.setSpacing(6)

        self._styles_scroll = QScrollArea(card)
        self._styles_scroll.setWidgetResizable(True)
        self._styles_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._styles_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._styles_scroll.setWidget(self._styles_grid_container)
        layout.addWidget(self._styles_scroll)

        initial_letters = sorted(
            ({lt.upper() for lt in self._header.styles.keys()} | self._used_styles) or {"A"},
            key=style_letter_to_index,
        )
        for letter in initial_letters:
            self._add_style_row(letter)

        self._styles_error_lbl = QLabel("", card)
        self._styles_error_lbl.setWordWrap(True)
        self._styles_error_lbl.setStyleSheet(
            "font-size: 11px; color: #fca5a5; font-weight: bold; background: transparent; border: none;"
        )
        self._styles_error_lbl.hide()
        layout.addWidget(self._styles_error_lbl)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 2, 0, 0)
        hint_text = (
            "Duet defaults: [A] Singer 1, [B] Singer 2, [C] Together, [D] Label"
            if self._duet_mode
            else "Defaults: [A] Default, [B] Male, [C] Female, [D] Other"
        )
        default_lbl = QLabel(hint_text, card)
        default_lbl.setWordWrap(True)
        default_lbl.setStyleSheet("font-size: 11px; color: #64748b; background: transparent; border: none;")
        layout.addWidget(default_lbl)

        self._add_style_btn = QPushButton("+ Add Style", card)
        self._add_style_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._add_style_btn.setToolTip("Add another KBP style slot (up to [T] / Style19)")
        self._add_style_btn.clicked.connect(self._on_add_style_clicked)
        footer.addWidget(self._add_style_btn)
        footer.addStretch(1)

        self._revert_colors_btn = QPushButton("Revert Colors", card)
        self._revert_colors_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._revert_colors_btn.setToolTip("Revert colors, background, and fonts back to how they were when opening settings")
        self._revert_colors_btn.clicked.connect(self._revert_colors_to_original)
        footer.addWidget(self._revert_colors_btn)

        self._reset_styles_btn = QPushButton("Reset Defaults", card)
        self._reset_styles_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._reset_styles_btn.setToolTip("Restore default names for Styles [A]–[D]")
        self._reset_styles_btn.clicked.connect(self._reset_styles_to_default)
        footer.addWidget(self._reset_styles_btn)
        layout.addLayout(footer)

        return card

    def _update_styles_scroll_height(self) -> None:
        self._styles_rows_layout.invalidate()
        self._styles_rows_layout.activate()
        self._styles_grid_container.adjustSize()

        count = len(self._style_name_edits)
        grid_h = self._styles_grid_container.sizeHint().height()
        if count <= 6:
            target_h = max(32, grid_h + 4)
        else:
            row_h = grid_h / max(1, count)
            target_h = int(round(row_h * 6)) + 12

        self._styles_scroll.setFixedHeight(target_h)
        self._styles_scroll.updateGeometry()
        if self._styles_card.layout() is not None:
            self._styles_card.layout().invalidate()
            self._styles_card.layout().activate()
        self._styles_card.updateGeometry()
        if self.layout() is not None:
            self.layout().invalidate()
            self.layout().activate()
        if self.isVisible():
            self.resize(max(self.width(), self.sizeHint().width()), self.sizeHint().height())

    def _refresh_style_row_appearance(self, letter: str) -> None:
        st = self._header.styles.get(letter)
        s_idx = st.index if st is not None else style_letter_to_index(letter)
        badge = self._style_letter_btns.get(letter)
        swatch = self._style_swatch_btns.get(letter)
        font_btn = self._style_font_btns.get(letter)
        if badge is None or swatch is None or font_btn is None:
            return

        if st is not None:
            t_rgb, o_rgb, w_rgb, wo_rgb = self._header.effective_style_colors(letter)
            swatch.set_colors(t_rgb, o_rgb, w_rgb, wo_rgb, defined=True)
            swatch.setToolTip(
                f"Base (Unwiped): {rgb_to_hex24(t_rgb)} (KBS #{rgb_to_12bit_hex(t_rgb)})\n"
                f"Highlight (Wiped): {rgb_to_hex24(w_rgb)} (KBS #{rgb_to_12bit_hex(w_rgb)})\n"
                f"Click to edit font and colors for Style [{letter}]"
            )
            badge.setToolTip(
                f"Style{s_idx:02d} ({letter}) — {st.font_name} {st.font_size}pt\nClick to edit font and colors"
            )
            fs_tag = st.font_style if st.font_style != "R" else ""
            caps_tag = " AA" if st.uppercase == "U" else ""
            font_btn.setText(f"{st.font_name} {st.font_size}{fs_tag}{caps_tag}")
            font_btn.setToolTip(f"{st.font_name} {st.font_size}pt ({st.font_style}) — Click to edit font and colors")
        else:
            fb = FALLBACK_PREVIEW_WIPES.get(letter)
            if fb is not None:
                fb_txt, fb_out, fb_wipe, fb_wout = fb
            else:
                fb_txt, fb_out, fb_wipe, fb_wout = self._header.effective_style_colors("A")
            swatch.set_colors(fb_txt, fb_out, fb_wipe, fb_wout, defined=False)
            swatch.setToolTip("Not yet defined in KBP header — click or type a name to customize")
            badge.setToolTip(f"Style{s_idx:02d} ({letter}) — click to define & customize font/colors")
            base_a = self._header.get_style("A")
            font_btn.setText(f"{base_a.font_name} {base_a.font_size}{base_a.font_style}")
            font_btn.setToolTip("Click to customize font and colors")

    def _add_style_row(self, letter: str) -> QLineEdit:
        st = self._header.styles.get(letter)
        fill_c, border_c, _lbl_c = style_palette(letter)

        row_w = QWidget(self._styles_grid_container)
        row_w.setStyleSheet("background: transparent; border: none;")
        row_layout = QHBoxLayout(row_w)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(8)

        badge = QPushButton(f"[{letter}]", row_w)
        badge.setFixedSize(34, 22)
        badge.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        badge.setCursor(Qt.CursorShape.PointingHandCursor)
        badge.setStyleSheet(
            f"QPushButton {{ font-size: 11px; font-weight: bold; color: #f8fafc; "
            f"background-color: rgba({fill_c.red()}, {fill_c.green()}, {fill_c.blue()}, 180); "
            f"border: 1px solid rgb({border_c.red()}, {border_c.green()}, {border_c.blue()}); "
            f"border-radius: 4px; padding: 0px; }}"
            f"QPushButton:hover {{ border: 2px solid #f8fafc; }}"
        )
        badge.clicked.connect(lambda _chk=False, lt=letter: self._open_style_editor(lt))

        swatch = _DualColorSwatchButton(row_w)
        swatch.clicked.connect(lambda _chk=False, lt=letter: self._open_style_editor(lt))

        edit = QLineEdit(st.name if st is not None else "", row_w)
        edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"[^,\r\n]*"), edit))
        if st is not None:
            edit.setPlaceholderText(self._default_style_names.get(letter, f"Style {letter}"))
        elif letter in self._used_styles:
            edit.setPlaceholderText(f"Used in project — type a name to define Style {letter}")
        else:
            edit.setPlaceholderText(f"Optional — type a name to add Style {letter}")
        edit.textChanged.connect(lambda _t: self._update_styles_state())

        font_btn = QPushButton("Arial 12B", row_w)
        font_btn.setFixedSize(98, 22)
        font_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        font_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        font_btn.setStyleSheet(
            "QPushButton { font-size: 10px; color: #cbd5e1; background-color: #232936; "
            "border: 1px solid #323846; border-radius: 4px; padding: 0px 4px; text-align: center; }"
            "QPushButton:hover { border-color: #60a5fa; color: #f8fafc; }"
        )
        font_btn.clicked.connect(lambda _chk=False, lt=letter: self._open_style_editor(lt))

        remove_btn = QPushButton("✕", row_w)
        remove_btn.setFixedSize(24, 22)
        remove_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if letter == "A":
            remove_btn.setEnabled(False)
            remove_btn.setToolTip("Style [A] is the base style and cannot be removed")
            remove_btn.setStyleSheet(
                "QPushButton { color: #475569; background: transparent; border: 1px solid #2b3240; border-radius: 4px; font-size: 11px; }"
            )
        else:
            remove_btn.setToolTip(f"Remove Style [{letter}]")
            remove_btn.setStyleSheet(
                "QPushButton { color: #94a3b8; background: transparent; border: 1px solid #323846; border-radius: 4px; font-size: 11px; }"
                "QPushButton:hover { color: #fecaca; background-color: rgba(185, 28, 28, 120); border-color: #ef4444; }"
            )
            remove_btn.clicked.connect(lambda _chk=False, lt=letter: self._on_remove_style_clicked(lt))

        row_layout.addWidget(badge)
        row_layout.addWidget(swatch)
        row_layout.addWidget(edit, 1)
        row_layout.addWidget(font_btn)
        row_layout.addWidget(remove_btn)
        self._styles_rows_layout.addWidget(row_w)

        self._style_name_edits[letter] = edit
        self._style_letter_btns[letter] = badge
        self._style_swatch_btns[letter] = swatch
        self._style_font_btns[letter] = font_btn
        self._style_remove_btns[letter] = remove_btn
        self._style_row_widgets[letter] = row_w

        self._refresh_style_row_appearance(letter)

        if self._styles_grid_container.isVisible():
            row_w.show()
        self._update_styles_scroll_height()
        return edit

    def _open_style_editor(self, letter: str) -> None:
        lt = letter.upper()
        edit = self._style_name_edits.get(lt)
        cur_name = sanitize_style_name(edit.text()) if edit is not None else ""
        snapshot = deepcopy(self._header)
        was_defined = lt in self._header.styles

        if not was_defined:
            self._header.set_style_name(lt, cur_name or f"Style {lt}", create_if_missing=True)
        st_obj = self._header.get_style(lt)

        def _on_live_style(
            f_name: str,
            f_size: int,
            f_style: str,
            uc: str,
            t_rgb: Tuple[int, int, int],
            o_rgb: Tuple[int, int, int],
            w_rgb: Tuple[int, int, int],
            wo_rgb: Tuple[int, int, int],
        ) -> None:
            self._header.set_style_font(
                lt,
                font_name=f_name,
                font_size=f_size,
                font_style=f_style,
                uppercase=uc,
            )
            self._header.set_style_colors(
                lt,
                text_rgb=t_rgb,
                outline_rgb=o_rgb,
                wipe_rgb=w_rgb,
                wipe_outline_rgb=wo_rgb,
            )
            self._refresh_style_row_appearance(lt)
            if lt == "A":
                self._update_margins_state(notify_live=False)
            self._notify_live_header()

        dlg = StyleEditorDialog(
            lt,
            st_obj,
            self._header,
            extended_palette=bool(self._header.extended_palette.enabled),
            parent=self,
            on_live_changed=_on_live_style,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if not was_defined and edit is not None and not cur_name:
                edit.blockSignals(True)
                edit.setText(self._default_style_names.get(lt, f"Style {lt}"))
                edit.blockSignals(False)
            if dlg.apply_font_to_all_requested:
                for all_lt in list(self._header.styles.keys()):
                    self._header.set_style_font(
                        all_lt,
                        font_name=dlg.font_name(),
                        font_size=dlg.font_size(),
                        font_style=dlg.font_style(),
                        uppercase=dlg.uppercase(),
                    )
                    self._refresh_style_row_appearance(all_lt)
                self._update_margins_state(notify_live=False)
            else:
                self._header.set_style_font(
                    lt,
                    font_name=dlg.font_name(),
                    font_size=dlg.font_size(),
                    font_style=dlg.font_style(),
                    uppercase=dlg.uppercase(),
                )
            self._header.set_style_colors(
                lt,
                text_rgb=dlg.text_rgb(),
                outline_rgb=dlg.outline_rgb(),
                wipe_rgb=dlg.wipe_rgb(),
                wipe_outline_rgb=dlg.wipe_outline_rgb(),
            )
            self._refresh_style_row_appearance(lt)
            if lt == "A" or dlg.apply_font_to_all_requested:
                self._update_margins_state(notify_live=False)
            self._refresh_palette_controls()
            self._update_styles_state()
            self._notify_live_header()
        else:
            self._header = snapshot
            self._refresh_style_row_appearance(lt)
            if lt == "A":
                self._update_margins_state(notify_live=False)
            self._refresh_palette_controls()
            self._notify_live_header()

    def _on_pick_background_color(self) -> None:
        cur_bg = self._header.effective_background_rgb()
        chosen_rgb: Optional[Tuple[int, int, int]] = None
        if self._header.extended_palette.enabled:
            chosen = QColorDialog.getColor(_qcolor(cur_bg), self, "Select Background Color")
            if chosen.isValid():
                chosen_rgb = (chosen.red(), chosen.green(), chosen.blue())
        else:
            dlg = KbsColorPickerDialog(cur_bg, title="Select KBS Background Color (12-bit)", parent=self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                chosen_rgb = dlg.selected_rgb()
        if chosen_rgb is None:
            return
        self._header.set_background_rgb(chosen_rgb)
        self._refresh_palette_controls()
        self._update_styles_state()
        self._notify_live_header()

    def _on_extended_palette_toggled(self, checked: bool) -> None:
        self._header.set_extended_palette_enabled(checked)
        self._refresh_palette_controls()
        for lt in self._style_name_edits:
            self._refresh_style_row_appearance(lt)
        self._update_styles_state()
        self._notify_live_header()

    def _refresh_palette_controls(self) -> None:
        ext_on = bool(self._header.extended_palette.enabled)
        self._extended_palette_cb.blockSignals(True)
        self._extended_palette_cb.setChecked(ext_on)
        self._extended_palette_cb.blockSignals(False)

        bg = self._header.effective_background_rgb()
        self._bg_color_btn.setStyleSheet(
            f"QPushButton {{ background-color: rgb({bg[0]}, {bg[1]}, {bg[2]}); "
            f"border: 1px solid #94a3b8; border-radius: 3px; }}"
            f"QPushButton:hover {{ border: 2px solid #f8fafc; }}"
        )
        if ext_on:
            self._bg_hex_lbl.setText(f"{rgb_to_hex24(bg)} (KBS #{rgb_to_12bit_hex(bg)})")
            self._palette_mode_lbl.setText(
                "Extended Palette: saves a companion .mjkp alongside .kbp with full 24-bit RGB and sync data (closest 12-bit in .kbp; exact 24-bit in .ass)."
            )
        else:
            self._bg_hex_lbl.setText(f"#{rgb_to_12bit_hex(bg)} ({rgb_to_hex24(bg)})")
            self._palette_mode_lbl.setText(
                "KBS Compatibility Mode (12-bit RGB 0–15): colors match identically across .kbp, 16:9 preview, and .ass."
            )
        self._revert_colors_btn.setEnabled(self.has_appearance_changes())

    def _revert_colors_to_original(self) -> None:
        cur_margins = self.margins()
        self._header = deepcopy(self._orig_header)
        self._header.margins = cur_margins
        # Keep previously deleted styles removed so reverting colors doesn't resurrect them
        for rem_lt in list(self._removed_styles):
            self._header.remove_style(rem_lt)
        for lt in list(self._style_name_edits.keys()):
            self._refresh_style_row_appearance(lt)
        self._refresh_palette_controls()
        self._update_margins_state(notify_live=False)
        self._update_styles_state()
        self._notify_live_header()

    def _refresh_theme_combo(self, select_name: Optional[str] = None) -> None:
        themes = self._theme_store.list_themes()
        default_name = self._theme_store.default_theme_name()
        prev_selected = select_name if select_name is not None else str(self._theme_combo.currentData() or "")

        self._theme_combo.blockSignals(True)
        self._theme_combo.clear()
        self._theme_combo.addItem("— Select Theme —", "")
        for theme in themes:
            is_def = bool(default_name) and theme.name.strip().lower() == default_name.strip().lower()
            label = f"★ {theme.name}" if is_def else theme.name
            self._theme_combo.addItem(label, theme.name)
        if prev_selected:
            for i in range(self._theme_combo.count()):
                if str(self._theme_combo.itemData(i) or "").lower() == prev_selected.lower():
                    self._theme_combo.setCurrentIndex(i)
                    break
        self._theme_combo.blockSignals(False)
        self._update_theme_buttons()

    def _update_theme_buttons(self) -> None:
        sel_name = str(self._theme_combo.currentData() or "").strip()
        theme = self._theme_store.get_theme(sel_name) if sel_name else None
        default_name = self._theme_store.default_theme_name()
        is_default = bool(sel_name and default_name and sel_name.lower() == default_name.lower())

        self._set_default_theme_btn.setEnabled(theme is not None)
        self._set_default_theme_btn.setText("Default ★" if is_default else "Set Default")
        self._set_default_theme_btn.setToolTip(
            "Click to clear the default theme" if is_default else "Set selected theme as default for new projects"
        )
        self._delete_theme_btn.setEnabled(theme is not None and not theme.builtin)

    def _on_theme_selected(self, idx: int) -> None:
        sel_name = str(self._theme_combo.itemData(idx) or "").strip()
        self._update_theme_buttons()
        if not sel_name:
            return
        theme = self._theme_store.get_theme(sel_name)
        if theme is None:
            return
        apply_theme_to_header(self._header, theme)
        for lt in sorted(theme.styles.keys(), key=style_letter_to_index):
            if lt not in self._style_name_edits:
                self._add_style_row(lt)
            self._removed_styles.discard(lt)
            ed = self._style_name_edits[lt]
            ed.blockSignals(True)
            ed.setText(theme.styles[lt].name)
            ed.blockSignals(False)
        for lt in list(self._style_name_edits.keys()):
            self._refresh_style_row_appearance(lt)
        self._refresh_palette_controls()
        self._update_margins_state(notify_live=False)
        self._update_styles_state()
        self._notify_live_header()

    def _build_current_theme(self, name: str) -> ProjectTheme:
        snap = deepcopy(self._header)
        for lt, ed in self._style_name_edits.items():
            cleaned = sanitize_style_name(ed.text())
            if cleaned:
                snap.set_style_name(lt, cleaned, create_if_missing=True)
        return theme_from_header(name, snap)

    def _on_save_theme_clicked(self) -> None:
        sel_name = str(self._theme_combo.currentData() or "").strip()
        existing = self._theme_store.get_theme(sel_name) if sel_name else None
        suggested = sel_name if (existing and not existing.builtin) else ""
        name, ok = QInputDialog.getText(
            self,
            "Save Theme",
            "Theme name (saves style names, fonts, colors, and background):",
            text=suggested,
        )
        if not ok:
            return
        clean = sanitize_style_name(name)
        if not clean:
            QMessageBox.warning(self, "Invalid Name", "Theme name cannot be empty.")
            return
        try:
            self._theme_store.save_theme(self._build_current_theme(clean))
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot Save Theme", str(exc))
            return
        self._refresh_theme_combo(select_name=clean)

    def _on_set_default_theme_clicked(self) -> None:
        sel_name = str(self._theme_combo.currentData() or "").strip()
        if not sel_name:
            return
        cur_def = self._theme_store.default_theme_name()
        if cur_def.lower() == sel_name.lower():
            self._theme_store.set_default_theme("")
        else:
            self._theme_store.set_default_theme(sel_name)
        self._refresh_theme_combo(select_name=sel_name)

    def _on_delete_theme_clicked(self) -> None:
        sel_name = str(self._theme_combo.currentData() or "").strip()
        if not sel_name:
            return
        if self._theme_store.delete_theme(sel_name):
            self._refresh_theme_combo(select_name="")

    def _effective_line_count(self, letter: str) -> int:
        current_active = list(self._style_name_edits.keys())
        direct = self._style_line_counts.get(letter, 0)
        cascaded = sum(
            cnt
            for rem, cnt in self._style_line_counts.items()
            if rem in self._removed_styles and next_available_style_up(rem, current_active) == letter
        )
        return direct + cascaded

    def _on_remove_style_clicked(self, letter: str) -> None:
        if letter == "A" or letter not in self._style_name_edits:
            return
        current_active = list(self._style_name_edits.keys())
        affected = self._effective_line_count(letter)
        remaining_after = [lt for lt in current_active if lt != letter] or ["A"]
        target = next_available_style_up(letter, remaining_after)

        if affected > 0:
            cur_name = sanitize_style_name(self._style_name_edits[letter].text())
            cur_disp = f"[{letter}] {cur_name}" if cur_name else f"[{letter}]"
            tgt_edit = self._style_name_edits.get(target)
            tgt_name = sanitize_style_name(tgt_edit.text()) if tgt_edit is not None else ""
            tgt_disp = f"[{target}] {tgt_name}" if tgt_name else f"[{target}]"
            line_word = "line" if affected == 1 else "lines"
            reply = QMessageBox.warning(
                self,
                "Remove Style",
                f"{affected} {line_word} currently use Style {cur_disp}.\n\n"
                f"Remove Style [{letter}] anyway and move {line_word} up to Style {tgt_disp}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        row_w = self._style_row_widgets.pop(letter, None)
        if row_w is not None:
            self._styles_rows_layout.removeWidget(row_w)
            row_w.hide()
            row_w.setParent(None)
            row_w.deleteLater()
        self._style_name_edits.pop(letter, None)
        self._style_letter_btns.pop(letter, None)
        self._style_swatch_btns.pop(letter, None)
        self._style_font_btns.pop(letter, None)
        self._style_remove_btns.pop(letter, None)
        self._header.remove_style(letter)
        if letter in self._orig_header.styles or letter in self._used_styles:
            self._removed_styles.add(letter)

        self._update_styles_scroll_height()
        self._update_styles_state()
        self._notify_live_header()

    def _next_available_style_letter(self) -> Optional[str]:
        for i in range(MAX_KBP_STYLES):
            lt = style_index_to_letter(i)
            if lt not in self._style_name_edits:
                return lt
        return None

    def _on_add_style_clicked(self) -> None:
        nxt = self._next_available_style_letter()
        if nxt is None:
            return
        edit = self._add_style_row(nxt)
        sb = self._styles_scroll.verticalScrollBar()
        sb.setValue(sb.maximum())
        edit.setFocus()
        self._update_styles_state()

    def removed_styles(self) -> List[str]:
        return sorted(
            (
                lt
                for lt in self._removed_styles
                if not (
                    lt in self._style_name_edits
                    and sanitize_style_name(self._style_name_edits[lt].text())
                )
            ),
            key=style_letter_to_index,
        )

    def style_names(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for lt, ed in self._style_name_edits.items():
            cleaned = sanitize_style_name(ed.text())
            if cleaned or (lt in self._orig_header.styles and lt not in self._removed_styles):
                out[lt] = cleaned
        return out

    def has_appearance_changes(self) -> bool:
        """True if background, extended palette mode, or any style's colors/fonts differ from initial header."""
        if self._header.effective_background_rgb() != self._orig_header.effective_background_rgb():
            return True
        if self._header.extended_palette != self._orig_header.extended_palette:
            return True
        if self._header.palette != self._orig_header.palette:
            return True
        for lt, st in self._header.styles.items():
            if lt in self._removed_styles:
                continue
            orig_st = self._orig_header.styles.get(lt)
            if orig_st is None:
                return True
            if (
                st.font_name != orig_st.font_name
                or st.font_size != orig_st.font_size
                or st.font_style != orig_st.font_style
                or st.uppercase != orig_st.uppercase
                or self._header.effective_style_colors(lt) != self._orig_header.effective_style_colors(lt)
            ):
                return True
        return False

    def apply_appearance_to(self, target_header: KbpHeader) -> bool:
        """Apply edited background, extended palette mode, and per-style fonts & colors to `target_header`."""
        changed = self.has_appearance_changes()
        target_header.extended_palette = deepcopy(self._header.extended_palette)
        target_header.border_color_idx = self._header.border_color_idx

        for lt, st in self._header.styles.items():
            if lt in target_header.styles:
                target_header.set_style_font(
                    lt,
                    font_name=st.font_name,
                    font_size=st.font_size,
                    font_style=st.font_style,
                    uppercase=st.uppercase,
                )

        style_rgbs = {
            lt: self._header.effective_style_colors(lt)
            for lt in target_header.styles
        }
        target_header.rebuild_kbs_palette_and_raw_lines(
            bg_rgb=self._header.effective_background_rgb(),
            style_rgbs=style_rgbs,
        )
        if changed and isinstance(target_header.ass_style_snapshot, dict):
            sync_kbp_header_into_snapshot(target_header)
        return changed

    def _reset_styles_to_default(self) -> None:
        for letter, default_name in self._default_style_names.items():
            edit = self._style_name_edits.get(letter)
            if edit is not None and (
                (letter in self._orig_header.styles and letter not in self._removed_styles)
                or sanitize_style_name(edit.text())
            ):
                edit.blockSignals(True)
                edit.setText(default_name)
                edit.blockSignals(False)
        self._update_styles_state()

    def _update_styles_state(self) -> None:
        has_empty = any(
            lt not in self._removed_styles
            and not sanitize_style_name(ed.text())
            and (lt in self._orig_header.styles or lt in self._header.styles)
            for lt, ed in self._style_name_edits.items()
        )
        if has_empty:
            self._styles_error_lbl.setText("Style names cannot be empty.")
            self._styles_error_lbl.show()
        else:
            self._styles_error_lbl.hide()

        if self._ok_btn is not None:
            self._ok_btn.setEnabled(not has_empty)

        self._add_style_btn.setEnabled(self._next_available_style_letter() is not None)
        self._revert_colors_btn.setEnabled(self.has_appearance_changes())
        cur_row_count = len(self._style_name_edits)
        if self.isVisible() and cur_row_count != getattr(self, "_last_scroll_row_count", -1):
            self._last_scroll_row_count = cur_row_count
            self._update_styles_scroll_height()

        can_reset = any(
            letter in self._style_name_edits
            and (
                (letter in self._orig_header.styles and letter not in self._removed_styles)
                or bool(sanitize_style_name(self._style_name_edits[letter].text()))
            )
            and sanitize_style_name(self._style_name_edits[letter].text()) != default_name
            for letter, default_name in self._default_style_names.items()
        )
        self._reset_styles_btn.setEnabled(can_reset)
