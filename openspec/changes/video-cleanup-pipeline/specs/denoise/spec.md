# denoise Specification

## Purpose
Remove background noise from speech audio while preserving intelligibility, as an independently runnable stage.

## ADDED Requirements

### Requirement: Denoise speech audio
The system SHALL produce a denoised speech WAV from the ingested audio using a selectable local backend.

#### Scenario: Denoise with default backend
- **WHEN** the `denoise` stage runs with default config
- **THEN** it writes `audio_denoised.wav` (48kHz WAV) derived from the ingested audio and records backend/params in context

#### Scenario: Select denoise backend
- **WHEN** config sets `denoise.backend` to `deepfilternet`, `noisereduce`, or `afftdn`
- **THEN** the stage uses the requested backend and fails with a clear error if its dependency is unavailable

### Requirement: Preserve original audio
The system SHALL retain the pre-denoise audio artifact for comparison.

#### Scenario: Retain original
- **WHEN** denoise completes
- **THEN** the original ingested `audio.wav` remains available alongside `audio_denoised.wav`
