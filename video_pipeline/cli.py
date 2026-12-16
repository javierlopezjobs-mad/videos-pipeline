"""Command-line entry point."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from rich.console import Console

from video_pipeline.config import ConfigError, load_config
from video_pipeline.core.context import CONTEXT_FILENAME, PipelineContext
from video_pipeline.core.errors import PipelineError
from video_pipeline.core.registry import default_registry
from video_pipeline.core.runner import Runner, RunOptions


def _stage_list(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    return tuple(part.strip() for part in value.split(",") if part.strip())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="video-pipeline",
        description="Local, config-driven video cleanup pipeline",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run = subparsers.add_parser("run", help="run configured stages")
    run.add_argument("-c", "--config", type=Path, default=Path("config.yaml"))
    run.add_argument("--input", type=Path, help="override config.input")
    run.add_argument("--workdir", type=Path, help="override config.workdir")
    run.add_argument("--run-id", help="override config.run_id")
    run.add_argument("--only", help="comma-separated stages to run")
    run.add_argument("--from", dest="from_stage", help="resume from this stage")
    run.add_argument("--force", action="store_true", help="re-run stages even when cached")
    run.add_argument("--dry-run", action="store_true", help="print resolved steps and commands")

    subparsers.add_parser("list-stages", help="list available stages")

    show = subparsers.add_parser("show", help="show artifacts/status in a workdir")
    show.add_argument("--workdir", type=Path, default=Path("runs"))
    show.add_argument("--run-id", help="select runs/<run-id> when --workdir is not given")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    console = Console()
    try:
        if args.command == "list-stages":
            registry = default_registry()
            for name, stage in registry.items():
                console.print(f"[bold]{name}[/bold]: {stage.description}")
            return 0
        if args.command == "show":
            workdir = args.workdir
            if args.run_id and workdir == Path("runs"):
                workdir = workdir / args.run_id
            context_path = workdir / CONTEXT_FILENAME
            if not context_path.is_file():
                raise PipelineError(f"no context at {context_path}")
            ctx = PipelineContext.load(context_path)
            console.print(f"Run: {ctx.run_id} — workdir: {ctx.work_dir}")
            for name, record in ctx.stages.items():
                artifacts = ", ".join(record.artifacts) or "no artifacts"
                console.print(f"  {name}: {record.status} ({artifacts})")
            console.print("Artifacts:")
            for key, relative in sorted(ctx.artifacts.items()):
                console.print(f"  {key}: {ctx.work_dir / relative}")
            return 0

        config = load_config(args.config)
        if args.input is not None:
            config = config.model_copy(update={"input": args.input})
        if args.workdir is not None:
            config = config.model_copy(update={"workdir": args.workdir})
        if args.run_id is not None:
            config = config.model_copy(update={"run_id": args.run_id})
        registry = default_registry()
        runner = Runner(
            config,
            registry,
            RunOptions(
                only=_stage_list(args.only),
                from_stage=args.from_stage,
                force=args.force,
                dry_run=args.dry_run,
            ),
            console,
        )
        ctx = runner.run()
        if not args.dry_run:
            console.print(f"Done. Artifacts in [bold]{ctx.work_dir}[/bold]")
        return 0
    except (ConfigError, PipelineError, ValueError, OSError) as exc:
        console.print(f"[red]error:[/red] {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
