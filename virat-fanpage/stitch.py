#!/usr/bin/env python3
"""Stitch clips into an Instagram-ready 9:16 Reel from a YAML edit list.

Usage:
    python stitch.py render edits/example.yaml          # build the reel
    python stitch.py scenes path/to/video.mp4 [0.35]    # list scene cuts to find moments
    python stitch.py probe path/to/video.mp4            # duration / size / audio

Works only on local files you supply. Use footage you shot, licensed, or have
permission to use (see STRATEGY.md, section 2).

Output spec: 1080x1920, 30 fps, H.264 High, yuv420p, AAC 48 kHz, -14 LUFS.
"""
import json, shutil, subprocess, sys, tempfile, textwrap
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

W, H, FPS = 1080, 1920, 30
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/inter/Inter-ExtraBold.otf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"ffmpeg failed:\n{' '.join(map(str, cmd))}\n\n{r.stderr[-3000:]}")
    return r


def probe(path):
    r = run(["ffprobe", "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,width,height", "-of", "json", str(path)])
    j = json.loads(r.stdout)
    v = next((s for s in j["streams"] if s["codec_type"] == "video"), {})
    return {
        "duration": float(j["format"].get("duration", 0) or 0),
        "width": v.get("width"), "height": v.get("height"),
        "has_audio": any(s["codec_type"] == "audio" for s in j["streams"]),
    }


def ff_path(p):
    """Escape a path for use inside an ffmpeg filter argument."""
    return str(p).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


_ALIGN = None


def center_flag():
    """ffmpeg >= 6.1 can centre each line of multi-line text; older builds left-align."""
    global _ALIGN
    if _ALIGN is None:
        h = subprocess.run(["ffmpeg", "-hide_banner", "-h", "filter=drawtext"],
                           capture_output=True, text=True).stdout
        _ALIGN = ":text_align=C" if "text_align" in h else ""
    return _ALIGN


def text_filter(text, tmp, font, size, y, box=True, color="white", enable=None):
    """drawtext reading from a file, so quotes/colons in captions need no escaping."""
    # wrap to ~88% of frame width (Inter/DejaVu bold average glyph is ~0.56 em)
    cols = max(8, int(W * 0.88 / (size * 0.56)))
    text = "\n".join(textwrap.fill(line, cols) for line in str(text).split("\n"))
    tf = Path(tempfile.mkstemp(suffix=".txt", dir=tmp)[1])
    tf.write_text(text, encoding="utf-8")
    f = (f"drawtext=fontfile='{ff_path(font)}':textfile='{ff_path(tf)}':"
         f"fontsize={size}:fontcolor={color}:x=(w-text_w)/2:y={y}:line_spacing=10"
         f"{center_flag()}")
    f += ":box=1:boxcolor=black@0.55:boxborderw=22" if box else ":borderw=4:bordercolor=black@0.8"
    if enable:
        f += f":enable='{enable}'"
    return f


def fit_filter(mode):
    if mode == "fill":   # crop to fill the frame (centre crop)
        return f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    if mode == "fit":    # letterbox on black
        return (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
                f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black")
    # blur: sharp video centred over a blurred, zoomed copy of itself (best for 16:9 TV footage)
    return (f"split[fa][fb];[fa]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
            f"boxblur=30:3,eq=brightness=-0.08[bg];"
            f"[fb]scale={W}:-2:force_original_aspect_ratio=decrease,"
            f"scale='min({W},iw)':-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2")


def render_segment(i, clip, cfg, tmp, font):
    """Normalise one clip/image into a 1080x1920/30fps segment with stereo audio."""
    if "card" in clip:  # generated stat card, see cards.py
        from cards import render_card
        c = clip["card"]
        src = render_card(tmp / f"card{i:03d}.png", c.get("big"), c.get("text"), c.get("kicker"),
                          c.get("theme", cfg.get("theme", "navy")))
        clip = {"fit": "fill", **clip}
    else:
        src = Path(clip["src"])
    if not src.is_absolute():
        src = (cfg["_base"] / src).resolve()
    if not src.exists():
        sys.exit(f"clip {i}: file not found: {src}")
    out = tmp / f"seg{i:03d}.mp4"
    speed = float(clip.get("speed", 1.0))
    mode = clip.get("fit", cfg.get("fit", "blur"))
    is_img = src.suffix.lower() in IMAGE_EXT

    if is_img:
        dur = float(clip.get("duration", 3.0))
        frames = int(dur * FPS)
        inputs = ["-loop", "1", "-t", f"{dur}", "-i", str(src),
                  "-f", "lavfi", "-t", f"{dur}", "-i", "anullsrc=r=48000:cl=stereo"]
        # slow push-in so stills don't feel static
        vf = (f"scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2},"
              f"zoompan=z='min(zoom+0.0007,1.08)':d={frames}:s={W}x{H}:fps={FPS}"
              if mode == "fill" else fit_filter(mode))
        a_in, src_dur = "1:a", dur
    else:
        info = probe(src)
        start = float(clip.get("start", 0))
        end = float(clip.get("end", info["duration"]))
        src_dur = end - start
        dur = src_dur / speed
        inputs = ["-ss", f"{start}", "-t", f"{src_dur}", "-i", str(src)]
        if not info["has_audio"]:
            inputs += ["-f", "lavfi", "-t", f"{src_dur}", "-i", "anullsrc=r=48000:cl=stereo"]
            a_in = "1:a"
        else:
            a_in = "0:a"
        vf = fit_filter(mode)
        if speed != 1.0:
            vf += f",setpts=PTS/{speed}"

    vf += f",fps={FPS},format=yuv420p,setsar=1"
    if clip.get("text"):
        vf += "," + text_filter(clip["text"], tmp, font, cfg.get("caption_size", 58),
                                cfg.get("caption_y", "h*0.68"))
    if clip.get("credit"):
        vf += "," + text_filter(clip["credit"], tmp, font, 30, "h*0.765", box=False,
                                color="white@0.85")

    vol = float(clip.get("volume", 1.0))
    af = f"aresample=48000,aformat=channel_layouts=stereo,volume={vol}"
    if speed != 1.0 and not is_img:
        s, chain = speed, []
        while s > 2.0:
            chain.append("atempo=2.0"); s /= 2.0
        while s < 0.5:
            chain.append("atempo=0.5"); s /= 0.5
        chain.append(f"atempo={s:.4f}")
        af += "," + ",".join(chain)
    af += f",apad,atrim=0:{dur:.3f}"

    fc = f"[0:v]{vf}[v];[{a_in}]{af}[a]"
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", fc,
         "-map", "[v]", "-map", "[a]", "-t", f"{dur:.3f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
         "-c:a", "pcm_s16le", "-f", "mov", str(out.with_suffix(".mov"))])
    return out.with_suffix(".mov"), dur


def end_card(cfg, tmp, font):
    ec = cfg["end_card"]
    dur = float(ec.get("duration", 2.0))
    out = tmp / "endcard.mov"
    vf = text_filter(ec.get("text", "Follow for more"), tmp, font, 74, "(h-text_h)/2-60", box=False)
    if cfg.get("handle"):
        vf += "," + text_filter(cfg["handle"], tmp, font, 52, "(h/2)+70", box=False,
                                color="0xF5C518")
    run(["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-t", f"{dur}", "-i", f"color=c={ec.get('color', '0x0B1B3F')}:s={W}x{H}:r={FPS}",
         "-f", "lavfi", "-t", f"{dur}", "-i", "anullsrc=r=48000:cl=stereo",
         "-filter_complex", f"[0:v]{vf},format=yuv420p,setsar=1[v]",
         "-map", "[v]", "-map", "1:a", "-t", f"{dur}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-c:a", "pcm_s16le", str(out)])
    return out, dur


def join(segments, cfg, tmp):
    """Chain segments with xfade/acrossfade (or hard cuts when transition is 'cut')."""
    tr = cfg.get("transition", {}) or {}
    kind = tr.get("type", "cut")
    td = float(tr.get("duration", 0.25))
    out = tmp / "joined.mov"
    inputs = sum((["-i", str(p)] for p, _ in segments), [])
    n = len(segments)

    if kind == "cut" or n == 1:
        fc = "".join(f"[{i}:v][{i}:a]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]"
        total = sum(d for _, d in segments)
    else:
        fc, v_prev, a_prev, t = [], "0:v", "0:a", segments[0][1]
        for i in range(1, n):
            vo, ao = f"v{i}", f"a{i}"
            fc.append(f"[{v_prev}][{i}:v]xfade=transition={kind}:duration={td}:offset={t - td:.3f}[{vo}]")
            fc.append(f"[{a_prev}][{i}:a]acrossfade=d={td}[{ao}]")
            v_prev, a_prev = vo, ao
            t += segments[i][1] - td
        fc = ";".join(fc).replace(f"[v{n-1}]", "[v]").replace(f"[a{n-1}]", "[a]")
        total = t
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", fc,
         "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "16", "-c:a", "pcm_s16le", str(out)])
    return out, total


def finish(joined, total, cfg, tmp, font, out_path):
    """Hook text, watermark, music bed with ducking, loudness normalisation, final encode."""
    vf = ["[0:v]null"]
    hook = cfg.get("hook")
    if hook:
        hs = float(cfg.get("hook_seconds", 2.5))
        vf.append(text_filter(hook, tmp, font, cfg.get("hook_size", 70), "h*0.17",
                              enable=f"lt(t,{hs})"))
    if cfg.get("handle"):
        vf.append(text_filter(cfg["handle"], tmp, font, 34, "h*0.125", box=False,
                              color="white@0.75"))
    fc = [",".join(vf) + "[v]"]

    inputs = ["-i", str(joined)]
    src_vol = float(cfg.get("source_volume", 1.0))
    if cfg.get("music"):
        m = Path(cfg["music"])
        m = m if m.is_absolute() else (cfg["_base"] / m).resolve()
        inputs += ["-stream_loop", "-1", "-i", str(m)]
        mv = float(cfg.get("music_volume", 0.5))
        fc.append(f"[0:a]volume={src_vol},asplit[s1][s2]")
        fc.append(f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume={mv},"
                  f"atrim=0:{total:.3f},afade=t=out:st={max(0, total - 1.0):.3f}:d=1[m]")
        if cfg.get("duck", True):   # music dips whenever commentary/crowd is loud
            fc.append("[m][s1]sidechaincompress=threshold=0.05:ratio=8:attack=20:release=300[md]")
        else:
            fc.append("[s1]anullsink;[m]anull[md]")
        fc.append("[s2][md]amix=inputs=2:duration=first:normalize=0[mix]")
        a_label = "mix"
    else:
        fc.append(f"[0:a]volume={src_vol}[mix]")
        a_label = "mix"
    fc.append(f"[{a_label}]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(fc),
         "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-profile:v", "high", "-preset", "slow", "-crf", "18",
         "-maxrate", "12M", "-bufsize", "24M", "-pix_fmt", "yuv420p", "-r", str(FPS),
         "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
         str(out_path)])


def cover(out_path, cfg):
    t = float(cfg.get("cover_at", 0.5))
    jpg = out_path.with_suffix(".cover.jpg")
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t}", "-i", str(out_path),
         "-frames:v", "1", "-q:v", "2", str(jpg)])
    return jpg


def cmd_render(cfg_path):
    cfg_path = Path(cfg_path).resolve()
    cfg = yaml.safe_load(cfg_path.read_text())
    cfg["_base"] = cfg_path.parent
    font = cfg.get("font") or next((f for f in FONT_CANDIDATES if Path(f).exists()), None)
    if not font:
        sys.exit("No font found; set `font:` in the YAML to a .ttf/.otf path.")
    out_path = Path(cfg.get("output", "out/reel.mp4"))
    if not out_path.is_absolute():
        out_path = (cfg["_base"] / out_path).resolve()

    tmp = Path(tempfile.mkdtemp(prefix="reel_"))
    try:
        segs = []
        for i, clip in enumerate(cfg["clips"]):
            segs.append(render_segment(i, clip, cfg, tmp, font))
            print(f"  segment {i + 1}/{len(cfg['clips'])}: {segs[-1][1]:.2f}s")
        if cfg.get("end_card"):
            segs.append(end_card(cfg, tmp, font))
        joined, total = join(segs, cfg, tmp)
        finish(joined, total, cfg, tmp, font, out_path)
        jpg = cover(out_path, cfg)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"done: {out_path}  ({total:.1f}s)\ncover: {jpg}")
    if total > 90:
        print("note: over 90s. Reels up to 3 min are allowed, but 15-45s edits get rewatched more.")


def cmd_scenes(video, thresh="0.35"):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", video, "-vf",
                        f"select='gt(scene,{thresh})',showinfo", "-f", "null", "-"],
                       capture_output=True, text=True)
    times = [float(l.split("pts_time:")[1].split()[0])
             for l in r.stderr.splitlines() if "pts_time:" in l]
    prev = 0.0
    for t in times + [probe(video)["duration"]]:
        print(f"{prev:8.2f} -> {t:8.2f}   ({t - prev:5.2f}s)")
        prev = t


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in {"render", "scenes", "probe"}:
        sys.exit(__doc__)
    if sys.argv[1] == "render":
        cmd_render(sys.argv[2])
    elif sys.argv[1] == "scenes":
        cmd_scenes(*sys.argv[2:4])
    else:
        print(json.dumps(probe(sys.argv[2]), indent=2))
