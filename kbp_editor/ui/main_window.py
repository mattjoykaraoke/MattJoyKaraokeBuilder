from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QEvent, QFileSystemWatcher, QProcess, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QDragEnterEvent, QDropEvent, QKeySequence
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressDialog,
    QPushButton,
    QStatusBar,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME
from ..ass_style_recall import sync_kbp_header_into_snapshot, sync_snapshot_into_kbp_header
from ..audio import AudioEngine
from ..history import HistoryManager
from ..model import KbpExtendedPalette, KbpProject, suggest_project_filename
from ..tap_sync import TapSyncDraft, register_saved_project
from ..updater import InstallerDownloadWorker, ReleaseInfo, UpdateCheckWorker, launch_installer
from .about_dialog import AboutDialog
from .common import (
    escape_qt_mnemonic,
    format_time_cs,
    load_app_icon,
    make_app_settings,
    make_ribbon_divider,
)
from .display_view import DisplayRemoveView
from .finishing_view import FinishingView
from .minimap_widget import SongMinimapWidget
from .preview_widget import FloatingPreviewWindow
from .tap_sync_view import TapSyncView
from .update_banner import UpdateBanner
from .wiping_view import LyricsWipingView


PLAYBACK_SPEED_OPTIONS: List[Tuple[str, float]] = [
    ("50%", 0.5),
    ("75%", 0.75),
    ("100%", 1.0),
    ("125%", 1.25),
    ("150%", 1.5),
    ("175%", 1.75),
    ("200%", 2.0),
]
PLAYBACK_SPEED_MAP: Dict[str, float] = dict(PLAYBACK_SPEED_OPTIONS)


class MainWindow(QMainWindow):
    def __init__(
        self,
        initial_file: Optional[str] = None,
        initial_audio: Optional[str] = None,
        initial_vocal: Optional[str] = None,
        initial_instrumental: Optional[str] = None,
        initial_ass_out: Optional[str] = None,
        initial_video_out: Optional[str] = None,
        initial_cover: Optional[str] = None,
        initial_tab: Optional[str] = None,
        initial_audio_source: Optional[str] = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        _ico = load_app_icon()
        if not _ico.isNull():
            self.setWindowIcon(_ico)
        self.resize(1440, 880)

        self.project: Optional[KbpProject] = None
        self._source_mjkp_path: Optional[Path] = None
        self.history = HistoryManager()
        self._coalesce_delta_cs: int = 0
        self.audio = AudioEngine(self)
        self._page_buttons: List[QPushButton] = []
        self._update_check_worker: Optional[UpdateCheckWorker] = None
        self._update_download_worker: Optional[InstallerDownloadWorker] = None
        self._update_check_manual: bool = False
        self._skip_close_confirm: bool = False

        # External file-change watcher for the active .kbp / .mjkp project
        self._watched_project_path: Optional[Path] = None
        self._watched_project_stat: Optional[Tuple[str, int, int]] = None
        self._external_reload_prompt_open: bool = False
        self._project_watcher = QFileSystemWatcher(self)
        self._project_watcher.fileChanged.connect(self._schedule_project_file_check)
        self._project_watcher.directoryChanged.connect(self._schedule_project_file_check)
        self._project_watch_timer = QTimer(self)
        self._project_watch_timer.setSingleShot(True)
        self._project_watch_timer.setInterval(400)
        self._project_watch_timer.timeout.connect(self._check_watched_project_file)

        # Central container: Update Banner + Song Minimap + Quick Page Bar + Tabs + Transport
        central = QWidget(self)
        c_layout = QVBoxLayout(central)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(0)

        self.update_banner = UpdateBanner(central)
        self.update_banner.install_requested.connect(self._download_and_install_update)
        self.update_banner.open_release_page_requested.connect(self._open_release_page)
        self.update_banner.skip_version_requested.connect(self._skip_update_version)

        # Top Navigation Strip: Song Overview Minimap + Quick Page Jump Bar
        nav_box = QWidget(central)
        nav_box.setStyleSheet("background-color: #1b1e25; border-bottom: 1px solid #353b47;")
        nav_layout = QVBoxLayout(nav_box)
        nav_layout.setContentsMargins(8, 6, 8, 6)
        nav_layout.setSpacing(4)

        self.minimap = SongMinimapWidget(self.audio, nav_box)
        self.minimap.jump_requested.connect(self._on_minimap_jump)
        self.minimap.scrub_drag_started.connect(self.audio.begin_scrub_drag)
        self.minimap.scrub_drag_ended.connect(self.audio.end_scrub_drag)
        nav_layout.addWidget(self.minimap)

        self._page_bar_layout = QHBoxLayout()
        self._page_bar_layout.setContentsMargins(0, 0, 0, 0)
        self._page_bar_layout.setSpacing(4)
        self._rebuild_page_buttons()
        nav_layout.addLayout(self._page_bar_layout)

        # Tabs: Tap Sync (modular), Lyrics Wiping, Display / Remove, Finishing
        self._tabs = QTabWidget(central)
        self.tap_sync_view = TapSyncView(self.audio, self._tabs)
        self.wiping_view = LyricsWipingView(self.audio, self._tabs)
        self.display_view = DisplayRemoveView(self._tabs)
        self.finishing_view = FinishingView(self._tabs)
        self._tabs.addTab(self.tap_sync_view, "Tap Sync")
        self._tabs.addTab(self.wiping_view, "Lyrics Wiping (Manual Alignment)")
        self._tabs.addTab(self.display_view, "Display / Remove Window")
        self._tabs.addTab(self.finishing_view, "Finishing")
        self._tabs.setCurrentWidget(self.wiping_view)
        self._tabs.currentChanged.connect(self._sync_minimap_from_active_tab)

        transport = self._build_transport_bar()

        c_layout.addWidget(self.update_banner)
        c_layout.addWidget(nav_box)
        c_layout.addWidget(self._tabs, 1)
        c_layout.addWidget(transport)
        self.setCentralWidget(central)

        # Windowless (frameless) floating 16:9 Live Preview overlay — drag & resize anywhere, no docking
        self.preview_win = FloatingPreviewWindow(self)
        self.preview_win.kbp_dropped.connect(self._open_project_path)
        self._preview_positioned = False
        self._preview_user_enabled = True
        self._preview_programmatic_hide = False

        self.setAcceptDrops(True)

        self.setStatusBar(QStatusBar(self))
        self._settings = make_app_settings()
        saved_auto_reset = self._settings.value("auto_reset_display", True, type=bool)
        self.wiping_view.set_auto_reset_display(saved_auto_reset)
        self.display_view.set_auto_reset_display(saved_auto_reset)
        saved_scrub = self._settings.value("scrub_audio_enabled", False, type=bool)
        self._scrub_audio_cb.blockSignals(True)
        self._scrub_audio_cb.setChecked(saved_scrub)
        self._scrub_audio_cb.blockSignals(False)
        self.audio.set_scrub_audio_enabled(saved_scrub)
        saved_speed = self._settings.value("playback_speed", "100%", type=str)
        if saved_speed in PLAYBACK_SPEED_MAP:
            self._speed_combo.setCurrentText(saved_speed)
        self._preview_user_enabled = self._settings.value("preview_visible", True, type=bool)
        self._preview_btn.blockSignals(True)
        self._preview_btn.setChecked(self._preview_user_enabled)
        self._preview_btn.blockSignals(False)
        self._build_menus()
        self._act_preview.blockSignals(True)
        self._act_preview.setChecked(self._preview_user_enabled)
        self._act_preview.blockSignals(False)
        self._wire_signals()
        self._refresh_actions()

        if initial_file:
            p_init = Path(initial_file)
            suf = p_init.suffix.lower()
            if suf == ".mjkp":
                self.open_mjkp(
                    p_init,
                    main_audio_override=initial_audio,
                    vocal_stem_override=initial_vocal,
                )
            elif suf == ".txt":
                if self.tap_sync_view.load_lyrics_txt(p_init):
                    if initial_audio and Path(initial_audio).exists():
                        if self.audio.load_main(initial_audio):
                            self._set_main_audio_missing_hint(False)
                    if initial_vocal and Path(initial_vocal).exists():
                        self.audio.load_vocal_stem(initial_vocal)
                    self._tabs.setCurrentWidget(self.tap_sync_view)
                    self._refresh_actions()
            else:
                self.open_kbp(
                    initial_file,
                    main_audio_override=initial_audio,
                    vocal_stem_override=initial_vocal,
                )
        else:
            if initial_audio and Path(initial_audio).exists():
                if self.audio.load_main(initial_audio):
                    self._set_main_audio_missing_hint(False)
            if initial_vocal and Path(initial_vocal).exists():
                self.audio.load_vocal_stem(initial_vocal)

        if initial_instrumental and Path(initial_instrumental).exists():
            self.audio.load_instrumental(initial_instrumental)

        if any((initial_instrumental, initial_ass_out, initial_video_out, initial_cover)):
            self.finishing_view.apply_launch_context(
                instrumental_path=initial_instrumental,
                ass_out_path=initial_ass_out,
                video_out_path=initial_video_out,
                cover_path=initial_cover,
            )

        if initial_audio_source:
            self._select_audio_source(initial_audio_source)

        if initial_tab:
            tab_map = {
                "tap": self.tap_sync_view,
                "tap_sync": self.tap_sync_view,
                "wiping": self.wiping_view,
                "display": self.display_view,
                "finishing": self.finishing_view,
            }
            target_tab = tab_map.get(initial_tab.strip().lower())
            if target_tab is not None:
                self._tabs.setCurrentWidget(target_tab)

        QTimer.singleShot(2500, self._maybe_auto_check_updates)

    def _rebuild_page_buttons(self) -> None:
        while self._page_bar_layout.count():
            item = self._page_bar_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._page_buttons.clear()

        lbl = QLabel("Jump to Page:")
        lbl.setStyleSheet("color: #9aa5b1; font-size: 11px;")
        self._page_bar_layout.addWidget(lbl)

        btn_prev = QPushButton("◀")
        btn_prev.setFixedSize(26, 22)
        btn_prev.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_prev.setToolTip("Previous Page")
        btn_prev.clicked.connect(lambda: self._step_page(-1))
        self._page_bar_layout.addWidget(btn_prev)

        if self.project:
            for p_idx in range(len(self.project.pages)):
                btn = QPushButton(f"P{p_idx + 1}")
                btn.setCheckable(True)
                btn.setFixedHeight(22)
                btn.setMinimumWidth(34)
                btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn.clicked.connect(lambda _checked=False, idx=p_idx: self.jump_to_page(idx))
                self._page_bar_layout.addWidget(btn)
                self._page_buttons.append(btn)

        btn_next = QPushButton("▶")
        btn_next.setFixedSize(26, 22)
        btn_next.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_next.setToolTip("Next Page")
        btn_next.clicked.connect(lambda: self._step_page(1))
        self._page_bar_layout.addWidget(btn_next)

        self._page_bar_layout.addStretch()
        hint = QLabel("Right-drag to pan  •  Ctrl+Wheel to zoom")
        hint.setStyleSheet("color: #7c8796; font-size: 11px;")
        self._page_bar_layout.addWidget(hint)

    def _highlight_page_button(self, page_idx: int) -> None:
        for i, btn in enumerate(self._page_buttons):
            btn.setChecked(i == page_idx)
        self.minimap.set_selected_page(page_idx)

    def _step_page(self, delta: int) -> None:
        if not self.project or not self.project.pages:
            return
        cur = self.display_view.canvas.selected_page
        nxt = max(0, min(len(self.project.pages) - 1, cur + delta))
        self.jump_to_page(nxt)

    def jump_to_page(self, page_idx: int) -> None:
        if not self.project or not (0 <= page_idx < len(self.project.pages)):
            return
        page = self.project.pages[page_idx]
        self._highlight_page_button(page_idx)
        self.wiping_view.set_selection(page_idx, 0, center=True)
        self.display_view.set_selection(page_idx, 0, scroll_to=True)
        self._scrub_to(float(page.first_syl_start))

    def _on_minimap_jump(self, cs: float) -> None:
        # Center active view on cs and move playhead there
        self.wiping_view.jump_to_cs(cs)
        self.display_view.jump_to_cs(cs)
        self._scrub_to(cs)
        # Also select the page containing cs if any
        if self.project:
            for p_idx, page in enumerate(self.project.pages):
                if page.display_start <= cs <= page.display_end:
                    self._highlight_page_button(p_idx)
                    self.wiping_view.set_selection(p_idx, 0, center=False)
                    self.display_view.set_selection(p_idx, 0, scroll_to=False)
                    break
        if self._tabs.currentWidget() is self.tap_sync_view:
            self.tap_sync_view.setFocus()

    def _sync_minimap_from_active_tab(self) -> None:
        if hasattr(self, "finishing_view"):
            self.finishing_view._check_watched_ass_changed()
        cs = self.audio.smooth_position_cs
        cur_tab = self._tabs.currentWidget()
        if hasattr(self, "_act_play"):
            # Let TapSyncView own Space press+release directly while on the Tap Sync tab
            self._act_play.setEnabled(cur_tab is not self.tap_sync_view)
        if cur_tab is not self.tap_sync_view and self.tap_sync_view.is_syncing:
            self.tap_sync_view.stop_syncing()
        if cur_tab is self.display_view:
            if self.wiping_view.is_word_adjust_mode:
                self.wiping_view.exit_word_adjust_mode()
            self.preview_win.canvas.set_static_page(None)
            if self._preview_user_enabled and not self.preview_win.isVisible() and self.isVisible():
                self._set_preview_visible(True)
            self.display_view.set_playhead_cs(cs, follow_if_playing=False)
            self.minimap.set_viewport(self.display_view.canvas.scroll_x_cs, self.display_view.canvas.view_span_cs())
        elif cur_tab is self.tap_sync_view:
            if self.wiping_view.is_word_adjust_mode:
                self.wiping_view.exit_word_adjust_mode()
            if self.preview_win.isVisible():
                self._hide_preview_programmatically()
            if self.project is not None and self.tap_sync_view.is_locked:
                self._sync_tap_view_from_project(locked=True)
            self.preview_win.set_outline_wipe_checked(bool(self.tap_sync_view.draft.outline_wipe_enabled))
            self.tap_sync_view.set_playhead_cs(cs)
            self.minimap.set_viewport(*self.tap_sync_view.viewport_window_cs())
            self.tap_sync_view.setFocus()
        elif cur_tab is self.finishing_view:
            if self.wiping_view.is_word_adjust_mode:
                self.wiping_view.exit_word_adjust_mode()
            if self.preview_win.isVisible():
                self._hide_preview_programmatically()
        else:
            self.preview_win.canvas.set_static_page(None)
            if self._preview_user_enabled and not self.preview_win.isVisible() and self.isVisible():
                self._set_preview_visible(True)
            self.wiping_view.set_playhead_cs(cs, follow_if_playing=False)
            self.minimap.set_viewport(self.wiping_view.canvas.scroll_x_cs, self.wiping_view.canvas.view_span_cs())
        if hasattr(self, "_act_undo"):
            self._refresh_actions()

    def _build_transport_bar(self) -> QWidget:
        bar = QFrame(self)
        bar.setObjectName("transportRibbon")
        bar.setStyleSheet(
            "QFrame#transportRibbon { background-color: #20242c; border-top: 1px solid #323846; }"
            "QPushButton { padding: 2px 8px; font-size: 11px; }"
            "QCheckBox, QLabel { font-size: 11px; color: #cbd5e1; }"
        )
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(10, 5, 10, 5)
        layout.setSpacing(10)

        def _div() -> QFrame:
            return make_ribbon_divider(bar)

        def _make_section(title: str) -> Tuple[QVBoxLayout, QHBoxLayout]:
            sec = QVBoxLayout()
            sec.setContentsMargins(0, 0, 0, 0)
            sec.setSpacing(3)
            lbl = QLabel(title, bar)
            lbl.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: bold;")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            sec.addWidget(lbl)
            sec.addLayout(row)
            return sec, row

        # Section 1: Playback
        sec_play, play_row = _make_section("Playback")
        self._play_btn = QPushButton("▶ Play", bar)
        self._play_btn.setFixedWidth(90)
        self._play_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._play_btn.clicked.connect(self.audio.toggle_play)
        play_row.addWidget(self._play_btn)

        self._play_line_btn = QPushButton("Play Line", bar)
        self._play_line_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._play_line_btn.clicked.connect(self._play_selected_line)
        play_row.addWidget(self._play_line_btn)

        self._play_word_btn = QPushButton("Play Word", bar)
        self._play_word_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._play_word_btn.setToolTip("Play the selected word/syllable and stop right at its end")
        self._play_word_btn.clicked.connect(self._play_selected_word)
        play_row.addWidget(self._play_word_btn)

        play_row.addWidget(QLabel("Speed:", bar))
        self._speed_combo = QComboBox(bar)
        self._speed_combo.addItems([label for label, _ in PLAYBACK_SPEED_OPTIONS])
        self._speed_combo.setCurrentText("100%")
        self._speed_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._speed_combo.currentTextChanged.connect(self._on_speed_changed)
        play_row.addWidget(self._speed_combo)

        self._speed_reset_btn = QPushButton("100%", bar)
        self._speed_reset_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._speed_reset_btn.setToolTip("Reset playback speed to 100%")
        self._speed_reset_btn.clicked.connect(self._reset_playback_speed)
        play_row.addWidget(self._speed_reset_btn)

        layout.addLayout(sec_play)
        layout.addWidget(_div())

        # Section 2: Audio
        sec_aud, aud_row = _make_section("Audio")
        self._audio_src_combo = QComboBox(bar)
        self._audio_src_combo.addItem("Main Audio", "main")
        self._audio_src_combo.addItem("Instrumental", "instrumental")
        self._audio_src_combo.addItem("Vocal Stem", "vocal")
        self._audio_src_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._audio_src_combo.currentIndexChanged.connect(self._on_audio_source_combo_changed)
        aud_row.addWidget(self._audio_src_combo)

        self._load_main_btn = QPushButton("Load Main Audio…", bar)
        self._load_main_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._load_main_btn.setToolTip("Load or replace the project's main audio track")
        self._load_main_btn.clicked.connect(self._open_main_audio_dialog)
        aud_row.addWidget(self._load_main_btn)

        self._load_inst_btn = QPushButton("Load Instrumental…", bar)
        self._load_inst_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._load_inst_btn.setToolTip("Load an instrumental track for syncing and rendering")
        self._load_inst_btn.clicked.connect(self._open_instrumental_dialog)
        aud_row.addWidget(self._load_inst_btn)

        self._load_vocal_btn = QPushButton("Load Vocal Stem…", bar)
        self._load_vocal_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._load_vocal_btn.setToolTip("Load an isolated vocal stem for visual/audio alignment")
        self._load_vocal_btn.clicked.connect(self._open_vocal_stem_dialog)
        aud_row.addWidget(self._load_vocal_btn)

        self._scrub_audio_cb = QCheckBox("Scrub Audio", bar)
        self._scrub_audio_cb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scrub_audio_cb.setChecked(False)
        self._scrub_audio_cb.setToolTip("Hear short audio snippets while dragging the playhead")
        self._scrub_audio_cb.toggled.connect(self._on_scrub_audio_toggled)
        aud_row.addWidget(self._scrub_audio_cb)

        layout.addLayout(sec_aud)
        layout.addWidget(_div())

        # Section 3: Preview
        sec_prev, prev_row = _make_section("Preview")
        btn_zin = QPushButton("Zoom +", bar)
        btn_zin.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_zin.clicked.connect(lambda: self._zoom_active(1.25))
        prev_row.addWidget(btn_zin)
        btn_zout = QPushButton("Zoom −", bar)
        btn_zout.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_zout.clicked.connect(lambda: self._zoom_active(0.8))
        prev_row.addWidget(btn_zout)
        btn_zreset = QPushButton("100%", bar)
        btn_zreset.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_zreset.setToolTip("Reset Zoom to 100% (Ctrl+0)")
        btn_zreset.clicked.connect(self._reset_zoom_active)
        prev_row.addWidget(btn_zreset)

        self._preview_btn = QPushButton("16:9 Preview", bar)
        self._preview_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._preview_btn.setCheckable(True)
        self._preview_btn.setChecked(True)
        self._preview_btn.toggled.connect(self._set_preview_visible)
        prev_row.addWidget(self._preview_btn)

        layout.addLayout(sec_prev)

        layout.addStretch()
        self._time_lbl = QLabel("00:00.00 / 00:00.00 (0 cs)", bar)
        self._time_lbl.setStyleSheet("font-family: Consolas; font-size: 13px; color: #e2e8f0;")
        layout.addWidget(self._time_lbl)
        return bar

    def _build_menus(self) -> None:
        mb = self.menuBar()

        m_file = mb.addMenu("&File")
        act_new = QAction("&New Project", self)
        act_new.setShortcut(QKeySequence.StandardKey.New)
        act_new.triggered.connect(self.new_project)
        m_file.addAction(act_new)

        act_new_win = QAction("New &Window", self)
        act_new_win.setShortcut(QKeySequence("Ctrl+Shift+N"))
        act_new_win.triggered.connect(lambda: self._launch_new_window())
        m_file.addAction(act_new_win)

        act_open = QAction("&Open .kbp…", self)
        act_open.setShortcut(QKeySequence.StandardKey.Open)
        act_open.triggered.connect(self._open_dialog)
        m_file.addAction(act_open)

        act_organizer = QAction("&Project Organizer (Saved Projects && Autosaves)…", self)
        act_organizer.triggered.connect(self._open_project_organizer)
        m_file.addAction(act_organizer)

        m_file.addSeparator()

        self._act_save = QAction("&Save", self)
        self._act_save.setShortcut(QKeySequence.StandardKey.Save)
        self._act_save.triggered.connect(self.save_kbp)
        m_file.addAction(self._act_save)

        self._act_save_as = QAction("Save &As…", self)
        self._act_save_as.setShortcut(QKeySequence.StandardKey.SaveAs)
        self._act_save_as.triggered.connect(self.save_kbp_as)
        m_file.addAction(self._act_save_as)

        m_file.addSeparator()
        act_main_audio = QAction("Load &Main Audio…", self)
        act_main_audio.triggered.connect(self._open_main_audio_dialog)
        m_file.addAction(act_main_audio)

        act_inst = QAction("Load &Instrumental Audio…", self)
        act_inst.triggered.connect(self._open_instrumental_dialog)
        m_file.addAction(act_inst)

        act_vocal = QAction("Load &Vocal Stem Audio…", self)
        act_vocal.triggered.connect(self._open_vocal_stem_dialog)
        m_file.addAction(act_vocal)

        m_file.addSeparator()
        act_exit = QAction("E&xit", self)
        act_exit.triggered.connect(self.close)
        m_file.addAction(act_exit)

        m_edit = mb.addMenu("&Edit")
        self._act_undo = QAction("&Undo", self)
        self._act_undo.setShortcut(QKeySequence("Ctrl+Z"))
        self._act_undo.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self._act_undo.triggered.connect(self.undo)
        m_edit.addAction(self._act_undo)

        self._act_redo = QAction("&Redo", self)
        self._act_redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        self._act_redo.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self._act_redo.triggered.connect(self.redo)
        m_edit.addAction(self._act_redo)

        m_edit.addSeparator()
        act_shift_all = QAction("Shift Whole &Track (±cs)…", self)
        act_shift_all.triggered.connect(self._shift_whole_track)
        m_edit.addAction(act_shift_all)

        act_shift_page = QAction("Shift Selected &Page (±cs)…", self)
        act_shift_page.triggered.connect(self._shift_selected_page)
        m_edit.addAction(act_shift_page)

        self._act_dup_line = QAction("Duplicate Selected &Line", self)
        self._act_dup_line.triggered.connect(self.wiping_view._duplicate_selected_line)
        m_edit.addAction(self._act_dup_line)

        self._act_move_line_up = QAction("Move Selected Line &Up", self)
        self._act_move_line_up.setShortcut(QKeySequence("Alt+Up"))
        self._act_move_line_up.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self._act_move_line_up.triggered.connect(lambda: self._move_selected_line(-1))
        m_edit.addAction(self._act_move_line_up)

        self._act_move_line_down = QAction("Move Selected Line D&own", self)
        self._act_move_line_down.setShortcut(QKeySequence("Alt+Down"))
        self._act_move_line_down.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self._act_move_line_down.triggered.connect(lambda: self._move_selected_line(1))
        m_edit.addAction(self._act_move_line_down)

        self._act_dup_page = QAction("&Duplicate Selected Page", self)
        self._act_dup_page.setShortcut(QKeySequence("Ctrl+D"))
        self._act_dup_page.triggered.connect(self.wiping_view._duplicate_selected_page)
        m_edit.addAction(self._act_dup_page)

        m_edit.aboutToShow.connect(self._update_edit_menu_labels)

        m_edit.addSeparator()
        self._act_word_adjust = QAction("&Word Adjust Mode (Enter)", self)
        self._act_word_adjust.setCheckable(True)
        self._act_word_adjust.toggled.connect(self._toggle_word_adjust_from_menu)
        m_edit.addAction(self._act_word_adjust)

        m_win = mb.addMenu("&Windows")
        act_reset_all = QAction("&Reset All Windows to Default", self)
        act_reset_all.triggered.connect(lambda: self.display_view._reset_windows(all_pages=True))
        m_win.addAction(act_reset_all)

        act_opt_all = QAction("&Optimized Windows (All Pages)", self)
        act_opt_all.triggered.connect(lambda: self.display_view._optimize_windows(all_pages=True))
        m_win.addAction(act_opt_all)

        m_view = mb.addMenu("&View")
        self._act_preview = QAction("&16:9 Live Preview", self)
        self._act_preview.setCheckable(True)
        self._act_preview.setChecked(True)
        self._act_preview.setShortcut(QKeySequence("F9"))
        self._act_preview.toggled.connect(self._set_preview_visible)
        m_view.addAction(self._act_preview)

        act_reset_zoom = QAction("&Reset Zoom (100%)", self)
        act_reset_zoom.setShortcut(QKeySequence("Ctrl+0"))
        act_reset_zoom.triggered.connect(self._reset_zoom_active)
        m_view.addAction(act_reset_zoom)

        m_help = mb.addMenu("&Help")
        act_check_updates = QAction("Check for &Updates…", self)
        act_check_updates.triggered.connect(lambda: self._check_for_updates(manual=True))
        m_help.addAction(act_check_updates)

        self._act_auto_updates = QAction("Check for Updates &Automatically on Startup", self)
        self._act_auto_updates.setCheckable(True)
        self._act_auto_updates.setChecked(self._settings.value("updates/auto_check", True, type=bool))
        self._act_auto_updates.toggled.connect(self._on_auto_update_toggled)
        m_help.addAction(self._act_auto_updates)

        m_help.addSeparator()
        act_about = QAction(f"&About {APP_NAME}…", self)
        act_about.triggered.connect(self._open_about_dialog)
        m_help.addAction(act_about)

        self.preview_win.visibility_changed.connect(self._on_preview_visibility_changed)
        self.preview_win.outline_wipe_toggled.connect(self._on_outline_wipe_toggled)

        self._act_play = QAction("Play / Pause", self)
        self._act_play.setShortcut(QKeySequence(Qt.Key.Key_Space))
        self._act_play.triggered.connect(self._on_space_pressed)
        self.addAction(self._act_play)

        act_clear_sel = QAction("Clear Selection / Exit Word Adjust", self)
        act_clear_sel.setShortcut(QKeySequence(Qt.Key.Key_Escape))
        act_clear_sel.triggered.connect(self._on_escape_pressed)
        self.addAction(act_clear_sel)

    def _wire_signals(self) -> None:
        self.audio.position_changed_float.connect(self._on_playhead_moved)
        self.audio.state_changed.connect(lambda playing: self._play_btn.setText("⏸ Pause" if playing else "▶ Play"))
        self.audio.waveform_loaded.connect(self._on_waveform_loaded)

        self.display_view.playhead_scrubbed.connect(self._scrub_to)
        self.display_view.scrub_drag_started.connect(self.audio.begin_scrub_drag)
        self.display_view.scrub_drag_ended.connect(self.audio.end_scrub_drag)
        self.wiping_view.playhead_scrubbed.connect(self._scrub_to)
        self.wiping_view.scrub_drag_started.connect(self.audio.begin_scrub_drag)
        self.wiping_view.scrub_drag_ended.connect(self.audio.end_scrub_drag)
        self.tap_sync_view.playhead_scrubbed.connect(self._scrub_to)
        self.tap_sync_view.scrub_drag_started.connect(self.audio.begin_scrub_drag)
        self.tap_sync_view.scrub_drag_ended.connect(self.audio.end_scrub_drag)
        self.tap_sync_view.project_built.connect(self._on_tap_sync_project_built)
        self.tap_sync_view.status_message.connect(self.statusBar().showMessage)
        self.tap_sync_view.main_audio_status_changed.connect(self._on_tap_sync_main_audio_status)
        self.tap_sync_view.dirty_changed.connect(lambda _d: self._refresh_actions())
        self.tap_sync_view.history_changed.connect(self._refresh_actions)
        self.tap_sync_view.open_project_requested.connect(self._open_project_path)
        self.tap_sync_view.save_project_requested.connect(self.save_kbp)
        self.tap_sync_view.preview_page_changed.connect(self._update_tap_sync_preview)

        self.display_view.viewport_changed.connect(self._on_display_viewport)
        self.wiping_view.viewport_changed.connect(self._on_wiping_viewport)

        self.display_view.selection_changed.connect(self._on_display_selection)
        self.wiping_view.selection_changed.connect(self._on_wiping_selection)

        self.display_view.project_mutated.connect(self._on_project_mutated)
        self.wiping_view.project_mutated.connect(self._on_project_mutated)
        self.finishing_view.status_message.connect(self.statusBar().showMessage)
        self.finishing_view.outline_wipe_toggled.connect(self._on_outline_wipe_toggled)
        self.finishing_view.ass_styling_captured.connect(self._on_ass_styling_captured)
        self.finishing_view.set_save_callback(self.save_kbp)

        self.display_view.auto_reset_display_changed.connect(self._on_auto_reset_display_changed)
        self.wiping_view.auto_reset_display_changed.connect(self._on_auto_reset_display_changed)

        self.wiping_view.play_line_requested.connect(self.audio.play_range)
        self.wiping_view.play_word_requested.connect(self.audio.play_range)
        self.wiping_view.word_adjust_mode_changed.connect(self._on_word_adjust_mode_changed)
        self.wiping_view.border_warnings_changed.connect(self._on_border_warnings_changed)
        self.wiping_view.margins_preview_changed.connect(self._on_margins_preview_changed)

    def _on_border_warnings_changed(self) -> None:
        if self.preview_win.isVisible():
            self.preview_win.canvas.update()

    def _on_margins_preview_changed(self) -> None:
        self.preview_win.canvas.invalidate_cache()
        if self.preview_win.isVisible():
            self.preview_win.canvas.update()

    def _on_auto_reset_display_changed(self, enabled: bool) -> None:
        self._settings.setValue("auto_reset_display", bool(enabled))
        self._settings.sync()
        self.wiping_view.set_auto_reset_display(enabled)
        self.display_view.set_auto_reset_display(enabled)
        if enabled and self.project is not None:
            self.project.optimize_windows(
                optimized_lead_in_cs=self.display_view.optimized_lead_in_cs,
                gap_threshold_cs=self.display_view.gap_threshold_cs,
            )
            self._on_project_mutated("Auto Reset Display (with ➣➣➣ Optimization)")

    def _on_scrub_audio_toggled(self, enabled: bool) -> None:
        self.audio.set_scrub_audio_enabled(enabled)
        if hasattr(self, "_settings"):
            self._settings.setValue("scrub_audio_enabled", bool(enabled))
            self._settings.sync()

    def _on_waveform_loaded(self) -> None:
        self.wiping_view.canvas.invalidate_wave_cache()
        self.wiping_view.canvas.update()
        self.minimap.invalidate_cache()
        self._update_time_label()

    def _on_display_viewport(self, start_cs: float, span_cs: float) -> None:
        if self._tabs.currentWidget() is self.display_view:
            self.minimap.set_viewport(start_cs, span_cs)

    def _on_wiping_viewport(self, start_cs: float, span_cs: float) -> None:
        if self._tabs.currentWidget() is self.wiping_view:
            self.minimap.set_viewport(start_cs, span_cs)

    def _scrub_to(self, cs: float) -> None:
        self.audio.set_position_cs(cs, scrub_audio=True)
        self._on_playhead_moved(cs)

    def _effective_duration_cs(self) -> int:
        if self.audio.duration_cs > 0:
            return int(self.audio.duration_cs)
        if self.project is not None:
            return int(self.project.total_duration_cs)
        return 0

    def _update_time_label(self, cs: Optional[float] = None) -> None:
        if cs is None:
            cs = self.audio.smooth_position_cs
        cur_str = format_time_cs(cs, include_cs_suffix=False)
        end_str = format_time_cs(self._effective_duration_cs(), include_cs_suffix=False)
        lbl_text = f"{cur_str} / {end_str} ({int(round(cs))} cs)"
        if getattr(self, "_last_time_lbl_text", None) != lbl_text:
            self._last_time_lbl_text = lbl_text
            self._time_lbl.setText(lbl_text)

    def _on_playhead_moved(self, cs: float) -> None:
        playing = self.audio.is_playing
        self._update_time_label(cs)
        cur = self._tabs.currentWidget()
        if cur is self.display_view:
            self.display_view.set_playhead_cs(cs, follow_if_playing=playing)
        elif cur is self.tap_sync_view:
            self.tap_sync_view.set_playhead_cs(cs)
            v_start, v_span = self.tap_sync_view.viewport_window_cs()
            self.minimap.set_viewport(v_start, v_span)
        elif cur is self.wiping_view:
            self.wiping_view.set_playhead_cs(cs, follow_if_playing=playing)
        if self.preview_win.isVisible():
            self.preview_win.canvas.set_time_cs(cs)
        self.minimap.set_playhead_cs(cs)

    def _on_display_selection(self, page_idx: int, line_idx: int) -> None:
        self._highlight_page_button(page_idx)
        self.wiping_view.set_selection(page_idx, line_idx, center=True)

    def _on_wiping_selection(self, page_idx: int, line_idx: int) -> None:
        self._highlight_page_button(page_idx)
        self.display_view.set_selection(page_idx, line_idx, scroll_to=True)

    def _on_speed_changed(self, text: str) -> None:
        rate = PLAYBACK_SPEED_MAP.get(text, 1.0)
        self.audio.set_playback_rate(rate)
        if hasattr(self, "_settings"):
            self._settings.setValue("playback_speed", text)
            self._settings.sync()

    def _reset_playback_speed(self) -> None:
        if self._speed_combo.currentText() != "100%":
            self._speed_combo.setCurrentText("100%")
        else:
            self._on_speed_changed("100%")

    def _zoom_active(self, factor: float) -> None:
        cur = self._tabs.currentWidget()
        if cur is self.display_view:
            self.display_view.zoom(factor)
        elif cur is self.tap_sync_view:
            self.tap_sync_view.zoom(factor)
            self.minimap.set_viewport(*self.tap_sync_view.viewport_window_cs())
        elif cur is self.wiping_view:
            self.wiping_view.zoom(factor)

    def _reset_zoom_active(self) -> None:
        cur = self._tabs.currentWidget()
        if cur is self.display_view:
            self.display_view.reset_zoom()
        elif cur is self.tap_sync_view:
            self.tap_sync_view.reset_zoom()
            self.minimap.set_viewport(*self.tap_sync_view.viewport_window_cs())
        elif cur is self.wiping_view:
            self.wiping_view.reset_zoom()

    def _play_selected_line(self) -> None:
        if not self.project or not self.project.pages:
            return
        p_idx = self.wiping_view.canvas.page_idx
        l_idx = self.wiping_view.canvas.line_idx
        if 0 <= p_idx < len(self.project.pages) and 0 <= l_idx < len(self.project.pages[p_idx].lines):
            ln = self.project.pages[p_idx].lines[l_idx]
            self.audio.play_range(max(0, ln.first_syl_start - 15), ln.last_syl_end)

    def _play_selected_word(self) -> None:
        self.wiping_view.play_current_word()

    def _update_edit_menu_labels(self) -> None:
        on_wiping = self._tabs.currentWidget() is self.wiping_view
        has_proj = self.project is not None and bool(self.project.pages)
        self._act_dup_line.setText("Duplicate Selected &Line")
        self._act_dup_page.setText("&Duplicate Selected Page")
        self._act_dup_line.setEnabled(has_proj and on_wiping)
        self._act_dup_page.setEnabled(has_proj and on_wiping)
        self._act_move_line_up.setEnabled(has_proj and on_wiping)
        self._act_move_line_down.setEnabled(has_proj and on_wiping)

    def _toggle_word_adjust_from_menu(self, checked: bool) -> None:
        if checked:
            if self._tabs.currentWidget() is not self.wiping_view:
                self._tabs.setCurrentWidget(self.wiping_view)
            self.wiping_view.enter_word_adjust_mode()
        else:
            self.wiping_view.exit_word_adjust_mode()

    def _on_word_adjust_mode_changed(self, active: bool) -> None:
        self._act_word_adjust.blockSignals(True)
        self._act_word_adjust.setChecked(active)
        self._act_word_adjust.blockSignals(False)

    def _on_space_pressed(self) -> None:
        fw = QApplication.focusWidget()
        if isinstance(fw, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox, QComboBox)):
            return
        if self._tabs.currentWidget() is self.wiping_view and self.wiping_view.is_word_adjust_mode:
            if self.audio.is_playing:
                self.audio.pause()
            else:
                self.wiping_view.play_current_word()
        else:
            self.audio.toggle_play()

    def _on_escape_pressed(self) -> None:
        if self._tabs.currentWidget() is self.tap_sync_view and self.tap_sync_view.is_syncing:
            self.tap_sync_view.stop_syncing()
        elif self.wiping_view.is_word_adjust_mode:
            self.wiping_view.exit_word_adjust_mode()
        else:
            self.wiping_view.canvas.clear_selection()

    def _on_tap_sync_main_audio_status(self, loaded: bool, raw_path: str) -> None:
        self._set_main_audio_missing_hint(not loaded, raw_path)
        if loaded and self.audio.vocal_path is None and self._audio_src_combo.currentIndex() != 0:
            self._audio_src_combo.setCurrentIndex(0)

    @staticmethod
    def _suggest_kbp_filename(proj: KbpProject, audio_path: Optional[Path] = None) -> str:
        return suggest_project_filename(
            proj.header.artist,
            proj.header.title,
            ext=".kbp",
            audio_path=audio_path,
            fallback_stem="untitled",
        )

    def _sync_tap_view_from_project(self, locked: bool = True, reason: str = "") -> None:
        if self.project is None:
            return
        self.tap_sync_view.load_synced_project(
            self.project,
            audio_path=str(self.audio.main_path) if self.audio.main_path else "",
            vocal_path=str(self.audio.vocal_path) if self.audio.vocal_path else "",
            locked=locked,
            reason=reason or ("Synced .kbp imported" if not self.tap_sync_view._lock_reason else self.tap_sync_view._lock_reason),
        )

    def _launch_new_window(self, file_path: Optional[str | Path] = None) -> bool:
        """Spawn a separate instance of Matt Joy Karaoke Builder (optionally opening a file)."""
        if getattr(sys, "frozen", False):
            args = [str(Path(file_path))] if file_path is not None else []
            workdir = str(Path(sys.executable).resolve().parent)
        else:
            script = str(Path(__file__).resolve().parents[2] / "main.py")
            args = [script]
            if file_path is not None:
                args.append(str(Path(file_path)))
            workdir = str(Path(script).parent)
        ok = QProcess.startDetached(sys.executable, args, workdir)
        if not ok:
            QMessageBox.warning(
                self,
                "Could Not Open New Window",
                "Failed to launch a new instance of Matt Joy Karaoke Builder.",
            )
        return ok

    def _finalize_kbp_save(self, target_path: Optional[Path] = None) -> bool:
        """Atomically save self.project, persist companion sidecar/vocal metadata, and sync views."""
        if self.project is None:
            return False
        self.project.header.ensure_default_comments()
        try:
            saved = self.project.save(target_path)
        except OSError as exc:
            QMessageBox.critical(self, "Save Failed", f"Could not save project file:\n{exc}")
            return False
        self._source_mjkp_path = None
        self._watch_project_file(saved)
        sidecar_err = self._save_extended_palette_for_project(saved, self.project.header.extended_palette)
        register_saved_project(saved)
        if self.audio.vocal_path:
            self._save_vocal_stem_for_project(saved, self.audio.vocal_path, audio_path=self.audio.main_path)
        self.history.mark_saved()
        self._sync_tap_view_from_project(locked=True, reason="Sync saved")
        self.finishing_view.set_project(self.project, reset_state=False, source_mjkp_path=None)
        self._refresh_actions()
        if sidecar_err:
            QMessageBox.warning(
                self,
                "Sidecar Save Warning",
                f"Saved {saved.name}, but the companion .mjkp sidecar could not be updated:\n{sidecar_err}",
            )
        return True

    def _on_tap_sync_project_built(
        self,
        proj: KbpProject,
        vocal_path: str,
        target_format: str = "kbp",
    ) -> None:
        existing_source = self.project.source_path if self.project is not None else None
        existing_mjkp = self._source_mjkp_path
        if existing_source is not None:
            proj.source_path = existing_source
        existing_target = existing_source or existing_mjkp

        if (
            target_format == "mjkp"
            and existing_target is None
            and not proj.header.extended_palette.enabled
            and self.tap_sync_view.draft.extended_palette is None
        ):
            proj.header.set_extended_palette_enabled(True)
            self.tap_sync_view.draft.extended_palette = proj.header.extended_palette.to_dict()

        self.project = proj
        if existing_target is not None:
            self.history.push("Update from Tap Sync", proj)
        else:
            self.history.reset(proj, label="Build Project from Tap Sync")
            self.history.mark_dirty()
        self.tap_sync_view.set_synced_project_active(True)
        self._bind_project_to_views(preserve_view=False)
        self._rebuild_page_buttons()
        if proj.header.audio_path and (self.audio.main_path is None or str(self.audio.main_path) != proj.header.audio_path):
            loaded = self.audio.load_main(proj.header.audio_path)
            self._set_main_audio_missing_hint(not loaded, proj.header.audio_path)
        if vocal_path and (self.audio.vocal_path is None or str(self.audio.vocal_path) != vocal_path):
            self.audio.load_vocal_stem(vocal_path)
        self._tabs.setCurrentWidget(self.wiping_view)
        if proj.pages:
            self._highlight_page_button(0)
            self._scrub_to(0.0)
        self._sync_minimap_from_active_tab()
        self._refresh_actions()

        if existing_target is not None and (target_format == "mjkp" or existing_source is not None):
            reply = QMessageBox.question(
                self,
                "Save Updated Project",
                f"Apply and save the updated sync to '{existing_target.name}' now?\n\n"
                "(Choose No to review it in Lyrics Wiping first and press Ctrl+S when ready.)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self.save_kbp()
            else:
                self.statusBar().showMessage(
                    f"Applied Tap Sync changes to {existing_target.name} — unsaved (press Ctrl+S to save)",
                    6000,
                )
            return

        if target_format == "mjkp":
            draft_path = self.tap_sync_view.draft_file_path
            if draft_path is not None and not self.tap_sync_view._is_autosave_file(draft_path):
                self._source_mjkp_path = draft_path
                if self.save_kbp():
                    self.statusBar().showMessage(
                        f"Saved synced {draft_path.name} ({len(proj.pages)} pages) — Tap Sync frozen",
                        6000,
                    )
                return

            if self.tap_sync_view.source_kbp_path is not None:
                default_target = str(self.tap_sync_view.source_kbp_path.with_suffix(".mjkp"))
            else:
                default_dir = self.audio.main_path.parent if self.audio.main_path else None
                suggested_name = Path(self._suggest_kbp_filename(proj, self.audio.main_path)).with_suffix(".mjkp").name
                default_target = str(default_dir / suggested_name) if default_dir else suggested_name
            save_path, _ = QFileDialog.getSaveFileName(
                self,
                "Save Synced MJKP Project",
                default_target,
                "Matt Joy Karaoke Project (*.mjkp)",
            )
            if save_path:
                target = Path(save_path)
                if target.suffix.lower() != ".mjkp":
                    target = target.with_suffix(".mjkp")
                self._source_mjkp_path = target
                if self.save_kbp():
                    self.statusBar().showMessage(
                        f"Saved synced {target.name} ({len(proj.pages)} pages) — Tap Sync frozen",
                        6000,
                    )
            else:
                self.statusBar().showMessage(
                    f"Continued in MJKB ({len(proj.pages)} pages) — unsaved (press Ctrl+S to save)",
                    6000,
                )
            return

        # Legacy .kbp path: prompt to save immediately so the newly built KBP is safely on disk
        if self.tap_sync_view.source_kbp_path is not None:
            default_target = str(self.tap_sync_view.source_kbp_path)
        else:
            default_dir = self.audio.main_path.parent if self.audio.main_path else None
            suggested_name = self._suggest_kbp_filename(proj, self.audio.main_path)
            default_target = str(default_dir / suggested_name) if default_dir else suggested_name
        save_path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Built KBP Project",
            default_target,
            "Karaoke Builder Projects (*.kbp)",
        )
        if save_path:
            if self._finalize_kbp_save(Path(save_path)):
                self.statusBar().showMessage(
                    f"Built and saved {Path(save_path).name} ({len(proj.pages)} pages) — Tap Sync frozen",
                    6000,
                )
        else:
            self.statusBar().showMessage(
                f"Built KBP project ({len(proj.pages)} pages) — unsaved (press Ctrl+S to save)",
                6000,
            )

    def _has_open_project(self) -> bool:
        return self.project is not None or bool(self.tap_sync_view.draft.pages)

    def _open_project_path(self, path_str: str) -> None:
        p = Path(path_str)
        if not p.exists():
            QMessageBox.warning(self, "File Not Found", f"Project file no longer exists:\n{path_str}")
            return
        if self._has_open_project():
            if self._launch_new_window(p):
                self.statusBar().showMessage(f"Opened {p.name} in a new window", 4000)
            return
        suf = p.suffix.lower()
        if suf == ".mjkp":
            self.open_mjkp(p)
        elif suf == ".txt":
            if self.tap_sync_view.load_lyrics_txt(p):
                self._tabs.setCurrentWidget(self.tap_sync_view)
                self._refresh_actions()
        else:
            self.open_kbp(p)

    def _open_project_organizer(self) -> None:
        self.tap_sync_view.open_project_organizer()

    def new_project(self) -> None:
        if self._has_unsaved_changes():
            reply = QMessageBox.warning(
                self,
                "New Project",
                "You have unsaved changes. Do you want to save before starting a fresh project?",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )
            if reply == QMessageBox.StandardButton.Cancel:
                return
            if reply == QMessageBox.StandardButton.Save and not self.save_kbp():
                return
        if self.wiping_view.is_word_adjust_mode:
            self.wiping_view.exit_word_adjust_mode(restore_view=False)
        if self.tap_sync_view.is_syncing:
            self.tap_sync_view.stop_syncing()
        self.audio.clear_vocal()
        self.audio.clear_instrumental()
        self.audio.clear_main()
        self._sync_audio_source_combo()
        self._set_main_audio_missing_hint(False)
        self.project = None
        self._source_mjkp_path = None
        self._watch_project_file(None)
        self.history = HistoryManager()
        self._coalesce_delta_cs = 0
        self._bind_project_to_views(preserve_view=False)
        self._rebuild_page_buttons()
        archived = self.tap_sync_view.reset_fresh()
        self._tabs.setCurrentWidget(self.tap_sync_view)
        self._refresh_actions()
        msg = "Started a fresh project"
        if archived is not None:
            msg += f" (autosave kept: {archived.name})"
        self.statusBar().showMessage(msg, 4500)

    def _open_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Project",
            "",
            "Karaoke Projects (*.kbp *.mjkp);;Karaoke Builder Projects (*.kbp);;Matt Joy Karaoke Projects (*.mjkp);;All Files (*.*)",
        )
        if path:
            self._open_project_path(path)

    def _default_audio_dir(self) -> str:
        if self.audio.main_path and self.audio.main_path.parent.exists():
            return str(self.audio.main_path.parent)
        if self.project and self.project.source_path:
            return str(self.project.source_path.parent)
        return ""

    def _default_vocal_dir(self) -> str:
        if self.audio.main_path and self.audio.main_path.parent.exists():
            return str(self.audio.main_path.parent)
        if self.tap_sync_view.draft.audio_path:
            p = Path(self.tap_sync_view.draft.audio_path).parent
            if p.exists():
                return str(p)
        return self._default_audio_dir()

    @staticmethod
    def _vocal_stem_key(kbp_path: Path) -> str:
        try:
            return str(kbp_path.resolve()).lower()
        except Exception:
            return str(kbp_path).lower()

    def _load_vocal_stem_map(self) -> Dict[str, str]:
        raw = self._settings.value("vocal_stems_json", "{}", type=str)
        try:
            data = json.loads(raw) if raw else {}
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
        except Exception:
            pass
        return {}

    def _get_saved_vocal_stem(self, kbp_path: Optional[Path] = None, audio_path: Optional[Path | str] = None) -> Optional[str]:
        mapping = self._load_vocal_stem_map()
        if kbp_path is not None:
            hit = mapping.get(self._vocal_stem_key(kbp_path))
            if hit and Path(hit).exists():
                return hit
        if audio_path:
            hit = mapping.get(self._vocal_stem_key(Path(audio_path)))
            if hit and Path(hit).exists():
                return hit
        return None

    def _save_vocal_stem_for_project(
        self,
        kbp_path: Optional[Path],
        vocal_path: str | Path,
        audio_path: Optional[Path | str] = None,
    ) -> None:
        mapping = self._load_vocal_stem_map()
        v_str = str(Path(vocal_path))
        if kbp_path is not None:
            mapping[self._vocal_stem_key(kbp_path)] = v_str
        if audio_path:
            mapping[self._vocal_stem_key(Path(audio_path))] = v_str
        self._settings.setValue("vocal_stems_json", json.dumps(mapping))
        self._settings.sync()

    def _load_extended_palette_map(self) -> Dict[str, Any]:
        raw = self._settings.value("extended_palettes_json", "{}", type=str)
        try:
            data = json.loads(raw) if raw else {}
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {}

    def _get_saved_extended_palette(self, kbp_path: Path) -> Optional[KbpExtendedPalette]:
        sibling_mjkp = kbp_path.with_suffix(".mjkp")
        if sibling_mjkp.is_file():
            try:
                raw = json.loads(sibling_mjkp.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    ext_data = raw.get("extended_palette")
                    if isinstance(ext_data, dict):
                        pal = KbpExtendedPalette.from_dict(ext_data)
                        if pal.enabled:
                            return pal
                    return None
            except Exception:
                pass
        mapping = self._load_extended_palette_map()
        hit = mapping.get(self._vocal_stem_key(kbp_path))
        if isinstance(hit, dict):
            pal = KbpExtendedPalette.from_dict(hit)
            if pal.enabled:
                return pal
        return None

    def _write_synced_mjkp(self, target_mjkp: Path) -> None:
        if self.project is None:
            return
        audio_str = str(self.audio.main_path) if self.audio.main_path else (self.project.header.audio_path or "")
        vocal_str = str(self.audio.vocal_path) if self.audio.vocal_path else ""
        draft = TapSyncDraft.from_kbp_project(
            self.project,
            audio_path=audio_str,
            vocal_path=vocal_str,
            include_synced_kbp=True,
        )
        cur_tap = self.tap_sync_view.draft
        draft.template_kbp_path = cur_tap.template_kbp_path
        draft.latency_enabled = cur_tap.latency_enabled
        draft.latency_cs = cur_tap.latency_cs
        draft.pre_roll_cs = cur_tap.pre_roll_cs
        if target_mjkp.is_file():
            try:
                existing = TapSyncDraft.load_json(target_mjkp)
                if existing.draft_id:
                    draft.draft_id = existing.draft_id
                if existing.template_kbp_path:
                    draft.template_kbp_path = existing.template_kbp_path
                if draft.ass_style_snapshot is None and isinstance(existing.ass_style_snapshot, dict):
                    draft.ass_style_snapshot = existing.ass_style_snapshot
                draft.latency_enabled = existing.latency_enabled
                draft.latency_cs = existing.latency_cs
                draft.pre_roll_cs = existing.pre_roll_cs
            except Exception:
                pass
        draft.save_json(target_mjkp)

    def _get_saved_ass_style_snapshot(self, kbp_path: Path) -> Optional[Dict[str, Any]]:
        sibling_mjkp = kbp_path.with_suffix(".mjkp")
        if sibling_mjkp.is_file():
            try:
                raw = json.loads(sibling_mjkp.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    snap = raw.get("ass_style_snapshot")
                    if isinstance(snap, dict):
                        return snap
            except Exception:
                pass
        return None

    def _on_ass_styling_captured(self, snapshot: Dict[str, Any], ass_path_str: str) -> None:
        if self.project is None or not isinstance(snapshot, dict):
            return
        sync_snapshot_into_kbp_header(self.project.header, snapshot)
        self.tap_sync_view.draft.ass_style_snapshot = self.project.header.ass_style_snapshot
        self.tap_sync_view.draft.extended_palette = (
            self.project.header.extended_palette.to_dict()
            if self.project.header.extended_palette.enabled
            else None
        )
        self.tap_sync_view.draft.outline_wipe_enabled = bool(self.project.header.outline_wipe_enabled)
        self.tap_sync_view.draft.raw_header_lines = list(self.project.header.raw_lines)
        self.tap_sync_view._invalidate_header_cache()
        self.tap_sync_view._teleprompter.invalidate_cache()
        self.history.update_current_header(self.project.header)

        self.preview_win.set_outline_wipe_checked(bool(self.project.header.outline_wipe_enabled))
        self.finishing_view.set_outline_wipe_checked(bool(self.project.header.outline_wipe_enabled))
        self.preview_win.canvas.invalidate_cache()
        self.preview_win.canvas.update()
        if self._tabs.currentWidget() is self.tap_sync_view:
            self._update_tap_sync_preview()
        self.wiping_view.canvas.invalidate_layout_cache()
        self.wiping_view._rebuild_tree(preserve_view=True)
        self.wiping_view.canvas.update()
        self.display_view.canvas.update()

        # Persist silently to .mjkp sidecar WITHOUT touching .kbp or marking undo history dirty
        try:
            if self._source_mjkp_path is not None:
                self._write_synced_mjkp(self._source_mjkp_path)
                self._watch_project_file(self._source_mjkp_path)
            elif self.project.source_path is not None:
                key = self._vocal_stem_key(self.project.source_path)
                if self.project.header.extended_palette.enabled:
                    mapping = self._load_extended_palette_map()
                    mapping[key] = self.project.header.extended_palette.to_dict()
                    self._settings.setValue("extended_palettes_json", json.dumps(mapping))
                    self._settings.sync()
                self._save_outline_wipe_for_project(
                    self.project.source_path,
                    bool(self.project.header.outline_wipe_enabled),
                )
                self._write_synced_mjkp(self.project.source_path.with_suffix(".mjkp"))
        except Exception:
            pass

        if ass_path_str:
            self.statusBar().showMessage(f"Recalled styling from {Path(ass_path_str).name}", 4000)

    def _load_outline_wipe_map(self) -> Dict[str, Any]:
        raw = self._settings.value("outline_wipe_projects_json", "{}", type=str)
        try:
            data = json.loads(raw) if raw else {}
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {}

    def _get_saved_outline_wipe(self, kbp_path: Path) -> bool:
        sibling_mjkp = kbp_path.with_suffix(".mjkp")
        if sibling_mjkp.is_file():
            try:
                raw = json.loads(sibling_mjkp.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and "outline_wipe_enabled" in raw:
                    return bool(raw.get("outline_wipe_enabled", False))
            except Exception:
                pass
        mapping = self._load_outline_wipe_map()
        hit = mapping.get(self._vocal_stem_key(kbp_path))
        if isinstance(hit, bool):
            return hit
        return False

    def _save_outline_wipe_for_project(
        self,
        kbp_path: Optional[Path],
        enabled: bool,
    ) -> None:
        if kbp_path is None:
            return
        mapping = self._load_outline_wipe_map()
        key = self._vocal_stem_key(kbp_path)
        if enabled:
            mapping[key] = True
        else:
            mapping.pop(key, None)
        self._settings.setValue("outline_wipe_projects_json", json.dumps(mapping))
        self._settings.sync()

    def _save_extended_palette_for_project(
        self,
        kbp_path: Optional[Path],
        ext: KbpExtendedPalette,
    ) -> None:
        if kbp_path is None:
            return
        mapping = self._load_extended_palette_map()
        key = self._vocal_stem_key(kbp_path)
        if ext.enabled:
            mapping[key] = ext.to_dict()
        else:
            mapping.pop(key, None)
        self._settings.setValue("extended_palettes_json", json.dumps(mapping))
        self._settings.sync()

        outline_wipe_on = bool(self.project.header.outline_wipe_enabled) if self.project is not None else False
        self._save_outline_wipe_for_project(kbp_path, outline_wipe_on)

        has_snap = bool(self.project is not None and self.project.header.ass_style_snapshot)
        sibling_mjkp = kbp_path.with_suffix(".mjkp")
        if self.project is not None and (ext.enabled or outline_wipe_on or has_snap or sibling_mjkp.is_file()):
            try:
                self._write_synced_mjkp(sibling_mjkp)
            except Exception as exc:
                return str(exc)
        return None

    def _set_main_audio_missing_hint(self, missing: bool, raw_path: str = "") -> None:
        if missing:
            self._load_main_btn.setStyleSheet("background-color: #b45309; color: white; font-weight: bold;")
            detail = f"\nMissing/unreadable path in KBP:\n{raw_path}" if raw_path else "\nNo audio path set in KBP."
            self._load_main_btn.setToolTip(f"Main audio could not be loaded — click to locate it.{detail}")
        else:
            self._load_main_btn.setStyleSheet("")
            self._load_main_btn.setToolTip("Load or replace the project's main audio track")

    def _open_main_audio_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Load Main Audio",
            self._default_audio_dir(),
            "Audio Files (*.mp3 *.flac *.wav *.ogg);;All Files (*.*)",
        )
        if not path:
            return
        if not self.audio.load_main(path):
            QMessageBox.warning(
                self,
                "Audio Load Failed",
                f"Could not read audio file:\n{path}\n\nThe file may be corrupted or in an unsupported format.",
            )
            return
        self._set_main_audio_missing_hint(False)
        if self._audio_src_combo.currentIndex() != 0 and self.audio.vocal_path is None:
            self._audio_src_combo.setCurrentIndex(0)
        if self.project is not None:
            norm = str(Path(path))
            if self.project.header.audio_path != norm:
                self.project.header.set_audio_path(norm)
                self._on_project_mutated(f"Set Main Audio → {Path(path).name}")
                return
        self.statusBar().showMessage(f"Loaded main audio: {Path(path).name}", 4000)
        if self._tabs.currentWidget() is self.tap_sync_view:
            self.tap_sync_view.setFocus()

    def _sync_audio_source_combo(self) -> None:
        target = self.audio.active_source
        idx = self._audio_src_combo.findData(target)
        if idx >= 0 and self._audio_src_combo.currentIndex() != idx:
            self._audio_src_combo.blockSignals(True)
            self._audio_src_combo.setCurrentIndex(idx)
            self._audio_src_combo.blockSignals(False)

    def _select_audio_source(self, source: str) -> bool:
        ok = self.audio.set_active_source(source)
        self._sync_audio_source_combo()
        return ok

    def _on_audio_source_combo_changed(self, idx: int) -> None:
        src = str(self._audio_src_combo.itemData(idx) or "main")
        if not self.audio.set_active_source(src):
            self._sync_audio_source_combo()
            labels = {
                "main": "main audio",
                "instrumental": "an instrumental track",
                "vocal": "a vocal stem",
            }
            self.statusBar().showMessage(f"Load {labels.get(src, src)} first to switch to it.", 3500)

    def _open_instrumental_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Load Instrumental Audio",
            self._default_vocal_dir(),
            "Audio Files (*.mp3 *.flac *.wav *.ogg);;All Files (*.*)",
        )
        if not path:
            return
        if not self.audio.load_instrumental(path):
            QMessageBox.warning(
                self,
                "Audio Load Failed",
                f"Could not read instrumental file:\n{path}\n\nThe file may be corrupted or in an unsupported format.",
            )
            return
        if not self.finishing_view._vid_audio_edit.text().strip():
            self.finishing_view._vid_audio_edit.setText(str(Path(path)))
        self.statusBar().showMessage(f"Loaded instrumental: {Path(path).name}", 4000)
        if self._tabs.currentWidget() is self.tap_sync_view:
            self.tap_sync_view.setFocus()

    def _open_vocal_stem_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Load Vocal Stem Audio",
            self._default_vocal_dir(),
            "Audio Files (*.flac *.wav *.mp3 *.ogg);;All Files (*.*)",
        )
        if not path:
            return
        if self.audio.load_vocal_stem(path):
            kbp_src = self.project.source_path if (self.project and self.project.source_path) else None
            aud_src = self.audio.main_path or (self.tap_sync_view.draft.audio_path or None)
            if kbp_src is not None or aud_src is not None:
                self._save_vocal_stem_for_project(kbp_src, path, audio_path=aud_src)
            self.statusBar().showMessage(f"Loaded vocal stem: {Path(path).name}", 4000)
            if self._tabs.currentWidget() is self.tap_sync_view:
                self.tap_sync_view.setFocus()
        else:
            QMessageBox.warning(
                self,
                "Vocal Stem Load Failed",
                f"Could not read vocal stem file:\n{path}\n\nThe file may be corrupted or in an unsupported format.",
            )

    def open_mjkp(
        self,
        path: str | Path,
        main_audio_override: Optional[str | Path] = None,
        vocal_stem_override: Optional[str | Path] = None,
        *,
        replace_current: bool = False,
    ) -> bool:
        if not replace_current and self._has_open_project():
            if self._launch_new_window(path):
                self.statusBar().showMessage(f"Opened {Path(path).name} in a new window", 4000)
            return False

        p = Path(path)

        def _fallback_tap_draft() -> bool:
            if replace_current:
                if self.tap_sync_view.is_syncing:
                    self.tap_sync_view.stop_syncing()
                self.project = None
                self._source_mjkp_path = None
                self.finishing_view.set_project(None, source_mjkp_path=None)
            ok = self.tap_sync_view.load_draft_file(p)
            if ok:
                if main_audio_override and Path(main_audio_override).exists():
                    if self.audio.load_main(main_audio_override):
                        self._set_main_audio_missing_hint(False)
                if vocal_stem_override and Path(vocal_stem_override).exists():
                    self.audio.load_vocal_stem(vocal_stem_override)
                self._watch_project_file(p)
                self._tabs.setCurrentWidget(self.tap_sync_view)
                self._refresh_actions()
            return ok

        try:
            draft = TapSyncDraft.load_json(p)
        except Exception:
            return _fallback_tap_draft()

        if not draft.synced_kbp_text:
            return _fallback_tap_draft()

        sib_kbp = p.with_suffix(".kbp")
        vocal_lookup_kbp = sib_kbp if sib_kbp.is_file() else None
        try:
            proj = draft.to_synced_kbp_project(source_path=None)
        except Exception:
            proj = None
        if proj is None:
            return _fallback_tap_draft()

        if self.tap_sync_view.is_syncing:
            self.tap_sync_view.stop_syncing()

        self._source_mjkp_path = p
        self.project = proj

        audio_loaded = False
        if main_audio_override and Path(main_audio_override).exists():
            audio_loaded = self.audio.load_main(main_audio_override)
        if not audio_loaded and draft.audio_path:
            resolved_a = TapSyncDraft._resolve_audio_path(draft.audio_path, p.parent)
            if resolved_a and Path(resolved_a).is_file():
                audio_loaded = self.audio.load_main(resolved_a)
        if not audio_loaded and proj.header.audio_path:
            resolved_p_a = TapSyncDraft._resolve_audio_path(proj.header.audio_path, p.parent)
            if resolved_p_a and Path(resolved_p_a).is_file():
                audio_loaded = self.audio.load_main(resolved_p_a)
        if audio_loaded and self.audio.main_path is not None and (
            not proj.header.audio_path or not Path(proj.header.audio_path).exists()
        ):
            proj.header.set_audio_path(str(self.audio.main_path))
        if not audio_loaded:
            self.audio.clear_main()
        self._set_main_audio_missing_hint(not audio_loaded, draft.audio_path or proj.header.audio_path)

        # Reset history AFTER applying resolved audio override so Undo never reverts to a missing path
        self.history.reset(proj, label=f"Open {p.name}")
        self._bind_project_to_views(preserve_view=False)
        self._rebuild_page_buttons()

        vocal_loaded = False
        loaded_vocal_path: Optional[str] = None
        if vocal_stem_override and Path(vocal_stem_override).exists():
            vocal_loaded = self.audio.load_vocal_stem(vocal_stem_override)
            if vocal_loaded:
                loaded_vocal_path = str(Path(vocal_stem_override))
        if not vocal_loaded and draft.vocal_path:
            resolved_v = TapSyncDraft._resolve_audio_path(draft.vocal_path, p.parent)
            if resolved_v and Path(resolved_v).is_file():
                vocal_loaded = self.audio.load_vocal_stem(resolved_v)
                if vocal_loaded:
                    loaded_vocal_path = resolved_v
        if not vocal_loaded:
            saved_vocal = self._get_saved_vocal_stem(vocal_lookup_kbp, self.audio.main_path or proj.header.audio_path)
            if saved_vocal:
                vocal_loaded = self.audio.load_vocal_stem(saved_vocal)
                if vocal_loaded:
                    loaded_vocal_path = saved_vocal
        if not vocal_loaded:
            self.audio.clear_vocal()
            if self._audio_src_combo.currentIndex() != 0:
                self._audio_src_combo.blockSignals(True)
                self._audio_src_combo.setCurrentIndex(0)
                self._audio_src_combo.blockSignals(False)

        self._sync_tap_view_from_project(locked=True, reason="Synced .mjkp opened")
        if not self.tap_sync_view._is_autosave_file(p):
            register_saved_project(p)
        if self._tabs.currentWidget() is self.tap_sync_view:
            self._tabs.setCurrentWidget(self.wiping_view)
        if proj.pages:
            self._highlight_page_button(0)
            self._scrub_to(0.0)
        self._sync_minimap_from_active_tab()
        self._refresh_actions()
        self._watch_project_file(p)

        msg = f"Opened {p.name} ({len(proj.pages)} pages)"
        if vocal_loaded and loaded_vocal_path:
            msg += f" — vocal stem: {Path(loaded_vocal_path).name}"
        if not audio_loaded:
            msg += " — main audio missing/unreadable (click 'Load Main Audio…')"
        self.statusBar().showMessage(msg, 7000 if not audio_loaded else 4000)
        return True

    def open_kbp(
        self,
        path: str | Path,
        main_audio_override: Optional[str | Path] = None,
        vocal_stem_override: Optional[str | Path] = None,
        *,
        replace_current: bool = False,
    ) -> None:
        # If another project is already open in this window, automatically open the new file in a fresh window
        if not replace_current and self._has_open_project():
            if self._launch_new_window(path):
                self.statusBar().showMessage(f"Opened {Path(path).name} in a new window", 4000)
            return

        try:
            proj = KbpProject.load(path)
        except ValueError as exc:
            if "LYRICSV2" in str(exc):
                if self.tap_sync_view.load_unsynced_kbp(path):
                    if main_audio_override and Path(main_audio_override).exists():
                        if self.audio.load_main(main_audio_override):
                            self._set_main_audio_missing_hint(False)
                    vocal_to_load = (
                        str(Path(vocal_stem_override))
                        if vocal_stem_override and Path(vocal_stem_override).exists()
                        else self._get_saved_vocal_stem(
                            Path(path),
                            self.audio.main_path or self.tap_sync_view.draft.audio_path,
                        )
                    )
                    if vocal_to_load and self.audio.load_vocal_stem(vocal_to_load):
                        if vocal_stem_override and Path(vocal_stem_override).exists():
                            self._save_vocal_stem_for_project(
                                Path(path),
                                vocal_to_load,
                                audio_path=self.audio.main_path or self.tap_sync_view.draft.audio_path,
                            )
                    self._tabs.setCurrentWidget(self.tap_sync_view)
                    self._refresh_actions()
                return
            QMessageBox.critical(self, "Open Failed", f"Could not load KBP file:\n{exc}")
            return
        except Exception as exc:
            QMessageBox.critical(self, "Open Failed", f"Could not load KBP file:\n{exc}")
            return

        if self.tap_sync_view.is_syncing:
            self.tap_sync_view.stop_syncing()

        flushed_gaps = proj.flush_one_cs_gaps()
        cleaned_underscores = proj.normalized_underscore_count
        saved_ext = self._get_saved_extended_palette(Path(path))
        if saved_ext is not None:
            proj.header.extended_palette = saved_ext
        proj.header.outline_wipe_enabled = self._get_saved_outline_wipe(Path(path))
        proj.header.ass_style_snapshot = self._get_saved_ass_style_snapshot(Path(path))
        if isinstance(proj.header.ass_style_snapshot, dict):
            sync_snapshot_into_kbp_header(proj.header, proj.header.ass_style_snapshot)

        self._source_mjkp_path = None
        self.project = proj

        audio_loaded = False
        if main_audio_override and Path(main_audio_override).exists():
            audio_loaded = self.audio.load_main(main_audio_override)
            if audio_loaded and (
                not proj.header.audio_path or not Path(proj.header.audio_path).exists()
            ):
                proj.header.set_audio_path(str(Path(main_audio_override)))
        if not audio_loaded and proj.header.audio_path:
            resolved_a = TapSyncDraft._resolve_audio_path(proj.header.audio_path, Path(path).parent)
            if resolved_a and Path(resolved_a).is_file():
                audio_loaded = self.audio.load_main(resolved_a)
                if audio_loaded and proj.header.audio_path != resolved_a:
                    proj.header.set_audio_path(resolved_a)
        if not audio_loaded:
            self.audio.clear_main()
        self._set_main_audio_missing_hint(not audio_loaded, proj.header.audio_path)

        # Reset history AFTER applying resolved audio override so Undo never reverts to a missing path
        self.history.reset(proj, label=f"Open {Path(path).name}")

        bak_path: Optional[Path] = None
        if proj.load_issues or flushed_gaps > 0 or cleaned_underscores > 0:
            try:
                bak_path = KbpProject.create_backup(Path(path))
            except Exception:
                bak_path = None
            self.history.mark_dirty()

        self._bind_project_to_views(preserve_view=False)
        self._rebuild_page_buttons()

        vocal_loaded = False
        loaded_vocal_path: Optional[str] = None
        if vocal_stem_override and Path(vocal_stem_override).exists():
            vocal_loaded = self.audio.load_vocal_stem(vocal_stem_override)
            if vocal_loaded:
                loaded_vocal_path = str(Path(vocal_stem_override))
                self._save_vocal_stem_for_project(
                    Path(path),
                    loaded_vocal_path,
                    audio_path=self.audio.main_path or proj.header.audio_path,
                )
        if not vocal_loaded:
            saved_vocal = self._get_saved_vocal_stem(Path(path), self.audio.main_path or proj.header.audio_path)
            if saved_vocal:
                vocal_loaded = self.audio.load_vocal_stem(saved_vocal)
                if vocal_loaded:
                    loaded_vocal_path = saved_vocal
        if not vocal_loaded:
            sibling_mjkp = Path(path).with_suffix(".mjkp")
            if sibling_mjkp.is_file():
                try:
                    sib = TapSyncDraft.load_json(sibling_mjkp)
                    if sib.vocal_path:
                        resolved_v = TapSyncDraft._resolve_audio_path(sib.vocal_path, Path(path).parent)
                        if resolved_v and Path(resolved_v).is_file():
                            vocal_loaded = self.audio.load_vocal_stem(resolved_v)
                            if vocal_loaded:
                                loaded_vocal_path = resolved_v
                except Exception:
                    pass
        if not vocal_loaded:
            self.audio.clear_vocal()
            if self._audio_src_combo.currentIndex() != 0:
                self._audio_src_combo.blockSignals(True)
                self._audio_src_combo.setCurrentIndex(0)
                self._audio_src_combo.blockSignals(False)

        # Populate Tap Sync with the imported synced project and freeze it so it can be inspected or unfrozen to re-tap
        self._sync_tap_view_from_project(locked=True, reason="Synced .kbp imported")
        self._watch_project_file(Path(path))
        if self._tabs.currentWidget() is self.tap_sync_view:
            self._tabs.setCurrentWidget(self.wiping_view)

        if proj.pages:
            self._highlight_page_button(0)
            self._scrub_to(0.0)
        self._sync_minimap_from_active_tab()
        self._refresh_actions()
        msg = f"Opened {Path(path).name} ({len(proj.pages)} pages)"
        bak_info = f", backup: {bak_path.name}" if bak_path is not None else ""
        if flushed_gaps > 0:
            msg += f" — flushed {flushed_gaps} × 1 cs gap{'s' if flushed_gaps != 1 else ''}{bak_info}"
        if cleaned_underscores > 0:
            u_bak = bak_info if flushed_gaps == 0 else ""
            msg += (
                f" — cleaned {cleaned_underscores} mid-syllable underscore"
                f"{'s' if cleaned_underscores != 1 else ''}{u_bak}"
            )
        if vocal_loaded and loaded_vocal_path:
            msg += f" — vocal stem: {Path(loaded_vocal_path).name}"
        if not audio_loaded:
            msg += " — main audio missing/unreadable (click 'Load Main Audio…')"
        self.statusBar().showMessage(
            msg, 7000 if (flushed_gaps > 0 or cleaned_underscores > 0 or not audio_loaded) else 4000
        )

        if proj.load_issues:
            self._show_repair_warning(Path(path), proj.load_issues, bak_path)

    def _show_repair_warning(self, orig_path: Path, issues: list, bak_path: Optional[Path]) -> None:
        count = len(issues)
        preview_lines = "\n".join(f"• {iss}" for iss in issues[:6])
        if count > 6:
            preview_lines += f"\n… and {count - 6} more (click 'Show Details…' for the full list)."

        bak_note = (
            f"A backup of the untouched original file was saved to:\n{bak_path.name}"
            if bak_path is not None
            else "The original file on disk has NOT been modified."
        )

        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Warning)
        msg.setWindowTitle("Non-Standard KBP File Auto-Repaired")
        msg.setText(
            f"Detected and automatically repaired {count} non-standard timing/format "
            f"issue{'s' if count != 1 else ''} in '{orig_path.name}'."
        )
        msg.setInformativeText(
            f"{preview_lines}\n\n"
            f"Please review and verify the sync at the affected location(s) before saving.\n"
            f"{bak_note}"
        )
        msg.setDetailedText("\n".join(str(iss) for iss in issues))
        msg.setStandardButtons(QMessageBox.StandardButton.Ok)
        msg.exec()

    def _open_about_dialog(self) -> None:
        dlg = AboutDialog(self, on_check_updates=lambda: self._check_for_updates(manual=True))
        dlg.exec()

    def _move_selected_line(self, delta: int) -> None:
        if self._tabs.currentWidget() is self.tap_sync_view:
            return
        self.wiping_view._move_selected_line(delta)

    # ------------------------------------------------------------------
    # GitHub Release Update Checker & In-App Installer
    # ------------------------------------------------------------------
    def _on_auto_update_toggled(self, enabled: bool) -> None:
        self._settings.setValue("updates/auto_check", bool(enabled))
        self._settings.sync()

    def _maybe_auto_check_updates(self) -> None:
        if not self._settings.value("updates/auto_check", True, type=bool):
            return
        try:
            last_checked = float(self._settings.value("updates/last_checked", 0.0))
        except (TypeError, ValueError):
            last_checked = 0.0
        # Check at most once every 24 hours on startup
        if (time.time() - last_checked) < 86400.0:
            return
        self._check_for_updates(manual=False)

    def _check_for_updates(self, manual: bool = False) -> None:
        if self._update_check_worker is not None and self._update_check_worker.isRunning():
            if manual:
                self._update_check_manual = True
                self.statusBar().showMessage("Checking GitHub for updates…", 3000)
            return
        self._update_check_manual = bool(manual)
        if manual:
            self.statusBar().showMessage("Checking GitHub for updates…", 3000)
        worker = UpdateCheckWorker(parent=self)
        worker.update_available.connect(self._on_update_available)
        worker.up_to_date.connect(self._on_update_up_to_date)
        worker.check_failed.connect(self._on_update_check_failed)
        worker.finished.connect(self._on_update_check_finished)
        self._update_check_worker = worker
        worker.start()

    def _on_update_check_finished(self) -> None:
        worker = self._update_check_worker
        self._update_check_worker = None
        if worker is not None:
            worker.deleteLater()

    def _on_update_available(self, release: ReleaseInfo) -> None:
        self._settings.setValue("updates/last_checked", time.time())
        self._settings.sync()
        skipped = str(self._settings.value("updates/skipped_version", "", type=str) or "")
        if not self._update_check_manual and skipped == release.version:
            return
        self.update_banner.show_release(release)
        self.statusBar().showMessage(f"Update available: v{release.version}", 5000)

    def _on_update_up_to_date(self, current_ver: str) -> None:
        self._settings.setValue("updates/last_checked", time.time())
        self._settings.sync()
        if self._update_check_manual:
            QMessageBox.information(
                self,
                "You're Up to Date",
                f"{APP_NAME} v{current_ver} is the latest available release.",
            )

    def _on_update_check_failed(self, err: str) -> None:
        if self._update_check_manual:
            QMessageBox.warning(
                self,
                "Update Check Failed",
                f"Could not check GitHub for updates.\n\n{err}",
            )

    def _skip_update_version(self, version: str) -> None:
        self._settings.setValue("updates/skipped_version", version)
        self._settings.sync()
        self.statusBar().showMessage(f"Skipped update reminder for v{version}", 3000)

    def _open_release_page(self, release: ReleaseInfo) -> None:
        QDesktopServices.openUrl(QUrl(release.html_url))

    def _download_and_install_update(self, release: ReleaseInfo) -> None:
        if self._update_download_worker is not None and self._update_download_worker.isRunning():
            return
        if not release.installer_url:
            self._open_release_page(release)
            return

        dlg = QProgressDialog(
            f"Downloading {APP_NAME} v{release.version} installer…",
            "Cancel",
            0,
            100,
            self,
        )
        dlg.setWindowTitle(f"Updating {APP_NAME}")
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setMinimumWidth(420)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)
        dlg.show()

        worker = InstallerDownloadWorker(release, parent=self)
        self._update_download_worker = worker

        def _on_progress(done: int, total: int) -> None:
            if total > 0:
                dlg.setMaximum(100)
                pct = min(100, int((done * 100) / total))
                dlg.setValue(pct)
                dlg.setLabelText(
                    f"Downloading {APP_NAME} v{release.version} installer…\n"
                    f"{done / (1024 * 1024):.1f} MB / {total / (1024 * 1024):.1f} MB ({pct}%)"
                )
            else:
                dlg.setMaximum(0)
                dlg.setLabelText(
                    f"Downloading {APP_NAME} v{release.version} installer…\n"
                    f"{done / (1024 * 1024):.1f} MB downloaded"
                )

        def _on_canceled() -> None:
            if worker.isRunning():
                worker.requestInterruption()

        def _on_finished_ok(installer_path: str) -> None:
            dlg.close()
            if not self._confirm_save_before_close():
                self.statusBar().showMessage(
                    f"Update paused — installer saved to {installer_path}", 6000
                )
                return
            try:
                launch_installer(installer_path)
            except Exception as exc:
                reply = QMessageBox.warning(
                    self,
                    "Could Not Launch Installer",
                    f"The installer was downloaded but could not be started:\n\n{exc}\n\n"
                    "Would you like to open the GitHub release page instead?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes,
                )
                if reply == QMessageBox.StandardButton.Yes:
                    self._open_release_page(release)
                return
            self._skip_close_confirm = True
            self.close()
            app = QApplication.instance()
            if app is not None:
                app.quit()

        def _on_failed(err: str) -> None:
            dlg.close()
            if not err:
                self.statusBar().showMessage("Update download cancelled.", 3000)
                return
            reply = QMessageBox.warning(
                self,
                "Update Download Failed",
                f"{err}\n\nWould you like to open the GitHub release page in your browser instead?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._open_release_page(release)

        def _cleanup() -> None:
            if self._update_download_worker is worker:
                self._update_download_worker = None
            dlg.deleteLater()
            worker.deleteLater()

        dlg.canceled.connect(_on_canceled)
        worker.progress.connect(_on_progress)
        worker.finished_ok.connect(_on_finished_ok)
        worker.failed.connect(_on_failed)
        worker.finished.connect(_cleanup)
        worker.start()

    def _bind_project_to_views(self, preserve_view: bool = False, *, reset_finishing: bool = True) -> None:
        self.display_view.set_project(self.project, preserve_view=preserve_view)
        self.wiping_view.set_project(self.project, preserve_view=preserve_view)
        self.finishing_view.set_project(
            self.project,
            reset_state=reset_finishing,
            source_mjkp_path=self._source_mjkp_path,
        )
        self.preview_win.canvas.set_project(self.project)
        self.preview_win.set_outline_wipe_checked(
            bool(self.project.header.outline_wipe_enabled) if self.project is not None else False
        )
        self.minimap.set_project(self.project)
        self._update_time_label()

    def _on_outline_wipe_toggled(self, enabled: bool) -> None:
        state = bool(enabled)
        self.tap_sync_view.draft.outline_wipe_enabled = state
        if self.project is not None:
            self.project.header.outline_wipe_enabled = state
            if isinstance(self.project.header.ass_style_snapshot, dict):
                sync_kbp_header_into_snapshot(self.project.header, sync_outline_wipe=True)
        self.preview_win.set_outline_wipe_checked(state)
        self.finishing_view.set_outline_wipe_checked(state)
        self.preview_win.canvas.invalidate_cache()
        if self._tabs.currentWidget() is self.tap_sync_view:
            self._update_tap_sync_preview()
        elif self.project is not None:
            self._on_project_mutated("Toggle Outline Wipe")

    def _on_project_mutated(self, label: str) -> None:
        if self.project is None:
            return
        if self.project.duet_mode and not label.startswith("Reset ") and not label.startswith("Disable Duet"):
            self.project.apply_duet_zone_offsets()
        if (
            self.wiping_view.auto_reset_display_enabled
            and not label.startswith("Reset ")
            and not label.startswith("Apply Optimized")
            and not label.startswith("Update Margins")
            and not label.startswith("Rename Style")
            and not label.startswith("Remove Style")
            and not label.startswith("Update Style")
            and not label.startswith("Update Project Settings")
            and not label.startswith("Toggle Outline Wipe")
            and not label.startswith("Set Main Audio")
        ):
            self.project.optimize_windows(
                optimized_lead_in_cs=self.display_view.optimized_lead_in_cs,
                gap_threshold_cs=self.display_view.gap_threshold_cs,
            )
        nudge_info = getattr(self.wiping_view, "_pending_nudge_coalesce", None)
        if nudge_info is not None:
            c_key, txt, edge_lbl, p_idx, l_idx, actual_delta = nudge_info
            coalesce_key: Optional[str] = c_key
            if self.history.can_coalesce(c_key):
                self._coalesce_delta_cs += actual_delta
            else:
                self._coalesce_delta_cs = actual_delta
            label = f"Nudge '{txt}' {edge_lbl} ({self._coalesce_delta_cs:+d} cs) (P{p_idx + 1} L{l_idx + 1})"
        else:
            coalesce_key = None
            self._coalesce_delta_cs = 0
        self.history.push(label, self.project, coalesce_key=coalesce_key)
        self.wiping_view.canvas.invalidate_layout_cache()
        needs_style_or_struct = label.startswith((
            "Add ", "Delete ", "Split", "Join", "Duplicate", "Move ",
            "Insert ", "Set Line Style", "Set Fixed", "Toggle Fixed",
            "Enable Duet", "Disable Duet", "Re-Split",
            "Rename Style", "Remove Style", "Update Style", "Update Project Settings",
        ))
        needs_preview_invalidate = needs_style_or_struct or label.startswith(("Update Margins", "Toggle Outline Wipe"))
        if needs_preview_invalidate:
            self.preview_win.canvas.invalidate_cache()
        if needs_style_or_struct:
            # Skip redundant full rebuild when WipingView just rebuilt its own tree synchronously
            if not getattr(self.wiping_view, "_tree_fresh_for_mutation", False):
                self.wiping_view.set_project(self.project, preserve_view=True)
            self._rebuild_page_buttons()
            self._highlight_page_button(min(self.display_view.canvas.selected_page, max(0, len(self.project.pages) - 1)))
        elif len(self._page_buttons) != len(self.project.pages):
            self._rebuild_page_buttons()
            self._highlight_page_button(min(self.display_view.canvas.selected_page, max(0, len(self.project.pages) - 1)))
            self.wiping_view.set_project(self.project, preserve_view=True)
        total_lines = sum(len(p.lines) for p in self.project.pages)
        if len(self.display_view.canvas._page_headers) != len(self.project.pages) or len(self.display_view.canvas._rows) != total_lines:
            self.display_view.set_project(self.project, preserve_view=True)
        else:
            self.display_view._sync_fixed_checkbox()
            self.display_view._sync_duet_controls()
            self.display_view.canvas.update()
        self.wiping_view._sync_style_combo()
        self.finishing_view.set_project(
            self.project,
            reset_state=False,
            source_mjkp_path=self._source_mjkp_path,
        )
        self.wiping_view.canvas.update()
        if self.preview_win.isVisible():
            self.preview_win.canvas.update()
        self.minimap.invalidate_cache()
        self._update_time_label()
        self._refresh_actions()
        self.statusBar().showMessage(f"{label}  (Undo stack: {self.history.current_index})", 3000)

    def _update_tap_sync_preview(self) -> None:
        if self._tabs.currentWidget() is self.tap_sync_view and self.preview_win.isVisible():
            proj, page_num, suffix = self.tap_sync_view.build_preview_page_project()
            self.preview_win.canvas.set_static_page(proj, page_num=page_num, hud_suffix=suffix)

    def _set_preview_visible(self, visible: bool) -> None:
        if self._tabs.currentWidget() is not self.tap_sync_view:
            self._preview_user_enabled = bool(visible)
            if hasattr(self, "_settings"):
                self._settings.setValue("preview_visible", self._preview_user_enabled)
                self._settings.sync()
        if visible:
            if not self._preview_positioned:
                g = self.geometry()
                self.preview_win.move(g.right() - self.preview_win.width() - 36, g.bottom() - self.preview_win.height() - 68)
                self._preview_positioned = True
            self.preview_win.canvas.set_time_cs(self.audio.smooth_position_cs)
            if self._tabs.currentWidget() is self.tap_sync_view:
                proj, page_num, suffix = self.tap_sync_view.build_preview_page_project()
                self.preview_win.canvas.set_static_page(proj, page_num=page_num, hud_suffix=suffix)
            else:
                self.preview_win.canvas.set_static_page(None)
            self.preview_win.show()
        else:
            self.preview_win.hide()

    def _hide_preview_programmatically(self) -> None:
        self._preview_programmatic_hide = True
        try:
            self.preview_win.hide()
        finally:
            self._preview_programmatic_hide = False

    def _on_preview_visibility_changed(self, visible: bool) -> None:
        cur = self._tabs.currentWidget()
        if not self._preview_programmatic_hide and cur not in (self.tap_sync_view, self.finishing_view):
            self._preview_user_enabled = bool(visible)
        self._act_preview.blockSignals(True)
        self._act_preview.setChecked(visible)
        self._act_preview.blockSignals(False)
        self._preview_btn.blockSignals(True)
        self._preview_btn.setChecked(visible)
        self._preview_btn.blockSignals(False)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowActivate and hasattr(self, "finishing_view"):
            self.finishing_view._check_watched_ass_changed()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if (
            not self._preview_positioned
            and self._act_preview.isChecked()
            and self._tabs.currentWidget() not in (self.tap_sync_view, self.finishing_view)
        ):
            self._set_preview_visible(True)

    def _has_unsaved_changes(self) -> bool:
        return bool(self.history.is_dirty or self.tap_sync_view.is_dirty)

    def _confirm_save_before_close(self) -> bool:
        """
        Prompt the user if there are unsaved .kbp or Tap Sync changes.
        Returns True if safe to proceed with closing, False to cancel closing.
        """
        if self.tap_sync_view.is_syncing:
            self.tap_sync_view.stop_syncing()

        kbp_dirty = self.project is not None and self.history.is_dirty
        tap_dirty = self.tap_sync_view.is_dirty
        if not kbp_dirty and not tap_dirty:
            return True

        if self.project is not None:
            proj_name = (
                self.project.source_path.name
                if self.project.source_path
                else (
                    self._source_mjkp_path.name
                    if self._source_mjkp_path
                    else (self.project.header.title or "Untitled .kbp")
                )
            )
            if tap_dirty and kbp_dirty:
                detail = (
                    f"'{proj_name}' has unsaved changes in both Tap Sync and Lyrics Wiping / Display.\n\n"
                    "Choose Save to apply your Tap Sync edits and save the .kbp file before closing."
                )
            elif tap_dirty:
                detail = (
                    f"'{proj_name}' has unapplied edits in Tap Sync.\n\n"
                    "Choose Save to apply those edits and save the .kbp file before closing."
                )
            else:
                detail = f"'{proj_name}' has unsaved changes.\n\nDo you want to save before closing?"
        elif self.tap_sync_view.will_save_to_unsynced_kbp and self.tap_sync_view.source_kbp_path is not None:
            kbp_name = self.tap_sync_view.source_kbp_path.name
            detail = (
                f"'{kbp_name}' has unsaved lyric edits in Tap Sync.\n\n"
                f"Do you want to save changes to '{kbp_name}' before closing?"
            )
        else:
            draft_name = self.tap_sync_view.draft.display_name
            detail = (
                f"Tap Sync draft '{draft_name}' has unsaved changes.\n\n"
                "Do you want to save your Tap Sync draft before closing?"
            )

        reply = QMessageBox.warning(
            self,
            "Unsaved Changes",
            detail,
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if reply == QMessageBox.StandardButton.Cancel:
            return False
        if reply == QMessageBox.StandardButton.Discard:
            return True

        # User chose Save
        if self.project is not None:
            if tap_dirty and self.tap_sync_view.draft.pages:
                if kbp_dirty:
                    QMessageBox.warning(
                        self,
                        "Conflicting Unsaved Edits",
                        "Saving your Lyrics Wiping / Display edits first to avoid overwriting them with Tap Sync. "
                        "Tap Sync edits remain unsaved in your autosave.",
                    )
                    return self.save_kbp()
                existing_source = self.project.source_path
                rebuilt = self.tap_sync_view.draft.build_kbp_project()
                rebuilt.source_path = existing_source
                old_proj = self.project
                self.project = rebuilt
                if self.save_kbp():
                    self.tap_sync_view.mark_clean()
                    return True
                # Save failed or cancelled: roll back in-memory project cleanly
                self.project = old_proj
                return False
            return self.save_kbp()
        return self.tap_sync_view.save_draft()

    def closeEvent(self, event) -> None:
        if not self._skip_close_confirm and self.finishing_view.has_active_jobs():
            reply = QMessageBox.warning(
                self,
                "Background Job Running",
                "A video render, title card, or ChromaLyric job is currently running.\n\n"
                "Cancel the running job and close?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        if not self._skip_close_confirm and not self._confirm_save_before_close():
            event.ignore()
            return
        self._watch_project_file(None)
        self.finishing_view.shutdown()
        self.audio.shutdown()
        for worker in (self._update_check_worker, self._update_download_worker):
            if worker is not None and worker.isRunning():
                worker.requestInterruption()
                if not worker.wait(1500):
                    worker.setParent(None)
        self.preview_win.close()
        super().closeEvent(event)

    def undo(self) -> None:
        if self._tabs.currentWidget() is self.tap_sync_view:
            if self.tap_sync_view.undo_edit():
                self._refresh_actions()
            return
        cur_src = self.project.source_path if self.project is not None else None
        snap = self.history.undo()
        if snap is not None:
            self._coalesce_delta_cs = 0
            snap.source_path = cur_src
            self.project = snap
            self._bind_project_to_views(preserve_view=True, reset_finishing=False)
            if len(self._page_buttons) != len(self.project.pages):
                self._rebuild_page_buttons()
            self._highlight_page_button(self.display_view.canvas.selected_page)
            self._sync_minimap_from_active_tab()
            self._refresh_actions()
            self.statusBar().showMessage("Undid last action", 2500)

    def redo(self) -> None:
        if self._tabs.currentWidget() is self.tap_sync_view:
            if self.tap_sync_view.redo_edit():
                self._refresh_actions()
            return
        cur_src = self.project.source_path if self.project is not None else None
        snap = self.history.redo()
        if snap is not None:
            self._coalesce_delta_cs = 0
            snap.source_path = cur_src
            self.project = snap
            self._bind_project_to_views(preserve_view=True, reset_finishing=False)
            if len(self._page_buttons) != len(self.project.pages):
                self._rebuild_page_buttons()
            self._highlight_page_button(self.display_view.canvas.selected_page)
            self._sync_minimap_from_active_tab()
            self._refresh_actions()
            self.statusBar().showMessage("Redid action", 2500)

    def save_kbp(self) -> bool:
        if self.project is None:
            if self.tap_sync_view.draft.pages:
                ok = self.tap_sync_view.save_draft()
                if ok:
                    if self.tap_sync_view.source_kbp_path is not None and self.audio.vocal_path:
                        self._save_vocal_stem_for_project(
                            self.tap_sync_view.source_kbp_path,
                            self.audio.vocal_path,
                            audio_path=self.audio.main_path,
                        )
                    self._watch_project_file(
                        self.tap_sync_view.draft_file_path or self.tap_sync_view.source_kbp_path
                    )
                self._refresh_actions()
                return ok
            return False
        if self.project.source_path is None:
            if self._source_mjkp_path is not None:
                self.project.header.ensure_default_comments()
                sib_kbp = self._source_mjkp_path.with_suffix(".kbp")
                sib_existed = sib_kbp.is_file()
                try:
                    self._write_synced_mjkp(self._source_mjkp_path)
                    if sib_existed:
                        self.project.save(sib_kbp)
                        self.project.source_path = None
                        if self.audio.vocal_path:
                            self._save_vocal_stem_for_project(
                                sib_kbp,
                                self.audio.vocal_path,
                                audio_path=self.audio.main_path,
                            )
                except OSError as exc:
                    self.project.source_path = None
                    QMessageBox.critical(self, "Save Failed", f"Could not save project file:\n{exc}")
                    return False
                self._watch_project_file(self._source_mjkp_path)
                register_saved_project(self._source_mjkp_path)
                self.history.mark_saved()
                self._sync_tap_view_from_project(locked=True, reason="Sync saved")
                self.finishing_view.set_project(
                    self.project,
                    reset_state=False,
                    source_mjkp_path=self._source_mjkp_path,
                )
                self._refresh_actions()
                self.statusBar().showMessage(f"Saved {self._source_mjkp_path.name}", 3500)
                return True
            return self.save_kbp_as()
        if not self._finalize_kbp_save():
            return False
        self.statusBar().showMessage(f"Saved {self.project.source_path.name}", 3500)
        return True

    def save_kbp_as(self) -> bool:
        if self.project is None:
            if self.tap_sync_view.draft.pages:
                ok = self.tap_sync_view.save_draft_as()
                self._refresh_actions()
                return ok
            return False
        suggested_name = self._suggest_kbp_filename(self.project, self.audio.main_path)
        if self.project.source_path is not None:
            default_target = str(self.project.source_path.parent / suggested_name)
        elif self._source_mjkp_path is not None:
            default_target = str(self._source_mjkp_path.with_suffix(".kbp"))
        elif self.audio.main_path is not None:
            default_target = str(self.audio.main_path.parent / suggested_name)
        else:
            default_target = suggested_name
        path, _ = QFileDialog.getSaveFileName(self, "Save KBP Project As", default_target, "Karaoke Builder Projects (*.kbp)")
        if path:
            if not self._finalize_kbp_save(Path(path)):
                return False
            self.statusBar().showMessage(f"Saved {Path(path).name}", 3500)
            return True
        return False

    def _shift_whole_track(self) -> None:
        if not self.project:
            return
        delta, ok = QInputDialog.getInt(self, "Shift Whole Track", "Offset in centiseconds (±100 = ±1.00s):", 0, -60000, 60000, 10)
        if ok and delta != 0:
            self.project.shift_all(delta)
            self._on_project_mutated(f"Shift Whole Track ({delta:+d} cs)")

    def _shift_selected_page(self) -> None:
        if not self.project or not self.project.pages:
            return
        p_idx = self.display_view.canvas.selected_page
        delta, ok = QInputDialog.getInt(self, f"Shift Page {p_idx + 1}", "Offset in centiseconds (±100 = ±1.00s):", 0, -60000, 60000, 10)
        if ok and delta != 0:
            self.project.shift_page(p_idx, delta)
            self._on_project_mutated(f"Shift Page {p_idx + 1} ({delta:+d} cs)")

    def _refresh_actions(self) -> None:
        can_save = self.project is not None or bool(self.tap_sync_view.draft.pages)
        self._act_save.setEnabled(can_save)
        self._act_save_as.setEnabled(can_save)

        if self._tabs.currentWidget() is self.tap_sync_view:
            self._act_undo.setEnabled(self.tap_sync_view.can_undo)
            self._act_undo.setText(
                f"&Undo: {escape_qt_mnemonic(self.tap_sync_view.undo_label)}"
                if self.tap_sync_view.can_undo
                else "&Undo"
            )
            self._act_redo.setEnabled(self.tap_sync_view.can_redo)
            self._act_redo.setText(
                f"&Redo: {escape_qt_mnemonic(self.tap_sync_view.redo_label)}"
                if self.tap_sync_view.can_redo
                else "&Redo"
            )
        else:
            self._act_undo.setEnabled(self.history.can_undo)
            self._act_undo.setText(
                f"&Undo: {escape_qt_mnemonic(self.history.undo_label)}" if self.history.can_undo else "&Undo"
            )

            self._act_redo.setEnabled(self.history.can_redo)
            self._act_redo.setText(
                f"&Redo: {escape_qt_mnemonic(self.history.redo_label)}" if self.history.can_redo else "&Redo"
            )

        title = "Matt Joy Karaoke Builder"
        dirty = "*" if self._has_unsaved_changes() else ""
        if self.project and self.project.source_path:
            title = f"{dirty}{self.project.source_path.name} — Matt Joy Karaoke Builder"
        elif self.project and self._source_mjkp_path:
            title = f"{dirty}{self._source_mjkp_path.name} — Matt Joy Karaoke Builder"
        elif self.project:
            proj_name = self.project.header.title or "Untitled.kbp"
            title = f"{dirty}{proj_name} — Matt Joy Karaoke Builder"
        elif self.tap_sync_view.source_kbp_path is not None:
            title = f"{dirty}{self.tap_sync_view.source_kbp_path.name} — Matt Joy Karaoke Builder"
        elif self.tap_sync_view.is_dirty:
            title = f"*{self.tap_sync_view.draft.display_name} — Matt Joy Karaoke Builder"
        self.setWindowTitle(title)

    def _watch_project_file(self, path: Optional[Path]) -> None:
        """Watch the active `.kbp`/`.mjkp` file (and parent dir for atomic saves) for external edits."""
        self._project_watch_timer.stop()
        existing_files = self._project_watcher.files()
        if existing_files:
            self._project_watcher.removePaths(existing_files)
        existing_dirs = self._project_watcher.directories()
        if existing_dirs:
            self._project_watcher.removePaths(existing_dirs)

        self._watched_project_path = path
        self._watched_project_stat = None
        if path is None:
            return

        if path.parent.is_dir():
            self._project_watcher.addPath(str(path.parent))
        if path.is_file():
            self._project_watcher.addPath(str(path))
            try:
                st = path.stat()
                self._watched_project_stat = (str(path), st.st_mtime_ns, st.st_size)
            except OSError:
                self._watched_project_stat = None

    def _schedule_project_file_check(self, _changed_path: str = "") -> None:
        if self._watched_project_path is not None and not self._external_reload_prompt_open:
            self._project_watch_timer.start()

    def _check_watched_project_file(self) -> None:
        path = self._watched_project_path
        if path is None or self._external_reload_prompt_open or not path.is_file():
            return
        try:
            st = path.stat()
        except OSError:
            return
        # Re-add file to watcher if an external tool saved via atomic replace
        if str(path) not in self._project_watcher.files():
            self._project_watcher.addPath(str(path))

        sig = (str(path), st.st_mtime_ns, st.st_size)
        if sig == self._watched_project_stat:
            return

        # Record the new stat immediately so we don't re-prompt repeatedly for the same change
        self._watched_project_stat = sig
        self._external_reload_prompt_open = True
        try:
            is_dirty = self._has_unsaved_changes()
            if is_dirty:
                msg = (
                    f"The file '{path.name}' was modified outside Matt Joy Karaoke Builder.\n\n"
                    "You have unsaved changes. Reload from disk and discard your unsaved edits?"
                )
            else:
                msg = (
                    f"The file '{path.name}' was modified outside Matt Joy Karaoke Builder.\n\n"
                    "Reload the updated file from disk?"
                )
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning if is_dirty else QMessageBox.Icon.Question)
            box.setWindowTitle("File Modified Externally")
            box.setText(msg)
            reload_btn = box.addButton("&Reload", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("&Keep Current", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(reload_btn if not is_dirty else box.buttons()[-1])
            box.exec()
            if box.clickedButton() is reload_btn:
                main_override = str(self.audio.main_path) if self.audio.main_path else None
                vocal_override = str(self.audio.vocal_path) if self.audio.vocal_path else None
                # Reset dirty state so open_kbp/open_mjkp does not prompt twice
                self.history.mark_saved()
                self.tap_sync_view.mark_clean()
                if path.suffix.lower() == ".mjkp":
                    self.open_mjkp(
                        path,
                        main_audio_override=main_override,
                        vocal_stem_override=vocal_override,
                        replace_current=True,
                    )
                else:
                    self.open_kbp(
                        path,
                        main_audio_override=main_override,
                        vocal_stem_override=vocal_override,
                        replace_current=True,
                    )
                self.statusBar().showMessage(f"Reloaded {path.name} from disk", 4500)
        finally:
            self._external_reload_prompt_open = False

    @staticmethod
    def _extract_project_drop(mime_data) -> Optional[str]:
        if mime_data and mime_data.hasUrls():
            for url in mime_data.urls():
                local = url.toLocalFile()
                if local and local.lower().endswith((".kbp", ".mjkp", ".txt")):
                    return local
        return None

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._extract_project_drop(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        dropped_path = self._extract_project_drop(event.mimeData())
        if dropped_path:
            self._open_project_path(dropped_path)
            event.acceptProposedAction()
        else:
            event.ignore()
