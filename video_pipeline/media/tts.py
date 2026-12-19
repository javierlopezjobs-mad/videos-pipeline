"""Local TTS engine adapters with a small, testable interface."""

from __future__ import annotations

import wave
from array import array
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

from video_pipeline.config import TTSConfig
from video_pipeline.media.ffmpeg import FFmpegError, resolve_tool, run_command


class TTSError(RuntimeError):
    """Raised when a TTS engine is unavailable or fails."""


def write_silence(output: Path, duration: float, sample_rate: int) -> None:
    with wave.open(str(output), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(b"\x00\x00" * max(0, round(duration * sample_rate)))


class TTSEngine(Protocol):
    def synthesize(self, text: str, output: Path) -> None: ...


def write_wave(samples: Sequence[float], output: Path, sample_rate: int) -> None:
    frames = array("h", (int(max(-1.0, min(1.0, value)) * 32767) for value in samples))
    with wave.open(str(output), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(frames.tobytes())


def _audio_samples(payload: Any) -> list[float]:
    if hasattr(payload, "detach"):
        payload = payload.detach().cpu().numpy()
    if hasattr(payload, "tolist"):
        payload = payload.tolist()
    return [float(value) for value in payload]


class KokoroEngine:
    def __init__(self, config: TTSConfig) -> None:
        self.voice = config.voice
        self.language = config.language
        self.speed = config.speed
        self.sample_rate = config.sample_rate

    def synthesize(self, text: str, output: Path) -> None:
        try:
            from kokoro import KPipeline
        except ImportError as exc:
            raise TTSError("kokoro is not installed; run pip install -e '.[tts]'") from exc
        try:
            pipeline = KPipeline(lang_code=self.language)
            samples: list[float] = []
            for result in pipeline(text, voice=self.voice, speed=self.speed):
                payload = getattr(result, "audio", None)
                if payload is None:
                    payload = result[-1]
                samples.extend(_audio_samples(payload))
        except Exception as exc:
            raise TTSError(f"kokoro synthesis failed: {exc}") from exc
        write_wave(samples, output, self.sample_rate)


def piper_command(model: Path, binary: str, output: Path) -> list[str]:
    return [binary, "--model", str(model), "--output_file", str(output)]


class PiperEngine:
    def __init__(self, config: TTSConfig) -> None:
        self.config = config

    def synthesize(self, text: str, output: Path) -> None:
        model = self.config.piper_model
        if model is None:
            raise TTSError("voice.tts.piper_model is required for the piper engine")
        if not model.is_file():
            raise TTSError(f"piper model does not exist: {model}")
        try:
            binary = resolve_tool("piper", self.config.piper_bin)
        except FFmpegError as exc:
            raise TTSError(str(exc)) from exc
        command = piper_command(model, binary, output)
        try:
            run_command(command, input=text)
        except FFmpegError as exc:
            raise TTSError(str(exc)) from exc


def resolve_engine(config: TTSConfig) -> TTSEngine:
    if config.engine == "kokoro":
        return KokoroEngine(config)
    return PiperEngine(config)
