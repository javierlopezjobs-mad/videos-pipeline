# Proposal: Local Python video cleanup pipeline

## Why
The workspace contains raw talking-head/source videos (e.g. `videoSharingTasting.mp4`) that need repeatable post-processing: noise cleanup, removal of unnecessary parts, optional voice replacement/translation, subtitles, and background-music mixing. A small, local Python pipeline keeps the workflow free, scriptable, and reproducible without paid media APIs.

## Goals
- Accept a source video and produce a cleaned MP4.
- Remove background noise from speech.
- Remove unnecessary parts (silences/dead air first; transcript-guided cuts supported).
- Support voice handling modes: keep original, timbre-clone/convert (RVC), or re-narrate via TTS (Kokoro / Piper).
- Support translating narration to a different language (transcribe → translate → TTS).
- Generate and mux/burn subtitles (SRT/VTT).
- Mix in background music with automatic ducking under speech.
- Be extensible: new processing steps can be added with minimal core changes.
- Run fully locally with free/open-source tools.

## Non-goals (v1)
- Perfect lip-sync after TTS replacement or translation (flag drift for review).
- GUI/editor; v1 is a CLI pipeline with reviewable intermediate artifacts.
- Bundling large voice/model weights in-repo (downloaded/cached on first use).

## Proposed approach
Build a staged, plugin-based Python CLI (`video_pipeline`) orchestrated with `ffmpeg`, with JSON/YAML config and cached intermediates per project.

### Extensibility (core design)
- Each step implements a small `Stage` interface (`name`, `run(context) -> context`) and is registered via an entry-point/registry.
- The pipeline is config-driven: `steps: [ingest, denoise, transcribe, cut, voice, translate, tts, subtitles, mix, render]`; users can reorder, disable, or insert custom stages without changing core code.
- Stages communicate through a typed `PipelineContext` and named artifacts on disk (`audio.wav`, `transcript.json/.srt`, `cuts.json`, `voice.wav`, `subs.srt`) so outputs are inspectable and re-runnable (`--from/--only <stage>`).

### Pipeline stages
1. **Ingest** – probe input (`ffprobe`), normalize working formats (wav 48k, working mp4).
2. **Denoise** – clean speech audio (default: DeepFilterNet; fallback: `noisereduce`/ffmpeg `afftdn`).
3. **Transcribe** – word/segment timestamps via `faster-whisper`; emit `transcript.json` + `transcript.srt`.
4. **Cut plan** – detect removable segments (silence via VAD/`silencedetect`, optional filler-word/regex rules over transcript); write reviewable `cuts.json`; apply cuts to produce a tightened video/audio.
5. **Voice** (selectable, `keep` default)
   - `keep`: keep cleaned original voice.
   - `rvc` (timbre conversion): convert the original performance to a target voice with RVC so timing/emotion/prosody are preserved; requires a user-supplied reference/model (GPU recommended).
   - `tts` (re-narration): synthesize from the (edited) transcript with Kokoro (default) or Piper; per-segment render then retime-fit (trim/pad/small atempo) with a drift report.
6. **Translate** (optional) – translate transcript text to a target language (Argos Translate offline, or NLLB-200 local) for `tts` re-narration and/or translated subtitles.
7. **Subtitles** (optional) – generate `.srt`/`.vtt` from (original or translated) transcript; mux as soft subs (`mov_text`) or burn-in (`subtitles` filter) via ffmpeg.
8. **Music mix** – loop/trim BGM, loudness-normalize, sidechain-duck under speech, mix (`ffmpeg`); configurable `bgm_volume`/duck amount.
9. **Render** – mux final audio + video, loudness-normalize (`loudnorm`), export `output.mp4`; keep an artifacts folder.

### Suggested layout
```
video_pipeline/
  cli.py              # run / list-stages / run --only/--from
  config.py           # pydantic/yaml config (step list + per-step options)
  core/               # Stage protocol, registry, PipelineContext, runner
  stages/             # ingest, denoise, transcribe, cut, voice_keep, voice_rvc, tts_kokoro, tts_piper, translate, subtitles, mix, render
  media/ffmpeg.py     # ffmpeg helpers
openspec/changes/video-cleanup-pipeline/proposal.md
README.md
.vscode/launch.json
```

### Key dependencies (free)
- Python 3.11+, `ffmpeg` (system)
- `faster-whisper` (transcribe/subtitles), `silero-vad` or `webrtcvad` (silence)
- `deepfilternet` or `noisereduce` (denoise)
- TTS: `kokoro` (default) and/or `piper-tts` (multilingual, local)
- Voice conversion (optional): RVC (`rvc-python`/RVC-WebUI tooling) with a user-supplied voice model
- Translation (optional): `argostranslate` (offline) or `transformers` + NLLB-200
- `pydub`/`ffmpeg-python`/`pyyaml`/`rich`

### Key dependencies (free)
- Python 3.11+, `ffmpeg` (system)
- `faster-whisper` (transcription), `silero-vad` or `webrtcvad` (silence)
- `deepfilternet` or `noisereduce` (denoise)
- `kokoro` (+ voice model assets) for TTS mode
- `pydub`/`ffmpeg-python`/`pyyaml`/`rich`

## Impact
- New standalone CLI project; no existing code behavior to regress (repo is currently empty except source media).
- Adds Python packaging (`pyproject.toml`), README usage, and `.vscode/launch.json` debug configs for pipeline stages.

## Risks / mitigations
- **Duration/lip-sync drift** (TTS/translation not same length as original): per-segment retime + drift report; `keep`/`rvc` modes preserve original timing.
- **Transcription/denoise/translation quality varies**: expose model/strength/language config; keep intermediates for manual tweak.
- **Large model downloads** (whisper/kokoro/RVC/NLLB): document first-run download and cache location; optional deps per stage.
- **Voice cloning ethics/rights**: only use voices/models you are authorized to clone; document consent/licensing expectation.
- **Destructive cuts**: non-destructive plan (`cuts.json`) reviewed before render; source media never overwritten.

## Verification
- Unit tests for stage registry/config resolution, cut-plan building, segment retime math, subtitle timing, and ffmpeg command construction (mocked).
- Smoke test: run default pipeline on a short sample clip and assert output exists, has audio+video streams, and loudness within target.
- Stage-level smoke tests: `--only subtitles` produces valid SRT; `--only translate,tts` produces target-language audio artifact.
- Lint/typecheck (e.g. `ruff`, `pyright`/`mypy`) run in CI/local.

## Open questions
- Default voice mode (`keep` vs `rvc` vs `tts`) and preferred Kokoro/Piper voice id + language.
- RVC model source/licensing (user-supplied) and whether GPU is available.
- Background music source/licensing for the bundled/default track.
- Whether "unnecessary parts" should be manual (edit `cuts.json`) or fully automatic for v1.
- Subtitle delivery default: soft-muxed vs burned-in, and which languages.
