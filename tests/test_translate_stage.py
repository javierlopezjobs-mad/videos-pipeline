from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.config import PipelineConfig, TranslateConfig
from video_pipeline.core.context import PipelineContext, StageRecord
from video_pipeline.core.time import utcnow
from video_pipeline.media import translate as translate_media
from video_pipeline.stages.translate import TranslateStage


def _context(tmp_path: Path, **translate: Any) -> PipelineContext:
    config = PipelineConfig(
        input=tmp_path / "source.mp4",
        workdir=tmp_path / "work",
        run_id="demo",
        steps=["ingest", "denoise", "transcribe", "translate", "cut", "voice"],
        translate=TranslateConfig(**translate),
    )
    ctx = PipelineContext.create(config, config.workdir or tmp_path, "demo")
    directory = ctx.stage_dir(3, "transcribe")
    directory.mkdir(parents=True, exist_ok=True)
    transcript = directory / "transcript.json"
    transcript.write_text(
        json.dumps(
            {
                "language": "es",
                "duration": 2.0,
                "segments": [
                    {
                        "id": 1,
                        "start": 0.0,
                        "end": 1.0,
                        "text": "hola",
                        "words": [{"word": "hola", "start": 0.0, "end": 1.0}],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    ctx.set_artifact("transcript", transcript)
    ctx.stages["translate"] = StageRecord(status="running", started_at=utcnow())
    return ctx


def test_disabled_translate_copies_transcript(tmp_path: Path) -> None:
    ctx = _context(tmp_path, enabled=False, target_language="en")
    result = TranslateStage().run(ctx)
    payload = json.loads(result.artifact_path("transcript_translated").read_text(encoding="utf-8"))
    assert payload["segments"][0]["text"] == "hola"
    assert payload["translation_disabled"] is True
    assert result.artifact_path("transcript_translated_srt").is_file()
    assert result.artifact_path("transcript_translated_vtt").is_file()
    report = json.loads(result.artifact_path("translate_report").read_text(encoding="utf-8"))
    assert report["enabled"] is False
    assert result.stages["translate"].metrics["segments"] == 1


def test_enabled_translate_writes_target_transcript(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class FakeTranslator:
        def translate(self, text: str, source: str, target: str) -> str:
            assert (text, source, target) == ("hola", "es", "en")
            return "hello"

    monkeypatch.setattr(translate_media, "resolve_translator", lambda config: FakeTranslator())
    ctx = _context(
        tmp_path,
        enabled=True,
        backend="argos",
        source_language="auto",
        target_language="en",
    )
    result = TranslateStage().run(ctx)
    payload = json.loads(result.artifact_path("transcript_translated").read_text(encoding="utf-8"))
    assert payload["language"] == "en"
    assert payload["segments"][0]["text"] == "hello"
    srt = result.artifact_path("transcript_translated_srt").read_text(encoding="utf-8")
    assert "hello" in srt
    report = json.loads(result.artifact_path("translate_report").read_text(encoding="utf-8"))
    assert report["enabled"] is True
    assert report["target_language"] == "en"
