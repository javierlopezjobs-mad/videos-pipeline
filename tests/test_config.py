from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from video_pipeline.config import (
    ConfigError,
    PipelineConfig,
    TranslateConfig,
    load_config,
    stage_config_hash,
)


def _write(tmp_path: Path, payload: dict[str, object]) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    return path


def test_load_config_defaults(tmp_path: Path) -> None:
    path = _write(tmp_path, {"input": "video.mp4"})
    config = load_config(path)
    assert config.steps == [
        "ingest",
        "denoise",
        "transcribe",
        "cut",
        "translate",
        "voice",
        "subtitles",
    ]
    assert config.denoise.backend == "deepfilternet"
    assert config.denoise.strength == 0.75
    assert config.transcribe.model == "tiny"
    assert config.transcribe.language == "auto"
    assert config.cut.noise_db == -30.0
    assert config.cut.rebuild_plan is False
    assert config.cut.trim_silent_tail is True
    assert config.cut.fade_out == 0.3
    assert config.voice.mode == "keep"
    assert config.voice.tts.engine == "kokoro"
    assert config.translate is not None
    assert config.translate.enabled is False
    assert config.translate.backend == "argos"
    assert config.translate.target_language == "en"
    assert config.subtitles.mode == "soft"
    assert config.subtitles.source_artifact == "transcript"


def test_load_config_rejects_unknown_keys(tmp_path: Path) -> None:
    path = _write(tmp_path, {"input": "video.mp4", "typo_option": True})
    with pytest.raises(ConfigError, match="typo_option"):
        load_config(path)


def test_load_config_validates_transcribe_options(tmp_path: Path) -> None:
    path = _write(tmp_path, {"input": "video.mp4", "transcribe": {"model": "small"}})
    config = load_config(path)
    assert config.transcribe.model == "small"
    assert config.transcribe.language == "auto"
    invalid = _write(tmp_path, {"input": "video.mp4", "transcribe": {"beam_size": 0}})
    with pytest.raises(ConfigError, match="beam_size"):
        load_config(invalid)


def test_load_config_coerces_legacy_transcribe_null(tmp_path: Path) -> None:
    path = _write(tmp_path, {"input": "video.mp4", "transcribe": None})
    config = load_config(path)
    assert config.transcribe.model == "tiny"


def test_load_config_coerces_legacy_cut_null(tmp_path: Path) -> None:
    path = _write(tmp_path, {"input": "video.mp4", "cut": None})
    config = load_config(path)
    assert config.cut.padding == 0.15


def test_load_config_validates_cut_options(tmp_path: Path) -> None:
    path = _write(tmp_path, {"input": "video.mp4", "cut": {"min_silence": 0}})
    with pytest.raises(ConfigError, match="min_silence"):
        load_config(path)


def test_load_config_coerces_legacy_voice_null(tmp_path: Path) -> None:
    path = _write(tmp_path, {"input": "video.mp4", "voice": None})
    config = load_config(path)
    assert config.voice.mode == "keep"


def test_load_config_validates_voice_options(tmp_path: Path) -> None:
    path = _write(tmp_path, {"input": "video.mp4", "voice": {"mode": "unknown"}})
    with pytest.raises(ConfigError, match="mode"):
        load_config(path)


def test_load_config_coerces_legacy_translate_null(tmp_path: Path) -> None:
    path = _write(tmp_path, {"input": "video.mp4", "translate": None})
    config = load_config(path)
    assert config.translate is not None
    assert config.translate.enabled is False


def test_load_config_validates_translate_options(tmp_path: Path) -> None:
    path = _write(tmp_path, {"input": "video.mp4", "translate": {"backend": "unknown"}})
    with pytest.raises(ConfigError, match="backend"):
        load_config(path)


def test_load_config_coerces_legacy_subtitles_null(tmp_path: Path) -> None:
    path = _write(tmp_path, {"input": "video.mp4", "subtitles": None})
    config = load_config(path)
    assert config.subtitles.mode == "soft"


def test_load_config_validates_subtitles_options(tmp_path: Path) -> None:
    path = _write(tmp_path, {"input": "video.mp4", "subtitles": {"mode": "sidecar"}})
    with pytest.raises(ConfigError, match="mode"):
        load_config(path)


def test_denoise_strength_bounds(tmp_path: Path) -> None:
    path = _write(tmp_path, {"input": "video.mp4", "denoise": {"strength": 1.5}})
    with pytest.raises(ConfigError, match="strength"):
        load_config(path)


def test_config_hash_tracks_relevant_settings() -> None:
    base = PipelineConfig(input=Path("a.mp4"))
    changed = PipelineConfig(input=Path("b.mp4"))
    denoise = base.denoise.model_copy(update={"strength": 0.2})
    denoised = base.model_copy(update={"denoise": denoise})
    transcribed = base.model_copy(
        update={"transcribe": base.transcribe.model_copy(update={"model": "small"})}
    )
    assert stage_config_hash(base, "ingest") != stage_config_hash(changed, "ingest")
    assert stage_config_hash(base, "denoise") != stage_config_hash(denoised, "denoise")
    assert stage_config_hash(base, "transcribe") != stage_config_hash(transcribed, "transcribe")
    cut = base.model_copy(update={"cut": base.cut.model_copy(update={"noise_db": -25.0})})
    assert stage_config_hash(base, "cut") != stage_config_hash(cut, "cut")
    voiced = base.model_copy(update={"voice": base.voice.model_copy(update={"mode": "tts"})})
    assert stage_config_hash(base, "voice") != stage_config_hash(voiced, "voice")
    translated = base.model_copy(
        update={"translate": TranslateConfig(enabled=True, target_language="fr")}
    )
    assert stage_config_hash(base, "translate") != stage_config_hash(translated, "translate")
    assert stage_config_hash(base, "ingest") != stage_config_hash(base, "denoise")
