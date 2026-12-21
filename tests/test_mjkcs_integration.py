from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication

import main as mjkb_main
from kbp_editor.cli import main as cli_main
from kbp_editor.model import KbpHeader, KbpProject, Line, Page, Syllable
from kbp_editor.tap_sync import DEFAULT_KBP_HEADER_LINES
from kbp_editor.ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def _make_sample_kbp(tmp_path: Path, name: str = "Artist - Song.kbp") -> Path:
    raw = []
    for ln in DEFAULT_KBP_HEADER_LINES:
        if ln.startswith("Title"):
            raw.append("Title     Song")
        elif ln.startswith("Artist"):
            raw.append("Artist    Artist")
        else:
            raw.append(ln)
    proj = KbpProject(
        header=KbpHeader.parse(raw),
        pages=[
            Page(
                lines=[
                    Line(
                        "C",
                        "A",
                        100,
                        350,
                        syllables=[
                            Syllable("Hel", 120, 180),
                            Syllable("lo ", 180, 240),
                            Syllable("world", 240, 300),
                        ],
                    )
                ]
            )
        ],
    )
    p = tmp_path / name
    proj.save(p)
    return p


def test_parse_cli_args_hidden_integration_flags() -> None:
    args = mjkb_main.parse_cli_args(
        [
            "song.kbp",
            "--audio",
            "main.flac",
            "--vocal",
            "vocals.flac",
            "--instrumental",
            "inst.flac",
            "--ass-out",
            "video/song.ass",
            "--video-out",
            "video/song.mp4",
            "--cover",
            "cover.jpg",
            "--tab",
            "finishing",
        ]
    )
    assert args.file == "song.kbp"
    assert args.audio == "main.flac"
    assert args.vocal == "vocals.flac"
    assert args.instrumental == "inst.flac"
    assert args.ass_out == "video/song.ass"
    assert args.video_out == "video/song.mp4"
    assert args.cover == "cover.jpg"
    assert args.tab == "finishing"


def test_cli_export_ass_from_kbp_and_synced_mjkp(tmp_path: Path) -> None:
    kbp_path = _make_sample_kbp(tmp_path)
    ass_out = tmp_path / "Video" / "Artist - Song.ass"

    rc = cli_main(["export-ass", str(kbp_path), "--out", str(ass_out), "--json"])
    assert rc == 0
    assert ass_out.is_file()
    text = ass_out.read_text(encoding="utf-8-sig")
    assert "[Script Info]" in text

    # Also verify synced .mjkp input directly
    mjkp_path = tmp_path / "Artist - Song.mjkp"
    mjkp_path.write_text(
        json.dumps(
            {
                "version": 1,
                "synced_kbp_text": kbp_path.read_text(encoding="utf-8"),
                "outline_wipe_enabled": True,
            }
        ),
        encoding="utf-8",
    )
    ass_out_2 = tmp_path / "Video" / "FromMjkp.ass"
    rc2 = cli_main(["export-ass", str(mjkp_path), "--out", str(ass_out_2)])
    assert rc2 == 0
    assert ass_out_2.is_file()
    assert "chromalyric_style_meta:" in ass_out_2.read_text(encoding="utf-8-sig")


def test_finishing_view_launch_context_and_tab(tmp_path: Path) -> None:
    _ensure_qapp()
    kbp_path = _make_sample_kbp(tmp_path)
    inst_path = tmp_path / "Artist - Song (Instrumental).flac"
    inst_path.write_bytes(b"fake")
    cover_path = tmp_path / "cover.jpg"
    cover_path.write_bytes(b"fake")
    ass_out = tmp_path / "Video" / "Artist - Song.ass"
    vid_out = tmp_path / "Video" / "Artist - Song.mp4"

    win = MainWindow(
        initial_file=str(kbp_path),
        initial_instrumental=str(inst_path),
        initial_ass_out=str(ass_out),
        initial_video_out=str(vid_out),
        initial_cover=str(cover_path),
        initial_tab="finishing",
    )
    try:
        assert win._tabs.currentWidget() is win.finishing_view
        assert win.finishing_view._vid_audio_edit.text() == str(inst_path)
        assert win.finishing_view._vid_out_edit.text() == str(vid_out)
        assert win.finishing_view._extract_edit.text() == str(cover_path)
        assert str(ass_out) in win.finishing_view._source_lbl.text()
    finally:
        win.finishing_view.shutdown()
        win.close()


def test_external_file_watcher_ignores_self_save_and_detects_external_edit(
    tmp_path: Path, monkeypatch
) -> None:
    _ensure_qapp()
    kbp_path = _make_sample_kbp(tmp_path)
    win = MainWindow(initial_file=str(kbp_path))
    try:
        assert win._watched_project_path == kbp_path
        initial_stat = win._watched_project_stat
        assert initial_stat is not None

        # Self-save must update _watched_project_stat and NOT trigger external reload prompt
        prompted = []
        monkeypatch.setattr(
            "kbp_editor.ui.main_window.QMessageBox.exec",
            lambda self: prompted.append(self.windowTitle()) or 0,
        )
        assert win.save_kbp() is True
        win._check_watched_project_file()
        assert prompted == []

        # External modification must trigger the prompt
        time.sleep(0.02)
        kbp_path.write_text(kbp_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        st = kbp_path.stat()
        os.utime(kbp_path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        win._check_watched_project_file()
        assert prompted == ["File Modified Externally"]
    finally:
        win.finishing_view.shutdown()
        win.close()


def _write_tiny_wav(path: Path, freq_hz: float = 440.0, duration_s: float = 0.2) -> Path:
    import math
    import struct
    import wave

    sr = 8000
    n_samples = int(sr * duration_s)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n_samples):
            val = int(8000 * math.sin(2.0 * math.pi * freq_hz * i / sr))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return path


def test_three_way_audio_sources_and_cli_audio_source_flag(tmp_path: Path) -> None:
    _ensure_qapp()
    kbp_path = _make_sample_kbp(tmp_path)
    main_wav = _write_tiny_wav(tmp_path / "main.wav", 440.0)
    inst_wav = _write_tiny_wav(tmp_path / "inst.wav", 330.0)
    vocal_wav = _write_tiny_wav(tmp_path / "vocal.wav", 660.0)

    args = mjkb_main.parse_cli_args(
        [
            str(kbp_path),
            "--audio",
            str(main_wav),
            "--instrumental",
            str(inst_wav),
            "--vocal",
            str(vocal_wav),
            "--audio-source",
            "vocal",
        ]
    )
    assert args.audio_source == "vocal"

    win = MainWindow(
        initial_file=args.file,
        initial_audio=args.audio,
        initial_vocal=args.vocal,
        initial_instrumental=args.instrumental,
        initial_audio_source=args.audio_source,
    )
    try:
        assert win.audio.has_main_audio
        assert win.audio.has_instrumental_audio
        assert win.audio.has_vocal_audio
        assert win.audio.active_source == "vocal"
        assert win.audio.use_vocal_audio is True
        assert win._audio_src_combo.currentData() == "vocal"

        # Switch to instrumental via combo box
        inst_idx = win._audio_src_combo.findData("instrumental")
        assert inst_idx >= 0
        win._audio_src_combo.setCurrentIndex(inst_idx)
        assert win.audio.active_source == "instrumental"
        assert win.audio.active_waveform is win.audio.instrumental_waveform

        # Switch back to main via combo box
        main_idx = win._audio_src_combo.findData("main")
        win._audio_src_combo.setCurrentIndex(main_idx)
        assert win.audio.active_source == "main"
        assert win.audio.active_waveform is win.audio.main_waveform
    finally:
        win.finishing_view.shutdown()
        win.close()
