# mix-render Specification

## Purpose
Mix background music under speech and render the final, loudness-normalized deliverable.

## ADDED Requirements

### Requirement: Mix background music with ducking
The system SHALL mix a background music track under speech with configurable level and ducking.

#### Scenario: Duck music under speech
- **WHEN** the `mix` stage runs with a BGM file and ducking enabled
- **THEN** it outputs `mix.wav` where BGM is attenuated during speech and respects configured `bgm_volume_db`

#### Scenario: No BGM provided
- **WHEN** no BGM path is configured
- **THEN** the stage passes through the voice audio and records that mixing was skipped

### Requirement: Render final deliverable
The system SHALL produce a final MP4 with normalized loudness and a run report.

#### Scenario: Render output
- **WHEN** the `render` stage runs
- **THEN** it writes `output.mp4` containing the final video and mixed audio, loudness-normalized to the configured target

#### Scenario: Emit run report
- **WHEN** rendering completes
- **THEN** the system writes `report.json` summarizing inputs, config hash, stage timings, drift warnings, and key ffmpeg commands
