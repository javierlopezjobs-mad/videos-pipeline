# transcribe-cut Specification

## Purpose
Transcribe speech with timestamps and produce a reviewable, non-destructive cut plan that removes unnecessary parts (silence/dead air and optional filler content).

## ADDED Requirements

### Requirement: Transcribe audio with timestamps
The system SHALL transcribe denoised speech into timestamped segments and subtitles using a local Whisper model.

#### Scenario: Produce transcript artifacts
- **WHEN** the `transcribe` stage runs
- **THEN** it writes `transcript.json` containing segments/words with timestamps and confidence, and `transcript.srt`/`transcript.vtt`

#### Scenario: Configurable model and language
- **WHEN** config specifies `transcribe.model` and/or `transcribe.language`
- **THEN** the stage uses those values (or auto-detect when language is `auto`)

### Requirement: Build a reviewable cut plan
The system SHALL identify removable segments and emit a non-destructive, editable cut plan.

#### Scenario: Detect silence
- **WHEN** the `cut` stage runs with silence detection enabled
- **THEN** it writes `cuts.json` listing kept and removed time ranges with reasons and configured padding

#### Scenario: Trim trailing dead air
- **WHEN** `cut.trim_silent_tail` is enabled and the transcript has a last speech timestamp
- **THEN** `cuts.json` includes a removable tail range beginning after that timestamp plus `cut.tail_padding`, with reason `tail`

#### Scenario: Fade the final held frame
- **WHEN** `cut.fade_out` is greater than zero
- **THEN** the applied cut fades out video and audio over the final `cut.fade_out` seconds

#### Scenario: Apply edited cut plan
- **WHEN** a user edits `cuts.json` and re-runs the `cut` stage
- **THEN** the stage applies the edited keep/remove ranges to produce tightened media

### Requirement: Apply cuts with A/V sync
The system SHALL cut audio and video in lockstep.

#### Scenario: Render tightened media
- **WHEN** cuts are applied
- **THEN** `audio_cut.wav` and `video_cut.mp4` are produced with matching duration and preserved A/V synchronization
