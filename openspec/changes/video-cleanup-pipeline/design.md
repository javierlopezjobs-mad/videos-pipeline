# Design: Local Python video cleanup pipeline

## Overview
This document defines the implementation design for the `video-cleanup-pipeline` proposal. The proposal owns *what* the pipeline does; this document owns *how* it is built.

## Architecture

### Core model
- **`Stage` protocol**: each step implements `name: str`, `run(ctx: PipelineContext) -> PipelineContext`, and declares `inputs`/`outputs` (artifact keys). Stages are pure with respect to core orchestration: they read/write artifacts and return updated context.
- **`PipelineContext`**: typed runtime object holding `run_id`, `work_dir`, source metadata, config, resolved paths to artifacts, and a step report (timings, warnings, drift metrics).
- **`StageRegistry`**: maps stage names to implementations. Built-ins registered at startup; external stages discoverable via Python entry points (`video_pipeline.stages`).
- **`Runner`**: resolves the configured step list, validates dependency/order constraints, executes stages sequentially, persists `context.json` after each stage, and supports resume.

This makes the pipeline config-driven:
```yaml
steps: [ingest, denoise, transcribe, cut, voice, translate, subtitles, mix, render]
```
Users can reorder/disable/insert stages or substitute an implementation (e.g. `voice: rvc` vs `voice: keep`) without modifying core code.

### Execution & caching
- Each run has a working directory: `runs/<run_id>/` (or `--workdir`). Artifacts are named and versioned by stage (`01_ingest/`, `02_denoise/…`).
- A stage is skipped when its inputs/config hash matches the last successful record in `context.json` unless `--force` is set.
- CLI supports `run` (full), `run --only <stage,...>`, `run --from <stage>`, and `list-stages`.
- Failures leave completed artifacts intact for inspection/resume; source media is never mutated.

## Config (YAML/JSON)
```yaml
input: videoSharingTasting.mp4
output: out/cleaned.mp4
workdir: runs/demo
steps: [ingest, denoise, transcribe, cut, voice, subtitles, mix, render]
denoise: { backend: deepfilternet }        # deepfilternet|noisereduce|afftdn
transcribe: { model: small, language: auto }
cut:
  silence: { enabled: true, min_silence_ms: 700, padding_ms: 150 }
  fillers: { enabled: false, patterns: ["um", "uh"] }
voice:
  mode: keep                                # keep|rvc|tts
  rvc: { model_path: models/voice.pth, f0_up_key: 0 }
  tts: { engine: kokoro, voice: af_heart, lang: en, speed: 1.0 }
translate: { enabled: false, target: es, backend: argos } # argos|nllb
subtitles: { enabled: true, mode: soft, lang: source }    # soft|burn
mix:
  bgm: assets/bgm.mp3
  bgm_volume_db: -24
  duck: { enabled: true, threshold: -30, ratio: 8 }
render: { loudnorm: true, target_lufs: -16 }
```
Config is validated with Pydantic; unknown keys rejected except under an `extensions:` namespace for custom stages.

## Stage designs

### 1. Ingest
- `ffprobe` to capture streams, duration, fps, sample rate. Normalize audio to 48kHz mono/stereo WAV for processing; keep a working video copy (stream-copy when possible).
- Artifact: `audio.wav`, `video.mp4`, `probe.json`.

### 2. Denoise
- Default `deepfilternet` (DFNet3) on extracted speech WAV; fallbacks `noisereduce` (spectral gating) or ffmpeg `afftdn`.
- Output `audio_denoised.wav`; retain original for A/B comparison. Configurable strength.

### 3. Transcribe
- `faster-whisper` (CTranslate2) with word timestamps. Emit `transcript.json` (segments/words/confidence) and `transcript.srt/.vtt`.
- Model/language/device configurable; defaults to CPU-friendly `small` with auto-detect.

### 4. Cut plan
- Build candidate removals from (a) silence regions (Silero-VAD or ffmpeg `silencedetect`) and (b) optional transcript rules (filler words/regex, low-confidence markers) — all configurable and off by default except silence.
- Write `cuts.json` as a reviewable, non-destructive edit decision list: `{keep: [{start,end,source}], remove: [{start,end,reason}]}`. CLI prints a summary; user may edit before apply.
- Apply by trimming/concat with ffmpeg (segment extract + concat demuxer) for video+audio in lockstep. Artifact: `audio_cut.wav`, `video_cut.mp4`, `cuts.json`.

### 5. Voice
- `keep`: pass through `audio_cut.wav`.
- `rvc` (timbre conversion): run RVC inference over the cut audio using a user-supplied `.pth`/index model; preserves original timing/prosody. Optional f0/pitch config. Runs as an optional extra (`video-pipeline[rvc]`) due to heavy deps/GPU.
- `tts` (re-narration): render narration from transcript text (source or translated) per kept segment.
  - Engines: `kokoro` (default, en/multi voices) and `piper-tts` (many languages, fully local).
  - **Retime**: measure TTS segment duration vs segment slot; apply small `atempo` (0.85–1.15) when close, else pad/trim silence and record drift in the report. `keep`/`rvc` avoid this class of drift.
- Artifact: `voice.wav`, `voice_report.json` (drift/engine metadata).

### 6. Translate (optional)
- Operates on transcript segments, not raw audio. Backends: `argostranslate` (offline, lightweight) or NLLB-200 via `transformers` (higher quality, heavier).
- Emits `transcript_translated.json/.srt`; downstream `tts` and `subtitles` consume the translated transcript when enabled.

### 7. Subtitles (optional)
- Source from `transcript.json` (or translated). Generate `.srt` and `.vtt` via `faster-whisper` output or direct writer (stable cue ids, bounded line length).
- `soft`: mux subtitle stream (`-c:s mov_text` for mp4, `srt` for mkv). `burn`: ffmpeg `subtitles=` filter (requires libass) with configurable font/size/style.
- Artifact: `subs.srt`, `subs.vtt`.

### 8. Music mix
- Prepare BGM: loop/trim to program length, loudness-normalize. Duck under speech using ffmpeg `sidechaincompress` (speech = sidechain) with configurable threshold/ratio/attack/release.
- Mix ducked BGM with voice at configured `bgm_volume_db`; produce `mix.wav`.

### 9. Render
- Mux `video_cut.mp4` + final audio; apply two-pass `loudnorm` to target LUFS; attach soft subs when requested. Export H.264/AAC `output.mp4` (copy video stream when no burn-in/re-time required).
- Emit `report.json` (inputs, config hash, stage timings, drift warnings, ffmpeg commands).

## CLI
- `video-pipeline run -c config.yaml` (or CLI flags for common options)
- `video-pipeline run --only denoise,transcribe`
- `video-pipeline run --from subtitles`
- `video-pipeline list-stages`
- `video-pipeline show --workdir runs/demo` (print artifacts/report)

Console output via `rich` (progress, stage status, drift warnings).

## Project layout
```
video_pipeline/
  cli.py
  config.py
  core/{stage.py,context.py,registry.py,runner.py}
  stages/{ingest,denoise,transcribe,cut,voice_keep,voice_rvc,tts_kokoro,tts_piper,translate,subtitles,mix,render}.py
  media/ffmpeg.py
tests/
  test_registry.py test_cuts.py test_retime.py test_subtitles.py test_ffmpeg.py
pyproject.toml
README.md
.vscode/launch.json
```

## Dependencies & packaging
- Core: `ffmpeg` (system, required), Python 3.11+, `pydantic`, `pyyaml`, `rich`.
- Optional extras by stage to keep base install light: `[denoise]` deepfilternet/noisereduce, `[transcribe]` faster-whisper, `[tts-kokoro]` kokoro, `[tts-piper]` piper-tts, `[rvc]` RVC deps, `[translate]` argostranslate / transformers+torch.
- `pyproject.toml` with console script `video-pipeline = video_pipeline.cli:main`.

## Error handling & observability
- Each stage returns structured result (ok/warn/fail, artifacts, metrics). Runner stops on fail, marks stage, preserves context for resume.
- `--dry-run` prints resolved steps and ffmpeg commands without executing.
- All ffmpeg invocations logged to `runs/<id>/logs/`.

## Testing
- Unit (no media/GPU): registry resolution, config validation, cut-plan builder, retime math, SRT/VTT formatting, ffmpeg command construction (mocked subprocess).
- Smoke/integration (gated, needs ffmpeg + small fixture): ingest→denoise→transcribe→cut→mix→render on a short clip; assert output exists, has audio+video streams, duration within tolerance; `--only subtitles` yields valid SRT.
- Static: `ruff` (lint/format) + `pyright` or `mypy` (typecheck).

## Security, privacy, licensing
- Fully local processing; no media uploaded. Model downloads are explicit and cached under user cache dir.
- Voice cloning (`rvc`/cloned TTS) requires user-supplied, rights-cleared voice models; README documents consent/licensing responsibility.
- No secrets committed; `.env`/model weights/cache dirs gitignored.
