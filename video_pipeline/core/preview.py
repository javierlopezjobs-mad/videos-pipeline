"""Preview rendering after each stage so every step leaves a playable MP4."""

from __future__ import annotations

import shutil
from pathlib import Path

from video_pipeline.core.context import PipelineContext
from video_pipeline.core.errors import StageError
from video_pipeline.media.ffmpeg import FFmpegError, mux_preview_command, run_ffmpeg

VIDEO_ARTIFACTS = ("video_subtitled", "video_cut", "video")
AUDIO_ARTIFACTS = ("mix", "voice", "audio_cut", "audio_denoised", "audio")
PREVIEW_KEY = "preview"
LATEST_KEY = "latest_preview"


def _artifact_position(ctx: PipelineContext, key: str) -> int | None:
    relative = ctx.artifacts.get(key, "")
    prefix = relative.split("/", 1)[0].split("_", 1)[0]
    return int(prefix) if prefix.isdigit() else None


def _select(
    ctx: PipelineContext, keys: tuple[str, ...], require_files: bool, position: int
) -> Path | None:
    for key in keys:
        produced_at = _artifact_position(ctx, key)
        if produced_at is None or produced_at > position:
            continue
        try:
            path = ctx.artifact_path(key)
        except KeyError:
            continue
        if not require_files or path.is_file():
            return path
    return None


def preview_paths(ctx: PipelineContext, position: int, name: str) -> tuple[Path, Path]:
    return ctx.stage_dir(position, name) / "output.mp4", ctx.work_dir / "output.mp4"


def preview_command(
    ctx: PipelineContext, position: int, name: str, *, require_files: bool = True
) -> list[str] | None:
    video = _select(ctx, VIDEO_ARTIFACTS, require_files, position)
    audio = _select(ctx, AUDIO_ARTIFACTS, require_files, position)
    if video is None or audio is None:
        return None
    stage_output, _ = preview_paths(ctx, position, name)
    if video.name == "video_subtitled.mp4":
        return [
            "-i",
            str(video),
            "-map",
            "0",
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(stage_output),
        ]
    return mux_preview_command(video, audio, stage_output)


def _publish(ctx: PipelineContext, stage_output: Path, latest: Path) -> dict[str, str]:
    latest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(stage_output, latest)
    ctx.set_artifact(PREVIEW_KEY, stage_output)
    ctx.set_artifact(LATEST_KEY, latest)
    return {PREVIEW_KEY: ctx.artifacts[PREVIEW_KEY], LATEST_KEY: ctx.artifacts[LATEST_KEY]}


def render_preview(ctx: PipelineContext, position: int, name: str) -> dict[str, str]:
    command = preview_command(ctx, position, name)
    if command is None:
        return {}
    stage_output, latest = preview_paths(ctx, position, name)
    stage_output.parent.mkdir(parents=True, exist_ok=True)
    log = ctx.stage_log_path(f"{name}_preview")
    try:
        run_ffmpeg(command, ffmpeg_bin=ctx.config.ffmpeg_bin, log_file=log)
    except FFmpegError as exc:
        raise StageError(f"preview render failed: {exc}") from exc
    if not stage_output.is_file():
        raise StageError(f"preview render produced no file: {stage_output}")
    return _publish(ctx, stage_output, latest)


def promote_preview(ctx: PipelineContext, position: int, name: str) -> dict[str, str]:
    stage_output, latest = preview_paths(ctx, position, name)
    if not stage_output.is_file():
        return render_preview(ctx, position, name)
    return _publish(ctx, stage_output, latest)
