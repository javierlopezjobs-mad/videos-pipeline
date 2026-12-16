"""Stage contract shared by built-in and external stages."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from video_pipeline.core.context import PipelineContext


@runtime_checkable
class Stage(Protocol):
    name: str
    description: str
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]

    def run(self, ctx: PipelineContext) -> PipelineContext: ...

    def plan(self, ctx: PipelineContext) -> Sequence[Sequence[str]]: ...
