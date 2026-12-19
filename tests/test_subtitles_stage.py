from __future__ import annotations

import json
from pathlib import Path

import pytest

from video_pipeline.config import PipelineConfig
from video_pipeline.core.context import PipelineContext
from video_pipeline.stages.subtitles import SubtitlesStage


def _ctx(tmp_path: Path, **config: object) -> PipelineContext:
    source = tmp_path / "source.mp4"
    source.write_bytes(b"src")
    cfg = PipelineConfig(input=source, workdir=tmp_path / "work", run_id="demo", **config)
    ctx = PipelineContext.create(cfg, cfg.workdir or tmp_path, "demo")
    for key, name in (
        ("video", "video.mp4"),
        ("audio", "audio.wav"),
        ("transcript", "transcript.json"),
    ):
        path = ctx.stage_dir(1, "ingest") / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        ctx.set_artifact(key, path)
    return ctx


def test_subtitles_stage_soft_writes_aligned_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _ctx(tmp_path, steps=["ingest", "transcribe", "cut", "subtitles"])
    transcript = ctx.artifact_path("transcript")
    transcript.write_text(
        json.dumps(
            {
                "segments": [
                    {"start": 0.0, "end": 2.0, "text": "hello world"},
                    {"start": 5.0, "end": 6.0, "text": "again"},
                ]
            }
        ),
        encoding="utf-8",
    )
    cuts = ctx.stage_dir(3, "cut") / "cuts.json"
    cuts.parent.mkdir(parents=True, exist_ok=True)
    cuts.write_text(
        json.dumps(
            {
                "segments": [
                    {"action": "keep", "start": 0.0, "end": 2.0},
                    {"action": "remove", "start": 2.0, "end": 5.0},
                    {"action": "keep", "start": 5.0, "end": 6.0},
                ]
            }
        ),
        encoding="utf-8",
    )
    ctx.set_artifact("cuts", cuts)
    captured: dict[str, list[str]] = {}

    def fake_run(args: list[str], **kwargs: object) -> None:
        captured["args"] = args
        Path(args[-1]).write_bytes(b"mp4")

    monkeypatch.setattr("video_pipeline.stages.subtitles.run_ffmpeg", fake_run)
    SubtitlesStage().run(ctx)

    srt = (tmp_path / "work" / "04_subtitles" / "subs.srt").read_text(encoding="utf-8")
    assert "00:00:00,000 --> 00:00:02,000" in srt
    assert "00:00:02,000 --> 00:00:03,000" in srt
    assert "mov_text" in captured["args"]
    assert ctx.artifacts["video_subtitled"] == "04_subtitles/video_subtitled.mp4"


def test_subtitles_stage_burn_uses_translated_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _ctx(
        tmp_path,
        steps=["ingest", "transcribe", "translate", "subtitles"],
        subtitles={"mode": "burn", "source_artifact": "transcript_translated", "font_size": 30},
    )
    translated = ctx.stage_dir(3, "translate") / "transcript_translated.json"
    translated.parent.mkdir(parents=True, exist_ok=True)
    translated.write_text(
        json.dumps({"segments": [{"start": 0.0, "end": 1.0, "text": "hola"}]}), encoding="utf-8"
    )
    ctx.set_artifact("transcript_translated", translated)
    captured: dict[str, list[str]] = {}

    def fake_run(args: list[str], **kwargs: object) -> None:
        captured["args"] = args
        Path(args[-1]).write_bytes(b"mp4")

    monkeypatch.setattr("video_pipeline.stages.subtitles.run_ffmpeg", fake_run)
    SubtitlesStage().run(ctx)

    filter_complex = captured["args"][captured["args"].index("-filter_complex") + 1]
    assert "subtitles='" in filter_complex
    assert "FontSize=30" in filter_complex
