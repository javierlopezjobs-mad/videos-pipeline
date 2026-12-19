from __future__ import annotations

import io
from pathlib import Path

import pytest
from rich.console import Console

from video_pipeline.config import PipelineConfig
from video_pipeline.core import runner as runner_module
from video_pipeline.core.context import CONTEXT_FILENAME, PipelineContext
from video_pipeline.core.errors import PipelineError
from video_pipeline.core.preview import preview_paths
from video_pipeline.core.registry import StageRegistry
from video_pipeline.core.runner import Runner, RunOptions
from video_pipeline.stages.cut import CutStage
from video_pipeline.stages.denoise import DenoiseStage
from video_pipeline.stages.ingest import IngestStage
from video_pipeline.stages.transcribe import TranscribeStage
from video_pipeline.stages.translate import TranslateStage
from video_pipeline.stages.voice import VoiceStage


class FakeStage:
    def __init__(
        self,
        name: str,
        inputs: tuple[str, ...] = (),
        outputs: tuple[str, ...] = ("fake",),
        fail: bool = False,
    ) -> None:
        self.name = name
        self.description = "fake stage"
        self.inputs = inputs
        self.outputs = outputs
        self.fail = fail
        self.calls = 0

    def plan(self, ctx: PipelineContext) -> list[list[str]]:
        return [["echo", self.name]]

    def run(self, ctx: PipelineContext) -> PipelineContext:
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        path = ctx.stage_dir(9, self.name) / "fake.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.name, encoding="utf-8")
        ctx.set_artifact(self.outputs[0], path)
        return ctx


class FakeMediaStage:
    name = "media"
    description = "fake stage producing audio and video"
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ("audio", "video")

    def plan(self, ctx: PipelineContext) -> list[list[str]]:
        return [["echo", self.name]]

    def run(self, ctx: PipelineContext) -> PipelineContext:
        directory = ctx.stage_dir(1, self.name)
        directory.mkdir(parents=True, exist_ok=True)
        for key, filename in (("audio", "audio.wav"), ("video", "video.mp4")):
            path = directory / filename
            path.write_bytes(b"media")
            ctx.set_artifact(key, path)
        return ctx


def _config(tmp_path: Path, steps: list[str]) -> PipelineConfig:
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    return PipelineConfig(input=source, workdir=tmp_path / "work", run_id="demo", steps=steps)


def _runner(config: PipelineConfig, **options: object) -> tuple[Runner, Console, io.StringIO]:
    stream = io.StringIO()
    console = Console(file=stream, force_terminal=False)
    registry = StageRegistry()
    return Runner(config, registry, RunOptions(**options), console), console, stream


def test_resolve_steps(tmp_path: Path) -> None:
    config = _config(tmp_path, ["ingest", "denoise", "render"])
    runner, _, _ = _runner(config)
    runner.registry.register(IngestStage())
    runner.registry.register(DenoiseStage())
    runner.registry.register(FakeStage("render"))
    assert runner.resolve_steps() == ["ingest", "denoise", "render"]
    only = Runner(config, runner.registry, RunOptions(only=("denoise",)))
    assert only.resolve_steps() == ["denoise"]
    resume = Runner(config, runner.registry, RunOptions(from_stage="denoise"))
    assert resume.resolve_steps() == ["denoise", "render"]
    with pytest.raises(PipelineError, match="unknown stage"):
        Runner(config, runner.registry, RunOptions(only=("missing",))).resolve_steps()


def test_run_cache_and_force(tmp_path: Path) -> None:
    config = _config(tmp_path, ["fake"])
    stage = FakeStage("fake")
    runner, _, stream = _runner(config)
    runner.registry.register(stage)
    ctx = runner.run()
    assert stage.calls == 1
    assert (tmp_path / "work" / CONTEXT_FILENAME).is_file()
    assert ctx.stages["fake"].status == "ok"

    runner, _, stream = _runner(config)
    runner.registry.register(stage)
    runner.run()
    assert stage.calls == 1
    assert "cached, skipped" in stream.getvalue()

    runner, _, _ = _runner(config, force=True)
    runner.registry.register(stage)
    runner.run()
    assert stage.calls == 2


def test_missing_prior_artifact(tmp_path: Path) -> None:
    config = _config(tmp_path, ["audio_only"])
    stage = FakeStage("audio_only", inputs=("audio",), outputs=())
    runner, _, _ = _runner(config)
    runner.registry.register(stage)
    with pytest.raises(PipelineError, match="missing artifact 'audio'"):
        runner.run()
    assert (tmp_path / "work" / CONTEXT_FILENAME).is_file()


def test_failure_preserves_context(tmp_path: Path) -> None:
    config = _config(tmp_path, ["bad"])
    runner, _, _ = _runner(config)
    runner.registry.register(FakeStage("bad", fail=True))
    with pytest.raises(PipelineError, match="stage 'bad' failed"):
        runner.run()
    ctx = PipelineContext.load(tmp_path / "work" / CONTEXT_FILENAME)
    assert ctx.stages["bad"].status == "failed"
    assert "boom" in (ctx.stages["bad"].error or "")


def test_dry_run_does_not_execute(tmp_path: Path) -> None:
    config = _config(tmp_path, ["fake"])
    stage = FakeStage("fake")
    runner, _, stream = _runner(config, dry_run=True)
    runner.registry.register(stage)
    runner.run()
    assert stage.calls == 0
    assert "echo fake" in stream.getvalue()
    assert not (tmp_path / "work" / CONTEXT_FILENAME).is_file()


def test_predicted_transcript_artifact_names(tmp_path: Path) -> None:
    config = _config(tmp_path, ["transcribe"])
    runner, _, _ = _runner(config)
    runner.registry.register(TranscribeStage())
    ctx = PipelineContext.create(config, config.workdir or tmp_path, "demo")
    runner._predict_artifacts(ctx)
    assert ctx.artifact_path("transcript").name == "transcript.json"
    assert ctx.artifact_path("transcript_srt").name == "transcript.srt"
    assert ctx.artifact_path("transcript_vtt").name == "transcript.vtt"


def test_predicted_cut_artifact_names(tmp_path: Path) -> None:
    config = _config(tmp_path, ["cut"])
    runner, _, _ = _runner(config)
    runner.registry.register(CutStage())
    ctx = PipelineContext.create(config, config.workdir or tmp_path, "demo")
    runner._predict_artifacts(ctx)
    assert ctx.artifact_path("cuts").name == "cuts.json"
    assert ctx.artifact_path("audio_cut").name == "audio_cut.wav"
    assert ctx.artifact_path("video_cut").name == "video_cut.mp4"


def test_predicted_translated_transcript_artifact_names(tmp_path: Path) -> None:
    config = _config(tmp_path, ["translate"])
    runner, _, _ = _runner(config)
    runner.registry.register(TranslateStage())
    ctx = PipelineContext.create(config, config.workdir or tmp_path, "demo")
    runner._predict_artifacts(ctx)
    assert ctx.artifact_path("transcript_translated").name == "transcript_translated.json"
    assert ctx.artifact_path("transcript_translated_srt").name == "transcript_translated.srt"
    assert ctx.artifact_path("transcript_translated_vtt").name == "transcript_translated.vtt"
    assert ctx.artifact_path("translate_report").name == "translate_report.json"


def test_predicted_voice_artifact_names(tmp_path: Path) -> None:
    config = _config(tmp_path, ["voice"])
    runner, _, _ = _runner(config)
    runner.registry.register(VoiceStage())
    ctx = PipelineContext.create(config, config.workdir or tmp_path, "demo")
    runner._predict_artifacts(ctx)
    assert ctx.artifact_path("voice").name == "voice.wav"
    assert ctx.artifact_path("voice_report").name == "voice_report.json"


def test_runner_records_preview_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config(tmp_path, ["media"])
    runner, _, _ = _runner(config)
    runner.registry.register(FakeMediaStage())

    def fake_render(ctx: PipelineContext, position: int, name: str) -> dict[str, str]:
        stage_preview, latest = preview_paths(ctx, position, name)
        stage_preview.parent.mkdir(parents=True, exist_ok=True)
        stage_preview.write_bytes(b"mp4")
        latest.write_bytes(b"mp4")
        ctx.set_artifact("preview", stage_preview)
        ctx.set_artifact("latest_preview", latest)
        return {
            "preview": ctx.artifacts["preview"],
            "latest_preview": ctx.artifacts["latest_preview"],
        }

    monkeypatch.setattr(runner_module, "render_preview", fake_render)
    ctx = runner.run()
    assert ctx.artifact_path("preview").is_file()
    assert ctx.artifact_path("latest_preview").is_file()
    assert {"preview", "latest_preview"} <= set(ctx.stages["media"].artifacts)
