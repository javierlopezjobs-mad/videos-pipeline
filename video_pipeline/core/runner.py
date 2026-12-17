"""Sequential pipeline runner with caching, resume and dry-run support."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rich.console import Console

from video_pipeline.config import PipelineConfig, stage_config_hash
from video_pipeline.core.context import CONTEXT_FILENAME, PipelineContext, StageRecord
from video_pipeline.core.errors import PipelineError
from video_pipeline.core.preview import preview_command, promote_preview, render_preview
from video_pipeline.core.registry import StageRegistry
from video_pipeline.core.stage import Stage
from video_pipeline.core.time import utcnow


@dataclass(frozen=True)
class RunOptions:
    only: tuple[str, ...] = ()
    from_stage: str | None = None
    force: bool = False
    dry_run: bool = False


@dataclass
class _PlannedStage:
    name: str
    stage: Stage
    position: int


@dataclass
class Runner:
    config: PipelineConfig
    registry: StageRegistry
    options: RunOptions = field(default_factory=RunOptions)
    console: Console = field(default_factory=Console)

    @property
    def work_dir(self) -> Path:
        if self.config.workdir is not None:
            return self.config.workdir
        stem = re.sub(r"[^A-Za-z0-9_.-]+", "-", self.config.input.stem).strip("-")
        run_id = self.config.run_id or stem
        return Path("runs") / (run_id or "run")

    def resolve_steps(self) -> list[str]:
        steps = list(self.config.steps)
        if self.options.only:
            unknown = [name for name in self.options.only if name not in self.registry.names()]
            if unknown:
                raise PipelineError(f"unknown stage(s): {', '.join(unknown)}")
            steps = [name for name in steps if name in self.options.only]
            missing = [name for name in self.options.only if name not in steps]
            if missing:
                raise PipelineError(f"stage(s) not in config.steps: {', '.join(missing)}")
        if self.options.from_stage:
            if self.options.from_stage not in steps:
                raise PipelineError(
                    f"stage '{self.options.from_stage}' is not in the selected steps"
                )
            steps = steps[steps.index(self.options.from_stage) :]
        return steps

    def run(self) -> PipelineContext:
        names = self.resolve_steps()
        if not names:
            raise PipelineError("no stages selected")
        planned = [self._plan_stage(name) for name in names]
        work_dir = self.work_dir
        context_path = work_dir / CONTEXT_FILENAME
        if context_path.is_file():
            ctx = PipelineContext.load(context_path)
            ctx.source = self.config.input.resolve()
            ctx.config = self.config
        else:
            ctx = PipelineContext.create(self.config, work_dir, self.config.run_id or work_dir.name)
        if self.options.dry_run:
            self._predict_artifacts(ctx)
        else:
            work_dir.mkdir(parents=True, exist_ok=True)
            ctx.save()
        self.console.print(f"[bold]Run {ctx.run_id}[/bold] — workdir: {work_dir}")

        for item in planned:
            if self.options.dry_run:
                self._print_plan(item, ctx)
                continue
            self._validate_inputs(ctx, item.stage)
            config_hash = stage_config_hash(self.config, item.name)
            inputs_hash = self._hash_inputs(ctx, item.stage.inputs)
            record = ctx.stages.get(item.name)
            reusable = (
                record is not None
                and record.status == "ok"
                and record.config_hash == config_hash
                and record.inputs_hash == inputs_hash
                and all(ctx.artifact_path(key).is_file() for key in item.stage.outputs)
            )
            if reusable and not self.options.force:
                try:
                    artifacts = promote_preview(ctx, item.position, item.name)
                except Exception as exc:
                    raise PipelineError(f"stage '{item.name}' preview failed: {exc}") from exc
                if record is not None:
                    record.artifacts.update(artifacts)
                ctx.save()
                self.console.print(f"[dim]{item.name}: cached, skipped[/dim]")
                continue
            self._execute(ctx, item, config_hash, inputs_hash)
        return ctx

    def _plan_stage(self, name: str) -> _PlannedStage:
        stage = self.registry.get(name)
        position = self.config.steps.index(name) + 1
        return _PlannedStage(name=name, stage=stage, position=position)

    def _execute(
        self,
        ctx: PipelineContext,
        item: _PlannedStage,
        config_hash: str,
        inputs_hash: str,
    ) -> None:
        name, stage = item.name, item.stage
        started = utcnow()
        record = StageRecord(
            status="running",
            started_at=started,
            config_hash=config_hash,
            inputs_hash=inputs_hash,
        )
        ctx.stages[name] = record
        ctx.save()
        preview_artifacts: dict[str, str] = {}
        self.console.print(f"[cyan]{name}[/cyan]: running")
        try:
            stage.run(ctx)
            preview_artifacts = render_preview(ctx, item.position, name)
        except Exception as exc:
            record.status = "failed"
            record.error = str(exc)
            record.finished_at = utcnow()
            record.duration_ms = (record.finished_at - started).total_seconds() * 1000
            ctx.save()
            raise PipelineError(f"stage '{name}' failed: {exc}") from exc
        record.status = "ok"
        record.finished_at = utcnow()
        record.duration_ms = (record.finished_at - started).total_seconds() * 1000
        record.artifacts = {
            key: ctx.artifacts[key] for key in stage.outputs if key in ctx.artifacts
        }
        record.artifacts.update(preview_artifacts)
        ctx.save()
        artifacts = ", ".join(record.artifacts) or "none"
        self.console.print(f"[green]{name}[/green]: ok ({record.duration_ms:.0f} ms) — {artifacts}")
        for warning in record.warnings:
            self.console.print(f"[yellow]{name}[/yellow]: warning: {warning}")

    def _validate_inputs(self, ctx: PipelineContext, stage: Stage) -> None:
        for key in stage.inputs:
            try:
                path = ctx.artifact_path(key)
            except KeyError as exc:
                raise PipelineError(
                    f"stage '{stage.name}' requires missing artifact '{key}'; "
                    f"include earlier stages (e.g. ingest) in the run"
                ) from exc
            if not path.is_file():
                raise PipelineError(
                    f"stage '{stage.name}' requires missing artifact '{key}' at {path}; "
                    f"include earlier stages (e.g. ingest) in the run"
                )

    @staticmethod
    def _hash_inputs(ctx: PipelineContext, inputs: Sequence[str]) -> str:
        digest = hashlib.sha256()
        for key in sorted(inputs):
            path = ctx.artifact_path(key)
            digest.update(key.encode("utf-8"))
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
        return digest.hexdigest()

    def _predict_artifacts(self, ctx: PipelineContext) -> None:
        for position, name in enumerate(self.config.steps, start=1):
            stage = self.registry.get(name)
            for key in stage.outputs:
                if key in ctx.artifacts:
                    continue
                stem = key
                if key == "voice":
                    extension = "wav"
                elif key.startswith("audio"):
                    extension = "wav"
                elif key.startswith("video"):
                    extension = "mp4"
                elif key.endswith("_srt"):
                    extension = "srt"
                    stem = key.removesuffix("_srt")
                elif key.endswith("_vtt"):
                    extension = "vtt"
                    stem = key.removesuffix("_vtt")
                else:
                    extension = "json"
                ctx.set_artifact(key, ctx.stage_dir(position, name) / f"{stem}.{extension}")

    def _print_plan(self, item: _PlannedStage, ctx: PipelineContext) -> None:
        self.console.print(f"[dim]{item.name}: planned[/dim]")
        try:
            commands: Sequence[Sequence[Any]] = item.stage.plan(ctx)
        except KeyError as exc:
            self.console.print(f"  {exc}", emoji=False, markup=False)
            return
        for command in commands:
            self.console.print(
                f"  {' '.join(str(part) for part in command)}", emoji=False, markup=False
            )
        preview = preview_command(ctx, item.position, item.name, require_files=False)
        if preview is not None:
            self.console.print(f"  preview: {' '.join(preview)}", emoji=False, markup=False)
