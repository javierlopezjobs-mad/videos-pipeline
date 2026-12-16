# Review — Tasting Partner mobile explainer

## Creative calls
- Pivoted per feedback: subject is **Tasting Partner mobile app** (not a watch), format **1080x1920 vertical/mobile**. Source: https://jlhorizonlabs.com/tasting-partner?lang=en (screenshots copied into `assets/`).
- Story: hook ("Your tasting journal") → problem ("Tried it before? Can't remember / scattered") → proof (scan/save, rate+notes, tasting sessions) → payoff → 100% offline/value → end card with app icon.
- No voiceover/captions; **no audio** (silent). Reason: no HeyGen sign-in and no local BGM/TTS model installed on this machine; `hyperframes check` reports `film_silent`. To add audio: sign in (`npx hyperframes auth login`) then resolve/generate a bgm track via HyperFrames media tools, or place your own licensed track as `<audio>` in `index.html` and re-check.

## Measured / looked at
- Measured: `hyperframes check --json` passes (0 lint/runtime/layout errors). Remaining craft warning: `film_silent` (intentional until audio source available).
- Looked at: snapshots at 0/0.5/4/7/10/12.5/16/19/23.5s (`.hyperframes/artifacts/snapshots/`).
- Not checked: sound (none). No final render (FFmpeg/FFprobe not installed).

## Weakest shot / next improvement
- Weakest: proof labels are generic; could use exact feature copy/icons per screen.
- Next: add music/SFX, add real device status-bar safe margins if targeting a specific platform, split into sub-compositions, render after installing ffmpeg.

## Run
- Preview: `node /home/g/.agents/skills/hyperframes/scripts/plugin-cli.mjs preview --background` (from `premium-tracker-explainer/`)
- Check: `node /home/g/.agents/skills/hyperframes/scripts/plugin-cli.mjs check --json`
- Render (needs ffmpeg): `npm run render`
