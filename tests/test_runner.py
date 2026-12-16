from __future__ import annotations

import io
from pathlib import Path

import pytest
from rich.console import Console

from video_pipeline.config import PipelineConfig
from video_pipeline.core.context import CONTEXT_FILENAME, PipelineContext
from video_pipeline.core.errors import PipelineError
from video_pipeline.core.registry import StageRegistry
from video_pipeline.core.runner import Runner, RunOptions
from video_pipeline.stages.denoise import DenoiseStage
from video_pipeline.stages.ingest import IngestStage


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
