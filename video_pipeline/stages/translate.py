"""Stage 6: translate transcript segments for downstream TTS and subtitles."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from video_pipeline.config import TranslateConfig
from video_pipeline.core.context import PipelineContext
from video_pipeline.core.errors import StageError
from video_pipeline.media import translate as translate_media
from video_pipeline.media.subtitles import segments_to_srt, segments_to_vtt


class TranslateStage:
    name = "translate"
    description = "Translate transcript segments to a target language"
    inputs: tuple[str, ...] = ("transcript",)
    outputs: tuple[str, ...] = (
        "transcript_translated",
        "transcript_translated_srt",
        "transcript_translated_vtt",
        "translate_report",
    )

    def stage_dir(self, ctx: PipelineContext) -> Path:
        return ctx.stage_dir(ctx.config.steps.index(self.name) + 1, self.name)

    def plan(self, ctx: PipelineContext) -> Sequence[Sequence[Any]]:
        config = ctx.config.translate or TranslateConfig()
        source = ctx.artifact_path(config.source_artifact)
        output = self.stage_dir(ctx) / "transcript_translated.json"
        return [
            [
                "translate",
                f"backend={config.backend}",
                f"source={config.source_language}",
                f"target={config.target_language}",
                f"enabled={str(config.enabled).lower()}",
                str(source),
                str(output),
            ]
        ]

    def run(self, ctx: PipelineContext) -> PipelineContext:
        config = ctx.config.translate or TranslateConfig()
        source = ctx.artifact_path(config.source_artifact)
        if not source.is_file():
            raise StageError(f"missing transcript: {source}")
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise StageError(f"cannot read transcript: {exc}") from exc
        if not isinstance(payload, Mapping):
            raise StageError("transcript must be a JSON object")

        if config.enabled:
            translator = translate_media.resolve_translator(config)
            translated = translate_media.translate_payload(payload, config, translator)
        else:
            translated = self._passthrough(payload, config)

        directory = self.stage_dir(ctx)
        directory.mkdir(parents=True, exist_ok=True)
        json_path = directory / "transcript_translated.json"
        srt_path = directory / "transcript_translated.srt"
        vtt_path = directory / "transcript_translated.vtt"
        segments = translated.get("segments", [])
        if not isinstance(segments, Sequence):
            raise StageError("translated segments must be a list")
        report = {
            "enabled": config.enabled,
            "backend": config.backend,
            "source_language": translated.get("source_language"),
            "target_language": translated.get("target_language"),
            "segments": len(segments),
            "source": str(source),
        }
        report_path = directory / "translate_report.json"
        try:
            json_path.write_text(
                json.dumps(translated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            srt_path.write_text(segments_to_srt(segments), encoding="utf-8")
            vtt_path.write_text(segments_to_vtt(segments), encoding="utf-8")
            report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            raise StageError(f"cannot write translated transcript: {exc}") from exc

        ctx.set_artifact("transcript_translated", json_path)
        ctx.set_artifact("transcript_translated_srt", srt_path)
        ctx.set_artifact("transcript_translated_vtt", vtt_path)
        ctx.set_artifact("translate_report", report_path)
        record = ctx.stages.get(self.name)
        if record is not None:
            record.metrics = {
                "enabled": config.enabled,
                "backend": config.backend,
                "source_language": report["source_language"],
                "target_language": report["target_language"],
                "segments": report["segments"],
            }
        return ctx

    @staticmethod
    def _passthrough(payload: Mapping[str, Any], config: TranslateConfig) -> dict[str, Any]:
        source_language, target_language = translate_media.resolve_languages(payload, config)
        result = dict(payload)
        result.update(
            {
                "source_language": source_language,
                "target_language": target_language,
                "backend": config.backend,
                "translation_disabled": True,
            }
        )
        return result
