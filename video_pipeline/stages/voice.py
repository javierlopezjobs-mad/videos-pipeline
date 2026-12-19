"""Stage 5: keep, convert, or re-synthesize the cut voice audio."""

from __future__ import annotations

import json
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from video_pipeline.config import RVCConfig, VoiceConfig
from video_pipeline.core.context import PipelineContext
from video_pipeline.core.errors import StageError
from video_pipeline.media import tts as tts_media
from video_pipeline.media.cuts import keep_ranges
from video_pipeline.media.ffmpeg import FFmpegError, run_command, run_ffmpeg
from video_pipeline.media.retime import (
    drift_metrics,
    fit_tempo,
    mix_command,
    retime_segments,
    wav_duration,
)


class VoiceStage:
    name = "voice"
    description = "Keep, RVC-convert, or TTS-render the cut voice audio"
    inputs: tuple[str, ...] = ("audio_cut",)
    outputs: tuple[str, ...] = ("voice", "voice_report")

    def stage_dir(self, ctx: PipelineContext) -> Path:
        return ctx.stage_dir(ctx.config.steps.index(self.name) + 1, self.name)

    def plan(self, ctx: PipelineContext) -> Sequence[Sequence[Any]]:
        directory = self.stage_dir(ctx)
        source = ctx.artifact_path("audio_cut")
        output = directory / "voice.wav"
        config = ctx.config.voice
        if config.mode == "keep":
            return [["cp", str(source), str(output)]]
        if config.mode == "rvc":
            return [self._rvc_command(config.rvc, source, output)]
        return [["tts", config.tts.engine, f"segments={directory / 'tts'}", str(output)]]

    def run(self, ctx: PipelineContext) -> PipelineContext:
        directory = self.stage_dir(ctx)
        directory.mkdir(parents=True, exist_ok=True)
        log = ctx.stage_log_path(self.name)
        source = ctx.artifact_path("audio_cut")
        if not source.is_file():
            raise StageError(f"missing cut audio: {source}")
        output = directory / "voice.wav"
        config = ctx.config.voice

        if config.mode == "keep":
            report = self._keep(source, output)
        elif config.mode == "rvc":
            report = self._rvc(ctx, config.rvc, source, output, log)
        else:
            report = self._tts(ctx, config, source, output, log)
        if not output.is_file():
            raise StageError(f"voice stage produced no file: {output}")

        report_path = directory / "voice_report.json"
        try:
            report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            raise StageError(f"cannot write voice_report.json: {exc}") from exc

        ctx.set_artifact("voice", output)
        ctx.set_artifact("voice_report", report_path)
        record = ctx.stages.get(self.name)
        if record is not None:
            record.metrics = {
                "mode": config.mode,
                "segments": len(report.get("segments", [])),
                "needs_review": report.get("needs_review", 0),
                "duration": report.get("duration", 0.0),
            }
        return ctx

    @staticmethod
    def _keep(source: Path, output: Path) -> dict[str, Any]:
        try:
            shutil.copy2(source, output)
        except OSError as exc:
            raise StageError(f"cannot copy cut audio to voice.wav: {exc}") from exc
        return {
            "mode": "keep",
            "source": source.name,
            "duration": round(wav_duration(output), 3),
            "segments": [],
            "needs_review": 0,
        }

    @staticmethod
    def _rvc_command(config: RVCConfig, source: Path, output: Path) -> list[str]:
        if not config.command:
            raise StageError("voice.rvc.command is required when mode is rvc")
        values = {
            "{input}": str(source),
            "{output}": str(output),
            "{model}": str(config.model_path or ""),
            "{index}": str(config.index_path or ""),
            "{pitch}": str(config.pitch),
            "{f0}": config.f0_method,
        }
        rendered: list[str] = []
        for part in config.command:
            for key, value in values.items():
                part = part.replace(key, value)
            rendered.append(part)
        return rendered

    def _rvc(
        self,
        ctx: PipelineContext,
        config: RVCConfig,
        source: Path,
        output: Path,
        log: Path,
    ) -> dict[str, Any]:
        if config.model_path is not None and not config.model_path.is_file():
            raise StageError(f"RVC model does not exist: {config.model_path}")
        if config.index_path is not None and not config.index_path.is_file():
            raise StageError(f"RVC index does not exist: {config.index_path}")
        command = self._rvc_command(config, source, output)
        try:
            run_command(command, log_file=log)
        except FFmpegError as exc:
            raise StageError(str(exc)) from exc
        if not output.is_file():
            raise StageError(f"RVC command produced no file: {output}")
        source_duration = wav_duration(source)
        output_duration = wav_duration(output)
        drift = output_duration - source_duration
        review = abs(drift) > source_duration * config.drift_tolerance
        record = ctx.stages.get(self.name)
        if record is not None and review:
            record.warnings.append(
                f"RVC timing drift {drift:+.3f}s exceeds "
                f"{config.drift_tolerance:.1%} of source duration"
            )
        return {
            "mode": "rvc",
            "source": str(source),
            "duration": round(output_duration, 3),
            "source_duration": round(source_duration, 3),
            "drift": round(drift, 3),
            "segments": [],
            "needs_review": 1 if review else 0,
        }

    def _tts(
        self,
        ctx: PipelineContext,
        config: VoiceConfig,
        source: Path,
        output: Path,
        log: Path,
    ) -> dict[str, Any]:
        tts_config = config.tts
        duration = self._timeline_duration(ctx, source)
        slots = self._slots(ctx, duration)
        if not slots:
            tts_media.write_silence(output, duration, tts_config.sample_rate)
            return {
                "mode": "tts",
                "engine": tts_config.engine,
                "duration": round(duration, 3),
                "segments": [],
                "needs_review": 0,
            }

        engine = tts_media.resolve_engine(tts_config)
        raw_dir = self.stage_dir(ctx) / "tts"
        raw_dir.mkdir(parents=True, exist_ok=True)
        fitted_paths: list[Path] = []
        starts: list[float] = []
        reports: list[dict[str, Any]] = []
        for index, slot in enumerate(slots):
            text = str(slot["text"])
            slot_duration = float(slot["duration"])
            if not text or slot_duration <= 0:
                continue
            raw = raw_dir / f"{index:03d}.wav"
            try:
                engine.synthesize(text, raw)
                raw_duration = wav_duration(raw)
            except (OSError, ValueError, tts_media.TTSError) as exc:
                raise StageError(f"TTS failed for segment {index}: {exc}") from exc
            tempo = fit_tempo(raw_duration, slot_duration, tts_config.max_tempo_shift)
            fitted = raw_dir / f"{index:03d}_fit.wav"
            try:
                run_ffmpeg(
                    [
                        "-i",
                        str(raw),
                        "-af",
                        f"atempo={tempo},apad,atrim=duration={slot_duration:.3f}",
                        "-ar",
                        "48000",
                        "-c:a",
                        "pcm_s16le",
                        str(fitted),
                    ],
                    ffmpeg_bin=ctx.config.ffmpeg_bin,
                    log_file=log,
                )
            except FFmpegError as exc:
                raise StageError(str(exc)) from exc
            item = drift_metrics(raw_duration, slot_duration, tempo, tts_config.drift_tolerance)
            item.update(
                {
                    "index": index,
                    "start": slot["start"],
                    "end": slot["end"],
                    "text": text,
                }
            )
            reports.append(item)
            fitted_paths.append(fitted)
            starts.append(float(slot["start"]))

        if fitted_paths:
            try:
                run_ffmpeg(
                    mix_command(fitted_paths, starts, duration, output),
                    ffmpeg_bin=ctx.config.ffmpeg_bin,
                    log_file=log,
                )
            except FFmpegError as exc:
                raise StageError(str(exc)) from exc
        else:
            tts_media.write_silence(output, duration, tts_config.sample_rate)

        needs_review = sum(1 for item in reports if item["needs_review"])
        record = ctx.stages.get(self.name)
        if record is not None and needs_review:
            record.warnings.append(f"{needs_review} TTS segment(s) exceeded drift tolerance")
        return {
            "mode": "tts",
            "engine": tts_config.engine,
            "duration": round(duration, 3),
            "segments": reports,
            "needs_review": needs_review,
        }

    @staticmethod
    def _timeline_duration(ctx: PipelineContext, source: Path) -> float:
        try:
            cuts_path = ctx.artifact_path("cuts")
            plan = json.loads(cuts_path.read_text(encoding="utf-8"))
            ranges = keep_ranges(plan)
            if ranges:
                return sum(end - start for start, end in ranges)
        except (KeyError, OSError, json.JSONDecodeError, ValueError):
            pass
        return wav_duration(source)

    @staticmethod
    def _slots(ctx: PipelineContext, duration: float) -> list[dict[str, Any]]:
        config = ctx.config.voice
        try:
            transcript_path = ctx.artifact_path(config.transcript_artifact)
            transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
        except (KeyError, OSError, json.JSONDecodeError) as exc:
            raise StageError(
                f"voice mode=tts requires {config.transcript_artifact}: {exc}"
            ) from exc
        try:
            cuts_path = ctx.artifact_path("cuts")
            ranges = keep_ranges(json.loads(cuts_path.read_text(encoding="utf-8")))
        except (KeyError, OSError, json.JSONDecodeError, ValueError):
            ranges = [(0.0, duration)]
        segments = transcript.get("segments", [])
        if not isinstance(segments, list):
            raise StageError("transcript segments must be a list")
        return retime_segments(segments, ranges)
