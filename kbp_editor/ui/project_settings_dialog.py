from __future__ import annotations

from copy import deepcopy
from typing import Callable, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..model import DEFAULT_KBP_MARGINS, KbpHeader
from .common import max_lines_per_page_16_9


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
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Project Settings")
        self.setMinimumWidth(440)
        self._header = header
        self._on_live_margins_changed = on_live_margins_changed

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        self._sections_layout = QVBoxLayout()
        self._sections_layout.setContentsMargins(0, 0, 0, 0)
        self._sections_layout.setSpacing(10)
        root.addLayout(self._sections_layout)

        self._sections_layout.addWidget(self._build_margins_section())
        self._sections_layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._update_margins_state(notify_live=False)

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
