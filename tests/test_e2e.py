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
from video_pipeline.media import translate as translate_media
from video_pipeline.media import tts as tts_media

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


def _silent_clip(tmp_path: Path) -> Path:
    clip = tmp_path / "with_silence.mp4"
    subprocess.run(
        [
            FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-t",
            "3",
            "-i",
            str(SAMPLE),
            "-filter_complex",
            "[0:v]tpad=stop_mode=clone:stop_duration=3[v];[0:a]apad=pad_dur=3[a]",
            "-map",
            "[v]",
            "-map",
            "[a]",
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


def _duration(path: Path) -> float:
    result = subprocess.run(
        [
            FFPROBE,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(result.stdout.strip())


def _stream_durations(path: Path) -> dict[str, float]:
    result = subprocess.run(
        [FFPROBE, "-v", "error", "-show_streams", "-of", "json", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    return {
        stream["codec_type"]: float(stream["duration"])
        for stream in json.loads(result.stdout)["streams"]
        if stream.get("codec_type") in ("audio", "video") and stream.get("duration")
    }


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


def test_e2e_cut_with_editable_plan(tmp_path: Path) -> None:
    clip = _silent_clip(tmp_path)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "input": str(clip),
                "workdir": str(tmp_path / "work" / "demo"),
                "run_id": "demo",
                "steps": ["ingest", "denoise", "cut"],
                "ffmpeg_bin": FFMPEG,
                "ffprobe_bin": FFPROBE,
                "denoise": {"backend": "afftdn", "strength": 0.75},
                "cut": {
                    "noise_db": -35,
                    "min_silence": 0.4,
                    "padding": 0.1,
                    "min_keep": 0.4,
                    "rebuild_plan": False,
                },
            }
        ),
        encoding="utf-8",
    )

    assert main(["run", "-c", str(config_path)]) == 0
    work = tmp_path / "work" / "demo"
    for relative in (
        "03_cut/cuts.json",
        "03_cut/audio_cut.wav",
        "03_cut/video_cut.mp4",
        "03_cut/output.mp4",
        "output.mp4",
    ):
        assert (work / relative).is_file(), relative
    assert _has_av(work / "03_cut" / "video_cut.mp4")
    assert _has_av(work / "output.mp4")

    plan_path = work / "03_cut" / "cuts.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    removes = [segment for segment in plan["segments"] if segment["action"] == "remove"]
    assert removes
    assert any("silence" in segment["reason"] for segment in removes)
    source_duration = _duration(clip)
    cut_duration = _duration(work / "03_cut" / "video_cut.mp4")
    assert cut_duration < source_duration - 1.0
    durations = _stream_durations(work / "03_cut" / "video_cut.mp4")
    assert abs(durations["audio"] - durations["video"]) < 0.3

    for segment in plan["segments"]:
        segment["action"] = "keep"
    plan_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")

    assert main(["run", "-c", str(config_path), "--only", "cut", "--force"]) == 0
    reapplied = _duration(work / "03_cut" / "video_cut.mp4")
    assert reapplied >= source_duration - 0.3
    assert _has_av(work / "03_cut" / "video_cut.mp4")


def test_e2e_voice_keep(tmp_path: Path) -> None:
    clip = _short_clip(tmp_path)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "input": str(clip),
                "workdir": str(tmp_path / "work" / "demo"),
                "run_id": "demo",
                "steps": ["ingest", "denoise", "cut", "voice"],
                "ffmpeg_bin": FFMPEG,
                "ffprobe_bin": FFPROBE,
                "denoise": {"backend": "afftdn", "strength": 0.75},
                "voice": {"mode": "keep"},
            }
        ),
        encoding="utf-8",
    )
    assert main(["run", "-c", str(config_path)]) == 0
    work = tmp_path / "work" / "demo"
    voice = work / "04_voice" / "voice.wav"
    assert voice.is_file()
    assert voice.read_bytes() == (work / "03_cut" / "audio_cut.wav").read_bytes()
    assert (work / "04_voice" / "voice_report.json").is_file()
    assert _has_av(work / "04_voice" / "output.mp4")


@pytest.mark.skipif(not HAS_FASTER_WHISPER, reason="requires faster-whisper")
def test_e2e_voice_tts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeEngine:
        def synthesize(self, text: str, output: Path) -> None:
            assert text
            tts_media.write_silence(output, 0.3, 24000)

    monkeypatch.setattr(tts_media, "resolve_engine", lambda config: FakeEngine())
    clip = _short_clip(tmp_path)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "input": str(clip),
                "workdir": str(tmp_path / "work" / "demo"),
                "run_id": "demo",
                "steps": ["ingest", "denoise", "transcribe", "cut", "voice"],
                "ffmpeg_bin": FFMPEG,
                "ffprobe_bin": FFPROBE,
                "denoise": {"backend": "afftdn", "strength": 0.75},
                "transcribe": {"model": "tiny", "language": "es", "beam_size": 1},
                "voice": {"mode": "tts", "tts": {"engine": "kokoro"}},
            }
        ),
        encoding="utf-8",
    )
    assert main(["run", "-c", str(config_path)]) == 0
    work = tmp_path / "work" / "demo"
    transcript_path = work / "03_transcribe" / "transcript.json"
    transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
    assert transcript["segments"]
    transcript["segments"][0]["text"] = "Hola editado"
    transcript_path.write_text(json.dumps(transcript, indent=2) + "\n", encoding="utf-8")

    assert main(["run", "-c", str(config_path), "--only", "voice", "--force"]) == 0
    voice = work / "05_voice" / "voice.wav"
    assert voice.is_file()
    report = json.loads((work / "05_voice" / "voice_report.json").read_text(encoding="utf-8"))
    assert report["mode"] == "tts"
    assert report["segments"]
    assert report["segments"][0]["text"] == "Hola editado"
    assert report["needs_review"] > 0
    assert _has_av(work / "05_voice" / "output.mp4")


@pytest.mark.skipif(not HAS_FASTER_WHISPER, reason="requires faster-whisper")
def test_e2e_translate_feeds_tts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rendered: list[str] = []

    class FakeTranslator:
        def translate(self, text: str, source: str, target: str) -> str:
            assert (source, target) == ("es", "en")
            return f"Translated: {text}"

    class FakeEngine:
        def synthesize(self, text: str, output: Path) -> None:
            rendered.append(text)
            tts_media.write_silence(output, 0.3, 24000)

    monkeypatch.setattr(translate_media, "resolve_translator", lambda config: FakeTranslator())
    monkeypatch.setattr(tts_media, "resolve_engine", lambda config: FakeEngine())
    clip = _short_clip(tmp_path)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "input": str(clip),
                "workdir": str(tmp_path / "work" / "demo"),
                "run_id": "demo",
                "steps": ["ingest", "denoise", "transcribe", "translate", "cut", "voice"],
                "ffmpeg_bin": FFMPEG,
                "ffprobe_bin": FFPROBE,
                "denoise": {"backend": "afftdn", "strength": 0.75},
                "transcribe": {"model": "tiny", "language": "es", "beam_size": 1},
                "translate": {
                    "enabled": True,
                    "backend": "argos",
                    "source_language": "es",
                    "target_language": "en",
                },
                "voice": {
                    "mode": "tts",
                    "transcript_artifact": "transcript_translated",
                    "tts": {"engine": "kokoro"},
                },
            }
        ),
        encoding="utf-8",
    )
    assert main(["run", "-c", str(config_path)]) == 0
    work = tmp_path / "work" / "demo"
    translated = work / "04_translate" / "transcript_translated.json"
    assert translated.is_file()
    payload = json.loads(translated.read_text(encoding="utf-8"))
    assert payload["language"] == "en"
    assert payload["segments"][0]["text"].startswith("Translated:")
    srt = (work / "04_translate" / "transcript_translated.srt").read_text(encoding="utf-8")
    assert "Translated:" in srt
    assert rendered
    assert all(text.startswith("Translated:") for text in rendered)
    report = json.loads((work / "06_voice" / "voice_report.json").read_text(encoding="utf-8"))
    assert report["mode"] == "tts"
    assert report["segments"][0]["text"].startswith("Translated:")
    assert _has_av(work / "06_voice" / "output.mp4")
