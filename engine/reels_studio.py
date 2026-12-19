#!/usr/bin/env python3
"""
AJANS Reels Studio v2 (engine/reels_studio.py)

End-to-end 9:16 Vertical Reels Studio powered by Remotion (`UniversalReel.tsx`),
Multi-Account AGY Pool (Orchestrator, Helium, Neon, Carbon, Claude 5.5), and FreeLLM TTS:
  1. Instant Draft (`draft`) — 0-token structured 9:16 script + storyboard ready to edit or render.
  2. Inline Script Editor (`get` / `save`) — edit scenes, durations, badges, visual theme, and CTA.
  3. Asset & Prop Stager (`stage`) — wires real app screens (`SCOUT-*`), AI scene art, FreeLLM voiceover,
     brand font, and pixel logo into `collaboration/media/remotion/public/<CID>/` + `reel_props.json`.
  4. Fast Direct Render (`fast-render` / `render-dir`) — deterministic 1080x1920 @ 30fps H.264 MP4 render
     through `UniversalReel` without spending 80K LLM tokens writing bespoke React files per video.
"""

import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(ENGINE_DIR)
PREVIEWS_DIR = os.path.join(PROJECT_ROOT, "collaboration", "media", "previews")
REMOTION_DIR = os.path.join(PROJECT_ROOT, "collaboration", "media", "remotion")
REMOTION_PUBLIC_DIR = os.path.join(REMOTION_DIR, "public")
TEMPLATE_PATH = os.path.join(ENGINE_DIR, "remotion_templates", "UniversalReel.tsx")
MARKETING_CFG = os.path.join(PROJECT_ROOT, "config", "marketing.json")

VALID_STYLES = ("pixel", "editorial", "spotlight")

if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import media_factory  # noqa: E402


def utc_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _load_marketing_cfg():
    try:
        with open(MARKETING_CFG, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _brand_assets():
    cfg = _load_marketing_cfg()
    sc = cfg.get("scout") or {}
    repo = sc.get("appRepo") or ""

    def _resolve(rel_or_abs, fallback):
        raw = sc.get(rel_or_abs) or fallback
        if os.path.isabs(raw):
            return raw
        return os.path.join(repo, raw) if repo else os.path.join(PROJECT_ROOT, raw)

    return {
        "brandName": (cfg.get("appName") or "Zeytin").upper(),
        "language": cfg.get("contentLanguage") or "tr",
        "fontPath": _resolve("font", "frontend/assets/fonts/Jersey10.ttf"),
        "logoPath": _resolve("logo", "brand/zeytin-isaret-seffaf.png"),
    }


def _pipeline_path():
    return os.path.join(PROJECT_ROOT, "collaboration", "media", "pipeline.json")


def _save_pipeline(pipeline):
    next_pipe = {**pipeline, "updatedAt": utc_iso()}
    media_factory._atomic_write(_pipeline_path(), next_pipe)
    return next_pipe


def _find_item(pipeline, item_id):
    norm = str(item_id or "").strip()
    alt = norm if norm.endswith("-VID") else f"{norm}-VID"
    for it in pipeline.get("items", []):
        if it.get("id") in (norm, alt) or it.get("campaignId") == norm:
            return it
    return None


def _resolve_campaign_dir(item_id):
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    item = _find_item(pipeline, item_id)
    if item and item.get("campaignDir"):
        return os.path.join(PREVIEWS_DIR, item["campaignDir"]), item, pipeline
    cid = item_id[:-4] if str(item_id).endswith("-VID") else str(item_id)
    cdir = os.path.join(PREVIEWS_DIR, "campaigns", cid)
    return cdir, item, pipeline


def validate_script(script):
    errs = []
    scenes = script.get("scenes") or []
    if not 3 <= len(scenes) <= 8:
        errs.append("3 ile 8 arasında sahne gerekli (need 3-8 scenes)")
    total = sum(float(s.get("duration", 0) or 0) for s in scenes)
    if not 8 <= total <= 45:
        errs.append(f"toplam süre {total:.0f}s (8-45s aralığında olmalı)")
    for i, sc in enumerate(scenes, 1):
        on_screen = str(sc.get("on_screen") or "").strip()
        visual = str(sc.get("visual") or "").strip()
        if not on_screen or not visual:
            errs.append(f"sahne {i}: ekran metni (on_screen) ve görsel tanımı (visual) zorunlu")
        if len(on_screen.split()) > 8:
            errs.append(f"sahne {i}: ekran metni en fazla 8 kelime olmalı")
    return errs, round(total, 1)


def write_script_preview_html(cdir, script, total_sec):
    """Write a rich 9:16 Reels Studio storyboard preview (`script.html`)."""
    style = script.get("style") or "pixel"
    cards = "".join(
        f"""<div class="sc">
          <div class="sc-top"><span class="idx">SAHNE {i}</span><span class="dur">{html.escape(str(s.get('duration', 3)))} sn</span></div>
          <div class="ost">{html.escape(str(s.get('on_screen', '')))}</div>
          {f'<span class="bdg">{html.escape(str(s.get("badge")))}</span>' if s.get('badge') else ''}
          {f'<div class="vo">🎙️ {html.escape(str(s.get("voiceover", "")))}</div>' if s.get('voiceover') else ''}
          <div class="vis">🎨 {html.escape(str(s.get('visual', '')))}</div>
        </div>"""
        for i, s in enumerate(script.get("scenes", []), 1)
    )
    caps = script.get("captions") or {}
    cap_txt = caps.get("instagram") or caps.get("tiktok") or ""
    tags = " ".join(script.get("hashtags") or [])
    doc = f"""<!doctype html>
<html lang="{html.escape(script.get('language', 'tr'))}">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(script.get('title', 'Reels Senaryosu'))}</title>
<style>
  *{{box-sizing:border-box}}
  body{{margin:0;padding:20px;background:#0b110d;color:#eef3ea;font:14px/1.45 -apple-system,BlinkMacSystemFont,Inter,sans-serif}}
  .wrap{{max-width:760px;margin:0 auto}}
  .head{{background:#142018;border:1px solid #2b4230;border-radius:16px;padding:16px 18px;margin-bottom:14px}}
  h1{{font-size:19px;margin:0 0 6px;color:#f4f1e8}}
  .meta{{font-size:12px;color:#a7c4aa;display:flex;flex-wrap:wrap;gap:8px}}
  .pill{{background:#1f3324;border:1px solid #3c5e43;padding:3px 9px;border-radius:99px;font-weight:700;font-size:11px;color:#d9f99d}}
  .grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px}}
  .sc{{background:#131c15;border:1px solid #27382b;border-radius:14px;padding:13px;display:flex;flex-direction:column;gap:7px}}
  .sc-top{{display:flex;justify-content:space-between;font-size:11px;font-weight:800;color:#86efac}}
  .ost{{font-size:16px;font-weight:800;color:#fff;background:#1c2a1f;padding:9px 11px;border-radius:10px;border-left:3px solid #D7263D}}
  .bdg{{align-self:flex-start;background:#D7263D;color:#fff;font-size:11px;font-weight:800;padding:2px 8px;border-radius:6px}}
  .vo{{font-size:12.5px;color:#e2e8f0}}
  .vis{{font-size:11.5px;color:#94a3b8}}
  .foot{{margin-top:14px;background:#142018;border:1px solid #2b4230;border-radius:14px;padding:14px 16px}}
</style>
</head>
<body>
  <div class="wrap">
    <div class="head">
      <h1>🎬 {html.escape(script.get('title', ''))}</h1>
      <div style="font-size:13px;color:#cbd5e1;margin-bottom:8px;">{html.escape(script.get('concept', ''))}</div>
      <div class="meta">
        <span class="pill">9:16 Dikey Reels</span>
        <span class="pill">⏱ {total_sec:.1f} sn ({len(script.get('scenes', []))} sahne)</span>
        <span class="pill">✨ Tema: {html.escape(style)}</span>
        <span class="pill">🎵 {html.escape(script.get('music_mood', 'enerjik akustik'))}</span>
      </div>
    </div>
    <div class="grid">{cards}</div>
    <div class="foot">
      <div style="font-weight:800;color:#fde68a;margin-bottom:6px;">🎯 CTA: {html.escape(script.get('cta', ''))}</div>
      {f'<div style="font-size:12.5px;color:#cbd5e1;margin-bottom:6px;">{html.escape(cap_txt)}</div>' if cap_txt else ''}
      {f'<div style="font-size:11.5px;color:#86efac;font-family:monospace;">{html.escape(tags)}</div>' if tags else ''}
    </div>
  </div>
</body></html>"""
    os.makedirs(cdir, exist_ok=True)
    with open(os.path.join(cdir, "script.html"), "w", encoding="utf-8") as f:
        f.write(doc)


def write_video_player_html(cdir, cid, script=None, duration_sec=0.0):
    """Write a rich 9:16 vertical MP4 studio review player (`video.html`) with Download & Copy Caption."""
    script = script or {}
    title = script.get("title") or cid
    caps = script.get("captions") or {}
    cap = caps.get("instagram") or caps.get("tiktok") or ""
    tags = " ".join(script.get("hashtags") or [])
    full_copy = (cap + ("\n\n" + tags if tags else "")).strip()
    doc = f"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)} — 9:16 Reels</title>
<style>
  *{{box-sizing:border-box}}
  body{{margin:0;min-height:100vh;background:#070b08;color:#f1f5f9;font:14px/1.45 -apple-system,BlinkMacSystemFont,Inter,sans-serif;display:flex;align-items:center;justify-content:center;padding:16px;gap:22px;flex-wrap:wrap}}
  .phone{{background:#000;border-radius:26px;border:3px solid #2f5227;box-shadow:0 24px 64px rgba(0,0,0,0.85);overflow:hidden;height:min(90vh,760px);aspect-ratio:9/16;display:flex}}
  video{{width:100%;height:100%;object-fit:contain;background:#000}}
  .meta{{max-width:380px;background:#111913;border:1px solid #263829;border-radius:18px;padding:18px;display:flex;flex-direction:column;gap:12px}}
  h1{{font-size:17px;margin:0;color:#f4f1e8}}
  .row{{display:flex;gap:8px;flex-wrap:wrap}}
  .btn{{background:#2f5227;color:#fff;text-decoration:none;border:1px solid #4a7c3f;padding:9px 14px;border-radius:10px;font-weight:700;font-size:12.5px;cursor:pointer}}
  .btn.acc{{background:#D7263D;border-color:#f87171}}
  pre{{white-space:pre-wrap;background:#0b100c;border:1px solid #1f2e22;border-radius:10px;padding:10px;font:12px/1.45 -apple-system,sans-serif;color:#cbd5e1;margin:0;max-height:200px;overflow:auto}}
</style>
</head>
<body>
  <div class="phone"><video src="final.mp4" poster="thumb.jpg" controls autoplay playsinline loop></video></div>
  <div class="meta">
    <div style="font-size:11px;font-weight:800;color:#86efac;text-transform:uppercase;">🎬 AJANS Reels Studio • 1080×1920 H.264{f' • {duration_sec:.1f}s' if duration_sec else ''}</div>
    <h1>{html.escape(title)}</h1>
    <div class="row">
      <a class="btn acc" href="final.mp4" download="{html.escape(cid)}.mp4">⬇ MP4 İndir</a>
      <button class="btn" onclick="navigator.clipboard.writeText(document.getElementById('cap').innerText).then(()=>this.innerText='✅ Kopyalandı')">📋 Açıklama + Hashtag Kopyala</button>
    </div>
    <pre id="cap">{html.escape(full_copy or title)}</pre>
  </div>
</body></html>"""
    with open(os.path.join(cdir, "video.html"), "w", encoding="utf-8") as f:
        f.write(doc)


def _words_limit(text, max_words=6):
    words = [w for w in re.split(r"\s+", str(text or "").strip()) if w]
    return " ".join(words[:max_words])


def create_instant_draft(brief_text, style="pixel", duration=16, language=None):
    """Create a structured 4-scene 9:16 Reels script immediately with 0 LLM tokens."""
    clean = " ".join(str(brief_text or "").split())[:500]
    if len(clean) < 3:
        return {"ok": False, "error": "Brief metni çok kısa (en az 3 karakter girin)"}
    brand = _brand_assets()
    lang = language or brand["language"] or "tr"
    theme = style if style in VALID_STYLES else "pixel"
    total_target = max(10, min(36, int(duration or 16)))
    s_dur = max(3, round(total_target / 4))

    cid = f"MKT-REEL-{time.strftime('%Y%m%d-%H%M%S')}"
    cdir = os.path.join(PREVIEWS_DIR, "campaigns", cid)
    os.makedirs(cdir, exist_ok=True)

    hook_line = _words_limit(clean, 6) or "Akşam fırınından sıcak sürpriz"
    script = {
        "id": cid,
        "title": clean[:64],
        "language": lang,
        "style": theme,
        "concept": clean,
        "music_mood": "Sıcak, tempolu akustik ritim",
        "hook_score": 9,
        "scenes": [
            {
                "duration": s_dur,
                "on_screen": hook_line,
                "voiceover": f"{clean[:120]}.",
                "visual": "Mahalle fırını ve taze akşam lezzetleri vitrini, sıcak ışık",
                "badge": "%50–70 indirim",
            },
            {
                "duration": s_dur,
                "on_screen": "1 fiyatına 3 taze lezzet",
                "voiceover": "Haritadan yakınındaki dükkanı seç ve sürpriz paketini tek dokunuşla ayırt.",
                "visual": "Uygulama harita ekranı ve mahalledeki aktif sürpriz paket pinleri",
                "badge": "Teslimde öde",
            },
            {
                "duration": s_dur,
                "on_screen": "Her pakette 2,5 kg CO₂ önle",
                "voiceover": "Gün sonu taze ürünler israf olmak yerine yarı fiyatına sofrana gelsin.",
                "visual": "Kese paketi açılışı ve Zeytinle Ölç etki sayacı",
                "badge": "Zeytinle Ölç",
            },
            {
                "duration": max(3, total_target - 3 * s_dur),
                "on_screen": "Karekodla kasadan hemen teslim al",
                "voiceover": "Akşam saatini kaçırma, şimdi uygulamadan paketini ayırt.",
                "visual": "Koyu yeşil karekod teslim ekranı ve marka kapanış kartı",
            },
        ],
        "cta": "Zeytin'den Ayırt",
        "captions": {
            "instagram": f"{clean} — 1 fiyatına 3 taze lezzet ile akşam sürpriz paketini ayırt, teslimde öde.",
            "tiktok": f"{clean} • Akşam saatini kaçırma, yakınındaki sürpriz paketleri keşfet.",
        },
        "hashtags": ["#Zeytin", "#İzmir", "#SürprizPaket", "#SıfırAtık", "#BirFiyatınaÜçLezzet"],
    }

    errs, total_sec = validate_script(script)
    if errs:
        return {"ok": False, "error": "; ".join(errs)}

    with open(os.path.join(cdir, "video_script.json"), "w", encoding="utf-8") as f:
        json.dump(script, f, ensure_ascii=False, indent=2)
    write_script_preview_html(cdir, script, total_sec)

    rel = os.path.relpath(cdir, PREVIEWS_DIR)
    item_id = f"{cid}-VID"
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    item = {
        "id": item_id,
        "kind": "video_script",
        "campaignId": cid,
        "campaignDir": rel,
        "title": "Reels senaryo: " + script["title"],
        "brief": clean,
        "operatorBrief": clean,
        "style": theme,
        "platform": "multi",
        "platforms": ["instagram_reels", "tiktok", "youtube_shorts"],
        "aspectRatio": "9:16",
        "tier": "REMOTION",
        "status": "AWAITING_SCRIPT_APPROVAL",
        "engineUsed": f"Reels Studio taslağı ({theme}) — düzenleyip Hızlı Render veya Kai ile üretebilirsiniz",
        "costUsd": 0.0,
        "durationSec": total_sec,
        "qa": {"hook_score": 9, "passed": True},
        "caption": {
            "caption": script["captions"]["instagram"],
            "hashtags": script["hashtags"],
            "hashtags_str": " ".join(script["hashtags"]),
        },
        "previewUrl": f"/preview/media/{rel}/script.html",
        "videoUrl": "",
        "createdAt": utc_iso(),
        "source": "reels-studio",
    }
    next_items = [item] + [i for i in pipeline.get("items", []) if i.get("id") != item_id]
    _save_pipeline({**pipeline, "items": next_items[:40]})
    return {"ok": True, "id": item_id, "campaignId": cid, "status": "AWAITING_SCRIPT_APPROVAL", "previewUrl": item["previewUrl"]}


def get_script(item_id):
    cdir, item, _ = _resolve_campaign_dir(item_id)
    spath = os.path.join(cdir, "video_script.json")
    if not os.path.exists(spath):
        return {"ok": False, "error": f"video_script.json bulunamadı ({item_id})"}
    with open(spath, "r", encoding="utf-8") as f:
        script = json.load(f)
    return {
        "ok": True,
        "id": (item or {}).get("id") or (f"{os.path.basename(cdir)}-VID"),
        "campaignId": script.get("id") or os.path.basename(cdir),
        "campaignDirAbs": cdir,
        "script": script,
        "item": item,
    }


def save_script(item_id, patch):
    """Immutably update `video_script.json`, regenerate `script.html`, and sync `pipeline.json`."""
    res = get_script(item_id)
    if not res["ok"]:
        return res
    cdir = res["campaignDirAbs"]
    current = res["script"]
    patch = patch or {}

    raw_scenes = patch.get("scenes") if isinstance(patch.get("scenes"), list) else current.get("scenes", [])
    clean_scenes = []
    for sc in raw_scenes:
        if not isinstance(sc, dict):
            continue
        entry = {
            **sc,
            "duration": round(max(1.5, min(15.0, float(sc.get("duration") or 3.0))), 1),
            "on_screen": str(sc.get("on_screen") or "").strip(),
            "voiceover": str(sc.get("voiceover") or "").strip(),
            "visual": str(sc.get("visual") or "Marka sahnesi").strip(),
        }
        if sc.get("badge") is not None:
            b = str(sc.get("badge") or "").strip()
            if b:
                entry["badge"] = b
            else:
                entry.pop("badge", None)
        clean_scenes.append(entry)

    style = patch.get("style") or current.get("style") or "pixel"
    if style not in VALID_STYLES:
        style = "pixel"

    hashtags = patch.get("hashtags") if patch.get("hashtags") is not None else current.get("hashtags", [])
    if isinstance(hashtags, str):
        hashtags = [t for t in hashtags.split() if t.strip()]

    captions = dict(current.get("captions") or {})
    if isinstance(patch.get("captions"), dict):
        captions = {**captions, **patch["captions"]}
    elif isinstance(patch.get("caption"), str):
        captions = {**captions, "instagram": patch["caption"].strip(), "tiktok": patch["caption"].strip()}

    updated = {
        **current,
        "title": str(patch.get("title") if patch.get("title") is not None else current.get("title", "")).strip() or current.get("id", "Reels"),
        "concept": str(patch.get("concept") if patch.get("concept") is not None else current.get("concept", "")).strip(),
        "style": style,
        "music_mood": str(patch.get("music_mood") if patch.get("music_mood") is not None else current.get("music_mood", "")).strip(),
        "cta": str(patch.get("cta") if patch.get("cta") is not None else current.get("cta", "")).strip(),
        "captions": captions,
        "hashtags": list(hashtags),
        "scenes": clean_scenes,
    }

    errs, total_sec = validate_script(updated)
    if errs:
        return {"ok": False, "error": "; ".join(errs)}

    with open(os.path.join(cdir, "video_script.json"), "w", encoding="utf-8") as f:
        json.dump(updated, f, ensure_ascii=False, indent=2)
    write_script_preview_html(cdir, updated, total_sec)

    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    target_id = res["id"]
    rel = os.path.relpath(cdir, PREVIEWS_DIR)
    next_items = []
    matched = False
    for it in pipeline.get("items", []):
        if it.get("id") == target_id:
            matched = True
            next_items.append({
                **it,
                "title": ("Reels: " if it.get("kind") == "video" else "Video script: ") + updated["title"],
                "style": style,
                "durationSec": total_sec,
                "previewUrl": it.get("previewUrl") if it.get("videoUrl") else f"/preview/media/{rel}/script.html",
                "caption": {
                    "caption": captions.get("instagram") or next(iter(captions.values()), ""),
                    "hashtags": updated["hashtags"],
                    "hashtags_str": " ".join(updated["hashtags"]),
                },
            })
        else:
            next_items.append(it)
    if matched:
        _save_pipeline({**pipeline, "items": next_items})

    return {
        "ok": True,
        "id": target_id,
        "campaignDirAbs": cdir,
        "durationSec": total_sec,
        "script": updated,
    }


def discover_real_screens(cdir):
    """Return sorted real app screenshot paths from `<cdir>/screens/` or newest `SCOUT-*/screens/`."""
    local_screens = sorted(glob.glob(os.path.join(cdir, "screens", "*.png")))
    if local_screens:
        return local_screens
    scout_dirs = sorted(glob.glob(os.path.join(PREVIEWS_DIR, "campaigns", "SCOUT-*")), reverse=True)
    for sdir in scout_dirs:
        found = sorted(glob.glob(os.path.join(sdir, "screens", "*.png")))
        if found:
            return found
    return []


def stage_remotion_props(cdir, script=None, assets_manifest=None):
    """Copy campaign images, voiceovers, real app screens, font & logo into Remotion `public/<cid>/`
    and write `<cdir>/reel_props.json` for `UniversalReel.tsx`."""
    cdir = os.path.abspath(cdir)
    if script is None:
        with open(os.path.join(cdir, "video_script.json"), "r", encoding="utf-8") as f:
            script = json.load(f)
    if assets_manifest is None and os.path.exists(os.path.join(cdir, "assets.json")):
        try:
            with open(os.path.join(cdir, "assets.json"), "r", encoding="utf-8") as f:
                assets_manifest = json.load(f)
        except Exception:
            assets_manifest = None

    cid = re.sub(r"[^A-Za-z0-9_-]", "_", str(script.get("id") or os.path.basename(cdir)))
    pub_sub = os.path.join(REMOTION_PUBLIC_DIR, cid)
    os.makedirs(pub_sub, exist_ok=True)

    def _stage_file(src_path, dest_name=None):
        if not src_path or not os.path.isfile(src_path):
            return None
        dname = dest_name or os.path.basename(src_path)
        shutil.copy2(src_path, os.path.join(pub_sub, dname))
        return f"{cid}/{dname}"

    brand = _brand_assets()
    font_rel = _stage_file(brand["fontPath"], "brand_font.ttf")
    logo_rel = _stage_file(brand["logoPath"], "brand_logo.png")
    real_screens = discover_real_screens(cdir)
    manifest_scenes = (assets_manifest or {}).get("scenes") or []
    theme = script.get("style") if script.get("style") in VALID_STYLES else "pixel"

    staged_scenes = []
    for idx, sc in enumerate(script.get("scenes") or [], start=1):
        m_sc = manifest_scenes[idx - 1] if idx - 1 < len(manifest_scenes) else {}
        # 1. Background image: scene_NN.png -> bg_NN.png -> manifest image
        img_rel = None
        for cand in (
            m_sc.get("image"),
            f"scene_{idx:02d}.png",
            f"bg_{idx:02d}.png",
            f"poster_{idx:02d}_story.png",
        ):
            if cand and os.path.isfile(os.path.join(cdir, cand)):
                img_rel = _stage_file(os.path.join(cdir, cand), f"scene_{idx:02d}_{os.path.basename(cand)}")
                break

        # 2. Audio voiceover: manifest audio -> vo_NN.{mp3,wav,ogg}
        aud_rel = None
        for cand in (
            m_sc.get("audio"),
            f"vo_{idx:02d}.mp3",
            f"vo_{idx:02d}.wav",
            f"vo_{idx:02d}.ogg",
        ):
            if cand and os.path.isfile(os.path.join(cdir, cand)):
                aud_rel = _stage_file(os.path.join(cdir, cand), os.path.basename(cand))
                break

        # 3. Real app screen: explicit scene.screen -> spotlight mode or middle scenes when no bg art exists
        scr_rel = None
        explicit_scr = sc.get("screen")
        if explicit_scr and os.path.isfile(os.path.join(cdir, explicit_scr)):
            scr_rel = _stage_file(os.path.join(cdir, explicit_scr), f"scr_{idx:02d}.png")
        elif real_screens and (theme == "spotlight" or (not img_rel and idx < len(script.get("scenes", [])))):
            picked = real_screens[(idx - 1) % len(real_screens)]
            scr_rel = _stage_file(picked, f"scr_{idx:02d}.png")

        staged_scenes.append({
            "duration": float(sc.get("duration") or 3.5),
            "onScreen": str(sc.get("on_screen") or "").strip(),
            "voiceover": str(sc.get("voiceover") or "").strip(),
            "badge": str(sc.get("badge") or "").strip() or None,
            "imageFile": img_rel,
            "screenFile": scr_rel,
            "audioFile": aud_rel,
        })

    props = {
        "campaignId": cid,
        "title": script.get("title") or cid,
        "brandName": brand["brandName"],
        "theme": theme,
        "cta": script.get("cta") or "Hemen Keşfet",
        "fontFile": font_rel,
        "logoFile": logo_rel,
        "scenes": staged_scenes,
    }
    props_path = os.path.join(cdir, "reel_props.json")
    with open(props_path, "w", encoding="utf-8") as f:
        json.dump(props, f, ensure_ascii=False, indent=2)
    return {"ok": True, "propsPath": props_path, "publicSubdir": pub_sub, "props": props}


def _probe_duration(path):
    fp = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"
    if not os.path.exists(fp):
        return 0.0
    try:
        out = subprocess.run(
            [fp, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=30,
        ).stdout.strip()
        return round(float(out), 1)
    except Exception:
        return 0.0


def _extract_thumb(video_path, thumb_path):
    ff = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    if not os.path.exists(ff):
        return False
    res = subprocess.run(
        [ff, "-y", "-v", "error", "-ss", "1.0", "-i", video_path, "-frames:v", "1", "-q:v", "3", thumb_path],
        capture_output=True, timeout=60,
    )
    return res.returncode == 0 and os.path.exists(thumb_path)


def ensure_universal_reel_installed(remotion_dir=None):
    """Sync tracked `engine/remotion_templates/UniversalReel.tsx` into the local Remotion workspace."""
    rdir = remotion_dir or REMOTION_DIR
    src_dir = os.path.join(rdir, "src")
    if not os.path.isdir(src_dir) or not os.path.isfile(TEMPLATE_PATH):
        return False
    dst = os.path.join(src_dir, "UniversalReel.tsx")
    shutil.copy2(TEMPLATE_PATH, dst)
    root_tsx = os.path.join(src_dir, "Root.tsx")
    if os.path.isfile(root_tsx):
        with open(root_tsx, "r", encoding="utf-8") as f:
            txt = f.read()
        if 'id="UniversalReel"' not in txt and "<>" in txt:
            imp = (
                'import { UniversalReel, DEFAULT_REEL_PROPS, REEL_FPS, calculateUniversalReelMetadata } '
                'from "./UniversalReel";\n'
            )
            comp = (
                '      <Composition id="UniversalReel" component={UniversalReel} durationInFrames={450} '
                'fps={REEL_FPS} width={1080} height={1920} defaultProps={DEFAULT_REEL_PROPS} '
                'calculateMetadata={calculateUniversalReelMetadata} />\n'
            )
            txt = imp + txt.replace("<>", "<>\n" + comp, 1)
            with open(root_tsx, "w", encoding="utf-8") as f:
                f.write(txt)
    return True


def render_directory(cdir, skip_assets=False):
    """Deterministically compile `<cdir>/video_script.json` to `<cdir>/final.mp4` using Remotion `UniversalReel`."""
    ensure_universal_reel_installed()
    cdir = os.path.abspath(cdir)
    spath = os.path.join(cdir, "video_script.json")
    if not os.path.exists(spath):
        return {"ok": False, "error": f"video_script.json missing in {cdir}"}
    with open(spath, "r", encoding="utf-8") as f:
        script = json.load(f)

    if not skip_assets:
        try:
            import video_assets
            import video_script
            video_assets.generate(cdir, script, video_script.video_cfg())
        except Exception as exc:
            print(f"[reels_studio] asset generation warning: {exc}", flush=True)

    staged = stage_remotion_props(cdir, script)
    final_mp4 = os.path.join(cdir, "final.mp4")
    npx_shim = os.path.join(ENGINE_DIR, "shims", "npx")
    npx_bin = npx_shim if os.access(npx_shim, os.X_OK) else (shutil.which("npx") or "/opt/homebrew/bin/npx")

    env = dict(os.environ, AJANS_AGENT="1", AJANS_ROLE="director")
    env["PATH"] = f"{os.path.join(ENGINE_DIR, 'shims')}:/opt/homebrew/bin:/usr/local/bin:{env.get('PATH', '')}"

    cmd = [
        npx_bin, "remotion", "render", "src/index.ts", "UniversalReel",
        final_mp4, f"--props={staged['propsPath']}", "--codec", "h264",
    ]
    res = subprocess.run(cmd, cwd=REMOTION_DIR, env=env, capture_output=True, text=True, timeout=1800)
    if res.returncode != 0 or not os.path.exists(final_mp4) or os.path.getsize(final_mp4) < 10_000:
        err_tail = ((res.stderr or "") + "\n" + (res.stdout or "")).strip()[-500:]
        return {"ok": False, "error": f"Remotion render failed: {err_tail}"}

    cid = script.get("id") or os.path.basename(cdir)
    dur = _probe_duration(final_mp4) or sum(float(s.get("duration") or 3) for s in script.get("scenes", []))
    _extract_thumb(final_mp4, os.path.join(cdir, "thumb.jpg"))
    write_video_player_html(cdir, cid, script=script, duration_sec=dur)

    rel = os.path.relpath(cdir, PREVIEWS_DIR)
    item_id = f"{cid}-VID"
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    existing = _find_item(pipeline, item_id) or {
        "id": item_id,
        "campaignId": cid,
        "campaignDir": rel,
        "platform": "multi",
        "aspectRatio": "9:16",
        "createdAt": utc_iso(),
        "source": "reels-studio",
    }
    updated_item = {
        **existing,
        "kind": "video",
        "status": "AWAITING_APPROVAL",
        "tier": "REMOTION",
        "durationSec": round(dur, 1),
        "previewUrl": f"/preview/media/{rel}/video.html",
        "videoUrl": f"/preview/media/{rel}/final.mp4",
        "thumbUrl": f"/preview/media/{rel}/thumb.jpg" if os.path.exists(os.path.join(cdir, "thumb.jpg")) else "",
        "engineUsed": "Reels Studio v2 • UniversalReel (Remotion 1080×1920 H.264)",
        "renderedAt": utc_iso(),
    }
    updated_item.pop("assetsPending", None)
    next_items = [updated_item] + [i for i in pipeline.get("items", []) if i.get("id") != updated_item["id"]]
    _save_pipeline({**pipeline, "items": next_items[:40]})
    return {"ok": True, "id": updated_item["id"], "status": "AWAITING_APPROVAL", "videoUrl": updated_item["videoUrl"], "durationSec": dur}


def fast_render(item_id, skip_assets=False, background=True):
    """Queue & launch a direct UniversalReel Remotion render without an LLM coding turn."""
    cdir, item, pipeline = _resolve_campaign_dir(item_id)
    if not os.path.exists(os.path.join(cdir, "video_script.json")):
        return {"ok": False, "error": f"Senaryo bulunamadı: {item_id}"}

    target_id = (item or {}).get("id") or f"{os.path.basename(cdir)}-VID"
    if item:
        next_items = [
            {
                **it,
                "status": "RENDERING",
                "assetsPending": not skip_assets,
                "renderStartedAt": utc_iso(),
                "engineUsed": "Reels Studio v2 • Hızlı Remotion Render çalışıyor...",
            }
            if it.get("id") == target_id
            else it
            for it in pipeline.get("items", [])
        ]
        _save_pipeline({**pipeline, "items": next_items})

    if not background:
        return render_directory(cdir, skip_assets=skip_assets)

    os.makedirs(cdir, exist_ok=True)
    args = [sys.executable, os.path.abspath(__file__), "render-dir", cdir]
    if skip_assets:
        args.append("--skip-assets")
    with open(os.path.join(cdir, "render.log"), "a", encoding="utf-8") as log:
        subprocess.Popen(args, cwd=PROJECT_ROOT, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "id": target_id, "status": "RENDERING", "mode": "instant" if skip_assets else "fast_render"}


def main(argv):
    if not argv or argv[0] not in ("draft", "get", "save", "stage", "fast-render", "render-dir"):
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "draft":
        brief_txt = argv[1] if len(argv) > 1 else ""
        style = argv[2] if len(argv) > 2 else "pixel"
        dur = int(argv[3]) if len(argv) > 3 and str(argv[3]).isdigit() else 16
        res = create_instant_draft(brief_txt, style=style, duration=dur)
    elif cmd == "get":
        res = get_script(argv[1])
    elif cmd == "save":
        res = save_script(argv[1], json.loads(argv[2]))
    elif cmd == "stage":
        res = stage_remotion_props(argv[1])
    elif cmd == "fast-render":
        skip = "--skip-assets" in argv
        wait = "--wait" in argv
        res = fast_render(argv[1], skip_assets=skip, background=not wait)
    else:
        res = render_directory(argv[1], skip_assets="--skip-assets" in argv)
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
