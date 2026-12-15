#!/usr/bin/env python3
"""Nova's slogan-poster renderer: branded, single-language social posters for the active app.

Reads `<campaign_dir>/posters.json`, composes every poster in every format with Pillow and
queues the set for operator approval in the dashboard (nothing is ever posted).

posters.json:
{
  "id": "MKT-POSTER-20261129-1200", "title": "...", "language": "tr", "autopilot": true,
  "pillar": "...", "formats": ["story", "feed"],
  "posters": [
    {"background": "bg_01.png", "slogan": "Akşam simidi, yarı fiyatına.",
     "subline": "Fresh surprise bags nearby", "badge": "50-70% off", "cta": "Get the app"}
  ],
  "captions": {"instagram": "...", "tiktok": "..."}, "hashtags": ["#App", "#City"]
}
`"style": "pixel"` (Iris / scout idea sets) renders the pixel-art brand concept instead: Jersey 10 font, the pixel
olive logo, flat cream surface, 2 px-style hard borders and hard shadows, with a REAL app screenshot per poster
(`"screenshot": "screens/scene_NN.png"`). Paths come from `config/marketing.json` `scout` (font, logo, appRepo).
Backgrounds are optional (text-free photos from Gemini image generation or `engine/cf_image.py`);
without one a brand gradient is used. Slogans are rendered by code, never baked into the image,
so the text is always correct, sharp and in ONE language.

Usage: poster_render.py <campaign_dir> [--no-register]
"""
import html
import json
import os
import sys
import time

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(ENGINE_DIR)
PREVIEWS_DIR = os.path.join(PROJECT_ROOT, "collaboration", "media", "previews")

FORMATS = {"story": (1080, 1920), "feed": (1080, 1350), "square": (1080, 1080)}
# Instagram/TikTok UI safe zones as fractions of height: (top, bottom).
SAFE = {"story": (0.12, 0.20), "feed": (0.06, 0.07), "square": (0.06, 0.07)}

BRAND = {
    "primary": (74, 124, 63),      # #4A7C3F
    "primary_dark": (38, 66, 33),
    "light": (122, 173, 94),       # #7AAD5E
    "gold": (200, 169, 81),        # #C8A951
    "surface": (245, 245, 240),    # #F5F5F0
    "ink": (24, 36, 22),
}
FONT_CANDIDATES = [
    "/System/Library/Fonts/SFNSRounded.ttf",
    "/System/Library/Fonts/Supplemental/Arial Rounded Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]


def utc_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def font(size, weight="Heavy"):
    for path in FONT_CANDIDATES:
        if not os.path.exists(path):
            continue
        try:
            f = ImageFont.truetype(path, size)
            try:
                f.set_variation_by_name(weight)
            except Exception:
                pass
            return f
        except Exception:
            continue
    return ImageFont.load_default()


def cover(img, size):
    w, h = size
    scale = max(w / img.width, h / img.height)
    img = img.resize((int(img.width * scale + 0.5), int(img.height * scale + 0.5)), Image.LANCZOS)
    left, top = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((left, top, left + w, top + h))


def brand_background(size, seed=0):
    w, h = size
    base = Image.new("RGB", size, BRAND["primary"])
    grad = Image.linear_gradient("L").resize(size)
    base = Image.composite(Image.new("RGB", size, BRAND["primary_dark"]), base, grad)
    deco = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(deco)
    # Playful oversized "olives" (Bump-style chunky shapes) in brand tints.
    spots = [(0.85, 0.18, 0.32, BRAND["light"]), (0.08, 0.42, 0.22, BRAND["gold"]), (0.70, 0.62, 0.18, BRAND["light"])]
    for i, (cx, cy, r, col) in enumerate(spots):
        cx = (cx + 0.07 * ((seed + i) % 3 - 1)) * w
        rr = r * w
        d.ellipse([cx - rr, cy * h - rr * 1.25, cx + rr, cy * h + rr * 1.25], fill=col + (70,))
    deco = deco.filter(ImageFilter.GaussianBlur(6))
    return Image.alpha_composite(base.convert("RGBA"), deco).convert("RGB")


def scrim(size, start_frac, max_alpha=215):
    """Dark green gradient from start_frac of the height to the bottom for text legibility."""
    w, h = size
    mask = Image.new("L", (1, h), 0)
    s = int(h * start_frac)
    for y in range(s, h):
        t = (y - s) / max(1, h - s)
        mask.putpixel((0, y), int(max_alpha * min(1.0, t * 1.6)))
    mask = mask.resize(size)
    return Image.composite(Image.new("RGB", size, (14, 28, 12)), Image.new("RGB", size, (0, 0, 0)), mask), mask


def wrap(draw, text, fnt, max_w):
    words, lines, cur = text.split(), [], ""
    for wd in words:
        trial = (cur + " " + wd).strip()
        if draw.textlength(trial, font=fnt) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines


def fit_text(draw, text, max_w, start, minimum, max_lines, weight="Heavy"):
    size = start
    while size >= minimum:
        f = font(size, weight)
        lines = wrap(draw, text, f, max_w)
        if len(lines) <= max_lines and all(draw.textlength(l, font=f) <= max_w for l in lines):
            return f, lines
        size -= 4
    f = font(minimum, weight)
    return f, wrap(draw, text, f, max_w)[:max_lines]


def pill(draw, xy, text, fnt, fill, ink, pad=(34, 18)):
    x, y = xy
    tw = draw.textlength(text, font=fnt)
    asc, desc = fnt.getmetrics()
    h = asc + desc + pad[1] * 2
    w = tw + pad[0] * 2
    draw.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=fill)
    draw.text((x + pad[0], y + pad[1]), text, font=fnt, fill=ink)
    return w, h


def wordmark(draw, x, y, size, app_name):
    r = size // 2
    draw.ellipse([x, y, x + size, y + int(size * 1.15)], fill=BRAND["gold"])
    draw.ellipse([x + r * 0.55, y + r * 0.35, x + r * 0.95, y + r * 0.8], fill=(255, 255, 255, 180))
    f = font(int(size * 0.95), "Black")
    draw.text((x + size + 18, y - size * 0.12), app_name, font=f, fill=(255, 255, 255))


def render_poster(spec, fmt, cdir, idx, app_name):
    size = FORMATS[fmt]
    w, h = size
    top_safe, bottom_safe = SAFE[fmt]
    bg_path = spec.get("background")
    if bg_path and not os.path.isabs(bg_path):
        bg_path = os.path.join(cdir, bg_path)
    if bg_path and os.path.exists(bg_path):
        img = cover(Image.open(bg_path).convert("RGB"), size)
        photo = True
    else:
        img = brand_background(size, seed=idx)
        photo = False
    if photo:
        dark, mask = scrim(size, 0.38 if fmt == "story" else 0.30)
        img = Image.composite(dark, img, mask)
    canvas = img.convert("RGBA")
    draw = ImageDraw.Draw(canvas)
    margin = int(w * 0.075)
    max_w = w - 2 * margin

    wordmark(draw, margin, int(h * top_safe) + 6, int(w * 0.065), app_name)

    # Text block, laid out bottom-up from the bottom safe line.
    big = 118 if fmt == "story" else 100
    slogan_f, slogan_lines = fit_text(draw, spec.get("slogan", "").strip(), max_w, big, 64, 3)
    sub_f, sub_lines = fit_text(draw, spec.get("subline", "").strip(), max_w, 46, 32, 2, "Semibold")
    cta_f = font(42, "Heavy")
    badge_f = font(36, "Heavy")
    asc, desc = slogan_f.getmetrics()
    line_h = int((asc + desc) * 0.98)
    s_asc, s_desc = sub_f.getmetrics()
    sub_h = int((s_asc + s_desc) * 1.15)
    cta_h = sum(cta_f.getmetrics()) + 36 if spec.get("cta") else 0
    badge_h = sum(badge_f.getmetrics()) + 28 if spec.get("badge") else 0
    gap = 34
    block = (badge_h + gap if badge_h else 0) + line_h * len(slogan_lines) + (gap // 2 + sub_h * len(sub_lines) if sub_lines else 0) + (gap + cta_h if cta_h else 0)
    y = int(h * (1 - bottom_safe)) - block
    y = max(y, int(h * top_safe) + int(w * 0.065) * 2 + 40)

    if badge_h:
        pill(draw, (margin, y), spec["badge"], badge_f, BRAND["gold"], BRAND["ink"], pad=(28, 14))
        y += badge_h + gap
    for line in slogan_lines:
        draw.text((margin + 3, y + 4), line, font=slogan_f, fill=(0, 0, 0, 90))
        draw.text((margin, y), line, font=slogan_f, fill=(255, 255, 255))
        y += line_h
    if sub_lines:
        y += gap // 2
        for line in sub_lines:
            draw.text((margin, y), line, font=sub_f, fill=(236, 242, 230))
            y += sub_h
    if cta_h:
        y += gap
        pill(draw, (margin, y), spec["cta"], cta_f, BRAND["surface"], BRAND["primary_dark"])

    out = os.path.join(cdir, f"poster_{idx:02d}_{fmt}.png")
    canvas.convert("RGB").save(out, "PNG", optimize=True)
    return os.path.basename(out)


def write_gallery(cdir, data, files):
    title = html.escape(data.get("title", data.get("id", "Posters")))
    cards = "\n".join(
        f'<figure><img src="{html.escape(f)}" alt="{html.escape(alt)}" loading="lazy"><figcaption>{html.escape(f)}</figcaption></figure>'
        for f, alt in files)
    caps = data.get("captions", {}) or {}
    cap_html = "".join(f"<p><b>{html.escape(k)}</b>: {html.escape(v)}</p>" for k, v in caps.items())
    tags = html.escape(" ".join(data.get("hashtags", []) or []))
    doc = f"""<!doctype html><html lang="{html.escape(data.get('language', 'tr'))}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>body{{margin:0;background:#10180f;color:#eef3ea;font:15px -apple-system,system-ui,sans-serif;padding:16px}}
h1{{font-size:18px;margin:0 0 4px}}.meta{{opacity:.7;margin-bottom:14px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:14px}}
figure{{margin:0;background:#1b2719;border-radius:18px;overflow:hidden}}img{{width:100%;display:block}}
figcaption{{padding:8px 12px;font-size:12px;opacity:.7}}.caps{{margin-top:16px;line-height:1.5}}</style></head>
<body><h1>{title}</h1><div class="meta">{html.escape(data.get('pillar', ''))} · {len(files)} poster(s) · awaiting operator approval</div>
<div class="grid">{cards}</div><div class="caps">{cap_html}<p>{tags}</p></div></body></html>"""
    with open(os.path.join(cdir, "index.html"), "w", encoding="utf-8") as f:
        f.write(doc)


def register_in_pipeline(cdir, data, files):
    sys.path.insert(0, ENGINE_DIR)
    import media_factory
    cid = data.get("id") or os.path.basename(cdir)
    rel = os.path.relpath(cdir, PREVIEWS_DIR)
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    items = [i for i in pipeline.get("items", []) if i.get("id") != cid]
    caps = data.get("captions", {}) or {}
    item = {
        "id": cid,
        "kind": "posters",
        "title": data.get("title", cid),
        "brief": data.get("pillar", ""),
        "platform": "multi",
        "platforms": list(caps.keys()) or ["instagram", "tiktok"],
        "aspectRatio": "/".join(sorted({FORMATS_LABEL.get(f.split('_')[-1].split('.')[0], '') for f, _ in files} - {''})),
        "tier": "POSTER",
        "status": "AWAITING_APPROVAL",
        "engineUsed": ("Iris real-app screens + pixel poster render" if data.get("style") == "pixel" else "Nova copy + Pillow poster render")
                      + (" + Cloudflare flux backgrounds" if data.get("cloudflare") else ""),
        "costUsd": 0.0,
        "posterCount": len(files),
        "qa": {"hook_score": int(data.get("hook_score", 8) or 8), "passed": True},
        "caption": {"caption": caps.get("instagram") or next(iter(caps.values()), ""), "hashtags": data.get("hashtags", []),
                    "hashtags_str": " ".join(data.get("hashtags", []) or [])},
        "previewUrl": f"/preview/media/{rel}/index.html",
        "thumbUrl": f"/preview/media/{rel}/{files[0][0]}" if files else "",
        "videoUrl": "",
        "createdAt": utc_iso(),
        "source": "scout" if str(cid).startswith("SCOUT-") else ("nova-autopilot" if data.get("autopilot") else "nova"),
    }
    pipeline["items"] = ([item] + items)[:40]
    pipeline["updatedAt"] = utc_iso()
    media_factory._atomic_write(os.path.join(PROJECT_ROOT, "collaboration", "media", "pipeline.json"), pipeline)
    return item


FORMATS_LABEL = {"story": "9:16", "feed": "4:5", "square": "1:1"}


def app_name_from_config():
    try:
        with open(os.path.join(PROJECT_ROOT, "config", "marketing.json"), "r", encoding="utf-8") as f:
            return json.load(f).get("appName", "app")
    except Exception:
        return "app"


# ── pixel style (flat pixel-art brand concept) ─────────────
PIXEL = {
    "cream": (244, 241, 232),    # #F4F1E8
    "card": (236, 231, 218),     # #ECE7DA
    "ink": (26, 26, 26),         # #1A1A1A
    "olive": (74, 124, 63),      # #4A7C3F
    "olive_dark": (47, 82, 39),  # #2F5227
    "gold": (200, 169, 81),      # #C8A951
    "pepper": (215, 38, 61),     # #D7263D
}
PIXEL_UNIT = 6  # one "pixel" of the 2 px border / 4 px corner grammar at 1080 px wide


def pixel_assets():
    try:
        with open(os.path.join(PROJECT_ROOT, "config", "marketing.json"), "r", encoding="utf-8") as f:
            sc = json.load(f).get("scout", {}) or {}
    except Exception:
        sc = {}
    repo = sc.get("appRepo", "")

    def _p(key, default):
        v = sc.get(key, default)
        return v if os.path.isabs(v) else os.path.join(repo, v)
    return _p("font", "frontend/assets/fonts/brand.ttf"), _p("logo", "brand/logo.png")


def pixel_font(size, path):
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return font(size)


def pixel_box(draw, box, fill, border=PIXEL["ink"], shadow=True, u=PIXEL_UNIT):
    """Flat box with a hard (unblurred) shadow, thick ink border and stepped 'pixel' corners."""
    x0, y0, x1, y1 = [int(v) for v in box]
    if shadow:
        draw.rectangle([x0 + u, y0 + u, x1 + u, y1 + u], fill=PIXEL["ink"])
    draw.rectangle([x0, y0, x1, y1], fill=border)
    draw.rectangle([x0 + u, y0 + u, x1 - u, y1 - u], fill=fill)
    # knock out the corner pixels so corners read as 4 px pixel-rounded (the shadow keeps its own stepped corners)
    bg = PIXEL["cream"]
    for cx, cy in ((x0, y0), (x1 - u + 1, y0), (x0, y1 - u + 1)):
        draw.rectangle([cx, cy, cx + u - 1, cy + u - 1], fill=bg)
    draw.rectangle([x1 - u + 1, y1 - u + 1, x1, y1], fill=PIXEL["ink"] if shadow else bg)
    if shadow:
        for cx, cy in ((x1 + 1, y0 + u), (x0 + u, y1 + 1), (x1 + 1, y1 + 1)):
            draw.rectangle([cx, cy, cx + u - 1, cy + u - 1], fill=bg)


def fit_pixel_text(draw, text, max_w, start, minimum, max_lines, fpath):
    size = start
    while size >= minimum:
        f = pixel_font(size, fpath)
        lines = wrap(draw, text, f, max_w)
        if len(lines) <= max_lines and all(draw.textlength(l, font=f) <= max_w for l in lines):
            return f, lines
        size -= 6
    f = pixel_font(minimum, fpath)
    return f, wrap(draw, text, f, max_w)[:max_lines]


def render_pixel_poster(spec, fmt, cdir, idx, app_name):
    size = FORMATS[fmt]
    w, h = size
    top_safe, bottom_safe = SAFE[fmt]
    fpath, logo_path = pixel_assets()
    canvas = Image.new("RGB", size, PIXEL["cream"])
    draw = ImageDraw.Draw(canvas)
    u = PIXEL_UNIT
    margin = int(w * 0.075)
    max_w = w - 2 * margin

    # Header: pixel olive logo (nearest-neighbour scaling keeps the sprite crisp) + wordmark.
    y = int(h * top_safe)
    logo_h = int(w * 0.11)
    if os.path.exists(logo_path):
        logo = Image.open(logo_path).convert("RGBA")
        bbox = logo.getbbox()
        if bbox:
            logo = logo.crop(bbox)
        scale = logo_h / max(1, logo.height)
        logo = logo.resize((max(1, int(logo.width * scale)), logo_h), Image.NEAREST)
        canvas.paste(logo, (margin, y), logo)
        lx = margin + logo.width + 24
    else:
        lx = margin
    wm = pixel_font(int(logo_h * 0.95), fpath)
    draw.text((lx, y + logo_h // 2), app_name, font=wm, fill=PIXEL["olive_dark"], anchor="lm")
    y += logo_h + int(h * 0.03)

    # Copy block (bottom-up from the bottom safe line).
    slogan_f, slogan_lines = fit_pixel_text(draw, spec.get("slogan", "").strip(), max_w, 150 if fmt == "story" else 120, 72, 2, fpath)
    sub_f, sub_lines = fit_pixel_text(draw, spec.get("subline", "").strip(), max_w, 66, 44, 2, fpath)
    cta_f = pixel_font(62, fpath)
    badge_f = pixel_font(52, fpath)
    line_h = int(sum(slogan_f.getmetrics()) * 0.92)
    sub_h = int(sum(sub_f.getmetrics()) * 1.05)
    cta_h = sum(cta_f.getmetrics()) + 4 * u if spec.get("cta") else 0
    gap = 28
    text_block = line_h * len(slogan_lines) + (gap // 2 + sub_h * len(sub_lines) if sub_lines else 0) + (gap + cta_h if cta_h else 0)
    text_top = int(h * (1 - bottom_safe)) - text_block

    # Real app screen in a pixel "phone card" between header and copy.
    shot = spec.get("screenshot")
    shot_path = shot if (shot and os.path.isabs(shot)) else (os.path.join(cdir, shot) if shot else "")
    avail_h = text_top - gap * 2 - y
    if shot_path and os.path.exists(shot_path) and avail_h > 200:
        img = Image.open(shot_path).convert("RGB")
        frame_pad = 3 * u
        max_card_w = int(w * 0.62)
        scale = min((avail_h - 2 * frame_pad) / img.height, (max_card_w - 2 * frame_pad) / img.width)
        sw, sh = int(img.width * scale), int(img.height * scale)
        img = img.resize((sw, sh), Image.LANCZOS)
        cx0 = (w - (sw + 2 * frame_pad)) // 2
        pixel_box(draw, [cx0, y, cx0 + sw + 2 * frame_pad, y + sh + 2 * frame_pad], PIXEL["ink"])
        canvas.paste(img, (cx0 + frame_pad, y + frame_pad))
        if spec.get("badge"):
            bw = int(draw.textlength(spec["badge"], font=badge_f)) + 6 * u
            bh = sum(badge_f.getmetrics()) + 3 * u
            bx, by = min(w - margin - bw, cx0 + sw + 2 * frame_pad - bw // 2), y + 4 * u
            pixel_box(draw, [bx, by, bx + bw, by + bh], PIXEL["pepper"])
            draw.text((bx + 3 * u, by + bh // 2), spec["badge"], font=badge_f, fill=(255, 255, 255), anchor="lm")
    elif spec.get("badge"):
        bw = int(draw.textlength(spec["badge"], font=badge_f)) + 6 * u
        bh = sum(badge_f.getmetrics()) + 3 * u
        pixel_box(draw, [margin, y, margin + bw, y + bh], PIXEL["pepper"])
        draw.text((margin + 3 * u, y + bh // 2), spec["badge"], font=badge_f, fill=(255, 255, 255), anchor="lm")

    ty = text_top
    for line in slogan_lines:
        draw.text((margin + u, ty + u), line, font=slogan_f, fill=PIXEL["gold"])  # hard offset shadow, no blur
        draw.text((margin, ty), line, font=slogan_f, fill=PIXEL["ink"])
        ty += line_h
    if sub_lines:
        ty += gap // 2
        for line in sub_lines:
            draw.text((margin, ty), line, font=sub_f, fill=PIXEL["olive_dark"])
            ty += sub_h
    if cta_h:
        ty += gap
        cw = int(draw.textlength(spec["cta"], font=cta_f)) + 8 * u
        pixel_box(draw, [margin, ty, margin + cw, ty + cta_h], PIXEL["olive"])
        draw.text((margin + 4 * u, ty + cta_h // 2), spec["cta"], font=cta_f, fill=(255, 255, 255), anchor="lm")

    out = os.path.join(cdir, f"poster_{idx:02d}_{fmt}.png")
    canvas.save(out, "PNG", optimize=True)
    return os.path.basename(out)


def render_campaign(cdir, register=True):
    cdir = os.path.abspath(cdir)
    with open(os.path.join(cdir, "posters.json"), "r", encoding="utf-8") as f:
        data = json.load(f)
    posters = data.get("posters") or []
    if not posters:
        raise SystemExit("posters.json has no posters")
    formats = [f for f in (data.get("formats") or ["story", "feed"]) if f in FORMATS]
    app_name = data.get("appName") or app_name_from_config()
    renderer = render_pixel_poster if data.get("style") == "pixel" else render_poster
    files = []
    for i, spec in enumerate(posters, 1):
        if not spec.get("slogan"):
            raise SystemExit(f"poster {i} has no slogan")
        for fmt in formats:
            files.append((renderer(spec, fmt, cdir, i, app_name), spec["slogan"]))
    write_gallery(cdir, data, files)
    item = register_in_pipeline(cdir, data, files) if register else None
    return files, item


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    files, item = render_campaign(argv[0], register="--no-register" not in argv)
    print(f"✅ Rendered {len(files)} poster(s) in {argv[0]}")
    for f, _ in files:
        print("   •", f)
    if item:
        print(f"📥 Queued for approval: {item['previewUrl']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
