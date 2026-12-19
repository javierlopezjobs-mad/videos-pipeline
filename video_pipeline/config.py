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


class TranscribeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = "tiny"
    language: str = "auto"
    device: Literal["cpu", "cuda"] = "cpu"
    compute_type: Literal["int8", "float16", "float32"] = "int8"
    beam_size: int = Field(default=5, ge=1)
    word_timestamps: bool = True

    @field_validator("model", "language")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value


class CutConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    noise_db: float = -30.0
    min_silence: float = Field(default=0.5, gt=0.0)
    padding: float = Field(default=0.15, ge=0.0)
    min_keep: float = Field(default=0.4, ge=0.0)
    rebuild_plan: bool = False
    filler_patterns: list[str] = Field(default_factory=list)
    filler_padding: float = Field(default=0.05, ge=0.0)
    trim_silent_tail: bool = True
    tail_padding: float = Field(default=0.3, ge=0.0)
    fade_out: float = Field(default=0.3, ge=0.0)


class TTSConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    engine: Literal["kokoro", "piper"] = "kokoro"
    voice: str = "af_heart"
    language: str = "a"
    speed: float = Field(default=1.0, gt=0.0)
    sample_rate: int = Field(default=24000, gt=0)
    piper_model: Path | None = None
    piper_bin: str = "piper"
    max_tempo_shift: float = Field(default=0.25, gt=0.0, le=1.0)
    drift_tolerance: float = Field(default=0.15, gt=0.0)

    @field_validator("voice", "language")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value


class RVCConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command: list[str] = Field(default_factory=list)
    model_path: Path | None = None
    index_path: Path | None = None
    pitch: int = 0
    f0_method: str = "rmvpe"
    drift_tolerance: float = Field(default=0.02, gt=0.0)


class VoiceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["keep", "rvc", "tts"] = "keep"
    transcript_artifact: Literal["transcript", "transcript_translated"] = "transcript"
    tts: TTSConfig = Field(default_factory=TTSConfig)
    rvc: RVCConfig = Field(default_factory=RVCConfig)


class TranslateConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    backend: Literal["argos", "nllb"] = "argos"
    source_language: str = "auto"
    target_language: str = "en"
    source_artifact: Literal["transcript"] = "transcript"
    nllb_model: str = "facebook/nllb-200-distilled-600M"

    @field_validator("source_language", "target_language", "nllb_model")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value


class SubtitlesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["soft", "burn"] = "soft"
    source_artifact: Literal["transcript", "transcript_translated"] = "transcript"
    max_line_chars: int = Field(default=42, ge=10, le=120)
    font: str = "DejaVu Sans"
    font_size: int = Field(default=24, ge=8, le=96)
    margin_v: int = Field(default=24, ge=0, le=200)

    @field_validator("font")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value


class PipelineConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input: Path
    output: Path = Path("out/cleaned.mp4")
    workdir: Path | None = None
    run_id: str | None = None
    steps: list[str] = Field(
        default_factory=lambda: [
            "ingest",
            "denoise",
            "transcribe",
            "cut",
            "translate",
            "voice",
            "subtitles",
        ]
    )
    ffmpeg_bin: str = Field(default_factory=lambda: os.environ.get("FFMPEG_BIN", "ffmpeg"))
    ffprobe_bin: str = Field(default_factory=lambda: os.environ.get("FFPROBE_BIN", "ffprobe"))
    denoise: DenoiseConfig = Field(default_factory=DenoiseConfig)
    transcribe: TranscribeConfig = Field(default_factory=TranscribeConfig)
    cut: CutConfig = Field(default_factory=CutConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)

    translate: TranslateConfig = Field(default_factory=TranslateConfig)
    subtitles: SubtitlesConfig = Field(default_factory=SubtitlesConfig)
    mix: dict[str, Any] | None = None
    render: dict[str, Any] | None = None
    extensions: dict[str, Any] = Field(default_factory=dict)

    @field_validator("transcribe", mode="before")
    @classmethod
    def _coerce_legacy_transcribe(cls, value: Any) -> Any:
        return TranscribeConfig() if value is None else value

    @field_validator("cut", mode="before")
    @classmethod
    def _coerce_legacy_cut(cls, value: Any) -> Any:
        return CutConfig() if value is None else value

    @field_validator("voice", mode="before")
    @classmethod
    def _coerce_legacy_voice(cls, value: Any) -> Any:
        return VoiceConfig() if value is None else value

    @field_validator("translate", mode="before")
    @classmethod
    def _coerce_legacy_translate(cls, value: Any) -> Any:
        return TranslateConfig() if value is None else value

    @field_validator("subtitles", mode="before")
    @classmethod
    def _coerce_legacy_subtitles(cls, value: Any) -> Any:
        return SubtitlesConfig() if value is None else value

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
    elif stage == "transcribe":
        payload = {"transcribe": config.transcribe.model_dump(mode="json")}
    elif stage == "cut":
        payload = {
            "ffmpeg_bin": config.ffmpeg_bin,
            "cut": config.cut.model_dump(mode="json"),
        }
    elif stage == "voice":
        payload = {
            "ffmpeg_bin": config.ffmpeg_bin,
            "voice": config.voice.model_dump(mode="json"),
        }
    elif stage == "translate":
        payload = {
            "translate": (
                config.translate.model_dump(mode="json") if config.translate is not None else {}
            )
        }
    elif stage == "subtitles":
        payload = {
            "subtitles": config.subtitles.model_dump(mode="json"),
            "ffmpeg_bin": config.ffmpeg_bin,
        }
    else:
        payload = {}
    return _hash_json(payload)


def _hash_json(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
