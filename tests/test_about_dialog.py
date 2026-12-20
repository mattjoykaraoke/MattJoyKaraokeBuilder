from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QPalette
from PySide6.QtWidgets import QApplication, QTextBrowser

import main as app_main
from kbp_editor.ui.about_dialog import _LicensesDialog

REPO_ROOT = Path(__file__).resolve().parent.parent


def _get_app() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_license_file_uses_current_app_name():
    text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Matt Joy Karaoke Builder" in text
    assert "Advanced KBP Editor" not in text


def test_third_party_licenses_completeness_and_user_facing():
    text = (REPO_ROOT / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8")

    required_snippets = [
        "PySide6",
        "FFmpeg",
        "python-soundfile",
        "libsndfile",
        "NumPy",
        "OpenBLAS",
        "cffi",
        "MIT No Attribution",
        "pycparser",
        "kbputils",
        "ass_imbk",
        "charset-normalizer",
        "GNU LESSER GENERAL PUBLIC LICENSE",
        "Version 2.1",
        "Version 3",
        "GCC RUNTIME LIBRARY EXCEPTION",
    ]
    for snippet in required_snippets:
        assert snippet in text, f"Missing expected notice/text: {snippet}"

    forbidden_snippets = [
        "LGPL Compliance Notes",
        "PyInstaller",
        "Development / Test Dependencies",
        "does **not** invoke",
        "[LICENSE](LICENSE)",
    ]
    for snippet in forbidden_snippets:
        assert snippet not in text, f"Unexpected internal/outdated text: {snippet}"


def test_licenses_dialog_renders_markdown_without_raw_fences(monkeypatch):
    _get_app()
    dlg = _LicensesDialog()

    assert dlg._tabs.count() == 2
    assert dlg._tabs.tabText(0) == "Application License"
    assert dlg._tabs.tabText(1) == "Third-Party Licenses && Attribution"

    assert isinstance(dlg._third_party_view, QTextBrowser)
    assert dlg._third_party_view.openLinks() is False

    app_lic_text = dlg._app_license_view.toPlainText()
    assert "Matt Joy Karaoke Builder" in app_lic_text
    assert "Advanced KBP Editor" not in app_lic_text

    tp_plain = dlg._third_party_view.toPlainText()
    assert "```" not in tp_plain
    assert "charset-normalizer" in tp_plain
    assert "MIT No Attribution" in tp_plain
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in tp_plain
    assert "GCC RUNTIME LIBRARY EXCEPTION" in tp_plain

    opened_urls: list[str] = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened_urls.append(u.toString()) or True)

    dlg._open_external_url(QUrl("https://www.qt.io/qt-for-python"))
    dlg._open_external_url(QUrl("http://github.com/itmightbekaraoke/python-ass"))
    dlg._open_external_url(QUrl("mailto:mattjoykaraoke@gmail.com"))
    dlg._open_external_url(QUrl("file:///C:/Windows/System32/calc.exe"))
    dlg._open_external_url(QUrl("LICENSE"))
    dlg._open_external_url(QUrl("javascript:alert(1)"))

    assert opened_urls == [
        "https://www.qt.io/qt-for-python",
        "http://github.com/itmightbekaraoke/python-ass",
        "mailto:mattjoykaraoke@gmail.com",
    ]


def test_apply_dark_theme_sets_link_colors():
    app = _get_app()
    app_main.apply_dark_theme(app)
    pal = app.palette()
    assert pal.color(QPalette.ColorRole.Link).name().lower() == "#60a5fa"
    assert pal.color(QPalette.ColorRole.LinkVisited).name().lower() == "#93c5fd"


def test_licenses_dialog_has_no_horizontal_overflow():
    app = _get_app()
    dlg = _LicensesDialog()
    dlg.show()
    app.processEvents()

    assert dlg._app_license_view.horizontalScrollBar().maximum() == 0
    assert dlg._third_party_view.horizontalScrollBar().maximum() == 0

    dlg._tabs.setCurrentIndex(1)
    dlg.resize(480, 500)
    app.processEvents()
    assert dlg._third_party_view.horizontalScrollBar().maximum() == 0

    dlg.close()

    in_fence = False
    for line_no, line in enumerate(
        (REPO_ROOT / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8").splitlines(),
        start=1,
    ):
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            assert len(line) <= 100, f"Fenced line {line_no} too long ({len(line)} chars)"
