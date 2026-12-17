from __future__ import annotations

import wave
from pathlib import Path

from video_pipeline.media.retime import (
    drift_metrics,
    fit_tempo,
    mix_command,
    retime_segments,
    wav_duration,
)


def test_retime_segments_maps_source_time_to_cut_timeline() -> None:
    segments = [
        {"start": 0.0, "end": 2.0, "text": "hola"},
        {"start": 3.0, "end": 4.0, "text": "mundo"},
        {"start": 9.0, "end": 10.0, "text": "ignored"},
    ]
    slots = retime_segments(segments, [(0.0, 2.0), (3.0, 4.0)])
    assert [(slot["start"], slot["end"], slot["text"]) for slot in slots] == [
        (0.0, 2.0, "hola"),
        (2.0, 3.0, "mundo"),
    ]


def test_retime_segments_handles_segment_spanning_a_cut() -> None:
    slots = retime_segments([{"start": 1.0, "end": 5.0, "text": "frase"}], [(1.0, 2.0), (4.0, 5.0)])
    assert slots[0]["start"] == 0.0
    assert slots[0]["end"] == 2.0


def test_fit_tempo_is_bounded() -> None:
    assert fit_tempo(1.0, 2.0, 0.25) == 0.8
    assert fit_tempo(4.0, 2.0, 0.25) == 1.25
    assert fit_tempo(2.0, 2.0, 0.25) == 1.0


def test_drift_metrics_flags_excessive_drift() -> None:
    metrics = drift_metrics(3.0, 2.0, 1.25, 0.15)
    assert metrics["drift"] == 1.0
    assert metrics["relative_drift"] == 0.5
    assert metrics["needs_review"] is True


def test_mix_command_places_segments_on_timeline(tmp_path: Path) -> None:
    command = mix_command(
        [tmp_path / "a.wav", tmp_path / "b.wav"], [0.0, 2.5], 5.0, tmp_path / "out.wav"
    )
    joined = " ".join(command)
    assert "adelay=0:all=1[a0]" in joined
    assert "adelay=2500:all=1[a1]" in joined
    assert "amix=inputs=2:duration=longest:normalize=0" in joined
    assert "atrim=duration=5.000[out]" in joined


def test_wav_duration(tmp_path: Path) -> None:
    path = tmp_path / "tone.wav"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(24000)
        handle.writeframes(b"\x00\x00" * 12000)
    assert wav_duration(path) == 0.5
