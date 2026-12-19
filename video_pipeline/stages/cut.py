"""Stage 4: build a reviewable cut plan and apply it in A/V lockstep."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from video_pipeline.config import CutConfig
from video_pipeline.core.context import PipelineContext
from video_pipeline.core.errors import StageError
from video_pipeline.media.cuts import (
    build_plan,
    filler_intervals,
    keep_ranges,
    parse_silencedetect,
    validate_plan,
)
from video_pipeline.media.ffmpeg import (
    FFmpegError,
    concat_av_command,
    extract_audio_command,
    resolve_tool,
    run_command,
    run_ffmpeg,
    silence_detect_command,
)


class CutStage:
    name = "cut"
    description = "Detect silence, build editable cuts.json, and trim A/V together"
    inputs: tuple[str, ...] = ("video", "audio_denoised")
    outputs: tuple[str, ...] = ("cuts", "audio_cut", "video_cut")

    def stage_dir(self, ctx: PipelineContext) -> Path:
        return ctx.stage_dir(ctx.config.steps.index(self.name) + 1, self.name)

    def plan(self, ctx: PipelineContext) -> Sequence[Sequence[Any]]:
        directory = self.stage_dir(ctx)
        audio = ctx.artifact_path("audio_denoised")
        config = ctx.config.cut
        video = ctx.artifact_path("video")
        return [
            [
                ctx.config.ffmpeg_bin,
                *silence_detect_command(audio, config.noise_db, config.min_silence),
            ],
            [
                ctx.config.ffmpeg_bin,
                *concat_av_command(
                    video, audio, directory / "video_cut.mp4", [(0.0, 1.0)], config.fade_out
                ),
            ],
        ]

    def run(self, ctx: PipelineContext) -> PipelineContext:
        directory = self.stage_dir(ctx)
        directory.mkdir(parents=True, exist_ok=True)
        log = ctx.stage_log_path(self.name)
        duration = self._duration(ctx)
        plan, reused = self._load_or_build_plan(ctx, directory, duration, log)
        ranges = keep_ranges(plan)
        if not ranges:
            raise StageError("cut plan keeps no segments; edit cuts.json to keep at least one")

        video_out = directory / "video_cut.mp4"
        audio_out = directory / "audio_cut.wav"
        try:
            run_ffmpeg(
                concat_av_command(
                    ctx.artifact_path("video"),
                    ctx.artifact_path("audio_denoised"),
                    video_out,
                    ranges,
                    ctx.config.cut.fade_out,
                ),
                ffmpeg_bin=ctx.config.ffmpeg_bin,
                log_file=log,
            )
            run_ffmpeg(
                extract_audio_command(video_out, audio_out),
                ffmpeg_bin=ctx.config.ffmpeg_bin,
                log_file=log,
            )
        except FFmpegError as exc:
            raise StageError(str(exc)) from exc
        if not video_out.is_file() or not audio_out.is_file():
            raise StageError("cut application did not produce video_cut.mp4 and audio_cut.wav")

        ctx.set_artifact("cuts", directory / "cuts.json")
        ctx.set_artifact("audio_cut", audio_out)
        ctx.set_artifact("video_cut", video_out)
        record = ctx.stages.get(self.name)
        if record is not None:
            kept = sum(end - start for start, end in ranges)
            record.metrics = {
                "source_duration": round(duration, 3),
                "kept_duration": round(kept, 3),
                "segments": len(plan["segments"]),
                "silence_count": plan.get("silence_count", 0),
                "filler_count": plan.get("filler_count", 0),
                "tail_start": plan.get("tail_start"),
                "reused_plan": reused,
            }
            record.warnings.append(
                f"cut plan {'loaded from cuts.json' if reused else 'generated'}; "
                f"kept {kept:.2f}s of {duration:.2f}s"
            )
        return ctx

    @staticmethod
    def _duration(ctx: PipelineContext) -> float:
        raw = ctx.source_metadata.get("duration")
        if raw is None:
            try:
                probe = json.loads(ctx.artifact_path("probe").read_text(encoding="utf-8"))
            except (OSError, KeyError, json.JSONDecodeError) as exc:
                raise StageError("cannot determine source duration for cut plan") from exc
            raw = probe.get("format", {}).get("duration")
        try:
            duration = float(raw)
        except (TypeError, ValueError) as exc:
            raise StageError("cannot determine source duration for cut plan") from exc
        if duration <= 0:
            raise StageError("source duration must be positive to build a cut plan")
        return duration

    def _load_or_build_plan(
        self, ctx: PipelineContext, directory: Path, duration: float, log: Path
    ) -> tuple[dict[str, Any], bool]:
        plan_path = directory / "cuts.json"
        config = ctx.config.cut
        if plan_path.is_file() and not config.rebuild_plan:
            try:
                plan = json.loads(plan_path.read_text(encoding="utf-8"))
                validate_plan(plan, duration)
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                raise StageError(
                    f"invalid cuts.json: {exc}; edit the file or set cut.rebuild_plan: true"
                ) from exc
            if self._matches_config(plan, config):
                return dict(plan), True

        silences = self._detect_silences(ctx, log)
        fillers = self._detect_fillers(ctx)
        tail_start = self._tail_start(ctx)
        plan = build_plan(
            duration,
            silences,
            fillers,
            padding=config.padding,
            min_keep=config.min_keep,
            filler_padding=config.filler_padding,
            tail_start=tail_start,
        )
        plan["noise_db"] = config.noise_db
        plan["min_silence"] = config.min_silence
        plan["filler_patterns"] = list(config.filler_patterns)
        plan["trim_silent_tail"] = config.trim_silent_tail
        plan["tail_padding"] = config.tail_padding
        plan["fade_out"] = config.fade_out
        try:
            plan_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            raise StageError(f"cannot write cuts.json: {exc}") from exc
        return plan, False

    @staticmethod
    def _matches_config(plan: Mapping[str, Any], config: CutConfig) -> bool:
        return (
            plan.get("noise_db") == config.noise_db
            and plan.get("min_silence") == config.min_silence
            and plan.get("padding") == config.padding
            and plan.get("min_keep") == config.min_keep
            and plan.get("filler_padding") == config.filler_padding
            and plan.get("filler_patterns", []) == list(config.filler_patterns)
            and plan.get("trim_silent_tail", True) == config.trim_silent_tail
            and plan.get("tail_padding", 0.3) == config.tail_padding
            and plan.get("fade_out", 0.3) == config.fade_out
        )

    @staticmethod
    def _detect_silences(ctx: PipelineContext, log: Path) -> list[tuple[float, float]]:
        config = ctx.config.cut
        try:
            binary = resolve_tool("ffmpeg", ctx.config.ffmpeg_bin)
        except FFmpegError as exc:
            raise StageError(str(exc)) from exc
        command = [
            binary,
            *silence_detect_command(
                ctx.artifact_path("audio_denoised"), config.noise_db, config.min_silence
            ),
        ]
        try:
            result = run_command(command, log_file=log, capture_output=True)
        except FFmpegError as exc:
            raise StageError(str(exc)) from exc
        return parse_silencedetect(result.stderr)

    @staticmethod
    def _detect_fillers(ctx: PipelineContext) -> list[tuple[float, float]]:
        config = ctx.config.cut
        if not config.filler_patterns:
            return []
        try:
            transcript_path = ctx.artifact_path("transcript")
        except KeyError:
            return []
        if not transcript_path.is_file():
            return []
        try:
            transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
            return filler_intervals(transcript, config.filler_patterns, config.filler_padding)
        except (OSError, json.JSONDecodeError, re.error, TypeError, ValueError) as exc:
            raise StageError(f"cannot apply filler rules from transcript: {exc}") from exc

    @staticmethod
    def _tail_start(ctx: PipelineContext) -> float | None:
        config = ctx.config.cut
        if not config.trim_silent_tail:
            return None
        try:
            transcript_path = ctx.artifact_path("transcript")
        except KeyError:
            return None
        if not transcript_path.is_file():
            return None
        try:
            transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
            ends = [
                float(segment["end"])
                for segment in transcript.get("segments", [])
                if segment.get("end") is not None
            ]
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
            raise StageError(f"cannot read transcript end times: {exc}") from exc
        if not ends:
            return None
        return round(max(ends) + config.tail_padding, 3)
