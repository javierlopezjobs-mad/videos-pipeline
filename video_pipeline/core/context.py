"""Runtime context, artifact bookkeeping and persistence."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from video_pipeline.config import PipelineConfig
from video_pipeline.core.time import utcnow

CONTEXT_FILENAME = "context.json"


class StageRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["running", "ok", "failed"]
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: float = 0.0
    config_hash: str = ""
    inputs_hash: str = ""
    artifacts: dict[str, str] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class PipelineContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    work_dir: Path
    source: Path
    config: PipelineConfig
    artifacts: dict[str, str] = Field(default_factory=dict)
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    stages: dict[str, StageRecord] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @classmethod
    def create(cls, config: PipelineConfig, work_dir: Path, run_id: str) -> PipelineContext:
        return cls(
            run_id=run_id,
            work_dir=work_dir,
            source=config.input.resolve(),
            config=config,
        )

    @property
    def context_path(self) -> Path:
        return self.work_dir / CONTEXT_FILENAME

    @property
    def log_dir(self) -> Path:
        return self.work_dir / "logs"

    def stage_dir(self, position: int, name: str) -> Path:
        return self.work_dir / f"{position:02d}_{name}"

    def stage_log_path(self, name: str) -> Path:
        return self.log_dir / f"{name}.log"

    def artifact_path(self, key: str) -> Path:
        if key == "source":
            return self.source
        try:
            relative = self.artifacts[key]
        except KeyError as exc:
            available = ", ".join(sorted(self.artifacts))
            raise KeyError(f"unknown artifact '{key}' (available: {available})") from exc
        return self.work_dir / relative

    def set_artifact(self, key: str, path: Path) -> None:
        parts = self.work_dir.parts
        if path.is_absolute() or path.parts[: len(parts)] == parts:
            absolute = path if path.is_absolute() else Path.cwd() / path
            relative = os.path.relpath(absolute, Path.cwd() / self.work_dir)
        else:
            relative = str(path)
        self.artifacts[key] = Path(relative).as_posix()

    def save(self) -> None:
        self.updated_at = utcnow()
        self.work_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.context_path.with_suffix(".json.tmp")
        tmp.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(self.context_path)

    @classmethod
    def load(cls, path: Path) -> PipelineContext:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"cannot load context {path}: {exc}") from exc
        return cls.model_validate(data)
