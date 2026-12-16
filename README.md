# videos-pipeline

Local video cleanup pipeline (OpenSpec proposal in progress) plus HyperFrames video projects.

## HyperFrames: Tasting Partner explainer

Vertical mobile promo video for [Tasting Partner](https://jlhorizonlabs.com/tasting-partner?lang=en).

- Project: `premium-tracker-explainer/` (1080x1920, 24s, 30fps)
- Source assets: `premium-tracker-explainer/assets/` (screenshots from the Tasting Partner page)

### Commands

```bash
# preview (from premium-tracker-explainer/)
node /home/g/.agents/skills/hyperframes/scripts/plugin-cli.mjs preview --background

# check
node /home/g/.agents/skills/hyperframes/scripts/plugin-cli.mjs check --json

# render (requires FFmpeg/FFprobe)
sudo apt-get update && sudo apt-get install -y ffmpeg
cd premium-tracker-explainer && npm run render
```

### Audio

The current cut is silent. There is no audio because no HeyGen sign-in/local BGM model was available during generation (`hyperframes check` reports `film_silent`).
To add music/SFX: sign in with `npx hyperframes auth login`, resolve/generate a track with HyperFrames media tools, or place a licensed audio file and reference it as `<audio>` in `premium-tracker-explainer/index.html`.

## Python pipeline

See `openspec/` for the video-cleanup pipeline proposal/specs. Dev commands (when populated):

```bash
uv run pytest -q
uv run ruff check .
uv run mypy .
```
