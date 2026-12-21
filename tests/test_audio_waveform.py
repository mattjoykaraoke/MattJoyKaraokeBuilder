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


def test_qtaudio_enum_matches_qaudiosink_and_scrub_and_pcm_initialize(tmp_path) -> None:
    import time
    from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
    from kbp_editor.audio import AudioEngine, _QtAudio

    app = QApplication.instance() or QApplication([])
    dev = QMediaDevices.defaultAudioOutput()
    if dev.isNull():
        pytest.skip("No default audio output device available")

    # Verify _QtAudio enum classes match QAudioSink.error() / state() in this PySide6 version
    probe_fmt = QAudioFormat()
    probe_fmt.setSampleRate(44100)
    probe_fmt.setChannelCount(2)
    probe_fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    probe_sink = QAudioSink(dev, probe_fmt)
    try:
        assert probe_sink.error() == _QtAudio.Error.NoError
        assert probe_sink.state() == _QtAudio.State.StoppedState
    finally:
        probe_sink.stop()
        probe_sink.deleteLater()

    # Build a 1-second stereo 44.1 kHz sine wav
    sr = 44100
    t = np.linspace(0.0, 1.0, sr, endpoint=False, dtype=np.float32)
    mono = 0.4 * np.sin(2.0 * np.pi * 440.0 * t)
    stereo = np.stack([mono, mono], axis=1)
    wav_path = tmp_path / "scrub_test.wav"
    sf.write(str(wav_path), stereo, sr, subtype="PCM_16")

    eng = AudioEngine()
    try:
        assert eng.load_main(wav_path) is True
        # Direct 1.0x PCM sink must initialize without being falsely rejected by NoError/StoppedState check
        assert eng._pcm_sink is not None
        assert eng._pcm_sink.error() == _QtAudio.Error.NoError

        # Scrub audio must create and retain a live _scrub_sink & _scrub_io
        eng.set_scrub_audio_enabled(True)
        eng.set_position_cs(20.0, scrub_audio=True)
        assert eng._scrub_sink is not None
        assert eng._scrub_io is not None
        assert eng._scrub_sink.error() in (_QtAudio.Error.NoError, _QtAudio.Error.UnderrunError)
        assert eng._last_scrub_grain_wall > 0.0

        # Verify scrub still works after a play -> pause cycle
        first_wall = eng._last_scrub_grain_wall
        eng.play()
        time.sleep(0.08)
        app.processEvents()
        assert eng._pcm_active is True
        eng.pause()
        time.sleep(0.06)
        app.processEvents()
        assert eng.is_playing is False
        eng.set_position_cs(40.0, scrub_audio=True)
        assert eng._scrub_sink is not None
        assert eng._scrub_io is not None
        assert eng._last_scrub_grain_wall > first_wall
    finally:
        eng.shutdown()
        app.processEvents()


def test_scrub_drag_pauses_during_playback_and_resumes_on_release(tmp_path) -> None:
    import time
    from PySide6.QtMultimedia import QMediaDevices
    from kbp_editor.audio import AudioEngine

    app = QApplication.instance() or QApplication([])
    if QMediaDevices.defaultAudioOutput().isNull():
        pytest.skip("No default audio output device available")

    sr = 44100
    t = np.linspace(0.0, 2.0, sr * 2, endpoint=False, dtype=np.float32)
    mono = 0.35 * np.sin(2.0 * np.pi * 440.0 * t)
    wav_path = tmp_path / "drag_scrub.wav"
    sf.write(str(wav_path), np.stack([mono, mono], axis=1), sr, subtype="PCM_16")

    eng = AudioEngine()
    try:
        assert eng.load_main(wav_path) is True
        eng.set_scrub_audio_enabled(True)

        # Case 1: drag while playing -> pauses, plays clean scrub grain, resumes on release
        eng.play()
        time.sleep(0.05)
        app.processEvents()
        assert eng.is_playing is True

        eng.begin_scrub_drag()
        assert eng.is_playing is False
        assert eng._pcm_active is False
        assert eng._resume_after_scrub is True

        eng.set_position_cs(80.0, scrub_audio=True)
        assert eng.is_playing is False
        assert eng._pcm_active is False
        assert eng._scrub_sink is not None
        assert eng._last_scrub_grain_wall > 0.0

        eng.end_scrub_drag()
        assert eng.is_playing is True
        assert abs(eng.smooth_position_cs - 80.0) < 5.0

        # Case 2: manual pause clears scrub drag state
        eng.begin_scrub_drag()
        assert eng._resume_after_scrub is True
        eng.pause()
        assert eng._scrub_dragging is False
        assert eng._resume_after_scrub is False

        # Case 3: drag while paused -> stays paused on release
        assert eng.is_playing is False
        eng.begin_scrub_drag()
        eng.set_position_cs(40.0, scrub_audio=True)
        eng.end_scrub_drag()
        assert eng.is_playing is False
    finally:
        eng.shutdown()
        app.processEvents()
