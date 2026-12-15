# pipeline-framework Specification

## Purpose
Provide a config-driven, plugin-based pipeline runner so media-processing stages can be added, reordered, and executed independently with cached, inspectable artifacts.

## ADDED Requirements

### Requirement: Stage registry and config-driven execution
The system SHALL execute an ordered list of named stages defined in config, resolving each name through a stage registry.

#### Scenario: Run configured pipeline
- **WHEN** a user runs `video-pipeline run -c config.yaml` with `steps: [ingest, denoise, render]`
- **THEN** the runner executes those stages in order and stops on the first failure

#### Scenario: List available stages
- **WHEN** a user runs `video-pipeline list-stages`
- **THEN** the system prints built-in and registered external stages with their names and descriptions

### Requirement: Independent stage execution and resume
The system SHALL allow running a subset of stages and resuming from a prior stage using cached artifacts.

#### Scenario: Run a single stage
- **WHEN** a user runs with `--only ingest,denoise`
- **THEN** only the named stages execute in listed order and required prior artifacts are validated

#### Scenario: Resume from a stage
- **WHEN** a user runs with `--from subtitles` and prior artifacts exist in the workdir
- **THEN** the runner loads context and executes from the specified stage onward

#### Scenario: Skip completed stage
- **WHEN** a stage's inputs and config hash match a successful prior record and `--force` is not set
- **THEN** the runner skips execution and reuses the existing artifacts

### Requirement: Inspectable artifacts and context
The system SHALL persist per-stage artifacts and a machine-readable run context in a working directory.

#### Scenario: Persist context
- **WHEN** a stage completes
- **THEN** the runner writes updated `context.json` including artifact paths, status, timings, and warnings

#### Scenario: Source media preserved
- **WHEN** any pipeline stage runs
- **THEN** the original input file is never modified or overwritten

### Requirement: External stage extension
The system SHALL support registering custom stages without modifying core code.

#### Scenario: Register external stage
- **WHEN** a Python package exposes a `video_pipeline.stages` entry point providing a Stage implementation
- **THEN** the stage name becomes available for config and CLI selection
