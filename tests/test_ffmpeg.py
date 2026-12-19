from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from video_pipeline.media import ffmpeg


def test_command_builders(tmp_path: Path) -> None:
    source = tmp_path / "in.mp4"
    output = tmp_path / "out.wav"
    probe = ffmpeg.probe_command("ffprobe", source)
    assert probe[1:3] == ["-v", "error"]
    assert probe[-1] == str(source)
    assert "-ar" in ffmpeg.extract_audio_command(source, output)
    assert "48000" in ffmpeg.extract_audio_command(source, output)
    assert "copy" in ffmpeg.copy_video_command(source, output)
    assert "libx264" in ffmpeg.encode_video_command(source, output)
    afftdn = ffmpeg.afftdn_command(source, output, 0.5)
    assert "afftdn=nr=20" in afftdn
    assert ffmpeg.deepfilternet_command("deepFilter", source, tmp_path, 15)[1] == str(source)
    detect = ffmpeg.silence_detect_command(source, -38.0, 0.5)
    assert "silencedetect=noise=-38dB:d=0.5" in detect
    assert detect[-2:] == ["null", "-"]
    concat = ffmpeg.concat_av_command(
        source, output, tmp_path / "cut.mp4", [(0.0, 1.5), (2.0, 4.0)]
    )
    filter_complex = concat[concat.index("-filter_complex") + 1]
    assert "trim=start=0.000:end=1.500" in filter_complex
    assert "atrim=start=2.000:end=4.000" in filter_complex
    assert "concat=n=2:v=1:a=1[outv][outa]" in filter_complex
    assert "[v0][a0][v1][a1]" in filter_complex
    faded = ffmpeg.concat_av_command(
        source, output, tmp_path / "faded.mp4", [(0.0, 4.0)], fade_out=0.5
    )
    faded_filter = faded[faded.index("-filter_complex") + 1]
    assert "fade=t=out:st=3.500:d=0.500[fadev]" in faded_filter
    assert "afade=t=out:st=3.500:d=0.500[fadea]" in faded_filter
    assert faded[faded.index("-map") + 1] == "[fadev]"
    soft = ffmpeg.soft_subtitles_command(
        source, output, tmp_path / "subs.srt", tmp_path / "subbed.mp4"
    )
    assert "mov_text" in soft
    assert "-c:v" in soft and "copy" in soft
    assert soft.count("-i") == 3
    burn = ffmpeg.burn_subtitles_command(
        source,
        output,
        tmp_path / "subs.srt",
        tmp_path / "burned.mp4",
        font="DejaVu Sans",
        font_size=20,
        margin_v=30,
    )
    filter_complex = burn[burn.index("-filter_complex") + 1]
    assert "subtitles='" in filter_complex
    assert "force_style='FontName=DejaVu Sans,FontSize=20,MarginV=30'" in filter_complex
    assert "libx264" in burn


def test_run_ffmpeg_logs_and_uses_binary(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(ffmpeg.subprocess, "run", fake_run)
    monkeypatch.setattr(ffmpeg.shutil, "which", lambda name: f"/usr/bin/{name}")
    log = tmp_path / "logs" / "ingest.log"
    result = ffmpeg.run_ffmpeg(["-i", "in.mp4", "out.wav"], ffmpeg_bin="my-ffmpeg", log_file=log)
    assert result.returncode == 0
    assert calls[0][0] == "my-ffmpeg"
    assert "-y" in calls[0]
    assert "my-ffmpeg" in log.read_text(encoding="utf-8")


def test_run_command_raises_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 1, "", "boom")

    monkeypatch.setattr(ffmpeg.subprocess, "run", fake_run)
    with pytest.raises(ffmpeg.FFmpegError, match="boom"):
        ffmpeg.run_command(["false"])


def test_resolve_tool_honors_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FFPROBE_BIN", "/custom/ffprobe")
    assert ffmpeg.probe_command("ffprobe", Path("in.mp4"))[0] == "/custom/ffprobe"
