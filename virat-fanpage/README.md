# Virat Kohli fan page kit

- **[STRATEGY.md](STRATEGY.md)**: the growth playbook. It covers positioning, copyright rules, content pillars, hooks, posting cadence, the 90-day plan and the metrics to watch.
- **`stitch.py`**: turns a short YAML edit list into a finished 9:16 Reel.
- **[LAUNCH-2-WEEKS.md](LAUNCH-2-WEEKS.md)**: scripts for the first 14 reels and 6 carousels, with a posting schedule.
- **`edits/r01…r14-*.yaml`**: ready-to-render edit lists for the 14 launch reels. Fact-check notes are at the bottom of each file.
- **`drafts/`**: first-draft renders of all 14 reels (stat cards only, silent; add trending audio in-app).
- **`cards.py`**: the stat-card generator (navy / red / black / gold themes), used by `card:` clips.
- **`edits/example.yaml`**: a template edit list.

## Setup

```bash
# needs ffmpeg + Python 3.9+
pip install pyyaml
```

## Make a reel

1. Put your clips in `assets/clips/`, graphics in `assets/stat-cards/` and music in `assets/music/`.
   Use only footage you have the right to use (see STRATEGY.md §2).
2. Find the moments you want:
   ```bash
   python stitch.py probe  assets/clips/match.mp4         # duration, size
   python stitch.py scenes assets/clips/match.mp4 0.35    # lists every camera cut with timestamps
   ```
3. Copy `edits/example.yaml`, then fill in `start`/`end`, the captions and the hook.
4. Render:
   ```bash
   python stitch.py render edits/my-reel.yaml
   ```
   You get `out/<name>.mp4` (1080×1920, 30 fps, H.264, AAC, -14 LUFS) and `out/<name>.cover.jpg`.

## What the script does for you

| Feature | How |
|---|---|
| 16:9 → 9:16 | `fit: blur` places the video over a blurred copy of itself. `fill` centre-crops it. `fit` letterboxes it |
| Slow-mo / speed-up | `speed: 0.5` (audio pitch is kept) |
| Generated stat cards | `card: {kicker: "IPL 2016", big: "973", text: "Runs in one season", theme: red}` plus `duration:` |
| Photos / stat cards | Any `.png/.jpg` with `duration:`. With `fit: fill` it gets a slow push-in |
| Captions | `text:` per clip. Long lines wrap automatically, and quotes and colons are safe to use |
| Hook | `hook:` shows over the first `hook_seconds` |
| Watermark | `handle:` shows small near the top and on the end card |
| Credit line | `credit:` per clip |
| Transitions | `cut`, or any ffmpeg `xfade` name (`fade`, `slideleft`, `wipeup`, …) |
| Music | Loops to length, ducks under commentary/crowd and fades out at the end |
| Loudness | Normalised to -14 LUFS so the reel isn't quieter than the next one in the feed |
| Safe zones | Text stays clear of the areas Instagram's UI covers (top ~220 px, bottom ~420 px) |

Tip: in-app trending audio often outperforms a baked-in track. In that case, render with
`music:` removed and `source_volume: 0.3`, then add the sound in Instagram (or the Edits app) before posting.
