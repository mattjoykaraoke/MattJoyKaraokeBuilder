from __future__ import annotations

from copy import deepcopy
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

from PySide6.QtCore import QRegularExpression, Qt
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..model import (
    DEFAULT_KBP_MARGINS,
    DEFAULT_KBP_STYLE_NAMES,
    DUET_KBP_STYLE_NAMES,
    MAX_KBP_STYLES,
    KbpHeader,
    next_available_style_up,
    sanitize_style_name,
    style_index_to_letter,
    style_letter_to_index,
)
from .common import FALLBACK_PREVIEW_WIPES, max_lines_per_page_16_9, style_palette


class ProjectSettingsDialog(QDialog):
    """
    Modular Project Settings dialog for KBP project-level parameters.
    Designed with self-contained section cards so additional settings groups can
    be appended cleanly without cluttering the main toolbar.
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
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Project Settings")
        self.setMinimumWidth(460)
        self._header = header
        self._on_live_margins_changed = on_live_margins_changed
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
        self._update_styles_state()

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

    def _update_margins_state(self, *, notify_live: bool) -> None:
        cur = self.margins()
        self._reset_margins_btn.setEnabled(cur[2:] != DEFAULT_KBP_MARGINS[2:])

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

        if notify_live and self._on_live_margins_changed is not None:
            self._on_live_margins_changed(cur)

    def _build_styles_section(self) -> QFrame:
        card, layout = self._make_section_card(
            "<b>Style Names</b>",
            "Rename, add, or remove KBP styles shown in dropdowns, context menus, and exported .ass files (commas are not allowed).",
        )
        self._styles_card = card
        self._style_name_edits: Dict[str, QLineEdit] = {}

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
        footer.addWidget(default_lbl, 1)

        self._add_style_btn = QPushButton("+ Add Style", card)
        self._add_style_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._add_style_btn.setToolTip("Add another KBP style slot (up to [T] / Style19)")
        self._add_style_btn.clicked.connect(self._on_add_style_clicked)
        footer.addWidget(self._add_style_btn)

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

    def _add_style_row(self, letter: str) -> QLineEdit:
        st = self._header.styles.get(letter)
        s_idx = st.index if st is not None else style_letter_to_index(letter)
        fill_c, border_c, _lbl_c = style_palette(letter)

        row_w = QWidget(self._styles_grid_container)
        row_w.setStyleSheet("background: transparent; border: none;")
        row_layout = QHBoxLayout(row_w)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(8)

        badge = QLabel(f"[{letter}]", row_w)
        badge.setFixedSize(34, 22)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            f"font-size: 11px; font-weight: bold; color: #f8fafc; "
            f"background-color: rgba({fill_c.red()}, {fill_c.green()}, {fill_c.blue()}, 180); "
            f"border: 1px solid rgb({border_c.red()}, {border_c.green()}, {border_c.blue()}); "
            f"border-radius: 4px;"
        )
        if st is not None:
            badge.setToolTip(f"Style{s_idx:02d} ({letter}) — {st.font_name} {st.font_size}pt")
        else:
            badge.setToolTip(f"Style{s_idx:02d} ({letter}) — not yet defined in header")

        swatch = QFrame(row_w)
        swatch.setFixedSize(12, 12)
        if st is not None:
            txt_rgb = self._header.color(st.text_color_idx)
            wipe_rgb = self._header.color(st.wipe_color_idx)
            swatch.setStyleSheet(
                f"background-color: rgb({wipe_rgb[0]}, {wipe_rgb[1]}, {wipe_rgb[2]}); "
                f"border: 1.5px solid rgb({txt_rgb[0]}, {txt_rgb[1]}, {txt_rgb[2]}); "
                f"border-radius: 3px;"
            )
            swatch.setToolTip(f"{st.font_name} {st.font_size}pt • Text RGB{txt_rgb} / Wipe RGB{wipe_rgb}")
        else:
            fb = FALLBACK_PREVIEW_WIPES.get(letter)
            if fb is not None:
                fb_txt, _fb_out, fb_wipe, _fb_wout = fb
            else:
                base_a = self._header.get_style("A")
                fb_txt = self._header.color(base_a.text_color_idx)
                fb_wipe = self._header.color(base_a.wipe_color_idx)
            swatch.setStyleSheet(
                f"background-color: rgb({fb_wipe[0]}, {fb_wipe[1]}, {fb_wipe[2]}); "
                f"border: 1.5px dashed rgb({fb_txt[0]}, {fb_txt[1]}, {fb_txt[2]}); "
                f"border-radius: 3px;"
            )
            swatch.setToolTip("Not yet defined in KBP header — type a name to add this style")

        edit = QLineEdit(st.name if st is not None else "", row_w)
        edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"[^,\r\n]*"), edit))
        if st is not None:
            edit.setPlaceholderText(self._default_style_names.get(letter, f"Style {letter}"))
        elif letter in self._used_styles:
            edit.setPlaceholderText(f"Used in project — type a name to define Style {letter}")
        else:
            edit.setPlaceholderText(f"Optional — type a name to add Style {letter}")
        edit.textChanged.connect(lambda _t: self._update_styles_state())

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
        row_layout.addWidget(remove_btn)
        self._styles_rows_layout.addWidget(row_w)

        self._style_name_edits[letter] = edit
        self._style_remove_btns[letter] = remove_btn
        self._style_row_widgets[letter] = row_w

        if self._styles_grid_container.isVisible():
            row_w.show()
        self._update_styles_scroll_height()
        return edit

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
        self._style_remove_btns.pop(letter, None)
        if letter in self._header.styles or letter in self._used_styles:
            self._removed_styles.add(letter)

        self._update_styles_scroll_height()
        self._update_styles_state()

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
            if cleaned or (lt in self._header.styles and lt not in self._removed_styles):
                out[lt] = cleaned
        return out

    def _reset_styles_to_default(self) -> None:
        for letter, default_name in self._default_style_names.items():
            edit = self._style_name_edits.get(letter)
            if edit is not None and (
                (letter in self._header.styles and letter not in self._removed_styles)
                or sanitize_style_name(edit.text())
            ):
                edit.blockSignals(True)
                edit.setText(default_name)
                edit.blockSignals(False)
        self._update_styles_state()

    def _update_styles_state(self) -> None:
        has_empty = any(
            lt in self._header.styles
            and lt not in self._removed_styles
            and not sanitize_style_name(ed.text())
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

        can_reset = any(
            letter in self._style_name_edits
            and (
                (letter in self._header.styles and letter not in self._removed_styles)
                or bool(sanitize_style_name(self._style_name_edits[letter].text()))
            )
            and sanitize_style_name(self._style_name_edits[letter].text()) != default_name
            for letter, default_name in self._default_style_names.items()
        )
        self._reset_styles_btn.setEnabled(can_reset)
