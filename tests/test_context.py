from __future__ import annotations

from pathlib import Path

import pytest

from video_pipeline.config import PipelineConfig
from video_pipeline.core.context import CONTEXT_FILENAME, PipelineContext, StageRecord
from video_pipeline.core.time import utcnow


def test_context_save_load_and_artifacts(tmp_path: Path) -> None:
    config = PipelineConfig(input=tmp_path / "source.mp4")
    ctx = PipelineContext.create(config, tmp_path / "work", "demo")
    artifact = ctx.stage_dir(1, "ingest") / "audio.wav"
    artifact.parent.mkdir(parents=True)
    artifact.touch()
    ctx.set_artifact("audio", artifact)
    assert ctx.artifact_path("audio") == artifact
    ctx.stages["ingest"] = StageRecord(
        status="ok", started_at=utcnow(), artifacts={"audio": "01_ingest/audio.wav"}
    )
    ctx.save()

    loaded = PipelineContext.load(tmp_path / "work" / CONTEXT_FILENAME)
    assert loaded.artifact_path("audio") == artifact
    assert loaded.stages["ingest"].status == "ok"
    assert loaded.source == config.input.resolve()


def test_relative_workdir_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    config = PipelineConfig(input=Path("source.mp4"), workdir=Path("runs/demo"))
    ctx = PipelineContext.create(config, config.workdir, "demo")
    path = ctx.stage_dir(1, "ingest") / "audio.wav"
    ctx.set_artifact("audio", path)
    assert ctx.artifacts["audio"] == "01_ingest/audio.wav"
    assert ctx.artifact_path("audio") == Path("runs/demo/01_ingest/audio.wav")


def test_missing_artifact_message(tmp_path: Path) -> None:
    config = PipelineConfig(input=tmp_path / "source.mp4")
    ctx = PipelineContext.create(config, tmp_path / "work", "demo")
    with pytest.raises(KeyError, match="unknown artifact 'video'"):
        ctx.artifact_path("video")
