#!/usr/bin/env python3
"""Stitch clips into an Instagram-ready 9:16 Reel from a YAML edit list.

Usage:
    python stitch.py render edits/example.yaml          # build the reel
    python stitch.py scenes path/to/video.mp4 [0.35]    # list scene cuts to find moments
    python stitch.py probe path/to/video.mp4            # duration / size / audio
    python stitch.py sheet path/to/video.mp4 [2]        # thumbnail grid every N s, to spot shots fast
    python stitch.py beats path/to/song.mp3             # tempo + beat times of a track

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


GRADES = {
    "none": "",
    "punchy": "eq=contrast=1.12:saturation=1.3:gamma=0.97,unsharp=5:5:0.5",
    "cinematic": ("eq=contrast=1.08:saturation=0.95,"
                  "colorbalance=rs=-0.05:bs=0.06:rh=0.06:bh=-0.05,vignette=PI/5"),
    "bw": "hue=s=0,eq=contrast=1.25",
}


def fit_filter(mode, fx=0.5, fy=0.5, zoom=1.0):
    """fx/fy (0-1) choose where to crop, e.g. fx 0.4 keeps a batter left of centre in frame.
    zoom > 1 punches in (1.3 = 30% closer)."""
    zw, zh = int(W * zoom), int(H * zoom)
    if mode == "fill":   # crop to fill the frame
        return (f"scale={zw}:{zh}:force_original_aspect_ratio=increase,"
                f"crop={W}:{H}:(iw-ow)*{fx}:(ih-oh)*{fy}")
    if mode == "fit":    # letterbox on black
        return (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
                f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black")
    # blur: sharp video centred over a blurred, zoomed copy of itself (best for 16:9 TV footage)
    return (f"split[fa][fb];[fa]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
            f"boxblur=30:3,eq=brightness=-0.08[bg];"
            f"[fb]scale={zw}:-2,crop='min(iw,{W})':ih:(iw-ow)*{fx}:0[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2")


def atempo_chain(speed):
    s, chain = speed, []
    while s > 2.0:
        chain.append("atempo=2.0"); s /= 2.0
    while s < 0.5:
        chain.append("atempo=0.5"); s /= 0.5
    chain.append(f"atempo={s:.4f}")
    return ",".join(chain)


def video_parts(clip, src_len):
    """Split a clip into [src_start, src_end, speed] parts so `slowmo:` windows can sit
    inside a clip (normal -> slow on the shot -> normal)."""
    start = float(clip.get("start", 0))
    end = min(float(clip.get("end", src_len)), src_len)
    base = float(clip.get("speed", 1.0))
    wins = clip.get("slowmo") or []
    wins = [wins] if isinstance(wins, dict) else wins
    parts, cur = [], start
    for w in sorted(wins, key=lambda w: float(w["at"])):
        a = max(cur, start + float(w["at"]))
        b = min(end, a + float(w.get("length", 1.0)))
        if a > cur:
            parts.append([cur, a, base])
        if b > a:
            parts.append([a, b, float(w.get("speed", 0.4))])
        cur = max(cur, b)
    if end > cur + 1e-3:
        parts.append([cur, end, base])
    return parts


def parts_dur(parts):
    return sum((b - a) / sp for a, b, sp in parts)


def resolve(cfg, p):
    p = Path(p)
    return p if p.is_absolute() else (cfg["_base"] / p).resolve()


def plan_clips(cfg):
    """Work out what each clip is and how long it will run, before rendering."""
    plans = []
    for i, clip in enumerate(cfg["clips"]):
        if "card" in clip:
            plans.append({"kind": "card", "dur": float(clip.get("duration", 2.5))})
            continue
        src = resolve(cfg, clip["src"])
        if not src.exists():
            guess = parts_dur(video_parts(clip, float(clip["end"]))) if "end" in clip \
                else float(clip.get("duration", 2.5))
            print(f"  ! clip {i + 1}: MISSING {src.name}; rendering a placeholder")
            plans.append({"kind": "missing", "dur": guess, "src": src})
        elif src.suffix.lower() in IMAGE_EXT:
            plans.append({"kind": "image", "dur": float(clip.get("duration", 3.0)), "src": src})
        else:
            info = probe(src)
            parts = video_parts(clip, info["duration"])
            plans.append({"kind": "video", "src": src, "info": info, "parts": parts,
                          "dur": parts_dur(parts)})
    return plans


def set_dur(p, new):
    if p["kind"] != "video":
        p["dur"] = new
        return
    a, b, sp = p["parts"][-1]   # stretch/shrink the tail of the clip
    p["parts"][-1][1] = min(p["info"]["duration"], max(a + 0.05, b + (new - p["dur"]) * sp))
    p["dur"] = parts_dur(p["parts"])


def detect_beats(path, offset=0.0):
    """Tempo + beat grid from spectral-flux onsets (numpy only)."""
    import numpy as np
    sr, hop, n = 22050, 512, 2048
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{offset}", "-i", str(path), "-ac", "1",
                          "-ar", str(sr), "-f", "f32le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.float32)
    if len(x) < n * 8:
        return [], 0.0
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::hop] * np.hanning(n)
    mag = np.log1p(10 * np.abs(np.fft.rfft(frames, axis=1)))
    d = np.maximum(0, np.diff(mag, axis=0))
    low = d[:, : int(250 * n / sr)].sum(axis=1)   # kick + bass carry the beat in most edit music
    full = d.sum(axis=1)
    if full.std() < 1e-6:
        return [], 0.0                             # silent track
    flux = 0.35 * full / full.std() + (0.65 * low / low.std() if low.std() > 1e-6 else 0)
    flux = np.maximum(0, flux - np.convolve(flux, np.ones(16) / 16, "same"))
    fr = sr / hop
    ac = np.correlate(flux, flux, "full")[len(flux) - 1:]
    lags = np.arange(len(ac))
    acf = lambda l: np.interp(l, lags, ac, right=0)
    # score each tempo on a fine grid; a true beat also lines up at 2x and 4x its period
    bpms = np.arange(70, 175, 0.25)
    l = 60 * fr / bpms
    prior = np.exp(-0.5 * (np.log2(bpms / 120) / 0.9) ** 2)   # mild preference for ~120 BPM
    score = (acf(l) + 0.5 * acf(2 * l) + 0.25 * acf(4 * l)) * prior
    lag = 60 * fr / bpms[int(np.argmax(score))]
    # refine: fractional period + phase that best fit the onsets over the whole track
    idx = np.arange(len(flux))
    best = (-1.0, lag, 0.0)
    for per in np.arange(lag * 0.99, lag * 1.01, 0.01):
        for ph in np.arange(0, per, 0.25):
            pos = np.arange(ph, len(flux) - 1, per)
            val = np.interp(pos, idx, flux).sum() / len(pos)
            if val > best[0]:
                best = (val, per, ph)
    _, per, ph = best
    t0 = ph / fr + n / sr   # flux frame k = window starting at (k+1)*hop; onset at its far edge
    t0 -= (60 / (60 * fr / per)) * np.floor(t0 / (per / fr))
    return list(np.arange(t0, len(x) / sr, per / fr)), 60 * fr / per


def beat_snap(plans, beats, td, min_len=0.6):
    """Nudge every cut onto the nearest beat (trimming/extending each clip's tail)."""
    t = 0.0
    for p in plans:
        cut = t + p["dur"] - td / 2
        options = [b for b in beats if b >= t + min_len]
        if options:
            b = min(options, key=lambda b: abs(b - cut))
            set_dur(p, b - t + td / 2)
        t += p["dur"] - td


def render_segment(i, clip, plan, cfg, tmp, font):
    """Normalise one clip/image/card into a 1080x1920/30fps segment with stereo audio."""
    kind, dur = plan["kind"], plan["dur"]
    out = tmp / f"seg{i:03d}.mov"
    mode = clip.get("fit", cfg.get("fit", "blur"))
    fx, fy = float(clip.get("focus_x", 0.5)), float(clip.get("focus_y", 0.5))
    zoom = float(clip.get("zoom", cfg.get("zoom", 1.0)))
    grade = GRADES.get(clip.get("grade", cfg.get("grade", "none")), "")

    if kind in ("card", "missing"):
        from cards import render_card
        if kind == "card":
            c = clip["card"]
            src = render_card(tmp / f"card{i:03d}.png", c.get("big"), c.get("text"), c.get("kicker"),
                              c.get("theme", cfg.get("theme", "navy")))
        else:
            src = render_card(tmp / f"card{i:03d}.png", None,
                              clip.get("find") or plan["src"].name, "Clip needed", "black")
        kind, mode, grade = "image", "fill", ""
    else:
        src = plan["src"]

    if kind == "image":
        frames = int(dur * FPS)
        inputs = ["-loop", "1", "-t", f"{dur}", "-i", str(src),
                  "-f", "lavfi", "-t", f"{dur}", "-i", "anullsrc=r=48000:cl=stereo"]
        # slow push-in so stills don't feel static
        vf = (f"[0:v]scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2},"
              f"zoompan=z='min(zoom+0.0007,1.08)':d={frames}:s={W}x{H}:fps={FPS}"
              if mode == "fill" else f"[0:v]{fit_filter(mode, fx, fy, zoom)}")
        af = "[1:a]aresample=48000"
    else:
        parts = plan["parts"]
        s0, s1 = parts[0][0], parts[-1][1]
        inputs = ["-ss", f"{s0}", "-t", f"{s1 - s0}", "-i", str(src)]
        a_in = "0:a"
        if not plan["info"]["has_audio"]:
            inputs += ["-f", "lavfi", "-t", f"{s1 - s0}", "-i", "anullsrc=r=48000:cl=stereo"]
            a_in = "1:a"
        k = len(parts)
        smooth = clip.get("smooth", cfg.get("smooth", False))
        v = [f"[0:v]split={k}" + "".join(f"[vs{j}]" for j in range(k))]
        a = [f"[{a_in}]aresample=48000,aformat=channel_layouts=stereo,asplit={k}"
             + "".join(f"[as{j}]" for j in range(k))]
        for j, (pa, pb, sp) in enumerate(parts):
            ra, rb = pa - s0, pb - s0
            interp = (f",minterpolate=fps={FPS / sp:.3f}:mi_mode=mci:mc_mode=aobmc:vsbmc=1"
                      if smooth and sp < 1 else "")
            v.append(f"[vs{j}]trim=start={ra:.3f}:end={rb:.3f},setpts=PTS-STARTPTS{interp},"
                     f"setpts=PTS/{sp}[vp{j}]")
            tempo = "" if sp == 1 else "," + atempo_chain(sp)
            a.append(f"[as{j}]atrim={ra:.3f}:{rb:.3f},asetpts=PTS-STARTPTS{tempo}[ap{j}]")
        v.append("".join(f"[vp{j}]" for j in range(k)) + f"concat=n={k}:v=1:a=0[vc]")
        a.append("".join(f"[ap{j}]" for j in range(k)) + f"concat=n={k}:v=0:a=1[ac]")
        vf = ";".join(v) + f";[vc]{fit_filter(mode, fx, fy, zoom)}"
        af = ";".join(a) + ";[ac]anull"

    if grade:
        vf += "," + grade
    vf += f",fps={FPS},format=yuv420p,setsar=1"
    if clip.get("text"):
        vf += "," + text_filter(clip["text"], tmp, font, cfg.get("caption_size", 58),
                                cfg.get("caption_y", "h*0.68"))
    if clip.get("credit"):
        vf += "," + text_filter(clip["credit"], tmp, font, 30, "h*0.765", box=False,
                                color="white@0.85")
    vol = float(clip.get("volume", 1.0))
    af += f",aformat=channel_layouts=stereo,volume={vol},apad,atrim=0:{dur:.3f}"

    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", f"{vf}[v];{af}[a]",
         "-map", "[v]", "-map", "[a]", "-t", f"{dur:.3f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
         "-c:a", "pcm_s16le", "-f", "mov", str(out)])
    return out, dur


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
    if cfg.get("music") and cfg.get("music_in_output", True):
        m = resolve(cfg, cfg["music"])
        inputs += ["-ss", f"{float(cfg.get('music_start', 0))}", "-stream_loop", "-1", "-i", str(m)]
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

    plans = plan_clips(cfg)
    if cfg.get("beat_sync") and cfg.get("music"):
        beats, bpm = detect_beats(resolve(cfg, cfg["music"]), float(cfg.get("music_start", 0)))
        tr = cfg.get("transition") or {}
        td = 0.0 if tr.get("type", "cut") == "cut" else float(tr.get("duration", 0.25))
        every = int(cfg.get("beats_per_cut", 1))   # 2 = only cut on every other beat
        if beats:
            beat_snap(plans, beats[::every], td)
            print(f"  beat sync: {bpm:.0f} BPM, cuts snapped to the beat")
        else:
            print("  ! beat sync skipped: no beat found in the music track")

    tmp = Path(tempfile.mkdtemp(prefix="reel_"))
    try:
        segs = []
        for i, clip in enumerate(cfg["clips"]):
            segs.append(render_segment(i, clip, plans[i], cfg, tmp, font))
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


def cmd_sheet(video, every="2"):
    """Contact sheets: one thumbnail every N seconds with its timestamp, 5x6 per page."""
    font = next((f for f in FONT_CANDIDATES if Path(f).exists()), None)
    stamp = (f",drawtext=fontfile='{ff_path(font)}':text='%{{pts\\:hms}}':x=8:y=8:fontsize=26:"
             f"fontcolor=white:box=1:boxcolor=black@0.6") if font else ""
    out = Path("sheets"); out.mkdir(exist_ok=True)
    pattern = out / f"{Path(video).stem}_%02d.jpg"
    run(["ffmpeg", "-y", "-v", "error", "-i", video, "-vf",
         f"fps=1/{every},scale=384:-2{stamp},tile=5x6:padding=4:color=black",
         "-q:v", "3", str(pattern)])
    print(f"sheets written to {out}/  (one tile every {every}s; read the timestamp, set start/end)")


def cmd_beats(song, start="0"):
    beats, bpm = detect_beats(song, float(start))
    print(f"tempo ~{bpm:.1f} BPM; beat every {60 / bpm:.3f}s" if bpm else "no beat found (silent or very short track)")
    print("first beats:", ", ".join(f"{b:.2f}" for b in beats[:16]))


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in {"render", "scenes", "probe", "sheet", "beats"}:
        sys.exit(__doc__)
    if sys.argv[1] == "render":
        cmd_render(sys.argv[2])
    elif sys.argv[1] == "scenes":
        cmd_scenes(*sys.argv[2:4])
    elif sys.argv[1] == "sheet":
        cmd_sheet(*sys.argv[2:4])
    elif sys.argv[1] == "beats":
        cmd_beats(*sys.argv[2:4])
    else:
        print(json.dumps(probe(sys.argv[2]), indent=2))
