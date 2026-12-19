"""Stage 7: generate subtitles and attach them to the working video."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from video_pipeline.core.context import PipelineContext
from video_pipeline.core.errors import StageError
from video_pipeline.media.cuts import keep_ranges
from video_pipeline.media.ffmpeg import (
    FFmpegError,
    burn_subtitles_command,
    run_ffmpeg,
    soft_subtitles_command,
)
from video_pipeline.media.retime import retime_segments
from video_pipeline.media.subtitles import segments_to_srt, segments_to_vtt


class SubtitlesStage:
    name = "subtitles"
    description = "Generate SRT/VTT subtitles and mux them into a video"
    inputs: tuple[str, ...] = ("video",)
    outputs: tuple[str, ...] = ("subs_srt", "subs_vtt", "video_subtitled")

    def stage_dir(self, ctx: PipelineContext) -> Path:
        return ctx.stage_dir(ctx.config.steps.index(self.name) + 1, self.name)

    def plan(self, ctx: PipelineContext) -> Sequence[Sequence[str]]:
        directory = self.stage_dir(ctx)
        subs = directory / "subs.srt"
        output = directory / "video_subtitled.mp4"
        config = ctx.config.subtitles
        try:
            video = self._video_source(ctx)
        except StageError:
            video = ctx.stage_dir(ctx.config.steps.index("ingest") + 1, "ingest") / "video.mp4"
        try:
            audio = self._audio_source(ctx)
        except StageError:
            audio = ctx.stage_dir(ctx.config.steps.index("ingest") + 1, "ingest") / "audio.wav"
        if config.mode == "burn":
            command = burn_subtitles_command(
                video,
                audio,
                subs,
                output,
                font=config.font,
                font_size=config.font_size,
                margin_v=config.margin_v,
            )
        else:
            command = soft_subtitles_command(video, audio, subs, output)
        return [[ctx.config.ffmpeg_bin, *command]]

    def run(self, ctx: PipelineContext) -> PipelineContext:
        directory = self.stage_dir(ctx)
        directory.mkdir(parents=True, exist_ok=True)
        log = ctx.stage_log_path(self.name)
        config = ctx.config.subtitles

        transcript_path = self._transcript_source(ctx)
        try:
            payload = json.loads(transcript_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise StageError(f"cannot read transcript for subtitles: {exc}") from exc
        segments = payload.get("segments")
        if not isinstance(segments, list):
            raise StageError("transcript for subtitles must contain a segments list")
        segments = self._align_segments(ctx, segments)

        srt_path = directory / "subs.srt"
        vtt_path = directory / "subs.vtt"
        try:
            srt_path.write_text(segments_to_srt(segments, config.max_line_chars), encoding="utf-8")
            vtt_path.write_text(segments_to_vtt(segments, config.max_line_chars), encoding="utf-8")
        except OSError as exc:
            raise StageError(f"cannot write subtitles: {exc}") from exc

        video = self._video_source(ctx)
        audio = self._audio_source(ctx)
        output = directory / "video_subtitled.mp4"
        if config.mode == "burn":
            command = burn_subtitles_command(
                video,
                audio,
                srt_path,
                output,
                font=config.font,
                font_size=config.font_size,
                margin_v=config.margin_v,
            )
        else:
            command = soft_subtitles_command(video, audio, srt_path, output)
        try:
            run_ffmpeg(command, ffmpeg_bin=ctx.config.ffmpeg_bin, log_file=log)
        except FFmpegError as exc:
            raise StageError(str(exc)) from exc
        if not output.is_file():
            raise StageError(f"subtitles stage produced no file: {output}")

        for key, path in (
            ("subs_srt", srt_path),
            ("subs_vtt", vtt_path),
            ("video_subtitled", output),
        ):
            ctx.set_artifact(key, path)
        record = ctx.stages.get(self.name)
        if record is not None:
            record.metrics = {
                "mode": config.mode,
                "segments": len(segments),
                "source_artifact": config.source_artifact,
            }
        return ctx

    @staticmethod
    def _align_segments(
        ctx: PipelineContext, segments: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        try:
            cuts_path = ctx.artifact_path("cuts")
            ranges = keep_ranges(json.loads(cuts_path.read_text(encoding="utf-8")))
        except (KeyError, OSError, json.JSONDecodeError, ValueError):
            return segments
        if not ranges:
            return segments
        mapped = retime_segments(segments, ranges)
        return [
            {"start": item["start"], "end": item["end"], "text": item["text"]} for item in mapped
        ]

    @staticmethod
    def _video_source(ctx: PipelineContext) -> Path:
        for key in ("video_cut", "video"):
            try:
                path = ctx.artifact_path(key)
            except KeyError:
                continue
            if path.is_file():
                return path
        raise StageError("subtitles stage requires a video artifact")

    @staticmethod
    def _audio_source(ctx: PipelineContext) -> Path:
        for key in ("voice", "mix", "audio_cut", "audio_denoised", "audio"):
            try:
                path = ctx.artifact_path(key)
            except KeyError:
                continue
            if path.is_file():
                return path
        raise StageError("subtitles stage requires an audio artifact")

    def _transcript_source(self, ctx: PipelineContext) -> Path:
        key = ctx.config.subtitles.source_artifact
        try:
            path = ctx.artifact_path(key)
        except KeyError as exc:
            raise StageError(
                f"subtitles source artifact '{key}' is missing; run the producing stage first"
            ) from exc
        if not path.is_file():
            raise StageError(f"subtitles source artifact '{key}' is missing: {path}")
        return path
