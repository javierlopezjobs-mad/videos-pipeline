from __future__ import annotations

import json
from pathlib import Path

import pytest

from video_pipeline.config import PipelineConfig
from video_pipeline.core.context import PipelineContext, StageRecord
from video_pipeline.core.time import utcnow
from video_pipeline.media.ffmpeg import CommandResult
from video_pipeline.stages import ingest as ingest_module
from video_pipeline.stages.ingest import IngestStage


def test_ingest_uses_resolved_ffprobe_and_writes_artifacts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    config = PipelineConfig(input=source, workdir=tmp_path / "work", ffprobe_bin="custom-probe")
    ctx = PipelineContext.create(config, config.workdir or tmp_path, "demo")
    ctx.stages["ingest"] = StageRecord(status="running", started_at=utcnow())
    calls: list[list[str]] = []

    def fake_run_command(args: list[str], **kwargs: object) -> CommandResult:
        calls.append(args)
        return CommandResult(
            tuple(args),
            0,
            json.dumps(
                {
                    "format": {"duration": "2.5"},
                    "streams": [
                        {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000"},
                        {"codec_type": "video", "codec_name": "h264"},
                    ],
                }
            ),
            "",
        )

    def fake_run_ffmpeg(args: list[str], **kwargs: object) -> None:
        Path(args[-1]).write_bytes(b"media")

    monkeypatch.setattr(ingest_module, "resolve_tool", lambda name, override: "/resolved/ffprobe")
    monkeypatch.setattr(ingest_module, "run_command", fake_run_command)
    monkeypatch.setattr(ingest_module, "run_ffmpeg", fake_run_ffmpeg)

    result = IngestStage().run(ctx)
    assert calls[0][0] == "/resolved/ffprobe"
    assert result.artifact_path("audio").is_file()
    assert result.artifact_path("video").is_file()
    assert result.artifact_path("probe").is_file()
    assert result.source_metadata["duration"] == 2.5
    assert set(result.artifacts) == {"audio", "video", "probe"}
