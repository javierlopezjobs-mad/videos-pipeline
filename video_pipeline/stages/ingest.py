"""Stage 1: probe the source and create normalized working media."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from video_pipeline.core.context import PipelineContext
from video_pipeline.core.errors import StageError
from video_pipeline.media.ffmpeg import (
    FFmpegError,
    copy_video_command,
    encode_video_command,
    extract_audio_command,
    preview_ffmpeg,
    probe_command,
    resolve_tool,
    run_command,
    run_ffmpeg,
)


class IngestStage:
    name = "ingest"
    description = "Probe source with ffprobe and normalize to 48 kHz WAV + working MP4"
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ("audio", "video", "probe")

    def stage_dir(self, ctx: PipelineContext) -> Path:
        return ctx.stage_dir(1, self.name)

    def plan(self, ctx: PipelineContext) -> Sequence[Sequence[str]]:
        directory = self.stage_dir(ctx)
        ffmpeg_bin = ctx.config.ffmpeg_bin
        return [
            probe_command(ctx.config.ffprobe_bin, ctx.source),
            preview_ffmpeg(extract_audio_command(ctx.source, directory / "audio.wav"), ffmpeg_bin),
            preview_ffmpeg(copy_video_command(ctx.source, directory / "video.mp4"), ffmpeg_bin),
        ]

    def run(self, ctx: PipelineContext) -> PipelineContext:
        source = ctx.source
        if not source.is_file():
            raise StageError(f"input file does not exist: {source}")
        directory = self.stage_dir(ctx)
        directory.mkdir(parents=True, exist_ok=True)
        log = ctx.stage_log_path(self.name)

        metadata = self._probe(ctx, log)
        ctx.source_metadata = metadata
        probe_path = directory / "probe.json"
        probe_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        ctx.set_artifact("probe", probe_path)

        audio_path = directory / "audio.wav"
        try:
            run_ffmpeg(
                extract_audio_command(source, audio_path),
                ffmpeg_bin=ctx.config.ffmpeg_bin,
                log_file=log,
            )
        except FFmpegError as exc:
            raise StageError(str(exc)) from exc
        if not audio_path.is_file():
            raise StageError(f"audio extraction produced no file: {audio_path}")
        ctx.set_artifact("audio", audio_path)

        video_path = directory / "video.mp4"
        try:
            run_ffmpeg(
                copy_video_command(source, video_path),
                ffmpeg_bin=ctx.config.ffmpeg_bin,
                log_file=log,
            )
        except FFmpegError as exc:
            ctx.stages[self.name].warnings.append(f"video stream copy failed, re-encoding: {exc}")
            try:
                run_ffmpeg(
                    encode_video_command(source, video_path),
                    ffmpeg_bin=ctx.config.ffmpeg_bin,
                    log_file=log,
                )
            except FFmpegError as inner:
                raise StageError(str(inner)) from inner
        if not video_path.is_file():
            raise StageError(f"video normalization produced no file: {video_path}")
        ctx.set_artifact("video", video_path)
        return ctx

    def _probe(self, ctx: PipelineContext, log: Path) -> dict[str, Any]:
        try:
            binary = resolve_tool("ffprobe", ctx.config.ffprobe_bin)
        except FFmpegError as exc:
            raise StageError(str(exc)) from exc
        command = probe_command(binary, ctx.source)
        try:
            result = run_command(command, log_file=log, capture_output=True)
        except FFmpegError as exc:
            raise StageError(str(exc)) from exc
        try:
            probe = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise StageError(f"ffprobe returned invalid JSON: {exc}") from exc
        streams: list[dict[str, Any]] = probe.get("streams", [])
        audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        if audio_stream is None:
            raise StageError(f"no audio stream found in {ctx.source}")
        if video_stream is None:
            raise StageError(f"no video stream found in {ctx.source}")
        fmt: dict[str, Any] = probe.get("format", {})
        duration = fmt.get("duration") or max(
            (s.get("duration") or 0.0 for s in (audio_stream, video_stream)), default=0.0
        )
        return {
            "source": str(ctx.source),
            "duration": float(duration),
            "format": fmt,
            "streams": streams,
            "audio": {
                "codec": audio_stream.get("codec_name"),
                "sample_rate": audio_stream.get("sample_rate"),
                "channels": audio_stream.get("channels"),
            },
            "video": {
                "codec": video_stream.get("codec_name"),
                "width": video_stream.get("width"),
                "height": video_stream.get("height"),
                "fps": video_stream.get("r_frame_rate"),
            },
        }
