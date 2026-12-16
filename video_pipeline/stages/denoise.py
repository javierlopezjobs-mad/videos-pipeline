"""Stage 2: denoise the ingested speech audio with a selectable local backend."""

from __future__ import annotations

import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

from video_pipeline.config import PipelineConfig
from video_pipeline.core.context import PipelineContext
from video_pipeline.core.errors import StageError
from video_pipeline.media.ffmpeg import (
    FFmpegError,
    afftdn_command,
    deepfilternet_command,
    preview_ffmpeg,
    run_command,
    run_ffmpeg,
    tool_name,
)

DFNET_BINARIES = ("deepFilter", "deep-filter-py", "deepfilternet")


class DenoiseStage:
    name = "denoise"
    description = "Denoise speech to audio_denoised.wav (deepfilternet/noisereduce/afftdn)"
    inputs: tuple[str, ...] = ("audio",)
    outputs: tuple[str, ...] = ("audio_denoised",)

    def stage_dir(self, ctx: PipelineContext) -> Path:
        return ctx.stage_dir(2, self.name)

    def plan(self, ctx: PipelineContext) -> Sequence[Sequence[str]]:
        directory = self.stage_dir(ctx)
        source = ctx.artifact_path("audio")
        output = directory / "audio_denoised.wav"
        config = ctx.config.denoise
        if config.backend == "afftdn":
            command = afftdn_command(source, output, config.strength)
            return [preview_ffmpeg(command, ctx.config.ffmpeg_bin)]
        if config.backend == "deepfilternet":
            binary = tool_name("deepfilternet", None)
            return [
                deepfilternet_command(
                    binary,
                    source,
                    directory / "_deepfilternet",
                    round(config.strength * 30),
                )
            ]
        return [
            [
                sys.executable,
                "-c",
                "noisereduce backend (in-process)",
                str(source),
                str(output),
                str(config.strength),
            ]
        ]

    def run(self, ctx: PipelineContext) -> PipelineContext:
        source = ctx.artifact_path("audio")
        if not source.is_file():
            raise StageError(f"missing ingested audio: {source} (run the ingest stage first)")
        directory = self.stage_dir(ctx)
        directory.mkdir(parents=True, exist_ok=True)
        output = directory / "audio_denoised.wav"
        config = ctx.config.denoise
        log = ctx.stage_log_path(self.name)

        if config.backend == "afftdn":
            self._run_afftdn(ctx, source, output, ctx.config, log)
        elif config.backend == "noisereduce":
            self._run_noisereduce(source, output, config.strength)
        else:
            self._run_deepfilternet(source, output, config.strength, log)

        if not output.is_file():
            raise StageError(f"denoise produced no file: {output}")
        ctx.set_artifact("audio_denoised", output)
        record = ctx.stages[self.name]
        record.metrics = {"backend": config.backend, "strength": config.strength}
        return ctx

    @staticmethod
    def _run_afftdn(
        ctx: PipelineContext,
        source: Path,
        output: Path,
        config: PipelineConfig,
        log: Path,
    ) -> None:
        try:
            run_ffmpeg(
                afftdn_command(source, output, config.denoise.strength),
                ffmpeg_bin=config.ffmpeg_bin,
                log_file=log,
            )
        except FFmpegError as exc:
            raise StageError(str(exc)) from exc

    @staticmethod
    def _run_noisereduce(source: Path, output: Path, strength: float) -> None:
        try:
            import noisereduce as nr
            import numpy as np
        except ImportError as exc:
            raise StageError(
                "noisereduce backend requires extra dependencies: pip install -e '.[denoise]'"
            ) from exc
        try:
            import wave

            with wave.open(str(source), "rb") as reader:
                channels = reader.getnchannels()
                sample_width = reader.getsampwidth()
                sample_rate = reader.getframerate()
                frames = reader.readframes(reader.getnframes())
            if sample_width != 2:
                raise StageError(f"expected 16-bit WAV input, got sample width {sample_width}")
            samples = np.frombuffer(frames, dtype="<i2").reshape(-1, channels).T.astype(np.float32)
            denoised = np.stack(
                [
                    nr.reduce_noise(
                        y=channel, sr=sample_rate, prop_decrease=strength, stationary=True
                    )
                    for channel in samples
                ]
            )
            pcm = np.clip(denoised.T.reshape(-1) * 32767.0, -32768, 32767).astype("<i2")
            with wave.open(str(output), "wb") as writer:
                writer.setnchannels(channels)
                writer.setsampwidth(2)
                writer.setframerate(sample_rate)
                writer.writeframes(pcm.tobytes())
        except StageError:
            raise
        except Exception as exc:
            raise StageError(f"noisereduce failed: {exc}") from exc

    @staticmethod
    def _run_deepfilternet(source: Path, output: Path, strength: float, log: Path) -> None:
        configured = tool_name("deepfilternet", None)
        candidates = [configured, *(name for name in DFNET_BINARIES if name != configured)]
        binary = next((name for name in candidates if shutil.which(name)), None)
        if binary is None:
            raise StageError(
                "deepfilternet backend not found; install DeepFilterNet "
                "(pip install deepfilternet) or choose denoise.backend=afftdn"
            )
        temporary_output = output.parent / "_deepfilternet"
        temporary_output.mkdir(parents=True, exist_ok=True)
        command = deepfilternet_command(binary, source, temporary_output, round(strength * 30))
        try:
            run_command(command, log_file=log)
        except FFmpegError as exc:
            raise StageError(str(exc)) from exc
        produced = temporary_output / source.name
        if not produced.is_file():
            raise StageError(f"deepfilternet produced no file at {produced}")
        shutil.move(str(produced), str(output))
