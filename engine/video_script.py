#!/usr/bin/env python3
"""Operator-approved video ads: a script is written, the operator approves it in the dashboard,
then Kai, the Video Director (`director` role, Claude Code CLI + Remotion), builds and renders the MP4.

Flow:
  0. (optional) Operator brief from the dashboard: `video_script.py brief "<text>" [sonnet|opus]` creates
     `MKT-BRIEF-<ts>/operator_brief.json`, a pipeline item in SCRIPT_REQUESTED and a script-writing task for Nova
     that runs on Claude. Nothing renders yet.
  1. Nova writes `<campaign_dir>/video_script.json` and runs `video_script.py submit <campaign_dir>`
     → pipeline item `<CID>-VID`, status AWAITING_SCRIPT_APPROVAL (script.html preview).
  2. Operator clicks "Approve script" and picks Sonnet or Opus → `video_script.py approve <CID>-VID [sonnet|opus]`
     → status SCRIPT_APPROVED and an `MKT-VIDEO-<CID>` task is dispatched to the `director` role with that model.
  3. The director only runs tasks whose script is SCRIPT_APPROVED (`director_gate`), renders `<campaign_dir>/final.mp4`
     with Remotion and runs `video_script.py done <campaign_dir>` → AWAITING_APPROVAL (final video review).
     Nothing is ever published automatically.

video_script.json:
{"id": "<CID>", "title": "...", "language": "tr", "concept": "...", "music_mood": "...",
 "scenes": [{"duration": 3, "on_screen": "≤6 words", "voiceover": "one sentence", "visual": "what we see"}],
 "cta": "...", "captions": {"instagram": "...", "tiktok": "..."}, "hashtags": [...]}
"""
import html
import json
import os
import subprocess
import sys
import time

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(ENGINE_DIR)
PREVIEWS_DIR = os.path.join(PROJECT_ROOT, "collaboration", "media", "previews")
CAMPAIGNS_DIR = os.path.join(PREVIEWS_DIR, "campaigns")
REMOTION_DIR = os.path.join(PROJECT_ROOT, "collaboration", "media", "remotion")
MARKETING_CFG = os.path.join(PROJECT_ROOT, "config", "marketing.json")
def _scout_paths():
    """App repo, idea spec, brand font and logo from config/marketing.json (scout section)."""
    try:
        with open(MARKETING_CFG, "r", encoding="utf-8") as f:
            sc = (json.load(f).get("scout") or {})
    except Exception:
        sc = {}
    repo = sc.get("appRepo") or ""
    p = lambda key, default: (sc.get(key) or default) if os.path.isabs(sc.get(key) or default) else os.path.join(repo, sc.get(key) or default)
    return repo, p("ideasSpec", "specs/MARKETING_IDEAS.md"), p("font", "frontend/assets/fonts/brand.ttf"), p("logo", "brand/logo.png")


APP_REPO, IDEAS_SPEC, BRAND_FONT, BRAND_LOGO = _scout_paths()


def _audience():
    try:
        with open(MARKETING_CFG, "r", encoding="utf-8") as f:
            return json.load(f).get("audience") or "the target audience"
    except Exception:
        return "the target audience"

STATUS_PENDING = "AWAITING_SCRIPT_APPROVAL"
STATUS_REQUESTED = "SCRIPT_REQUESTED"
STATUS_APPROVED = "SCRIPT_APPROVED"
STATUS_RENDERING = "RENDERING"
DIRECTOR_ROLE = "director"
SCRIPT_WRITER_ROLE = "media"
RENDER_MODELS = ("sonnet", "opus")

sys.path.insert(0, ENGINE_DIR)
import media_factory  # noqa: E402


def utc_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def video_cfg():
    try:
        with open(MARKETING_CFG, "r", encoding="utf-8") as f:
            m = json.load(f)
    except Exception:
        m = {}
    v = m.get("videoAds", {}) or {}
    return {
        "enabled": bool(v.get("enabled", True)),
        "model": v.get("model", "sonnet") if v.get("model", "sonnet") in RENDER_MODELS else "sonnet",
        "scriptModel": v.get("scriptModel", "sonnet"),
        "maxPendingScripts": int(v.get("maxPendingScripts", 2)),
        "voice": m.get("voice", "Yelda"),
        "language": m.get("contentLanguage", "tr"),
        "tts": v.get("tts", "freellm"),
        "ttsModel": v.get("ttsModel", "auto"),
        "ttsVoice": v.get("ttsVoice", "alloy"),
        "imageModel": v.get("imageModel"),
    }


def _pipeline_path():
    return os.path.join(PROJECT_ROOT, "collaboration", "media", "pipeline.json")


def _save(pipeline):
    pipeline["updatedAt"] = utc_iso()
    media_factory._atomic_write(_pipeline_path(), pipeline)


def _find(pipeline, item_id):
    for it in pipeline.get("items", []):
        if it.get("id") == item_id:
            return it
    return None


def _rel(cdir):
    return os.path.relpath(cdir, PREVIEWS_DIR)


def validate(script):
    errs = []
    scenes = script.get("scenes") or []
    if not 3 <= len(scenes) <= 8:
        errs.append("need 3-8 scenes")
    total = sum(float(s.get("duration", 0) or 0) for s in scenes)
    if not 8 <= total <= 45:
        errs.append(f"total duration {total:.0f}s must be 8-45s")
    for i, s in enumerate(scenes, 1):
        if not s.get("on_screen") or not s.get("visual"):
            errs.append(f"scene {i} needs on_screen and visual")
        if len(str(s.get("on_screen", "")).split()) > 8:
            errs.append(f"scene {i} on_screen text is longer than 8 words")
    return errs, total


def write_script_html(cdir, script, total):
    rows = "".join(
        f"<tr><td>{i}</td><td>{html.escape(str(s.get('duration', '')))}s</td><td><b>{html.escape(s.get('on_screen', ''))}</b></td>"
        f"<td>{html.escape(s.get('voiceover', ''))}</td><td class=v>{html.escape(s.get('visual', ''))}</td></tr>"
        for i, s in enumerate(script.get("scenes", []), 1))
    doc = f"""<!doctype html><html lang="{html.escape(script.get('language', 'tr'))}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(script.get('title', 'Script'))}</title>
<style>body{{margin:0;padding:16px;background:#10180f;color:#eef3ea;font:14px -apple-system,system-ui,sans-serif}}
h1{{font-size:18px;margin:0 0 6px}}.m{{opacity:.75;margin-bottom:12px}}table{{width:100%;border-collapse:collapse}}
td,th{{border-bottom:1px solid #2a3a27;padding:8px 6px;vertical-align:top;text-align:left}}th{{opacity:.6;font-weight:600}}
.v{{opacity:.8;font-size:13px}}.cta{{margin-top:12px;padding:10px 12px;background:#1b2719;border-radius:12px}}</style></head>
<body><h1>{html.escape(script.get('title', ''))}</h1>
<div class="m">{html.escape(script.get('concept', ''))}<br>≈{total:.0f}s · music: {html.escape(script.get('music_mood', '-'))} · awaiting your approval</div>
<table><tr><th>#</th><th>Time</th><th>On screen</th><th>Voiceover</th><th>Visual</th></tr>{rows}</table>
<div class="cta">CTA: <b>{html.escape(script.get('cta', ''))}</b></div></body></html>"""
    with open(os.path.join(cdir, "script.html"), "w", encoding="utf-8") as f:
        f.write(doc)


def submit(cdir):
    cdir = os.path.abspath(cdir)
    cfg = video_cfg()
    if not cfg["enabled"]:
        return {"ok": False, "error": "videoAds disabled in config/marketing.json"}
    brief_dir = cdir[: -len("-SCRIPT")] if cdir.endswith("-SCRIPT") else ""
    if brief_dir and os.path.exists(os.path.join(brief_dir, "operator_brief.json")):
        return {"ok": False, "error": f"wrong folder: write video_script.json into {brief_dir} (the brief's campaign folder) and submit that"}
    with open(os.path.join(cdir, "video_script.json"), "r", encoding="utf-8") as f:
        script = json.load(f)
    errs, total = validate(script)
    if errs:
        return {"ok": False, "error": "; ".join(errs)}
    cid = script.get("id") or os.path.basename(cdir)
    item_id = f"{cid}-VID"
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    operator_brief = os.path.exists(os.path.join(cdir, "operator_brief.json"))
    pending = [i for i in pipeline.get("items", []) if i.get("status") == STATUS_PENDING and i.get("id") != item_id]
    if not operator_brief and len(pending) >= cfg["maxPendingScripts"]:
        return {"ok": False, "error": f"{len(pending)} scripts already await approval; not adding more."}
    write_script_html(cdir, script, total)
    caps = script.get("captions", {}) or {}
    item = {
        "id": item_id, "kind": "video_script", "campaignId": cid, "campaignDir": _rel(cdir),
        "title": "Video script: " + script.get("title", cid), "brief": script.get("concept", ""),
        "platform": "multi", "platforms": list(caps.keys()) or ["instagram_reels", "tiktok"],
        "aspectRatio": "9:16", "tier": "CLAUDE", "status": STATUS_PENDING,
        "engineUsed": "Script awaiting approval; Kai (director) renders with Claude + Remotion after approval",
        "costUsd": 0.0, "durationSec": round(total, 1),
        "qa": {"hook_score": int(script.get("hook_score", 8) or 8), "passed": True},
        "caption": {"caption": caps.get("instagram") or next(iter(caps.values()), ""), "hashtags": script.get("hashtags", []),
                    "hashtags_str": " ".join(script.get("hashtags", []) or [])},
        "previewUrl": f"/preview/media/{_rel(cdir)}/script.html", "videoUrl": "",
        "createdAt": utc_iso(), "source": "operator-brief" if operator_brief else "nova",
    }
    prev = _find(pipeline, item_id) or {}
    if prev.get("operatorBrief"):
        item["operatorBrief"] = prev["operatorBrief"]
    pipeline["items"] = ([item] + [i for i in pipeline.get("items", []) if i.get("id") != item_id])[:40]
    _save(pipeline)
    return {"ok": True, "id": item_id, "status": STATUS_PENDING, "previewUrl": item["previewUrl"]}


def render_instruction(cid, cdir, cfg):
    return f"""MKT-VIDEO-{cid}: The operator APPROVED the video ad script `{cdir}/video_script.json` (preview: script.html).
You are Kai, the Video Director, running on Claude. Build and render it with Remotion (use your Remotion skills if available).

1. Shared Remotion project: `{REMOTION_DIR}`. If it does not exist, scaffold it non-interactively exactly as the remotion-create skill says:
   `cd "{os.path.dirname(REMOTION_DIR)}" && npx create-video@latest --yes --blank --no-tailwind remotion && cd remotion && npm i`.
   Reuse it for later campaigns; never commit node_modules. Follow the Remotion best-practices / multi-scene skills.
2. Create `src/campaigns/{cid.replace('-', '_')}.tsx` and register composition id `{cid.replace('_', '-')}` in Root: 1080x1920, 30 fps, duration = sum of
   scene durations. Follow the approved script EXACTLY: same scenes, order, timings and on-screen text verbatim (no new claims, no English words).
3. Visuals: the brand concept from `{IDEAS_SPEC}`: Jersey 10 font (`{BRAND_FONT}`, load it with @remotion/fonts or a
   FontFace in public/), the pixel olive logo (`{BRAND_LOGO}`, scale with image-rendering: pixelated), 4 px corners, 2 px flat borders,
   hard shadows without blur, palette #4A7C3F / #2F5227 / #C8A951 / #F4F1E8 / #1A1A1A with the red pepper #D7263D as the only accent.
   Snappy step-like motion (springs are fine, no glossy neon). Big readable text inside the 9:16 safe zone (clear top 12% and bottom 20%).
   Reuse campaign images from `{cdir}` (bg_NN.png, posters, real app screenshots in screens/) by copying them into `public/{cid}/`.
   No emojis anywhere on screen, no real people, no logos of others.
4. Gemini assets: read `{cdir}/assets.json` (generated by Gemini via agy before this task). Copy every scene_NN.png and
   vo_NN.wav/mp3 it lists into `public/{cid}/`. Use each scene image as the full-bleed background of its scene with a slow
   Ken Burns move and pixel-style (stepped) transitions between scenes; keep the on-screen text layer on top. Place each
   voiceover with `<Audio>` at its scene start. Scenes marked captionsOnly have no audio: show text only. If an image is
   missing, fall back to a flat palette background. NEVER use macOS `say` or any other local TTS. No copyrighted music.
5. Render: `npx remotion render src/index.ts {cid.replace('_', '-')} "{cdir}/final.mp4" --codec h264` (the studio heavy-job slot may make it wait — that is fine).
6. Verify the MP4 (ffprobe duration ≈ script, 1080x1920), extract `{cdir}/thumb.jpg` with ffmpeg, then run
   `python3 "{os.path.join(ENGINE_DIR, 'video_script.py')}" done "{cdir}"` to queue the final video for operator approval.
RULES: never publish or post anywhere; do not use Safari; do not edit app source code; do not change the approved script;
finish with a short English summary."""


def normalize_model(model, cfg=None):
    m = str(model or "").strip().lower()
    if m in RENDER_MODELS:
        return m
    return (cfg or video_cfg())["model"]


def approve(item_id, model=None, background=False):
    """Operator approved the script: dispatch the render to the director on Claude (`sonnet` default, `opus` on request).

    Scene images and voiceover take minutes, so the dashboard passes `background=True`: the item is marked approved at
    once and a detached `video_script.py build` process prepares the assets and then dispatches Kai."""
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    item = _find(pipeline, item_id)
    if not item or item.get("status") != STATUS_PENDING:
        return {"ok": False, "error": "script not found or not awaiting approval"}
    cfg = video_cfg()
    model = normalize_model(model, cfg)
    if not background:
        return _build(pipeline, item, model, cfg)
    cid = item.get("campaignId") or item_id[:-4]
    cdir = os.path.join(PREVIEWS_DIR, item.get("campaignDir") or os.path.join("campaigns", cid))
    item["status"] = STATUS_APPROVED
    item["approvedAt"] = utc_iso()
    item["renderModel"] = model
    item["assetsPending"] = True
    _save(pipeline)
    os.makedirs(cdir, exist_ok=True)
    with open(os.path.join(cdir, "assets.log"), "a", encoding="utf-8") as log:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "build", item_id, model], cwd=PROJECT_ROOT,
                         stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "id": item_id, "status": STATUS_APPROVED, "model": model, "assets": "preparing"}


def build(item_id, model=None):
    """Background half of a dashboard approval: generate scene images + voiceover, then dispatch Kai."""
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    item = _find(pipeline, item_id)
    if not item or item.get("status") != STATUS_APPROVED or not item.get("assetsPending"):
        return {"ok": False, "error": "item is not waiting for assets"}
    cfg = video_cfg()
    return _build(pipeline, item, normalize_model(model or item.get("renderModel"), cfg), cfg)


def _build(pipeline, item, model, cfg):
    item_id = item["id"]
    cid = item.get("campaignId") or item_id[:-4]
    cdir = os.path.join(PREVIEWS_DIR, item.get("campaignDir") or os.path.join("campaigns", cid))
    try:
        import video_assets
        with open(os.path.join(cdir, "video_script.json"), "r", encoding="utf-8") as f:
            video_assets.generate(cdir, json.load(f), cfg)
    except Exception as exc:
        print(f"[video_script] asset generation failed: {exc}")
    import agy_ctl
    task = f"MKT-VIDEO-{cid}"
    cmd = agy_ctl.dispatch_command(DIRECTOR_ROLE, render_instruction(cid, cdir, cfg), task_id=task,
                                   model=model, from_role="operator")
    # Asset generation takes minutes: reload so decisions made meanwhile on other items are kept.
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    item = _find(pipeline, item_id) or item
    item.pop("assetsPending", None)
    item["status"] = STATUS_APPROVED
    item["approvedAt"] = item.get("approvedAt") or utc_iso()
    item["renderTask"] = task
    item["renderModel"] = model
    item["renderRole"] = DIRECTOR_ROLE
    item["engineUsed"] = f"Gemini (agy) images + TTS; Kai edits on Claude {model} + Remotion"
    _save(pipeline)
    return {"ok": True, "id": item_id, "status": STATUS_APPROVED, "task": task, "model": model, "role": DIRECTOR_ROLE,
            "command": (cmd or {}).get("id") if isinstance(cmd, dict) else None}


def _find_by_task(pipeline, task_id):
    for it in pipeline.get("items", []):
        if it.get("renderTask") == task_id:
            return it
    return None


def director_gate(task_id):
    """The director only works on operator-approved scripts. Returns (ok, reason, item_id)."""
    if not str(task_id or "").startswith("MKT-VIDEO-"):
        return False, "the director only renders operator-approved MKT-VIDEO-* scripts", None
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    item = _find_by_task(pipeline, task_id)
    if not item:
        return False, f"no pipeline item has renderTask {task_id}; approve the script in the dashboard first", None
    if item.get("status") not in (STATUS_APPROVED, STATUS_RENDERING):
        return False, f"script {item.get('id')} is {item.get('status')}, not approved by the operator", item.get("id")
    return True, "approved", item.get("id")


def mark_rendering(task_id):
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    item = _find_by_task(pipeline, task_id)
    if not item:
        return False
    item["status"] = STATUS_RENDERING
    item["renderStartedAt"] = utc_iso()
    _save(pipeline)
    return True


def brief_instruction(cid, cdir, text, cfg):
    vs = os.path.join(ENGINE_DIR, "video_script.py")
    return f"""{cid}: The operator wrote a VIDEO BRIEF in the dashboard. Turn it into ONE video ad script for operator approval.
Operator brief (Turkish, verbatim): \"{text}\"
You are running on Claude. Do NOT render any video: Kai (director) renders only after the operator approves the script.
Read: the product spec (`appSpecPath` in `config/marketing.json`) and the idea file `{IDEAS_SPEC}`
(sections 5 and 7: pixel concept, Jersey 10 look, pixel olive logo, "1 fiyatına 3 lezzet", no emojis, no filler copy).
If `{os.path.join(PREVIEWS_DIR, 'campaigns')}` has a recent SCOUT-* folder with screens/, reference those real app screens in "visual".
1. Write `{cdir}/video_script.json`: {{"id": "{cid}", "title", "language": "{cfg['language']}", "concept", "music_mood", "hook_score",
   "scenes": [3-6 × {{"duration": s, "on_screen": "≤6 words", "voiceover": "one sentence", "visual": "what we see/animate"}}],
   "cta", "captions": {{"instagram", "tiktok"}}, "hashtags"}}; 15-25 s total; every customer-facing word in natural `{cfg['language']}` for
   {_audience()}, no mixed-language words, no emojis, no invented prices, ratings or testimonials. If the brief is a complaint or unclear, still write the best
   honest ad it points to and explain your reading in "concept".
2. Run `python3 "{vs}" submit "{cdir}"` (operator briefs are never blocked by the pending-script cap). Fix and resubmit if it reports errors.
RULES: never publish or post anywhere; do not use Safari; finish with a short English summary."""


def brief(text, model=None):
    """Dashboard video brief → script-writing task on Claude (never a direct render, never the legacy Firefly reel)."""
    text = " ".join(str(text or "").split())[:600]
    if len(text) < 3:
        return {"ok": False, "error": "brief is empty"}
    cfg = video_cfg()
    if not cfg["enabled"]:
        return {"ok": False, "error": "videoAds disabled in config/marketing.json"}
    writer_model = normalize_model(model or cfg["scriptModel"], cfg)
    cid = f"MKT-BRIEF-{time.strftime('%Y%m%d-%H%M%S')}"
    cdir = os.path.join(PREVIEWS_DIR, "campaigns", cid)
    os.makedirs(cdir, exist_ok=True)
    with open(os.path.join(cdir, "operator_brief.json"), "w", encoding="utf-8") as f:
        json.dump({"id": cid, "brief": text, "createdAt": utc_iso(), "scriptModel": writer_model}, f, ensure_ascii=False, indent=2)
    import agy_ctl
    cmd = agy_ctl.dispatch_command(SCRIPT_WRITER_ROLE, brief_instruction(cid, cdir, text, cfg), task_id=f"{cid}-SCRIPT",
                                   model=writer_model, from_role="operator")
    item_id = f"{cid}-VID"
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    item = {
        "id": item_id, "kind": "video_script", "campaignId": cid, "campaignDir": _rel(cdir),
        "title": "Video brief: " + text[:60], "brief": text, "operatorBrief": text,
        "platform": "multi", "platforms": ["instagram_reels", "tiktok"], "aspectRatio": "9:16", "tier": "CLAUDE",
        "status": STATUS_REQUESTED, "engineUsed": f"Nova writes the script on Claude {writer_model}; nothing renders before approval",
        "costUsd": 0.0, "qa": {"hook_score": 0, "passed": True}, "previewUrl": "", "videoUrl": "",
        "scriptTask": f"{cid}-SCRIPT", "createdAt": utc_iso(), "source": "operator-brief",
    }
    pipeline["items"] = ([item] + [i for i in pipeline.get("items", []) if i.get("id") != item_id])[:40]
    _save(pipeline)
    return {"ok": True, "id": item_id, "status": STATUS_REQUESTED, "task": item["scriptTask"], "model": writer_model,
            "command": (cmd or {}).get("id") if isinstance(cmd, dict) else None}


def reject(item_id, reason=""):
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    item = _find(pipeline, item_id)
    if not item:
        return {"ok": False, "error": "not found"}
    item["status"] = "SCRIPT_REJECTED"
    item["rejectReason"] = reason[:200]
    _save(pipeline)
    return {"ok": True, "id": item_id, "status": "SCRIPT_REJECTED"}


def _duration(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        return round(float(out), 1)
    except Exception:
        return 0.0


def done(cdir):
    cdir = os.path.abspath(cdir)
    final = os.path.join(cdir, "final.mp4")
    if not os.path.exists(final) or os.path.getsize(final) < 10000:
        return {"ok": False, "error": "final.mp4 missing or empty"}
    cid = os.path.basename(cdir)
    item_id = f"{cid}-VID"
    rel = _rel(cdir)
    with open(os.path.join(cdir, "video.html"), "w", encoding="utf-8") as f:
        f.write(f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(cid)}</title><style>body{{margin:0;background:#000;display:flex;justify-content:center;align-items:center;height:100vh}}
video{{max-height:100vh;max-width:100%}}</style></head><body><video src="final.mp4" controls autoplay playsinline loop></video></body></html>""")
    pipeline = media_factory.load_pipeline(PROJECT_ROOT)
    item = _find(pipeline, item_id)
    if not item:
        item = {"id": item_id, "kind": "video_script", "title": "Video: " + cid, "platform": "multi", "tier": "CLAUDE",
                "createdAt": utc_iso(), "source": "nova"}
        pipeline.setdefault("items", []).insert(0, item)
    item.update({
        "status": "AWAITING_APPROVAL", "kind": "video", "durationSec": _duration(final),
        "previewUrl": f"/preview/media/{rel}/video.html", "videoUrl": f"/preview/media/{rel}/final.mp4",
        "engineUsed": f"Kai (director) on Claude {item.get('renderModel', 'sonnet')} + Remotion (script approved by operator)",
        "renderedAt": utc_iso(),
    })
    _save(pipeline)
    return {"ok": True, "id": item_id, "status": "AWAITING_APPROVAL", "videoUrl": item["videoUrl"]}


def main(argv):
    if len(argv) < 2 or argv[0] not in ("submit", "approve", "build", "reject", "done", "brief", "gate"):
        print(__doc__)
        return 2
    if argv[0] == "submit":
        res = submit(argv[1])
    elif argv[0] == "approve":
        res = approve(argv[1], argv[2] if len(argv) > 2 else None, background="--wait" not in argv)
    elif argv[0] == "build":
        res = build(argv[1], argv[2] if len(argv) > 2 else None)
    elif argv[0] == "brief":
        res = brief(argv[1], argv[2] if len(argv) > 2 else None)
    elif argv[0] == "gate":
        ok, why, item_id = director_gate(argv[1])
        res = {"ok": ok, "reason": why, "id": item_id}
    elif argv[0] == "reject":
        res = reject(argv[1], argv[2] if len(argv) > 2 else "")
    else:
        res = done(argv[1])
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
