"""Thin, testable wrappers around ffmpeg/ffprobe."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


class FFmpegError(RuntimeError):
    """Raised when a media tool is missing or a command fails."""


@dataclass(frozen=True)
class CommandResult:
    args: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str


def tool_name(name: str, override: str | None = None) -> str:
    if override and override != name:
        return override
    return os.environ.get(f"{name.upper()}_BIN") or name


def _static_tool(name: str) -> str | None:
    if name not in ("ffmpeg", "ffprobe"):
        return None
    try:
        from static_ffmpeg import run as static_run
    except ImportError:
        return None
    tools = static_run.get_or_fetch_platform_executables_else_raise()
    return tools[0] if name == "ffmpeg" else tools[1]


def resolve_tool(name: str, override: str | None = None) -> str:
    tool = tool_name(name, override)
    if shutil.which(tool) is None:
        if not override or override == name:
            static = _static_tool(name)
            if static is not None and shutil.which(static):
                return static
        raise FFmpegError(
            f"'{tool}' not found on PATH; install ffmpeg or set {name.upper()}_BIN "
            f"(or config.{name}_bin) to an existing binary"
        )
    return tool


def _base_args(binary: str) -> list[str]:
    return [binary, "-hide_banner", "-nostdin", "-loglevel", "error", "-y"]


def _log_command(log_file: Path | None, args: Sequence[str]) -> None:
    if log_file is None:
        return
    log_file.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).isoformat()
    with log_file.open("a", encoding="utf-8") as handle:
        handle.write(f"[{stamp}] {shlex.join(args)}\n")


def run_command(
    args: Sequence[str],
    *,
    log_file: Path | None = None,
    capture_output: bool = False,
    check: bool = True,
    input: str | None = None,
) -> CommandResult:
    argv = list(args)
    _log_command(log_file, argv)
    try:
        completed = subprocess.run(
            argv,
            check=False,
            capture_output=capture_output,
            text=True,
            input=input,
        )
    except OSError as exc:
        raise FFmpegError(f"cannot execute {shlex.join(argv)}: {exc}") from exc
    stdout = completed.stdout or ""
    stderr = completed.stderr or ""
    if log_file is not None and (stdout or stderr):
        with log_file.open("a", encoding="utf-8") as handle:
            if stdout:
                handle.write(f"stdout: {stdout}\n")
            if stderr:
                handle.write(f"stderr: {stderr}\n")
    result = CommandResult(tuple(argv), completed.returncode, stdout, stderr)
    if check and completed.returncode != 0:
        detail = (stderr or stdout).strip()
        message = f"command failed (exit {completed.returncode}): {shlex.join(argv)}"
        raise FFmpegError(f"{message}\n{detail}" if detail else message)
    return result


def preview_ffmpeg(args: Sequence[str], ffmpeg_bin: str = "ffmpeg") -> list[str]:
    return [*_base_args(ffmpeg_bin), *args]


def run_ffmpeg(
    args: Sequence[str],
    *,
    ffmpeg_bin: str = "ffmpeg",
    log_file: Path | None = None,
    capture_output: bool = False,
) -> CommandResult:
    binary = resolve_tool("ffmpeg", ffmpeg_bin)
    return run_command(
        preview_ffmpeg(args, binary),
        log_file=log_file,
        capture_output=capture_output,
    )


def probe_command(ffprobe_bin: str, source: Path) -> list[str]:
    return [
        tool_name("ffprobe", ffprobe_bin),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(source),
    ]


def extract_audio_command(
    source: Path, output: Path, sample_rate: int = 48000, channels: int = 2
) -> list[str]:
    return [
        "-i",
        str(source),
        "-map",
        "0:a:0",
        "-vn",
        "-ac",
        str(channels),
        "-ar",
        str(sample_rate),
        "-c:a",
        "pcm_s16le",
        str(output),
    ]


def copy_video_command(source: Path, output: Path) -> list[str]:
    return [
        "-i",
        str(source),
        "-map",
        "0:v:0",
        "-c:v",
        "copy",
        "-an",
        "-movflags",
        "+faststart",
        str(output),
    ]


def encode_video_command(source: Path, output: Path) -> list[str]:
    return [
        "-i",
        str(source),
        "-map",
        "0:v:0",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        str(output),
    ]


def mux_preview_command(video: Path, audio: Path, output: Path) -> list[str]:
    return [
        "-i",
        str(video),
        "-i",
        str(audio),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(output),
    ]


def _escape_subtitles_path(path: Path) -> str:
    value = str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    return value.replace("[", "\\[").replace("]", "\\]")


def burn_subtitles_command(
    video: Path,
    audio: Path,
    subtitles: Path,
    output: Path,
    *,
    font: str = "DejaVu Sans",
    font_size: int = 24,
    margin_v: int = 24,
) -> list[str]:
    style = f"FontName={font},FontSize={font_size},MarginV={margin_v}"
    subtitle_filter = f"subtitles='{_escape_subtitles_path(subtitles)}':force_style='{style}'"
    return [
        "-i",
        str(video),
        "-i",
        str(audio),
        "-filter_complex",
        f"[0:v]{subtitle_filter}[v]",
        "-map",
        "[v]",
        "-map",
        "1:a:0",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(output),
    ]


def soft_subtitles_command(video: Path, audio: Path, subtitles: Path, output: Path) -> list[str]:
    return [
        "-i",
        str(video),
        "-i",
        str(audio),
        "-i",
        str(subtitles),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-map",
        "2:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-c:s",
        "mov_text",
        "-metadata:s:s:0",
        "language=und",
        "-shortest",
        "-movflags",
        "+faststart",
        str(output),
    ]


def silence_detect_command(source: Path, noise_db: float, min_duration: float) -> list[str]:
    return [
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "info",
        "-i",
        str(source),
        "-af",
        f"silencedetect=noise={noise_db:g}dB:d={min_duration:g}",
        "-f",
        "null",
        "-",
    ]


def concat_av_command(
    video: Path,
    audio: Path,
    output: Path,
    ranges: Sequence[tuple[float, float]],
    fade_out: float = 0.0,
) -> list[str]:
    filters: list[str] = []
    for index, (start, end) in enumerate(ranges):
        filters.append(f"[0:v]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS[v{index}]")
        filters.append(f"[1:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS[a{index}]")
    labels = "".join(f"[v{index}][a{index}]" for index in range(len(ranges)))
    filters.append(f"{labels}concat=n={len(ranges)}:v=1:a=1[outv][outa]")
    video_output, audio_output = "[outv]", "[outa]"
    total = sum(end - start for start, end in ranges)
    if fade_out > 0 and total > fade_out:
        fade_start = total - fade_out
        filters.append(f"[outv]fade=t=out:st={fade_start:.3f}:d={fade_out:.3f}[fadev]")
        filters.append(f"[outa]afade=t=out:st={fade_start:.3f}:d={fade_out:.3f}[fadea]")
        video_output, audio_output = "[fadev]", "[fadea]"
    filter_complex = ";".join(filters)
    return [
        "-i",
        str(video),
        "-i",
        str(audio),
        "-filter_complex",
        filter_complex,
        "-map",
        video_output,
        "-map",
        audio_output,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(output),
    ]


def afftdn_command(
    source: Path, output: Path, strength: float, sample_rate: int = 48000
) -> list[str]:
    reduction_db = round(strength * 40)
    return [
        "-i",
        str(source),
        "-map",
        "0:a:0",
        "-af",
        f"afftdn=nr={reduction_db}",
        "-ar",
        str(sample_rate),
        "-c:a",
        "pcm_s16le",
        str(output),
    ]


def deepfilternet_command(
    binary: str, source: Path, output_dir: Path, attenuation_db: int
) -> list[str]:
    return [
        binary,
        str(source),
        "-o",
        str(output_dir),
        "--no-suffix",
        "--log-level",
        "error",
        "-a",
        str(attenuation_db),
    ]
