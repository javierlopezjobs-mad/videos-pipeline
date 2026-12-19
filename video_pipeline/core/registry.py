"""Registry of built-in and entry-point-provided stages."""

from __future__ import annotations

from importlib import metadata
from typing import Any, cast

from video_pipeline.core.stage import Stage
from video_pipeline.stages.cut import CutStage
from video_pipeline.stages.denoise import DenoiseStage
from video_pipeline.stages.ingest import IngestStage
from video_pipeline.stages.subtitles import SubtitlesStage
from video_pipeline.stages.transcribe import TranscribeStage
from video_pipeline.stages.translate import TranslateStage
from video_pipeline.stages.voice import VoiceStage

ENTRY_POINT_GROUP = "video_pipeline.stages"


class StageRegistry:
    def __init__(self) -> None:
        self._stages: dict[str, Stage] = {}

    def register(self, stage: Stage) -> None:
        if not isinstance(stage, Stage):
            raise TypeError("stage must implement the Stage protocol")
        if not stage.name.strip():
            raise ValueError("stage name must not be empty")
        if stage.name in self._stages:
            raise ValueError(f"stage already registered: {stage.name}")
        self._stages[stage.name] = stage

    def get(self, name: str) -> Stage:
        try:
            return self._stages[name]
        except KeyError as exc:
            available = ", ".join(self.names())
            raise KeyError(f"unknown stage '{name}' (available: {available})") from exc

    def names(self) -> list[str]:
        return list(self._stages)

    def items(self) -> list[tuple[str, Stage]]:
        return list(self._stages.items())

    def load_entry_points(self) -> list[str]:
        errors: list[str] = []
        try:
            entry_points = cast(Any, metadata.entry_points())
            candidates = (
                entry_points.select(group=ENTRY_POINT_GROUP)
                if hasattr(entry_points, "select")
                else entry_points.get(ENTRY_POINT_GROUP, [])
            )
        except Exception as exc:  # pragma: no cover - defensive against broken metadata
            return [f"cannot read {ENTRY_POINT_GROUP} entry points: {exc}"]
        for entry_point in candidates:
            try:
                candidate = entry_point.load()
                stage = candidate() if isinstance(candidate, type) else candidate
                self.register(stage)
            except Exception as exc:
                errors.append(f"{entry_point.name}: {exc}")
        return errors


def default_registry() -> StageRegistry:
    registry = StageRegistry()
    registry.register(IngestStage())
    registry.register(DenoiseStage())
    registry.register(TranscribeStage())
    registry.register(CutStage())
    registry.register(TranslateStage())
    registry.register(VoiceStage())
    registry.register(SubtitlesStage())
    registry.load_entry_points()
    return registry
