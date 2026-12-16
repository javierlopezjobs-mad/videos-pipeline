"""Stage 3: transcribe denoised speech with a local Whisper model."""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from video_pipeline.core.context import PipelineContext
from video_pipeline.core.errors import StageError
from video_pipeline.media.subtitles import segments_to_srt, segments_to_vtt


class TranscribeStage:
    name = "transcribe"
    description = "Transcribe denoised audio to transcript.json/.srt/.vtt with faster-whisper"
    inputs: tuple[str, ...] = ("audio_denoised",)
    outputs: tuple[str, ...] = ("transcript", "transcript_srt", "transcript_vtt")

    def stage_dir(self, ctx: PipelineContext) -> Path:
        return ctx.stage_dir(3, self.name)

    def plan(self, ctx: PipelineContext) -> Sequence[Sequence[str]]:
        source = ctx.artifact_path("audio_denoised")
        config = ctx.config.transcribe
        output = self.stage_dir(ctx) / "transcript.json"
        return [
            [
                sys.executable,
                "-c",
                "faster-whisper.transcribe (in-process)",
                str(source),
                f"model={config.model}",
                f"language={config.language}",
                str(output),
            ]
        ]

    def run(self, ctx: PipelineContext) -> PipelineContext:
        source = ctx.artifact_path("audio_denoised")
        if not source.is_file():
            raise StageError(f"missing denoised audio: {source} (run the denoise stage first)")
        config = ctx.config.transcribe
        directory = self.stage_dir(ctx)
        directory.mkdir(parents=True, exist_ok=True)
        transcript_path = directory / "transcript.json"
        srt_path = directory / "transcript.srt"
        vtt_path = directory / "transcript.vtt"

        try:
            import faster_whisper
        except ImportError as exc:
            raise StageError(
                "faster-whisper is required for the transcribe stage: "
                "pip install -e '.[transcribe]'"
            ) from exc

        try:
            model = faster_whisper.WhisperModel(
                config.model,
                device=config.device,
                compute_type=config.compute_type,
            )
            language = None if config.language.lower() == "auto" else config.language
            raw_segments, info = model.transcribe(
                str(source),
                language=language,
                beam_size=config.beam_size,
                word_timestamps=config.word_timestamps,
            )
            segments = self._serialize_segments(raw_segments)
        except Exception as exc:
            raise StageError(f"transcription failed: {exc}") from exc

        payload: dict[str, Any] = {
            "model": config.model,
            "language": getattr(info, "language", None),
            "language_probability": round(float(getattr(info, "language_probability", 0.0)), 4),
            "duration": round(float(getattr(info, "duration", 0.0)), 3),
            "segments": segments,
        }
        transcript_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        srt_path.write_text(segments_to_srt(segments), encoding="utf-8")
        vtt_path.write_text(segments_to_vtt(segments), encoding="utf-8")

        for key, path in (
            ("transcript", transcript_path),
            ("transcript_srt", srt_path),
            ("transcript_vtt", vtt_path),
        ):
            ctx.set_artifact(key, path)
        record = ctx.stages.get(self.name)
        if record is not None:
            record.metrics = {
                "model": config.model,
                "language": payload["language"],
                "language_probability": payload["language_probability"],
                "segments": len(segments),
                "duration": payload["duration"],
            }
        return ctx

    @staticmethod
    def _serialize_segments(raw: Any) -> list[dict[str, Any]]:
        segments: list[dict[str, Any]] = []
        for index, segment in enumerate(raw, start=1):
            start = round(float(segment.start), 3)
            end = round(max(float(segment.end), start + 0.001), 3)
            avg_logprob = float(getattr(segment, "avg_logprob", 0.0))
            words: list[dict[str, Any]] = []
            for word in getattr(segment, "words", None) or []:
                words.append(
                    {
                        "word": str(getattr(word, "word", "")).strip(),
                        "start": round(float(getattr(word, "start", 0.0)), 3),
                        "end": round(float(getattr(word, "end", 0.0)), 3),
                        "confidence": round(float(getattr(word, "probability", 0.0)), 4),
                    }
                )
            segments.append(
                {
                    "id": index,
                    "start": start,
                    "end": end,
                    "text": str(segment.text).strip(),
                    "confidence": round(math.exp(avg_logprob), 4),
                    "avg_logprob": round(avg_logprob, 4),
                    "no_speech_prob": round(float(getattr(segment, "no_speech_prob", 0.0)), 4),
                    "words": words,
                }
            )
        return segments
