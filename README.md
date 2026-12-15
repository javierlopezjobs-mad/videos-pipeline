# videos-pipeline

Local, free Python pipeline to clean up talking-head/source videos: denoise speech, cut dead air, optionally change/replace voice (RVC or TTS), translate narration, add subtitles, and mix background music.

## Status
OpenSpec proposal/design in `openspec/changes/video-cleanup-pipeline/`. Implementation follows `tasks.md` (stage by stage, each with E2E verification).

## Planned pipeline (config-driven, plugin stages)
`ingest → denoise → transcribe → cut → voice → translate → subtitles → mix → render`

- **denoise**: DeepFilterNet (default) / `noisereduce` / ffmpeg `afftdn`
- **cut**: silence/VAD + reviewable `cuts.json` (non-destructive)
- **voice**: `keep` (default) | `rvc` timbre conversion | `tts` (Kokoro/Piper, re-narration)
- **translate**: Argos Translate / NLLB-200 (offline) for target-language TTS/subs
- **subtitles**: SRT/VTT, soft-mux or burn-in
- **mix/render**: BGM sidechain ducking + loudnorm MP4

## Requirements
- Python 3.11+
- `ffmpeg` / `ffprobe` on PATH

## Setup (once implemented)
```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Usage (planned)
```bash
# full run
video-pipeline run -c config.yaml

# stage-by-stage (implement/test incrementally)
video-pipeline run -c config.yaml --only ingest,denoise
video-pipeline run -c config.yaml --only ingest,denoise,transcribe,cut
video-pipeline run --from subtitles -c config.yaml
video-pipeline list-stages
```

## Config
See `openspec/changes/video-cleanup-pipeline/design.md` for the full config schema and per-stage options.

## Notes
- Runs fully local/free; model weights download on first use and are cached (not committed).
- Voice cloning/conversion requires a rights-cleared, user-supplied voice/model and consent.
- Source media is never overwritten; intermediates live under `runs/`.
