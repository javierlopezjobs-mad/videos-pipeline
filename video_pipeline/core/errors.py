"""Errors shared by stages and the runner."""

from __future__ import annotations


class StageError(RuntimeError):
    """A stage cannot complete; the runner preserves context for inspection."""


class PipelineError(RuntimeError):
    """The pipeline cannot be configured or resumed as requested."""
