from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from video_pipeline.config import PipelineConfig
from video_pipeline.core.context import PipelineContext, StageRecord
from video_pipeline.core.errors import StageError
from video_pipeline.core.time import utcnow
from video_pipeline.stages.transcribe import TranscribeStage


class FakeWord:
    def __init__(self) -> None:
        self.word = " Hola"
        self.start = 0.0
        self.end = 0.5
        self.probability = 0.95


class FakeSegment:
    def __init__(self) -> None:
        self.start = 0.0
        self.end = 1.25
        self.text = " Hola mundo "
        self.avg_logprob = -0.2
        self.no_speech_prob = 0.01
        self.words = [FakeWord()]


class FakeInfo:
    language = "es"
    language_probability = 0.98
    duration = 1.25


class FakeModel:
    def transcribe(self, path: str, **kwargs: Any) -> tuple[list[FakeSegment], FakeInfo]:
        assert Path(path).is_file()
        assert kwargs["language"] == "es"
        assert kwargs["beam_size"] == 1
        assert kwargs["word_timestamps"] is True
        return [FakeSegment()], FakeInfo()


def _context(tmp_path: Path, **transcribe: Any) -> PipelineContext:
    config = PipelineConfig(
        input=tmp_path / "source.mp4",
        workdir=tmp_path / "work",
        run_id="demo",
        transcribe=transcribe or {"language": "es", "beam_size": 1},
    )
    ctx = PipelineContext.create(config, config.workdir or tmp_path, "demo")
    audio = ctx.stage_dir(2, "denoise") / "audio_denoised.wav"
    audio.parent.mkdir(parents=True, exist_ok=True)
    audio.write_bytes(b"RIFFfake")
    ctx.set_artifact("audio_denoised", audio)
    ctx.stages["transcribe"] = StageRecord(status="running", started_at=utcnow())
    return ctx


def test_transcribes_and_writes_subtitles(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ctx = _context(tmp_path, model="base", language="es", beam_size=1)
    captured: dict[str, Any] = {}

    def fake_model(model: str, device: str, compute_type: str) -> FakeModel:
        captured.update(model=model, device=device, compute_type=compute_type)
        return FakeModel()

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=fake_model))

    result = TranscribeStage().run(ctx)

    transcript = json.loads(result.artifact_path("transcript").read_text(encoding="utf-8"))
    assert transcript["model"] == "base"
    assert transcript["language"] == "es"
    assert transcript["segments"][0]["text"] == "Hola mundo"
    assert transcript["segments"][0]["confidence"] > 0.7
    assert transcript["segments"][0]["words"][0]["word"] == "Hola"
    srt = result.artifact_path("transcript_srt").read_text(encoding="utf-8")
    assert "00:00:00,000 --> 00:00:01,250" in srt
    vtt = result.artifact_path("transcript_vtt").read_text(encoding="utf-8")
    assert vtt.startswith("WEBVTT")
    assert "00:00:00.000 --> 00:00:01.250" in vtt
    assert captured == {"model": "base", "device": "cpu", "compute_type": "int8"}
    assert result.stages["transcribe"].metrics["segments"] == 1


def test_missing_dependency_has_install_hint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    with pytest.raises(StageError, match="pip install"):
        TranscribeStage().run(_context(tmp_path))


def test_missing_input_fails_before_model_load(tmp_path: Path) -> None:
    ctx = _context(tmp_path)
    ctx.artifact_path("audio_denoised").unlink()
    with pytest.raises(StageError, match="missing denoised audio"):
        TranscribeStage().run(ctx)


def test_stage_contract_and_plan(tmp_path: Path) -> None:
    stage = TranscribeStage()
    assert stage.inputs == ("audio_denoised",)
    assert stage.outputs == ("transcript", "transcript_srt", "transcript_vtt")
    plan = stage.plan(_context(tmp_path, language="es"))
    assert any("language=es" in part for command in plan for part in command)
