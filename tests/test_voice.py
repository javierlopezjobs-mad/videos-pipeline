from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.config import PipelineConfig
from video_pipeline.core.context import PipelineContext, StageRecord
from video_pipeline.core.errors import StageError
from video_pipeline.core.time import utcnow
from video_pipeline.media import ffmpeg
from video_pipeline.media import tts as tts_media
from video_pipeline.media.retime import wav_duration
from video_pipeline.stages import voice as voice_module
from video_pipeline.stages.voice import VoiceStage

try:
    ffmpeg.resolve_tool("ffmpeg", None)
    HAS_FFMPEG = True
except ffmpeg.FFmpegError:
    HAS_FFMPEG = False

pytestmark = pytest.mark.skipif(not HAS_FFMPEG, reason="requires ffmpeg")


def _context(tmp_path: Path, **voice: Any) -> PipelineContext:
    config = PipelineConfig(
        input=tmp_path / "source.mp4",
        workdir=tmp_path / "work",
        run_id="demo",
        steps=["ingest", "denoise", "transcribe", "cut", "voice"],
        voice=voice,
    )
    ctx = PipelineContext.create(config, config.workdir or tmp_path, "demo")
    ctx.source_metadata = {"duration": 4.0}
    cut_dir = ctx.stage_dir(4, "cut")
    cut_dir.mkdir(parents=True, exist_ok=True)
    audio = cut_dir / "audio_cut.wav"
    tts_media.write_silence(audio, 4.0, 48000)
    ctx.set_artifact("audio_cut", audio)
    cuts = cut_dir / "cuts.json"
    cuts.write_text(
        json.dumps(
            {
                "segments": [
                    {"action": "keep", "start": 0.0, "end": 2.0},
                    {"action": "keep", "start": 2.0, "end": 4.0},
                ]
            }
        ),
        encoding="utf-8",
    )
    ctx.set_artifact("cuts", cuts)
    transcript_dir = ctx.stage_dir(3, "transcribe")
    transcript_dir.mkdir(parents=True, exist_ok=True)
    transcript = transcript_dir / "transcript.json"
    transcript.write_text(
        json.dumps(
            {
                "segments": [
                    {"start": 0.0, "end": 2.0, "text": "hola"},
                    {"start": 2.0, "end": 4.0, "text": "mundo"},
                ]
            }
        ),
        encoding="utf-8",
    )
    ctx.set_artifact("transcript", transcript)
    ctx.stages["voice"] = StageRecord(status="running", started_at=utcnow())
    return ctx


def test_keep_copies_cut_audio(tmp_path: Path) -> None:
    ctx = _context(tmp_path, mode="keep")
    result = VoiceStage().run(ctx)
    voice = result.artifact_path("voice")
    assert voice.read_bytes() == result.artifact_path("audio_cut").read_bytes()
    report = json.loads(result.artifact_path("voice_report").read_text(encoding="utf-8"))
    assert report["mode"] == "keep"
    assert report["needs_review"] == 0
    assert result.stages["voice"].metrics["mode"] == "keep"


def test_tts_renders_and_reports_drift(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class FakeEngine:
        def synthesize(self, text: str, output: Path) -> None:
            assert text in ("hola", "mundo")
            tts_media.write_silence(output, 0.4, 24000)

    monkeypatch.setattr(tts_media, "resolve_engine", lambda config: FakeEngine())
    ctx = _context(tmp_path, mode="tts", tts={"engine": "kokoro"})
    result = VoiceStage().run(ctx)
    report = json.loads(result.artifact_path("voice_report").read_text(encoding="utf-8"))
    assert report["mode"] == "tts"
    assert len(report["segments"]) == 2
    assert report["segments"][0]["start"] == 0.0
    assert report["segments"][1]["start"] == 2.0
    assert report["needs_review"] == 2
    assert abs(wav_duration(result.artifact_path("voice")) - 4.0) < 0.2


def test_rvc_command_substitution_and_timing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    model = tmp_path / "model.pth"
    model.write_bytes(b"model")
    captured: list[list[str]] = []
    calls: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured.append(args)
        calls.append(args)
        source = Path(args[args.index("--input") + 1])
        output = Path(args[args.index("--output") + 1])
        shutil.copy2(source, output)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(voice_module, "run_command", fake_run)
    ctx = _context(
        tmp_path,
        mode="rvc",
        rvc={
            "command": [
                "rvc",
                "--model",
                "{model}",
                "--input",
                "{input}",
                "--output",
                "{output}",
            ],
            "model_path": str(model),
        },
    )
    result = VoiceStage().run(ctx)
    assert str(model) in captured[0]
    report = json.loads(result.artifact_path("voice_report").read_text(encoding="utf-8"))
    assert report["mode"] == "rvc"
    assert report["drift"] == 0.0
    assert calls


def test_rvc_requires_command(tmp_path: Path) -> None:
    ctx = _context(tmp_path, mode="rvc")
    with pytest.raises(StageError, match="rvc.command"):
        VoiceStage().run(ctx)
