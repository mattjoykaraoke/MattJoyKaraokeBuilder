from __future__ import annotations

import os
import numpy as np
import pytest
import soundfile as sf
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from kbp_editor.audio import WaveformData
from kbp_editor.ui.common import draw_waveform_layer


def _write_impulse_wav(path, sr: int, duration_sec: float, impulse_sec: float) -> None:
    total = int(round(duration_sec * sr))
    samples = np.zeros(total, dtype=np.float32)
    idx = max(0, min(total - 1, int(round(impulse_sec * sr))))
    samples[idx] = 0.9
    sf.write(str(path), samples, sr, subtype="PCM_16")


def test_waveform_44100_no_drift_late_in_song(tmp_path) -> None:
    wav_path = tmp_path / "late_44100.wav"
    _write_impulse_wav(wav_path, sr=44100, duration_sec=290.0, impulse_sec=287.34)

    wf = WaveformData.from_file(wav_path, buckets_per_sec=200)

    expected_bucket = int(round(287.34 * 200))  # 57468
    old_drifted_bucket = 57598
    assert int(np.argmax(wf.peaks)) == expected_bucket
    assert wf.peaks[expected_bucket] == pytest.approx(1.0)
    assert wf.peaks[old_drifted_bucket] == 0.0


@pytest.mark.parametrize("sr", [48000, 22050])
def test_waveform_cross_sample_rate_alignment(tmp_path, sr: int) -> None:
    wav_path = tmp_path / f"late_{sr}.wav"
    _write_impulse_wav(wav_path, sr=sr, duration_sec=290.0, impulse_sec=287.34)

    wf = WaveformData.from_file(wav_path, buckets_per_sec=200)

    expected_bucket = int(round(287.34 * 200))  # 57468
    assert int(np.argmax(wf.peaks)) == expected_bucket
    assert wf.peaks[expected_bucket] == pytest.approx(1.0)


def test_waveform_tail_preservation_and_edge_cases(tmp_path) -> None:
    # Impulse inside the final 50 ms must not be trimmed away
    tail_wav = tmp_path / "tail_44100.wav"
    _write_impulse_wav(tail_wav, sr=44100, duration_sec=10.0, impulse_sec=9.98)
    wf_tail = WaveformData.from_file(tail_wav, buckets_per_sec=200)
    peak_idx = int(np.argmax(wf_tail.peaks))
    assert wf_tail.peaks[peak_idx] == pytest.approx(1.0)
    assert peak_idx == int(round(9.98 * 200))

    # 1-sample file edge case
    tiny_wav = tmp_path / "one_sample.wav"
    sf.write(str(tiny_wav), np.array([0.8], dtype=np.float32), 44100, subtype="PCM_16")
    wf_tiny = WaveformData.from_file(tiny_wav, buckets_per_sec=200)
    assert len(wf_tiny.peaks) == 1
    assert wf_tiny.peaks[0] == pytest.approx(1.0)

    # Odd sample rate should not be halved for scrub PCM
    odd_wav = tmp_path / "odd_sr.wav"
    sf.write(str(odd_wav), np.zeros(44101, dtype=np.float32), 44101, subtype="PCM_16")
    wf_odd = WaveformData.from_file(odd_wav, buckets_per_sec=200)
    assert wf_odd.scrub_sr == 44101


def test_draw_waveform_layer_position_and_end_cutoff(monkeypatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _app = QApplication.instance() or QApplication([])

    peaks = np.zeros(290 * 200, dtype=np.float32)  # 290.00 s = 29000 cs
    peaks[57468] = 1.0  # 287.34 s = 28734.0 cs
    peaks[-1] = 1.0     # final bucket at 289.995 s
    wf = WaveformData(peaks=peaks, duration_cs=29000, buckets_per_sec=200)

    img = QImage(400, 100, QImage.Format.Format_ARGB32)
    img.fill(0)
    painter = QPainter(img)
    drawn_lines = []
    orig_draw_lines = painter.drawLines

    def _capture_lines(lines):
        drawn_lines.extend(lines)
        return orig_draw_lines(lines)

    monkeypatch.setattr(painter, "drawLines", _capture_lines)
    try:
        # Check impulse alignment at 28734.0 cs
        draw_waveform_layer(
            painter,
            wf,
            width=400,
            top=0,
            height=100,
            scroll_left_cs=28700.0,
            px_per_cs=2.4,
            color=QColor(65, 225, 200),
            step_px=1,
        )
        tall_xs = [line.x1() for line in drawn_lines if abs(line.y2() - line.y1()) > 1.0]
        expected_x = (28734.0 - 28700.0) * 2.4  # 81.6 px
        assert len(tall_xs) == 1
        assert abs(tall_xs[0] - expected_x) <= 1.0

        # Check end cutoff at 29000.0 cs (x = (29000 - 28950) * 2.4 = 120.0 px)
        drawn_lines.clear()
        draw_waveform_layer(
            painter,
            wf,
            width=400,
            top=0,
            height=100,
            scroll_left_cs=28950.0,
            px_per_cs=2.4,
            color=QColor(65, 225, 200),
            step_px=1,
        )
        assert len(drawn_lines) > 0
        assert all(line.x1() < 120.0 for line in drawn_lines)
    finally:
        painter.end()
