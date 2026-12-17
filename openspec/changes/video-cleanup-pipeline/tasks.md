# Tasks: video-cleanup-pipeline

Implement incrementally, one pipeline stage at a time. Each stage ships with config, a runnable CLI path, and an end-to-end smoke test on a real (short) sample clip before moving to the next.

## 0. Project bootstrap (prerequisite)
- [x] 0.1 Scaffold Python project (`pyproject.toml`, `video_pipeline/` package, `tests/`, `.gitignore` for runs/cache/models/.env) and console script `video-pipeline`.
- [x] 0.2 Add dev tooling config (`ruff`, `pyright` or `mypy`) and a minimal `README.md` (setup, ffmpeg requirement, run commands).
- [x] 0.3 Add `.vscode/launch.json` debug configs (run full pipeline, run single stage via `--only`).
- [x] 0.4 Add a small sample/fixture clip reference and a `runs/` working-dir convention; confirm `ffmpeg`/`ffprobe` present (static-ffmpeg fallback added for hosts without system binaries).
- [x] 0.5 Verify: `ruff` + typecheck pass; `video-pipeline --help` runs.

## 1. Stage 1 — Ingest (foundation)
- [x] 1.1 Implement core `Stage` protocol, `PipelineContext`, `StageRegistry`, `Runner` (sequential, per-stage context persist, `--only/--from/--force`, `list-stages`).
- [x] 1.2 Implement config loading/validation (Pydantic, YAML/JSON) and the base step list.
- [x] 1.3 Implement `ingest` stage (ffprobe metadata, normalize to 48k WAV + working mp4, emit `probe.json`).
- [x] 1.4 Unit tests: registry resolution, config validation/reject-unknown-keys, context persist/resume.
- [x] 1.5 E2E: `video-pipeline run -c config.yaml --only ingest --input videoSharingTasting.mp4` produces `runs/<id>/01_ingest/{audio.wav,video.mp4,probe.json}`; re-run skips (cache) and `--force` re-executes.

## 2. Stage 2 — Denoise (first value)
- [x] 2.1 Implement ffmpeg helpers in `media/ffmpeg.py` (run/log commands, stream copy/encode helpers).
- [x] 2.2 Implement `denoise` stage with selectable backend (`deepfilternet` default, `noisereduce`, `afftdn` fallback) + strength config.
- [x] 2.3 Unit tests: backend selection/config, ffmpeg command construction (mocked subprocess, no GPU).
- [ ] 2.4 E2E: `video-pipeline run ... --only ingest,denoise` produces `audio_denoised.wav`; manually A/B the original vs denoised and confirm noise reduced without obvious speech clipping. (Artifacts generated and manually checked: `afftdn` reduces hiss but leaves distant speech; not acceptable if the original voice will be kept.)
- [x] 2.5 Document denoise options and the A/B check in `README.md`.

## 2A. Preview output after every stage
Every implemented stage leaves a playable MP4 so results can be inspected immediately; later stages inherit this automatically via the runner.

- [x] 2A.1 Add an ffmpeg mux helper that combines the current working video with the newest audio artifact into `NN_stage/output.mp4` and copies it to `runs/<id>/output.mp4` (latest preview).
- [x] 2A.2 Integrate preview generation into the runner after every successful stage (and refresh the latest preview on cache hits), recording `preview`/`latest_preview` artifacts in `context.json`.
- [x] 2A.3 Show the preview command in `--dry-run` and document per-stage vs latest preview paths in `README.md`.
- [x] 2A.4 Unit tests: mux command construction, artifact selection, runner preview artifacts.
- [x] 2A.5 E2E: ingest and denoise each produce `01_ingest/output.mp4` and `02_denoise/output.mp4` plus `runs/demo/output.mp4`, all with audio+video streams.

## 3. Stage 3 — Transcribe
- [x] 3.1 Implement `transcribe` stage (`faster-whisper`) emitting `transcript.json` (segments/words/confidence) and `transcript.srt/.vtt`.
- [x] 3.2 Unit tests: SRT/VTT formatting and segment mapping (fixture transcript, no model download).
- [x] 3.3 E2E: `video-pipeline run ... --only ingest,denoise,transcribe` produces valid SRT/VTT with timestamps aligned to the denoised audio.

## 4. Stage 4 — Cut plan (remove unnecessary parts)
- [x] 4.1 Implement silence detection (Silero-VAD or ffmpeg `silencedetect`) and cut-plan builder producing reviewable `cuts.json` (keep/remove with reasons) plus padding config.
- [x] 4.2 Implement cut application (ffmpeg trim/concat, video+audio lockstep) emitting `audio_cut.wav` + `video_cut.mp4`.
- [x] 4.3 Unit tests: cut-plan building (silence/filler rules), segment boundary math, ffmpeg concat command construction.
- [x] 4.4 E2E: run through `cut` on a sample with dead air; verify `cuts.json` is reviewable/editable, re-run applies edited cuts, and output is tighter with A/V in sync.
- [x] 4.5 (Optional toggle) Enable filler-word/regex cut rules and verify on a transcript fixture.
- [x] 4.6 Trim trailing dead air after the last transcript speech segment so a stopped/frozen recording tail is removed.
- [x] 4.7 Apply a short A/V fade-out so the trimmed ending does not look abruptly stopped.

## 5. Stage 5 — Voice (keep / RVC / TTS)
- [x] 5.1 Implement `voice_keep` (passthrough) as the default.
- [x] 5.2 Implement `tts` re-narration stage with engine interface: `kokoro` (default) and `piper-tts`; per-segment render + retime-fit (atempo/pad/trim) and `voice_report.json` drift metrics.
- [x] 5.3 Implement `voice_rvc` timbre-conversion stage (user-supplied model) as an optional extra; preserve original timing.
- [x] 5.4 Unit tests: retime math/drift classification, engine selection/config, command construction (no model/GPU).
- [x] 5.5 E2E (keep): pipeline through `voice` mode=keep yields unchanged voice artifact.
- [x] 5.6 E2E (tts): with an edited transcript, `--only ... ,transcribe,cut,voice` (mode=tts) produces re-narrated `voice.wav` and a drift report; confirm segments align.
- [ ] 5.7 E2E (rvc, optional/manual): convert a short sample with a user-supplied model and confirm timing preserved (requires user model/command).

## 6. Stage 6 — Translate (optional)
- [ ] 6.1 Implement `translate` stage over transcript segments (Argos Translate backend; NLLB backend behind optional extra) emitting `transcript_translated.json/.srt`.
- [ ] 6.2 Unit tests: segment mapping and language/config validation.
- [ ] 6.3 E2E: translate a sample transcript to a target language and feed into `tts` to produce target-language `voice.wav`; verify subtitle/tts consume translated transcript.

## 7. Stage 7 — Subtitles
- [ ] 7.1 Implement `subtitles` stage generating `.srt/.vtt` from source or translated transcript (stable cue ids, line wrapping).
- [ ] 7.2 Implement mux modes: soft (`mov_text`) and burn-in (`subtitles` filter, libass) with style config.
- [ ] 7.3 Unit tests: SRT/VTT formatting, cue timing, burn-in command construction.
- [ ] 7.4 E2E: `--only ingest,denoise,transcribe,subtitles` produces valid SRT; full run with `subtitles.mode=soft` yields mp4 with a subtitle stream; burn-in renders visible captions.

## 8. Stage 8 — Music mix + final render
- [ ] 8.1 Implement `mix` stage (BGM loop/trim, loudness normalize, sidechain duck under speech, configurable volume/duck params) emitting `mix.wav`.
- [ ] 8.2 Implement `render` stage (mux, two-pass loudnorm to target LUFS, attach subs, H.264/AAC export, `report.json` with timings/drift/commands).
- [ ] 8.3 Unit tests: mix/render ffmpeg filtergraph/command construction (mocked).
- [ ] 8.4 E2E: full default pipeline (`ingest,denoise,transcribe,cut,voice,subtitles,mix,render`) on a short clip produces `output.mp4` with audio+video streams, audible ducked BGM, and loudness near target.

## 9. Docs, debug config & hardening
- [ ] 9.1 Finalize `README.md` (install, ffmpeg, per-stage usage, config examples for denoise-only / keep / RVC / translate+TTS / subtitles soft+burn, model-download notes, voice-cloning consent note).
- [ ] 9.2 Finalize `.vscode/launch.json` with per-stage debug entries (denoise-only, full run, subtitles-only, translate+tts).
- [ ] 9.3 Ensure lint/typecheck clean (`ruff`, `pyright`/`mypy`) and smoke tests documented/runnable.
- [ ] 9.4 Confirm source media never overwritten and `runs/`/models/caches are gitignored.
