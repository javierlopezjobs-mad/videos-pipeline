# videos-pipeline

Local, free Python pipeline to clean up talking-head/source videos: denoise speech, cut dead air, optionally change/replace voice (RVC or TTS), translate narration, add subtitles, and mix background music.

## Status

Implemented so far: **stage 0 (bootstrap), stage 1 (ingest), stage 2 (denoise), stage 3 (transcribe), stage 4 (cut), stage 5 (voice: keep/TTS/RVC), stage 6 (translate: Argos/NLLB), stage 7 (subtitles: soft/burn)**. Later stages (mix, render) are designed in `openspec/changes/video-cleanup-pipeline/` but not runnable yet. `steps` in `config.yaml` lists `ingest`, `denoise`, `transcribe`, `cut`, `translate`, `voice`, and `subtitles`; `translate` is disabled by default and can be enabled before `voice`.

Implementation follows `tasks.md` stage by stage, with an E2E check after each stage.

## Requirements

- Python 3.11+
- `ffmpeg` / `ffprobe` on PATH, **or** the `static-ffmpeg` dev dependency (installed by `.[dev]`), which downloads static binaries once on first use.
- No GPU required; transcription uses faster-whisper on CPU by default. The model weights (e.g. `tiny`) download once on first use and are cached locally.
- `av<19` is pinned because released faster-whisper is incompatible with PyAV 19's removed `metadata_errors` argument.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

Optional denoise backends:

```bash
# noisereduce (numpy/scipy) backend
python -m pip install -e ".[denoise]"

# DeepFilterNet CLI (model weights download on first use and are cached)
python -m pip install deepfilternet

# transcription only (faster-whisper + compatible PyAV)
python -m pip install -e ".[transcribe]"

# Kokoro TTS engine (model weights download from Hugging Face on first use)
# On CPU-only machines, install the smaller CPU torch wheel first:
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install -e ".[tts]"
# Spanish/French/Hindi/Italian/Portuguese voices also need espeak-ng:
sudo apt install espeak-ng   # e.g. Ubuntu/Debian

# Piper TTS engine (install the CLI/binary separately, e.g. pip install piper-tts)
export PIPER_BIN=/path/to/piper

# Argos translation backend (language packs download on first use)
python -m pip install -e ".[translate]"

# NLLB translation backend instead of Argos
python -m pip install -e ".[nllb]"
```

`.[dev]` already includes the transcription dependency.
To use a system ffmpeg instead of the static fallback:

```bash
sudo apt install ffmpeg          # e.g. Ubuntu/Debian
# or point the pipeline at existing binaries:
export FFMPEG_BIN=/path/to/ffmpeg
export FFPROBE_BIN=/path/to/ffprobe
```

## Usage

The sample `config.yaml` processes `videoSharingTasting.mp4` into `runs/demo/`:

```bash
# all implemented stages (cached stages are skipped on re-run)
video-pipeline run -c config.yaml

# stage 1 only, with a different input
video-pipeline run -c config.yaml --only ingest --input videoSharingTasting.mp4

# stage 2 from cached ingest artifacts
video-pipeline run -c config.yaml --only denoise

# stage 3 from cached denoise artifacts
video-pipeline run -c config.yaml --only transcribe

# stage 4 from cached artifacts; edit the plan and force re-apply
video-pipeline run -c config.yaml --only cut
$EDITOR runs/demo/04_cut/cuts.json
video-pipeline run -c config.yaml --only cut --force

# stage 5 from cached cut artifacts; edit transcript first for TTS re-narration
video-pipeline run -c config.yaml --only voice --force

# stage 6: enable `translate` before `voice`, then run
video-pipeline run -c config.yaml --only transcribe,translate,voice --force

# stage 7: soft subtitles (mov_text) or burn-in
video-pipeline run -c config.yaml --only subtitles --force

# re-run regardless of cache / preview resolved stages and commands
video-pipeline run -c config.yaml --force
video-pipeline run -c config.yaml --dry-run

# inspect what is available / what a run produced
video-pipeline list-stages
video-pipeline show --workdir runs/demo

# play the preview from the latest executed stage
ffplay runs/demo/output.mp4
```

`python -m video_pipeline ...` works as well. Source media is never modified; every artifact lives under `runs/<run-id>/` (or `workdir` from config). `context.json` records status, timing, artifact paths, warnings and hashes so unchanged stages can be skipped.

## Stage artifacts

| Stage | Directory | Files |
| --- | --- | --- |
| ingest | `01_ingest/` | `audio.wav` (48 kHz WAV), `video.mp4` (working copy, no audio), `probe.json`, `output.mp4` (playable preview) |
| denoise | `02_denoise/` | `audio_denoised.wav`, `output.mp4` (playable preview with denoised audio), plus the ffmpeg/CLI log in `logs/` |
| transcribe | `03_transcribe/` | `transcript.json` (segments/words/timestamps/confidence), `transcript.srt`, `transcript.vtt`, `output.mp4` (preview) |
| cut | `04_cut/` | `cuts.json` (editable keep/remove ranges with reasons), `audio_cut.wav`, `video_cut.mp4`, `output.mp4` (preview) |
| translate (optional) | position-dependent, e.g. `05_translate/` | `transcript_translated.json/.srt/.vtt`, `translate_report.json`, `output.mp4` (preview) |
| voice | position-dependent, e.g. `06_voice/` | `voice.wav`, `voice_report.json` (mode/drift/review), `output.mp4` (preview with new voice) |
| subtitles | position-dependent, e.g. `07_subtitles/` | `subs.srt`, `subs.vtt`, `video_subtitled.mp4` (soft subtitle track or burned-in), `output.mp4` (preview) |

After **every** stage the runner also updates `runs/demo/output.mp4` with the latest playable preview (current best video + current best audio). Per-stage `NN_stage/output.mp4` files are kept so you can compare steps; the runner copies the stage just executed to the latest path, including on cached re-runs. `context.json` records both as the `preview` and `latest_preview` artifacts. A final `out/cleaned.mp4` is still reserved for the render stage (not implemented yet).

## Denoise options

```yaml
denoise:
  backend: afftdn      # deepfilternet | noisereduce | afftdn
  strength: 0.75       # 0.0–1.0
```

- `deepfilternet` (default in code when no backend is configured): DeepFilterNet3 via the `deepFilter` CLI; `strength` maps to the CLI attenuation limit in dB. Requires `pip install deepfilternet`; model weights download on first use.
- `noisereduce`: in-process spectral gating; `strength` is `prop_decrease`. Requires `pip install -e ".[denoise]"`.
- `afftdn`: ffmpeg-only fallback; `strength` maps to the `afftdn=nr=<dB>` noise-reduction amount.

The sample config uses `afftdn` so it works with just ffmpeg. Change `backend` to compare quality. A missing dependency fails with a clear install hint rather than silently falling back.

## Transcribe options

```yaml
transcribe:
  model: tiny             # faster-whisper model id or local path (tiny, base, small, ...)
  language: auto          # auto detects; set es/en/etc. to skip detection
  beam_size: 5
  word_timestamps: true
```

Transcription reads `audio_denoised.wav`, so background talkers can end up in the transcript. If the final voice will be replaced by TTS later, denoise only needs to be good enough to keep the transcript clean; perfect noise removal is unnecessary for the final mix. If you keep the original voice, denoise quality matters much more.

## Cut options

```yaml
cut:
  noise_db: -30           # ffmpeg silencedetect threshold (denoised audio has a raised noise floor)
  min_silence: 0.5        # minimum silent run to consider removable
  padding: 0.15           # seconds of silence kept around speech boundaries
  min_keep: 0.4           # shorter kept spans are absorbed into removals
  rebuild_plan: false     # true regenerates cuts.json instead of reusing edits
  filler_patterns: []     # optional regexes, e.g. ["\\b(um|uh|eh)\\b"]
  filler_padding: 0.05    # extra seconds around matched filler words
  trim_silent_tail: true  # remove video after the last transcript speech segment
  tail_padding: 0.3       # seconds kept after that last spoken word
  fade_out: 0.3           # A/V fade over the final seconds
```

`cut` runs ffmpeg `silencedetect` on `audio_denoised.wav`, builds an editable `cuts.json`, then trims/concatenates video and audio in lockstep into `video_cut.mp4` and `audio_cut.wav`. The default `-30 dB` threshold is much more effective than `-38 dB` on denoised audio, which has a raised noise floor. `trim_silent_tail` also removes the tail after the last transcript speech segment, which handles a frozen/held final frame after the speaker finishes; `fade_out` softens the final held frame so the cut does not look abruptly stopped. Set `fade_out: 0` to disable it. `filler_patterns` are matched against transcript words (or whole segments when no word timestamps exist) from stage 3. The plan is reused on later runs; after editing it, use `--only cut --force` to re-apply it. Changing cut settings regenerates the plan automatically; `rebuild_plan: true` forces regeneration with unchanged settings. The original media is never overwritten.

## Translate options

```yaml
steps: [ingest, denoise, transcribe, translate, cut, voice]
translate:
  enabled: true
  backend: nllb         # argos | nllb
  source_language: auto # auto uses transcript language
  target_language: en
  source_artifact: transcript
voice:
  mode: tts
  transcript_artifact: transcript_translated
```

`translate` rewrites only segment/word text and preserves original timings; timings stay aligned with the cut plan and TTS slots. `backend: nllb` uses `facebook/nllb-200-distilled-600M` by default, downloads the model on first use, and supports `en/es/fr/de/it/pt` codes. Argos downloads language packs on first use, but the current `translate-es_en-1_9` package emits repeated `mainstream...` text, so use NLLB for Spanish→English. With `enabled: false`, the stage copies the source transcript through so downstream configs can still point at `transcript_translated` without installing a backend.

## Subtitle options

```yaml
subtitles:
  mode: soft             # soft | burn
  source_artifact: transcript  # transcript | transcript_translated
  max_line_chars: 42
  font: DejaVu Sans      # burn mode only
  font_size: 24
  margin_v: 24
```

`subtitles` writes `subs.srt` and `subs.vtt` from the selected transcript. When `cuts.json` exists, subtitle timings are remapped onto the cut timeline (same mapping as voice TTS). `mode: soft` muxes a `mov_text` subtitle stream into `video_subtitled.mp4` without re-encoding video; `mode: burn` renders captions into the video (requires ffmpeg/libass subtitle filter support).

## Voice options

```yaml
voice:
  mode: keep              # keep | tts | rvc
  transcript_artifact: transcript
  tts:
    engine: kokoro        # kokoro | piper
    voice: ef_dora        # Spanish; use af_heart/language a for American English
    language: e
    speed: 1.0
    max_tempo_shift: 0.25
    drift_tolerance: 0.15
    # piper requires:
    # piper_model: /path/to/model.onnx
    # piper_bin: piper
  rvc:
    command: []           # e.g. ["rvc", "--model", "{model}", "--input", "{input}", "--output", "{output}"]
    model_path: null
    index_path: null
    pitch: 0
    f0_method: rmvpe
```

`keep` copies `audio_cut.wav` to `voice.wav` unchanged. `tts` maps transcript segments onto the cut timeline, renders each segment with Kokoro or Piper, applies bounded `atempo` plus pad/trim to fit the slot, and writes per-segment drift/review flags to `voice_report.json`; `transcript_artifact: transcript_translated` will consume stage 6 output when configured. Excessive drift warns but does not fail the run. `rvc` runs a user-supplied command with `{input}`, `{output}`, `{model}`, `{index}`, `{pitch}`, and `{f0}` placeholders and reports timing drift. Preview selection prefers `voice.wav` automatically.

### Manual A/B check (stage 2 verification)

After `video-pipeline run -c config.yaml`, compare the playable MP4 previews or the raw WAV files:

```bash
ffplay runs/demo/01_ingest/output.mp4
ffplay runs/demo/02_denoise/output.mp4
# or just the audio:
ffplay runs/demo/01_ingest/audio.wav
ffplay runs/demo/02_denoise/audio_denoised.wav

# check what the transcriber heard
sed -n '1,40p' runs/demo/03_transcribe/transcript.srt
```

Listen for reduced background noise/hiss without obvious speech clipping or a "watery" artifacts; try `strength: 0.5` and `0.9` to compare. The original is always retained at `01_ingest/audio.wav`. With `--force` you can regenerate variants into the same paths.

## Tests and static checks

```bash
python -m pytest -q     # unit tests + E2E (skips if ffmpeg/sample or faster-whisper unavailable)
ruff check .
ruff format --check .
mypy video_pipeline
```

## Notes

- Runs fully local/free; model weights download on first use and are cached (not committed).
- Voice cloning/conversion requires a rights-cleared, user-supplied voice/model and consent.
- `runs/`, caches, models, `.env` and media outputs are gitignored.
