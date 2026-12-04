"""Stat-card renderer used by stitch.py (`card:` clips). Also runnable on its own:

    python cards.py out.png --big 973 --kicker "IPL 2016" --text "Runs in one season" --theme red
"""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

THEMES = {  # top colour, bottom colour, accent, body text
    "navy":  ((16, 36, 84),  (5, 12, 32),  (245, 197, 24), (255, 255, 255)),
    "red":   ((150, 16, 22), (30, 4, 6),   (245, 197, 24), (255, 255, 255)),
    "black": ((28, 28, 32),  (0, 0, 0),    (245, 197, 24), (255, 255, 255)),
    "gold":  ((250, 214, 70), (196, 140, 10), (20, 20, 24), (20, 20, 24)),
}
FONT_DIRS = ["/usr/share/fonts/opentype/inter", "/Library/Fonts", "C:/Windows/Fonts"]
FALLBACK = {"Black": "DejaVuSans-Bold.ttf", "Bold": "DejaVuSans-Bold.ttf", "SemiBold": "DejaVuSans.ttf"}


def font(weight, size):
    for d in FONT_DIRS:
        p = Path(d) / f"Inter-{weight}.otf"
        if p.exists():
            return ImageFont.truetype(str(p), size)
    p = Path("/usr/share/fonts/truetype/dejavu") / FALLBACK[weight]
    return ImageFont.truetype(str(p), size) if p.exists() else ImageFont.load_default(size)


def wrap(draw, text, fnt, max_w):
    lines = []
    for para in str(text).split("\n"):
        cur = ""
        for word in para.split():
            trial = f"{cur} {word}".strip()
            if draw.textlength(trial, font=fnt) <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    return lines


def render_card(path, big=None, text=None, kicker=None, theme="navy", w=1080, h=1920):
    top, bot, accent, body = THEMES.get(theme, THEMES["navy"])
    img = Image.new("RGB", (w, h))
    px = ImageDraw.Draw(img)
    for y in range(h):  # vertical gradient
        t = y / (h - 1)
        px.line([(0, y), (w, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bot)))
    # soft glow behind the content
    glow = Image.new("L", (w, h), 0)
    ImageDraw.Draw(glow).ellipse([w * 0.1, h * 0.33, w * 0.9, h * 0.68], fill=70)
    img = Image.composite(Image.new("RGB", (w, h), accent), img, glow.filter(ImageFilter.GaussianBlur(160)))
    d = ImageDraw.Draw(img)
    margin, max_w = 90, w - 180

    blocks = []  # (lines, font, colour, gap_after)
    if kicker:
        f = font("Bold", 44)
        blocks.append(([str(kicker).upper()], f, accent, 34))
    if big:
        size = 300
        while size > 80:
            f = font("Black", size)
            if all(d.textlength(l, font=f) <= max_w for l in wrap(d, big, f, 10**6)):
                break
            size -= 10
        blocks.append((wrap(d, big, f, max_w), f, accent if theme != "gold" else body, 40))
    if text:
        f = font("Bold", 68 if not big else 60)
        blocks.append((wrap(d, text, f, max_w), f, body, 0))

    def line_h(f):
        a, b = f.getmetrics()
        return int((a + b) * 1.08)

    total = sum(len(ls) * line_h(f) + gap for ls, f, _, gap in blocks)
    y = int(h * 0.52 - total / 2)  # centred a little low: clear of the hook and Instagram's top UI
    for i, (ls, f, col, gap) in enumerate(blocks):
        for l in ls:
            lw = d.textlength(l, font=f)
            d.text(((w - lw) / 2, y), l, font=f, fill=col)
            y += line_h(f)
        if kicker and i == 0:  # short accent rule under the kicker
            d.rectangle([w / 2 - 50, y + 6, w / 2 + 50, y + 12], fill=accent)
        y += gap
    img.save(path)
    return path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--big"); ap.add_argument("--text"); ap.add_argument("--kicker")
    ap.add_argument("--theme", default="navy", choices=THEMES)
    a = ap.parse_args()
    render_card(a.out, a.big, a.text, a.kicker, a.theme)
