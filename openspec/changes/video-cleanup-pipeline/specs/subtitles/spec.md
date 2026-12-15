# subtitles Specification

## Purpose
Generate and attach subtitles from the source or translated transcript.

## ADDED Requirements

### Requirement: Generate subtitle files
The system SHALL generate subtitle artifacts from the active transcript.

#### Scenario: Export SRT and VTT
- **WHEN** the `subtitles` stage runs
- **THEN** it writes `subs.srt` and `subs.vtt` with stable cue ids and timestamps aligned to the rendered timeline

#### Scenario: Use translated transcript
- **WHEN** translation is enabled and subtitles are configured to use the translated language
- **THEN** subtitle text is sourced from the translated transcript

### Requirement: Attach subtitles to output video
The system SHALL support soft-muxed and burned-in subtitle delivery.

#### Scenario: Soft-mux subtitles
- **WHEN** `subtitles.mode` is `soft`
- **THEN** the rendered MP4 contains a subtitle stream (`mov_text`) preserving the video stream when possible

#### Scenario: Burn in subtitles
- **WHEN** `subtitles.mode` is `burn`
- **THEN** the render burns captions into the video using the ffmpeg subtitles filter with configured styling
