from __future__ import annotations

from importlib import metadata
from types import SimpleNamespace

import pytest

from video_pipeline.core.registry import ENTRY_POINT_GROUP, StageRegistry, default_registry
from video_pipeline.core.stage import Stage
from video_pipeline.stages.cut import CutStage
from video_pipeline.stages.denoise import DenoiseStage
from video_pipeline.stages.ingest import IngestStage
from video_pipeline.stages.subtitles import SubtitlesStage
from video_pipeline.stages.transcribe import TranscribeStage
from video_pipeline.stages.translate import TranslateStage
from video_pipeline.stages.voice import VoiceStage


class ExternalStage:
    name = "external"
    description = "test stage"
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()

    def run(self, ctx: object) -> object:
        return ctx

    def plan(self, ctx: object) -> list[list[str]]:
        return []


def test_default_registry() -> None:
    registry = default_registry()
    assert set(registry.names()) == {
        "ingest",
        "denoise",
        "transcribe",
        "cut",
        "translate",
        "voice",
        "subtitles",
    }
    assert isinstance(registry.get("ingest"), IngestStage)
    assert isinstance(registry.get("denoise"), DenoiseStage)
    assert isinstance(registry.get("transcribe"), TranscribeStage)
    assert isinstance(registry.get("cut"), CutStage)
    assert isinstance(registry.get("translate"), TranslateStage)
    assert isinstance(registry.get("voice"), VoiceStage)
    assert isinstance(registry.get("subtitles"), SubtitlesStage)


def test_unknown_stage_error() -> None:
    registry = default_registry()
    with pytest.raises(KeyError, match="unknown stage 'missing'"):
        registry.get("missing")


def test_duplicate_registration_rejected() -> None:
    registry = StageRegistry()
    registry.register(IngestStage())
    with pytest.raises(ValueError, match="already registered"):
        registry.register(IngestStage())


def test_entry_point_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    entry_point = SimpleNamespace(name="external", load=lambda: ExternalStage)
    entry_points = SimpleNamespace(
        select=lambda group: [entry_point] if group == ENTRY_POINT_GROUP else []
    )
    monkeypatch.setattr(metadata, "entry_points", lambda: entry_points)
    registry = StageRegistry()
    assert registry.load_entry_points() == []
    assert isinstance(registry.get("external"), Stage)
