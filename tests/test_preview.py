from __future__ import annotations

from pathlib import Path

import pytest

from video_pipeline.config import PipelineConfig
from video_pipeline.core import preview as preview_module
from video_pipeline.core.context import PipelineContext
from video_pipeline.media.ffmpeg import mux_preview_command


def _context(tmp_path: Path) -> PipelineContext:
    config = PipelineConfig(input=tmp_path / "source.mp4", workdir=tmp_path / "work", run_id="demo")
    ctx = PipelineContext.create(config, config.workdir or tmp_path, "demo")
    return ctx


def _artifact(
    ctx: PipelineContext,
    key: str,
    name: str,
    *,
    stage: int = 1,
    stage_name: str = "ingest",
    content: bytes = b"media",
) -> Path:
    path = ctx.stage_dir(stage, stage_name) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    ctx.set_artifact(key, path)
    return path


def test_mux_command() -> None:
    command = mux_preview_command(Path("video.mp4"), Path("audio.wav"), Path("output.mp4"))
    assert command[1] == "video.mp4"
    assert command[3] == "audio.wav"
    assert "aac" in command
    assert "copy" in command
    assert command[-1] == "output.mp4"


def test_preview_selects_newest_artifacts(tmp_path: Path) -> None:
    ctx = _context(tmp_path)
    _artifact(ctx, "video", "video.mp4")
    _artifact(ctx, "audio", "audio.wav")
    command = preview_module.preview_command(ctx, 2, "denoise")
    assert command is not None
    assert str(ctx.artifact_path("video")) in command
    assert str(ctx.artifact_path("audio")) in command

    _artifact(ctx, "video_cut", "video_cut.mp4", stage=4, stage_name="cut")
    _artifact(ctx, "mix", "mix.wav", stage=8, stage_name="render")
    command = preview_module.preview_command(ctx, 8, "render")
    assert command is not None
    assert str(ctx.artifact_path("video_cut")) in command
    assert str(ctx.artifact_path("mix")) in command
    assert str(ctx.stage_dir(8, "render") / "output.mp4") in command


def test_render_preview_writes_stage_and_latest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ctx = _context(tmp_path)
    _artifact(ctx, "video", "video.mp4")
    _artifact(ctx, "audio_denoised", "audio_denoised.wav", stage=2, stage_name="denoise")
    logs: list[Path] = []

    def fake_run(args: list[str], **kwargs: object) -> None:
        Path(args[-1]).write_bytes(b"mp4")
        logs.append(kwargs["log_file"])  # type: ignore[arg-type]

    monkeypatch.setattr(preview_module, "run_ffmpeg", fake_run)
    artifacts = preview_module.render_preview(ctx, 2, "denoise")
    stage_preview, latest = preview_module.preview_paths(ctx, 2, "denoise")
    assert stage_preview.is_file()
    assert latest.is_file()
    assert artifacts == {
        "preview": "02_denoise/output.mp4",
        "latest_preview": "output.mp4",
    }
    assert logs and logs[0].name == "denoise_preview.log"


def test_preview_ignores_future_stage_artifacts(tmp_path: Path) -> None:
    ctx = _context(tmp_path)
    _artifact(ctx, "video", "video.mp4")
    audio = _artifact(ctx, "audio", "audio.wav")
    future = ctx.stage_dir(2, "denoise") / "audio_denoised.wav"
    future.parent.mkdir(parents=True, exist_ok=True)
    future.write_bytes(b"wav")
    ctx.set_artifact("audio_denoised", future)
    command = preview_module.preview_command(ctx, 1, "ingest", require_files=False)
    assert command is not None
    assert str(audio) in command
    assert str(future) not in command


def test_promote_preview_refreshes_latest(tmp_path: Path) -> None:
    ctx = _context(tmp_path)
    stage_preview, latest = preview_module.preview_paths(ctx, 2, "denoise")
    stage_preview.parent.mkdir(parents=True, exist_ok=True)
    stage_preview.write_bytes(b"denoised-preview")
    latest.parent.mkdir(parents=True, exist_ok=True)
    latest.write_bytes(b"stale")
    artifacts = preview_module.promote_preview(ctx, 2, "denoise")
    assert latest.read_bytes() == b"denoised-preview"
    assert artifacts["latest_preview"] == "output.mp4"


def test_render_preview_without_media_is_noop(tmp_path: Path) -> None:
    ctx = _context(tmp_path)
    assert preview_module.preview_command(ctx, 1, "ingest") is None
    assert preview_module.render_preview(ctx, 1, "ingest") == {}
