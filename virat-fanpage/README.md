# Virat Kohli fan page kit

- **[STRATEGY.md](STRATEGY.md)**: the growth playbook. It covers positioning, rights, where to get batting footage, content pillars, hooks, posting cadence, the 90-day plan and the metrics to watch.
- **[LAUNCH-2-WEEKS.md](LAUNCH-2-WEEKS.md)**: scripts for the first 14 reels and 6 carousels, with a posting schedule.
- **`edits/r01…r14-*.yaml`**: footage-led edit lists for the 14 launch reels. Each clip's `find:` names the exact batting moment to get.
- **`stitch.py`**: the editor. It turns an edit list plus your clips into a finished 9:16 Reel.
- **`cards.py`**: the stat-card generator (navy / red / black / gold), used for short `card:` inserts.
- `edits/stat-only/`, `drafts/stat-only/`: the earlier stats-only versions, kept for reference.

## Setup

```bash
# needs ffmpeg + Python 3.9+
pip install pyyaml numpy pillow
```

## Workflow for a footage-led reel

1. **Collect clips.** Put each reel's clips in `assets/clips/<reel-name>/`, named as in that reel's YAML
   (e.g. `assets/clips/r01-mcg-82/six-straight.mp4`). See STRATEGY.md §2a for where footage can come from.
2. **Find the exact moment** in a long video:
   ```bash
   python stitch.py sheet match.mp4 2      # contact sheet, one timestamped thumbnail every 2s -> sheets/
   python stitch.py scenes match.mp4       # every camera cut with its timestamp
   ```
   Set `start`/`end` in the YAML (seconds within that file). Set the start about 1s before the ball is bowled.
3. **Pick the song** and save it as `assets/music/<reel-name>.mp3`. `python stitch.py beats song.mp3` shows its tempo.
   Set `music_start` to the part of the song you want (e.g. 12 seconds before the drop).
4. **Preview any time.** Missing clips render as "CLIP NEEDED" cards, so you can check the pacing before you have everything:
   ```bash
   python stitch.py render edits/r01-mcg-82.yaml
   ```
5. **Post.** The reels render *without* the song baked in (`music_in_output: false`), and every cut already sits on the
   beat. In Instagram, add the **same song** from the in-app library at the same start point. You get the
   licensed in-app audio and an edit that's cut to it.

## Editing features

| In the YAML | What it does |
|---|---|
| `slowmo: {at: 1.2, length: 0.9, speed: 0.35}` | Normal speed, then slow-motion on the shot, then normal again, all inside one clip (`at` = seconds after `start`) |
| `beat_sync: true` | Snaps every cut to the song's beat (tempo detected automatically). `beats_per_cut: 2` cuts less often |
| `fit: blur` / `fill` / `fit` | 16:9 → 9:16: video over a blurred copy of itself / full-screen crop / letterbox |
| `zoom: 1.3` | Punch in closer to the batter |
| `focus_x: 0.4` | Where to crop (0 = left, 1 = right). Use it to keep him in frame when the batter isn't centred |
| `grade: punchy` / `cinematic` / `bw` | Colour grade, for the whole reel or per clip (`bw` works well for "the bad days" sections) |
| `smooth: true` | Motion-interpolated slow-mo, for 25/30 fps sources. Much smoother, but slow to render (about 1 min per second of slow-mo) |
| `transition: {type: cut}` | Hard cuts (best on the beat). `fadewhite` gives a flash, and `fade`, `slideleft`, `zoomin` and any other ffmpeg xfade work too |
| `text:` / `credit:` | Caption / small credit line on a clip, kept clear of Instagram's UI |
| `hook:` | Opening text over the first `hook_seconds` |
| `card: {kicker, big, text, theme}` | A short generated stat card (1–1.5s) as a story beat between clips |
| `source_volume`, `music_volume`, `duck` | Audio mix. When the music is baked in, it ducks under crowd noise or commentary |
| `music_in_output: false` | Use the song only to time the cuts, then add it in-app |

Output: 1080×1920, 30 fps, H.264, AAC, -14 LUFS, plus `<name>.cover.jpg`.
