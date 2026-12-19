from __future__ import annotations

import sys
import types
import wave
from pathlib import Path

import pytest

from video_pipeline.config import TTSConfig
from video_pipeline.media import tts
from video_pipeline.media.retime import wav_duration


def test_wave_helpers(tmp_path: Path) -> None:
    samples = [0.0, 0.5, -0.5, 1.0]
    wav = tmp_path / "samples.wav"
    tts.write_wave(samples, wav, 24000)
    silent = tmp_path / "silence.wav"
    tts.write_silence(silent, 0.25, 24000)
    assert wav_duration(silent) == 0.25
    with wave.open(str(wav), "rb") as handle:
        assert handle.getframerate() == 24000
        assert handle.getnframes() == 4


def test_piper_command() -> None:
    assert tts.piper_command(Path("model.onnx"), "piper", Path("out.wav")) == [
        "piper",
        "--model",
        "model.onnx",
        "--output_file",
        "out.wav",
    ]


def test_resolve_engine_selects_backend() -> None:
    config = TTSConfig(engine="kokoro")
    assert isinstance(tts.resolve_engine(config), tts.KokoroEngine)
    config = TTSConfig(engine="piper", piper_model=Path("model.onnx"))
    assert isinstance(tts.resolve_engine(config), tts.PiperEngine)


def test_kokoro_missing_dependency_has_hint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setitem(sys.modules, "kokoro", None)
    engine = tts.KokoroEngine(TTSConfig())
    with pytest.raises(tts.TTSError, match="pip install"):
        engine.synthesize("hola", tmp_path / "out.wav")


def test_kokoro_writes_wave(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class FakePipeline:
        def __init__(self, lang_code: str) -> None:
            assert lang_code == "a"

        def __call__(
            self, text: str, voice: str, speed: float
        ) -> list[tuple[str, str, list[float]]]:
            assert text == "hola"
            assert voice == "af_heart"
            assert speed == 1.0
            return [("hola", "h", [0.0, 0.5, -0.5])]

    monkeypatch.setitem(sys.modules, "kokoro", types.SimpleNamespace(KPipeline=FakePipeline))
    output = tmp_path / "out.wav"
    tts.KokoroEngine(TTSConfig()).synthesize("hola", output)
    assert wav_duration(output) == 0.000125


def test_kokoro_reads_audio_from_result(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class FakeResult:
        def __init__(self) -> None:
            self.graphemes = "hola"
            self.phonemes = "h"
            self.audio = [0.0, 0.25, -0.25]

        def __getitem__(self, index: int) -> object:
            raise AssertionError("audio must be read from the result attribute")

    class FakePipeline:
        def __init__(self, lang_code: str) -> None:
            assert lang_code == "e"

        def __call__(self, text: str, voice: str, speed: float) -> list[FakeResult]:
            assert text == "hola"
            assert voice == "ef_dora"
            return [FakeResult()]

    config = TTSConfig(engine="kokoro", voice="ef_dora", language="e")
    monkeypatch.setitem(sys.modules, "kokoro", types.SimpleNamespace(KPipeline=FakePipeline))
    output = tmp_path / "out.wav"
    tts.KokoroEngine(config).synthesize("hola", output)
    assert wav_duration(output) == 0.000125


def test_piper_requires_model(tmp_path: Path) -> None:
    engine = tts.PiperEngine(TTSConfig(engine="piper"))
    with pytest.raises(tts.TTSError, match="piper_model"):
        engine.synthesize("hola", tmp_path / "out.wav")
