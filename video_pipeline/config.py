"""Config loading and validation for the pipeline."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator


class DenoiseConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backend: Literal["deepfilternet", "noisereduce", "afftdn"] = "deepfilternet"
    strength: float = Field(default=0.75, ge=0.0, le=1.0)


class PipelineConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input: Path
    output: Path = Path("out/cleaned.mp4")
    workdir: Path | None = None
    run_id: str | None = None
    steps: list[str] = Field(default_factory=lambda: ["ingest", "denoise"])
    ffmpeg_bin: str = Field(default_factory=lambda: os.environ.get("FFMPEG_BIN", "ffmpeg"))
    ffprobe_bin: str = Field(default_factory=lambda: os.environ.get("FFPROBE_BIN", "ffprobe"))
    denoise: DenoiseConfig = Field(default_factory=DenoiseConfig)

    transcribe: dict[str, Any] | None = None
    cut: dict[str, Any] | None = None
    voice: dict[str, Any] | None = None
    translate: dict[str, Any] | None = None
    subtitles: dict[str, Any] | None = None
    mix: dict[str, Any] | None = None
    render: dict[str, Any] | None = None
    extensions: dict[str, Any] = Field(default_factory=dict)

    @field_validator("steps")
    @classmethod
    def _validate_steps(cls, steps: list[str]) -> list[str]:
        if not steps:
            raise ValueError("steps must not be empty")
        seen: set[str] = set()
        for step in steps:
            if not step.strip():
                raise ValueError("steps must not contain empty names")
            if step in seen:
                raise ValueError(f"duplicate step: {step}")
            seen.add(step)
        return steps


class ConfigError(ValueError):
    """Raised when a config file cannot be loaded or validated."""


def load_config(path: Path) -> PipelineConfig:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read config {path}: {exc}") from exc
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {path}: {exc}") from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(f"config {path} must be a mapping")
    try:
        return PipelineConfig.model_validate(data)
    except ValueError as exc:
        raise ConfigError(f"invalid config {path}: {exc}") from exc


def stage_config_hash(config: PipelineConfig, stage: str) -> str:
    if stage == "ingest":
        payload: dict[str, Any] = {
            "input": str(config.input),
            "ffmpeg_bin": config.ffmpeg_bin,
            "ffprobe_bin": config.ffprobe_bin,
        }
    elif stage == "denoise":
        payload = {
            "ffmpeg_bin": config.ffmpeg_bin,
            "denoise": config.denoise.model_dump(mode="json"),
        }
    else:
        payload = {}
    return _hash_json(payload)


def _hash_json(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
