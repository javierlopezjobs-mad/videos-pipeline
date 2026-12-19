# voice-translate Specification

## Purpose
Provide selectable voice handling (keep, timbre conversion, TTS re-narration) and optional transcript translation to support voice replacement and different-language output.

## ADDED Requirements

### Requirement: Selectable voice mode
The system SHALL support a configurable voice mode with `keep` as the default.

#### Scenario: Keep original voice
- **WHEN** `voice.mode` is `keep` (or unset)
- **THEN** the pipeline uses the cleaned/cut voice audio without re-synthesis

#### Scenario: Timbre conversion with RVC
- **WHEN** `voice.mode` is `rvc` and a user-supplied voice model is configured
- **THEN** the system converts the performance to the target timbre while preserving original timing and emits `voice.wav` plus a report

#### Scenario: TTS re-narration
- **WHEN** `voice.mode` is `tts`
- **THEN** the system synthesizes narration from transcript text using the configured local engine (Kokoro or Piper) and emits `voice.wav`

### Requirement: Retime TTS to segment slots
The system SHALL fit TTS output to the source segment timeline and report drift.

#### Scenario: Retime per segment
- **WHEN** TTS audio duration differs from the target segment slot
- **THEN** the system applies bounded atempo adjustment or padding/trim and records per-segment drift in `voice_report.json`

#### Scenario: Flag excessive drift
- **WHEN** drift exceeds the configured tolerance
- **THEN** the report marks the segment for review without failing the whole run by default

### Requirement: Translate transcript for target language
The system SHALL optionally translate transcript segments using a local backend for downstream TTS and/or subtitles.

#### Scenario: Produce translated transcript
- **WHEN** `translate.enabled` is true and a target language is set
- **THEN** the system writes `transcript_translated.json/.srt` and downstream `tts`/`subtitles` stages consume it when configured

#### Scenario: Offline translation backend
- **WHEN** `translate.backend` is `argos` or `nllb`
- **THEN** the selected local backend is used and an unavailable dependency fails with a clear error
