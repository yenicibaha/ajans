#!/usr/bin/env python3
"""
AJANS 9:16 Video Renderer (engine/video_render.py)

Turns a campaign folder written by Nova (Marketing Team Lead) into a real vertical MP4:

  collaboration/media/previews/campaigns/<CID>/
    storyboard.json   <- scenes, voiceover, captions (authored by Nova on Gemini)
    scene_01.png ...  <- keyframes from Gemini image generation, or app screenshots
    clip_02.mp4  ...  <- optional real app screen recordings (xcrun simctl io booted recordVideo)

Output: final.mp4 (1080x1920, 30fps, H.264/AAC), thumb.jpg, index.html player, and an
AWAITING_APPROVAL item in collaboration/media/pipeline.json for the dashboard.

storyboard.json:
{
  "id": "MKT-20261128-01", "title": "...", "voice": "Samantha",
  "scenes": [{"image": "scene_01.png" | "video": "clip_01.mp4", "duration": 3.0,
              "text": "On-screen text", "voiceover": "Spoken line"}],
  "captions": {"tiktok": "...", "instagram_reels": "...", "youtube_shorts": "..."},
  "hashtags": ["#..."], "store_whats_new": "..."
}

Usage: python3 engine/video_render.py <campaign_dir>
"""

import os
import sys
import json
import shutil
import textwrap
import subprocess
from datetime import datetime, timezone

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CAMPAIGNS_DIR = os.path.join(PROJECT_ROOT, "collaboration", "media", "previews", "campaigns")
W, H, FPS = 1080, 1920, 30
FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)


def utc_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def find_ffmpeg():
    for name in ("ffmpeg", "ffprobe"):
        if not (shutil.which(name) or os.path.exists(f"/opt/homebrew/bin/{name}")):
            return None, None
    ff = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    fp = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"
    return ff, fp


def _font():
    return next((f for f in FONT_CANDIDATES if os.path.exists(f)), None)


def _has_filter(ff, name):
    try:
        out = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20).stdout
        return f" {name} " in out
    except Exception:
        return False


def _caption_png(text, out_png, font_path):
    """Render a safe-zone caption (rounded translucent box) onto a transparent 1080x1920 PNG with Pillow."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return False
    lines = textwrap.wrap(text, width=20)[:4]
    if not lines:
        return False
    try:
        font = ImageFont.truetype(font_path, 68) if font_path else ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    spacing = 14
    boxes = [d.textbbox((0, 0), ln, font=font) for ln in lines]
    line_h = max(b[3] - b[1] for b in boxes)
    text_w = max(b[2] - b[0] for b in boxes)
    block_h = line_h * len(lines) + spacing * (len(lines) - 1)
    pad = 32
    top = int(H * 0.60)
    left = (W - text_w) // 2
    d.rounded_rectangle([left - pad, top - pad, left + text_w + pad, top + block_h + pad], radius=28, fill=(0, 0, 0, 120))
    y = top
    for ln, b in zip(lines, boxes):
        lw = b[2] - b[0]
        d.text(((W - lw) // 2 - b[0], y - b[1]), ln, font=font, fill=(255, 255, 255, 255))
        y += line_h + spacing
    img.save(out_png)
    return True


def _esc_filter_path(p):
    return p.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def _probe_duration(ffprobe, path):
    try:
        out = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        return float(out)
    except Exception:
        return 0.0


def _voiceover(text, voice, out_aiff):
    if not text or not shutil.which("say"):
        return False
    txt_path = out_aiff + ".txt"
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(text)
    cmd = ["say", "-o", out_aiff, "-f", txt_path]
    if voice:
        cmd[1:1] = ["-v", voice]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if res.returncode != 0 and voice:
        res = subprocess.run(["say", "-o", out_aiff, "-f", txt_path], capture_output=True, text=True, timeout=120)
    return res.returncode == 0 and os.path.exists(out_aiff)


def render_scene(ff, fp, cdir, idx, scene, voice, font, drawtext_ok=False):
    seg = os.path.join(cdir, f"_seg_{idx:02d}.mp4")
    vo = os.path.join(cdir, f"_vo_{idx:02d}.aiff")
    has_vo = _voiceover(scene.get("voiceover", ""), voice, vo)
    dur = max(float(scene.get("duration", 3.0) or 3.0), (_probe_duration(fp, vo) + 0.35) if has_vo else 0)
    frames = int(dur * FPS)

    image = scene.get("image")
    video = scene.get("video")
    img_path = os.path.join(cdir, image) if image else None
    vid_path = os.path.join(cdir, video) if video else None

    inputs, vf = [], ""
    if vid_path and os.path.exists(vid_path):
        inputs = ["-stream_loop", "-1", "-t", f"{dur:.2f}", "-i", vid_path]
        vf = f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},setsar=1"
    elif img_path and os.path.exists(img_path):
        inputs = ["-loop", "1", "-t", f"{dur:.2f}", "-i", img_path]
        zoom_dir = "min(zoom+0.0008,1.12)" if idx % 2 else "if(eq(on,0),1.12,max(zoom-0.0008,1.0))"
        vf = (f"[0:v]scale={int(W * 1.25)}:{int(H * 1.25)}:force_original_aspect_ratio=increase,"
              f"crop={int(W * 1.25)}:{int(H * 1.25)},"
              f"zoompan=z='{zoom_dir}':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS},setsar=1")
    else:
        inputs = ["-f", "lavfi", "-t", f"{dur:.2f}", "-i", f"gradients=s={W}x{H}:c0=0x0f172a:c1=0x1e3a8a:speed=0.02:r={FPS}"]
        vf = "[0:v]setsar=1"

    # Captions sit around 60-78% height: clear of the top 12% and bottom 20% platform UI safe zones.
    text = (scene.get("text") or "").strip()
    next_in = 1
    cap_png = os.path.join(cdir, f"_cap_{idx:02d}.png")
    if text and _caption_png(text, cap_png, font):
        inputs += ["-loop", "1", "-t", f"{dur:.2f}", "-i", cap_png]
        vf += f"[base];[base][{next_in}:v]overlay=0:0:format=auto"
        next_in += 1
    elif text and not drawtext_ok:
        print(f"⚠️  Scene {idx}: caption skipped (Pillow unavailable and ffmpeg lacks drawtext): {text[:40]}")
    elif text and font and drawtext_ok:
        wrapped = "\n".join(textwrap.wrap(text, width=20)[:4])
        tfile = os.path.join(cdir, f"_txt_{idx:02d}.txt")
        with open(tfile, "w", encoding="utf-8") as f:
            f.write(wrapped)
        vf += (f",drawtext=fontfile='{_esc_filter_path(font)}':textfile='{_esc_filter_path(tfile)}':"
               "fontcolor=white:fontsize=68:line_spacing=12:box=1:boxcolor=black@0.45:boxborderw=30:"
               "x=(w-text_w)/2:y=h*0.60")
    vf += ",format=yuv420p[v]"

    if has_vo:
        inputs += ["-i", vo]
    else:
        inputs += ["-f", "lavfi", "-t", f"{dur:.2f}", "-i", "anullsrc=r=44100:cl=stereo"]
    # Pad voiceover with silence so every scene lasts its full duration (never cut at the audio end).
    vf += f";[{next_in}:a]aresample=44100,aformat=channel_layouts=stereo,apad[a]"

    cmd = [ff, "-y", "-v", "error"] + inputs + [
        "-filter_complex", vf, "-map", "[v]", "-map", "[a]",
        "-t", f"{dur:.2f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2", seg,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if res.returncode != 0:
        raise RuntimeError(f"scene {idx} failed: {res.stderr.strip()[-400:]}")
    return seg, dur


def _write_player(cdir, sb, has_video):
    caps = sb.get("captions", {}) or {}
    tags = " ".join(sb.get("hashtags", []) or [])
    cap_html = "".join(
        f"<h3>{k.replace('_', ' ').title()}</h3><p>{_html(v)}</p>" for k, v in caps.items()
    )
    media = ('<video src="final.mp4" poster="thumb.jpg" controls playsinline loop></video>' if has_video
             else '<div class="ph">Video not rendered yet — install ffmpeg (<code>brew install ffmpeg</code>) and re-run '
                  '<code>python3 engine/video_render.py</code>.</div>')
    html = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_html(sb.get('title', sb.get('id', 'Campaign')))}</title>
<style>body{{margin:0;background:#0b0d12;color:#e2e8f0;font:14px -apple-system,Inter,sans-serif;display:flex;gap:24px;padding:16px;flex-wrap:wrap}}
video,.ph{{width:min(360px,100%);aspect-ratio:9/16;border-radius:16px;background:#111827}}.ph{{display:flex;align-items:center;justify-content:center;padding:24px;box-sizing:border-box;text-align:center}}
.side{{flex:1;min-width:260px;max-width:560px}}h1{{font-size:18px}}h3{{font-size:12px;text-transform:uppercase;color:#94a3b8;margin:16px 0 4px}}p{{white-space:pre-wrap;margin:0}}</style></head>
<body>{media}<div class="side"><h1>{_html(sb.get('title', ''))}</h1>{cap_html}<h3>Hashtags</h3><p>{_html(tags)}</p>
<h3>App Store "What's New"</h3><p>{_html(sb.get('store_whats_new', ''))}</p></div></body></html>"""
    with open(os.path.join(cdir, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)


def _html(t):
    return str(t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def register_in_pipeline(cdir, sb, status, duration):
    sys.path.insert(0, os.path.dirname(__file__))
    import media_factory
    cid = sb.get("id") or os.path.basename(cdir)
    rel = os.path.relpath(cdir, os.path.join(PROJECT_ROOT, "collaboration", "media", "previews"))
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    items = [i for i in pipeline.get("items", []) if i.get("id") != cid]
    caps = sb.get("captions", {}) or {}
    item = {
        "id": cid,
        "title": sb.get("title", cid),
        "brief": sb.get("brief", ""),
        "platform": "multi",
        "platforms": list(caps.keys()) or ["tiktok", "instagram_reels", "youtube_shorts"],
        "aspectRatio": "9:16",
        "tier": "GEMINI",
        "status": status,
        "engineUsed": "Gemini (agy) storyboard + keyframes, FFmpeg render, macOS voiceover",
        "costUsd": 0.0,
        "durationSec": round(duration, 1),
        "qa": {"hook_score": int(sb.get("hook_score", 8) or 8), "passed": True},
        "caption": {"caption": caps.get("tiktok") or next(iter(caps.values()), ""), "hashtags": sb.get("hashtags", []),
                    "hashtags_str": " ".join(sb.get("hashtags", []) or [])},
        "previewUrl": f"/preview/media/{rel}/index.html",
        "videoUrl": f"/preview/media/{rel}/final.mp4" if status != "AWAITING_RENDER" else "",
        "createdAt": utc_iso(),
        "source": "nova-autopilot" if sb.get("autopilot") else "nova",
    }
    pipeline["items"] = ([item] + items)[:40]
    pipeline["updatedAt"] = utc_iso()
    media_factory._atomic_write(os.path.join(PROJECT_ROOT, "collaboration", "media", "pipeline.json"), pipeline)
    return item


def render_campaign(cdir):
    cdir = os.path.abspath(cdir)
    sb_path = os.path.join(cdir, "storyboard.json")
    with open(sb_path, "r", encoding="utf-8") as f:
        sb = json.load(f)
    scenes = sb.get("scenes") or []
    if not scenes:
        raise ValueError("storyboard.json has no scenes")

    ff, fp = find_ffmpeg()
    if not ff:
        _write_player(cdir, sb, has_video=False)
        item = register_in_pipeline(cdir, sb, "AWAITING_RENDER", 0)
        return {"ok": False, "error": "ffmpeg not installed (brew install ffmpeg)", "item": item}

    font = _font()
    drawtext_ok = _has_filter(ff, "drawtext")
    segs, total = [], 0.0
    for i, sc in enumerate(scenes, 1):
        seg, dur = render_scene(ff, fp, cdir, i, sc, sb.get("voice"), font, drawtext_ok)
        segs.append(seg)
        total += dur

    list_path = os.path.join(cdir, "_concat.txt")
    with open(list_path, "w", encoding="utf-8") as f:
        for s in segs:
            f.write(f"file '{s}'\n")
    final = os.path.join(cdir, "final.mp4")
    res = subprocess.run([ff, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", list_path, "-c", "copy",
                          "-movflags", "+faststart", final], capture_output=True, text=True, timeout=600)
    if res.returncode != 0:
        raise RuntimeError(f"concat failed: {res.stderr.strip()[-400:]}")
    subprocess.run([ff, "-y", "-v", "error", "-ss", "0.6", "-i", final, "-frames:v", "1", "-q:v", "3",
                    os.path.join(cdir, "thumb.jpg")], capture_output=True, timeout=60)
    for p in os.listdir(cdir):
        if p.startswith("_"):
            try:
                os.remove(os.path.join(cdir, p))
            except OSError:
                pass

    _write_player(cdir, sb, has_video=True)
    item = register_in_pipeline(cdir, sb, "AWAITING_APPROVAL", total)
    return {"ok": True, "video": final, "durationSec": round(total, 1), "item": item}


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    target = argv[1]
    if not os.path.isabs(target) and not os.path.isdir(target):
        target = os.path.join(CAMPAIGNS_DIR, target)
    try:
        out = render_campaign(target)
    except Exception as e:
        print(f"❌ Render failed: {e}")
        return 1
    if out["ok"]:
        print(f"✅ Rendered {out['video']} ({out['durationSec']}s) -> queued AWAITING_APPROVAL")
        return 0
    print(f"⚠️  {out['error']}. Storyboard queued as AWAITING_RENDER.")
    return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv))
