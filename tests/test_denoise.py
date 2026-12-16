from __future__ import annotations

import sys
from pathlib import Path

import pytest

from video_pipeline.config import PipelineConfig
from video_pipeline.core.context import PipelineContext, StageRecord
from video_pipeline.core.errors import StageError
from video_pipeline.core.time import utcnow
from video_pipeline.stages import denoise as denoise_module
from video_pipeline.stages.denoise import DenoiseStage


def _context(tmp_path: Path, backend: str) -> PipelineContext:
    config = PipelineConfig(
        input=tmp_path / "source.mp4",
        workdir=tmp_path / "work",
        run_id="demo",
        denoise={"backend": backend, "strength": 0.8},
    )
    ctx = PipelineContext.create(config, config.workdir or tmp_path / "work", "demo")
    audio = ctx.stage_dir(1, "ingest") / "audio.wav"
    audio.parent.mkdir(parents=True, exist_ok=True)
    audio.write_bytes(b"RIFFfake")
    ctx.set_artifact("audio", audio)
    ctx.stages["denoise"] = StageRecord(status="running", started_at=utcnow())
    return ctx


def test_backend_selection_and_validation(tmp_path: Path) -> None:
    config = PipelineConfig.model_validate(
        {"input": "in.mp4", "denoise": {"backend": "noisereduce"}}
    )
    assert config.denoise.backend == "noisereduce"
    with pytest.raises(ValueError, match="backend"):
        PipelineConfig.model_validate({"input": "in.mp4", "denoise": {"backend": "unknown"}})


def test_afftdn_command_construction(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ctx = _context(tmp_path, "afftdn")
    captured: list[list[str]] = []

    def fake_run_ffmpeg(args: list[str], **kwargs: object) -> object:
        captured.append(args)
        Path(args[-1]).write_bytes(b"wav")
        return None

    monkeypatch.setattr(denoise_module, "run_ffmpeg", fake_run_ffmpeg)
    result = DenoiseStage().run(ctx)
    assert captured and "afftdn=nr=32" in captured[0]
    assert result.artifact_path("audio_denoised").is_file()
    assert result.stages["denoise"].metrics == {"backend": "afftdn", "strength": 0.8}


def test_noisereduce_dependency_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ctx = _context(tmp_path, "noisereduce")
    monkeypatch.setitem(sys.modules, "noisereduce", None)
    with pytest.raises(StageError, match="pip install"):
        DenoiseStage().run(ctx)


def test_deepfilternet_dependency_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ctx = _context(tmp_path, "deepfilternet")
    monkeypatch.setattr(denoise_module.shutil, "which", lambda name: None)
    with pytest.raises(StageError, match="DeepFilterNet"):
        DenoiseStage().run(ctx)


def test_stage_contract(tmp_path: Path) -> None:
    stage = DenoiseStage()
    assert stage.inputs == ("audio",)
    assert stage.outputs == ("audio_denoised",)
    assert stage.plan(_context(tmp_path, "afftdn"))
