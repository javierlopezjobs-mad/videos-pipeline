from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import wave
from pathlib import Path

import pytest
import yaml

from video_pipeline.cli import main
from video_pipeline.media import ffmpeg

SAMPLE = Path(__file__).resolve().parents[1] / "videoSharingTasting.mp4"


def _tool(name: str) -> str:
    try:
        return ffmpeg.resolve_tool(name, None)
    except ffmpeg.FFmpegError:
        return name


FFMPEG = _tool("ffmpeg")
FFPROBE = _tool("ffprobe")
HAS_FASTER_WHISPER = importlib.util.find_spec("faster_whisper") is not None


def _short_clip(tmp_path: Path) -> Path:
    clip = tmp_path / "short.mp4"
    subprocess.run(
        [
            FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(SAMPLE),
            "-t",
            "3",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            str(clip),
        ],
        check=True,
        capture_output=True,
    )
    return clip


def _has_av(path: Path) -> bool:
    result = subprocess.run(
        [FFPROBE, "-v", "error", "-show_streams", "-of", "json", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    streams = json.loads(result.stdout)["streams"]
    return any(s.get("codec_type") == "video" for s in streams) and any(
        s.get("codec_type") == "audio" for s in streams
    )


pytestmark = pytest.mark.skipif(
    shutil.which(FFMPEG) is None or shutil.which(FFPROBE) is None or not SAMPLE.is_file(),
    reason="requires ffmpeg/ffprobe and the sample clip",
)


def test_e2e_ingest_denoise(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    clip = _short_clip(tmp_path)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "input": str(clip),
                "workdir": str(tmp_path / "work" / "demo"),
                "run_id": "demo",
                "steps": ["ingest", "denoise"],
                "ffmpeg_bin": FFMPEG,
                "ffprobe_bin": FFPROBE,
                "denoise": {"backend": "afftdn", "strength": 0.75},
            }
        ),
        encoding="utf-8",
    )

    assert main(["run", "-c", str(config_path)]) == 0
    work = tmp_path / "work" / "demo"
    for relative in (
        "01_ingest/audio.wav",
        "01_ingest/video.mp4",
        "01_ingest/probe.json",
        "01_ingest/output.mp4",
        "02_denoise/audio_denoised.wav",
        "02_denoise/output.mp4",
        "output.mp4",
    ):
        assert (work / relative).is_file(), relative
    for relative in ("01_ingest/output.mp4", "02_denoise/output.mp4", "output.mp4"):
        assert _has_av(work / relative), relative
    with wave.open(str(work / "02_denoise" / "audio_denoised.wav"), "rb") as reader:
        assert reader.getframerate() == 48000
        assert reader.getnframes() > 0
    probe = json.loads((work / "01_ingest" / "probe.json").read_text(encoding="utf-8"))
    assert probe["duration"] > 0

    (work / "output.mp4").unlink()
    capsys.readouterr()
    assert main(["run", "-c", str(config_path)]) == 0
    second_run = capsys.readouterr().out
    assert "cached, skipped" in second_run
    assert (work / "output.mp4").is_file()
    assert _has_av(work / "output.mp4")

    capsys.readouterr()
    assert main(["run", "-c", str(config_path), "--force"]) == 0
    assert "cached, skipped" not in capsys.readouterr().out
    assert (work / "02_denoise" / "audio_denoised.wav").is_file()


@pytest.mark.skipif(not HAS_FASTER_WHISPER, reason="requires faster-whisper")
def test_e2e_transcribe(tmp_path: Path) -> None:
    clip = _short_clip(tmp_path)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "input": str(clip),
                "workdir": str(tmp_path / "work" / "demo"),
                "run_id": "demo",
                "steps": ["ingest", "denoise", "transcribe"],
                "ffmpeg_bin": FFMPEG,
                "ffprobe_bin": FFPROBE,
                "denoise": {"backend": "afftdn", "strength": 0.75},
                "transcribe": {
                    "model": "tiny",
                    "language": "es",
                    "beam_size": 1,
                    "word_timestamps": True,
                },
            }
        ),
        encoding="utf-8",
    )

    assert main(["run", "-c", str(config_path)]) == 0
    work = tmp_path / "work" / "demo"
    for relative in (
        "03_transcribe/transcript.json",
        "03_transcribe/transcript.srt",
        "03_transcribe/transcript.vtt",
        "03_transcribe/output.mp4",
    ):
        assert (work / relative).is_file(), relative
    assert _has_av(work / "03_transcribe" / "output.mp4")
    transcript = json.loads((work / "03_transcribe" / "transcript.json").read_text())
    assert transcript["language"] == "es"
    assert transcript["duration"] > 0
    assert isinstance(transcript["segments"], list)
    srt = (work / "03_transcribe" / "transcript.srt").read_text(encoding="utf-8")
    vtt = (work / "03_transcribe" / "transcript.vtt").read_text(encoding="utf-8")
    assert "-->" in srt
    assert vtt.startswith("WEBVTT")
