from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _write_synced_kbp(path: Path, first_start: int, first_end: int) -> Path:
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES

    header_lines = list(DEFAULT_KBP_HEADER_LINES)
    # Replace Audio line if present or just append standard PAGEV2 after header
    mid = first_start + (first_end - first_start) // 2
    lines = header_lines + [
        "PAGEV2",
        f"C/A/{max(0, first_start - 50)}/{first_end + 100}/0/0/0",
        f"Start /{first_start}/{mid}/0",
        f"line/{mid}/{first_end}/0",
        "",
        f"C/A/{first_end + 120}/{first_end + 350}/0/0/0",
        f"Next /{first_end + 150}/{first_end + 250}/0",
        f"line/{first_end + 250}/{first_end + 320}/0",
        "",
    ]
    path.write_bytes("\r\n".join(lines).encode("utf-8"))
    return path


def test_opening_synced_kbp_starts_at_beginning_even_with_late_or_long_first_line(tmp_path):
    _app()
    from kbp_editor.ui.main_window import MainWindow

    for name, start_cs, end_cs in [
        ("late_intro.kbp", 1500, 2100),
        ("long_first_line.kbp", 0, 550),
    ]:
        kbp_path = _write_synced_kbp(tmp_path / name, start_cs, end_cs)
        # Open via initial_file before show() to reproduce startup layout timing
        win = MainWindow(initial_file=str(kbp_path))
        try:
            assert win.project is not None
            assert win.wiping_view.canvas.scroll_x_cs == 0.0
            assert win.wiping_view._hscroll.value() == 0
            assert win.wiping_view._line_tree.verticalScrollBar().value() == 0
            assert win.wiping_view.canvas.playhead_cs == 0.0
            assert win.wiping_view.canvas.page_idx == 0
            assert win.wiping_view.canvas.line_idx == 0
            assert win.display_view.canvas.scroll_x_cs == 0.0
            assert win.display_view._hscroll.value() == 0
        finally:
            win.close()


def test_wiping_view_set_project_preserve_view_flag():
    _app()
    from kbp_editor.audio import AudioEngine
    from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
    from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES
    from kbp_editor.ui.wiping_view import LyricsWipingView

    proj = KbpProject(
        header=KbpHeader.parse(DEFAULT_KBP_HEADER_LINES),
        pages=[
            Page(
                lines=[
                    Line(
                        align="C",
                        style="A",
                        display_start=1200,
                        display_end=2200,
                        syllables=[Syllable(text="Hello", start=1500, end=2100)],
                    )
                ]
            )
        ],
    )

    view = LyricsWipingView(AudioEngine())
    try:
        view.set_project(proj, preserve_view=False)
        assert view.canvas.scroll_x_cs == 0.0
        assert view._hscroll.value() == 0

        view.canvas.set_scroll_x_cs(800.0)
        assert view.canvas.scroll_x_cs == 800.0

        view.set_project(proj, preserve_view=True)
        assert view.canvas.scroll_x_cs == 800.0

        view.set_project(proj, preserve_view=False)
        assert view.canvas.scroll_x_cs == 0.0
        assert view._hscroll.value() == 0
    finally:
        view.close()
