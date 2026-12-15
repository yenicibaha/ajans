#!/usr/bin/env python3
"""Iris, the Content Scout (`scout` role): studies the REAL app and turns what it sees into idea sets + posters.

Flow (one run = one idea set `SCOUT-<YYYYmmdd-HHMM>`):
  1. capture  — run the app against the local Firebase emulators in an isolated iOS Simulator and save real
                screenshots (`scripts/e2e_ios.sh` + `integration_test/marketing_capture_test.dart`), inside the
                studio heavy-job slot. `--reuse` copies the newest earlier capture instead of booting a simulator.
  2. ideas    — the agent writes `ideas.json` (3-5 ideas, each tied to a real screen) and `posters.json`
                (`"style": "pixel"`, each poster uses one captured screen) following the idea file
                (FIKIRLER spec): pixel concept, Jersey 10 look, pixel olive logo, Turkish only, no emojis, no filler.
  3. lint     — `scout.py lint <dir>` rejects emojis, English words, filler phrases and posters without a real screen.
  4. render   — `scout.py render <dir>` lints, then renders through `engine/poster_render.py` and queues the set
                for operator approval in the dashboard. Nothing is ever published.

CLI:
  scout.py capture <dir> [--reuse]   scout.py lint <dir>   scout.py render <dir>
  scout.py dispatch [--force]        scout.py instruction <SID>
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(ENGINE_DIR)
CAMPAIGNS_DIR = os.path.join(PROJECT_ROOT, "collaboration", "media", "previews", "campaigns")
STATE_PATH = os.path.join(PROJECT_ROOT, "collaboration", "media", "scout_state.json")
MARKETING_CFG = os.path.join(PROJECT_ROOT, "config", "marketing.json")
ROLE = "scout"
sys.path.insert(0, ENGINE_DIR)

DEFAULT_SCOUT_CFG = {
    "enabled": True,
    "intervalMinutes": 1440,
    "appRepo": "",  # set scout.appRepo in config/marketing.json
    "captureScript": "scripts/e2e_ios.sh",
    "captureTarget": "integration_test/marketing_capture_test.dart",
    "captureMaxSeconds": 1500,
    "ideasSpec": "specs/MARKETING_IDEAS.md",
    "designSpec": "specs/DESIGN_SYSTEM.md",
    "font": "frontend/assets/fonts/brand.ttf",
    "logo": "brand/logo.png",
    "ideasPerRun": 4,
    "postersPerRun": 3,
}

def _app_name():
    try:
        with open(MARKETING_CFG, "r", encoding="utf-8") as f:
            return json.load(f).get("appName") or "app"
    except Exception:
        return "app"


# Emoji / pictograph ranges (product copy rule: no emojis anywhere customer-facing).
EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF️‍⭐⭕←-⇿]")
# Common English words that must never appear in Turkish customer copy.
ENGLISH_WORDS = {
    "the", "and", "you", "your", "now", "free", "app", "food", "deal", "deals", "save", "get", "new", "best", "off",
    "sale", "download", "shop", "order", "today", "with", "for", "only", "just", "bags", "surprise",
    "love", "coming", "soon", "check", "out", "join", "our", "more", "waste",
}
# Filler / hype phrases the idea file bans ("süs cümle yok").
FILLER_PHRASES = (
    "inanılmaz", "muhteşem", "harika", "mükemmel", "eşsiz", "kaçırma", "süper fırsat", "hemen şimdi",
    "sen de katıl", "fırsatı yakala", "bir tık uzağında", "hayatını değiştir", "en iyi", "dünyanın",
)
COPY_FIELDS = ("slogan", "subline", "badge", "cta")
IDEA_COPY_FIELDS = ("title", "hook", "copy")


def utc_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def scout_cfg():
    try:
        with open(MARKETING_CFG, "r", encoding="utf-8") as f:
            m = json.load(f)
    except Exception:
        m = {}
    cfg = dict(DEFAULT_SCOUT_CFG)
    cfg.update(m.get("scout", {}) or {})
    cfg["quietHours"] = m.get("quietHours") or []
    cfg["language"] = m.get("contentLanguage", "tr")
    return cfg


def app_path(cfg, key):
    p = cfg.get(key) or ""
    return p if os.path.isabs(p) else os.path.join(cfg["appRepo"], p)


# ── capture ─────────────────────────────────────────────────────────────────

def app_head_ts(cfg=None):
    """Commit time of the app repo's HEAD (0 when it is not a git repo)."""
    cfg = cfg or scout_cfg()
    try:
        out = subprocess.run(["git", "-C", cfg["appRepo"], "log", "-1", "--format=%ct"], capture_output=True, text=True, timeout=10)
        return int(out.stdout.strip() or 0)
    except Exception:
        return 0


def latest_capture_dir(cfg=None):
    """Newest real capture that is not older than the app's latest commit (stale screens would show an old app)."""
    cfg = cfg or scout_cfg()
    dirs = glob.glob(os.path.join(cfg["appRepo"], "artifacts", "e2e_ios", "*", "captures"))
    dirs += glob.glob(os.path.join(CAMPAIGNS_DIR, "SCOUT-*", "e2e", "captures"))
    fresh_after = app_head_ts(cfg)
    best, best_ts = None, 0
    for d in dirs:
        pngs = glob.glob(os.path.join(d, "*.png"))
        ts = max((os.path.getmtime(p) for p in pngs), default=0)
        if pngs and ts >= fresh_after and ts > best_ts:
            best, best_ts = d, ts
    return best


def _copy_screens(src_dir, cdir):
    screens = os.path.join(cdir, "screens")
    os.makedirs(screens, exist_ok=True)
    out = []
    for p in sorted(glob.glob(os.path.join(src_dir, "*.png"))):
        dst = os.path.join(screens, os.path.basename(p))
        shutil.copy2(p, dst)
        out.append(os.path.relpath(dst, cdir))
    return out


def capture(cdir, reuse=False, cfg=None):
    """Capture real app screens into `<cdir>/screens/`. Returns {"ok", "screens", "source"}."""
    cfg = cfg or scout_cfg()
    cdir = os.path.abspath(cdir)
    os.makedirs(cdir, exist_ok=True)
    source = "reused"
    if not reuse:
        script = app_path(cfg, "captureScript")
        art = os.path.join(cdir, "e2e")
        env = dict(os.environ)
        env.update({
            "E2E_DRIVE_TARGET": cfg["captureTarget"],
            "E2E_ARTIFACT_DIR": art,
            "E2E_MAX_SECONDS": str(int(cfg.get("captureMaxSeconds", 1500))),
            "AJANS_ROLE": env.get("AJANS_ROLE") or ROLE,
        })
        # Simulator + Flutter + emulators are one heavy job: wait for the studio slot so builds never overlap.
        cmd = [sys.executable, os.path.join(ENGINE_DIR, "heavy_lock.py"), "run", "--", "bash", script]
        log_path = os.path.join(cdir, "capture.log")
        try:
            with open(log_path, "w", encoding="utf-8") as log:
                rc = subprocess.run(cmd, cwd=cfg["appRepo"], env=env, stdout=log, stderr=subprocess.STDOUT,
                                    timeout=int(cfg.get("captureMaxSeconds", 1500)) + 3000).returncode
        except subprocess.TimeoutExpired:
            rc = 124
        cap_dir = os.path.join(art, "captures")
        if rc == 0 and glob.glob(os.path.join(cap_dir, "*.png")):
            screens = _copy_screens(cap_dir, cdir)
            return {"ok": True, "screens": screens, "source": "live-capture", "log": os.path.join(art, "flutter_integration_test.log")}
        source = f"reused-after-capture-failed(rc={rc}, log={log_path})"
    src = latest_capture_dir(cfg)
    if not src:
        return {"ok": False, "screens": [], "source": source,
                "error": "live capture failed and no capture is newer than the app's latest commit; see capture.log"}
    screens = _copy_screens(src, cdir)
    return {"ok": bool(screens), "screens": screens, "source": f"{source}:{src}"}


# ── lint ────────────────────────────────────────────────────────────────────

def lint_text(text):
    """Return a list of problems with one customer-facing string."""
    errs = []
    t = str(text or "")
    if EMOJI_RE.search(t):
        errs.append("contains an emoji")
    words = re.findall(r"[A-Za-zÇĞİÖŞÜçğıöşü]+", t)
    eng = sorted({w for w in words if w.lower() in ENGLISH_WORDS and w.lower() != str(_app_name()).lower()})
    if eng:
        errs.append("English word(s): " + ", ".join(eng))
    low = t.lower()
    fill = [p for p in FILLER_PHRASES if p in low]
    if fill:
        errs.append("filler phrase(s): " + ", ".join(fill))
    return errs


def lint(cdir):
    """Validate ideas.json + posters.json in a scout idea set. Returns a list of error strings."""
    cdir = os.path.abspath(cdir)
    errs = []
    try:
        with open(os.path.join(cdir, "ideas.json"), "r", encoding="utf-8") as f:
            ideas = json.load(f)
    except Exception as e:
        return [f"ideas.json unreadable: {e}"]
    items = ideas.get("ideas") or []
    if not 2 <= len(items) <= 8:
        errs.append("ideas.json needs 2-8 ideas")
    for i, it in enumerate(items, 1):
        scr = it.get("screen", "")
        if not scr or not os.path.exists(os.path.join(cdir, scr)):
            errs.append(f"idea {i}: screen '{scr}' is not a captured app screenshot")
        for k in IDEA_COPY_FIELDS:
            errs += [f"idea {i} {k}: {e}" for e in lint_text(it.get(k, ""))]
    try:
        with open(os.path.join(cdir, "posters.json"), "r", encoding="utf-8") as f:
            posters = json.load(f)
    except Exception as e:
        return errs + [f"posters.json unreadable: {e}"]
    if posters.get("style") != "pixel":
        errs.append('posters.json must set "style": "pixel"')
    if (posters.get("language") or "tr") != "tr":
        errs.append("posters.json language must be tr")
    for i, p in enumerate(posters.get("posters") or [], 1):
        scr = p.get("screenshot", "")
        if not scr or not os.path.exists(os.path.join(cdir, scr)):
            errs.append(f"poster {i}: screenshot '{scr}' missing (every scout poster shows a real app screen)")
        if len(str(p.get("slogan", "")).split()) > 6:
            errs.append(f"poster {i}: slogan longer than 6 words")
        for k in COPY_FIELDS:
            errs += [f"poster {i} {k}: {e}" for e in lint_text(p.get(k, ""))]
    if not posters.get("posters"):
        errs.append("posters.json has no posters")
    for k, v in (posters.get("captions") or {}).items():
        errs += [f"caption {k}: {e}" for e in lint_text(v)]
    for h in posters.get("hashtags") or []:
        errs += [f"hashtag {h}: {e}" for e in lint_text(h.lstrip("#"))]
    return errs


def render(cdir):
    errs = lint(cdir)
    if errs:
        return {"ok": False, "errors": errs}
    import poster_render
    files, item = poster_render.render_campaign(cdir)
    return {"ok": True, "files": [f for f, _ in files], "previewUrl": (item or {}).get("previewUrl")}


# ── instruction + dispatch ──────────────────────────────────────────────────

def instruction(sid, cfg=None):
    cfg = cfg or scout_cfg()
    cdir = os.path.join(CAMPAIGNS_DIR, sid)
    me = os.path.join(ENGINE_DIR, "scout.py")
    cfimg = os.path.join(ENGINE_DIR, "cf_image.py")
    return f"""{sid}: CONTENT SCOUT RUN (Iris). Study the REAL app and turn what you see into one idea set + pixel posters.
Read first: idea file `{app_path(cfg, 'ideasSpec')}` (sections 5 and 7 are binding), `{app_path(cfg, 'designSpec')}`,
the pixel olive logo `{app_path(cfg, 'logo')}` and the Jersey 10 font `{app_path(cfg, 'font')}` (the renderer uses both).

1. Capture real screens: `python3 "{me}" capture "{cdir}"`. It boots an isolated simulator, runs the app against the local Firebase
   emulators (seeded demo data) and saves `screens/scene_NN.png`; it waits for the studio heavy-job slot, do not cancel it.
   If it prints ok=false, STOP: do not reuse old screens, mockups or AI images. Finish with a short English failure report
   quoting the last 15 lines of `{cdir}/capture.log` (the operator fixes the capture). Screens must show the app as it is today. Open every screen PNG and note what is really on it (bag cards, prices, map pins, QR, impact counters, badges).
2. Write `{cdir}/ideas.json`: {{"id": "{sid}", "language": "tr", "capturedFrom": "<source printed by capture>",
   "ideas": [{cfg.get('ideasPerRun', 4)} × {{"title", "screen": "screens/scene_NN.png", "angle", "format": "poster|reel|carousel",
   "hook", "copy", "why"}}]}}. Every idea is anchored on ONE real screen and something the app really does (status YAPILDI in the idea file).
   Pick from the idea file's marketing direction (messages, offers and local angles it lists).
   No invented prices, ratings, user counts or testimonials.
3. Write `{cdir}/posters.json` for the {cfg.get('postersPerRun', 3)} strongest ideas: {{"id": "{sid}", "title", "language": "tr", "style": "pixel",
   "pillar": "scout", "formats": ["story", "feed"], "hook_score": 1-10 honest,
   "posters": [{{"screenshot": "screens/scene_NN.png", "slogan": "≤6 words", "subline": "≤8 words", "badge": "≤3 words or empty", "cta": "≤3 words"}}],
   "captions": {{"instagram", "tiktok"}}, "hashtags": [4-6 hashtags in the configured language]}}.
   Optional text-free background accent: `python3 "{cfimg}" generate "<pixel-art pattern prompt, no text>" "{cdir}/bg_NN.png" --size 1080x1920`.
4. COPY RULES (lint enforces them): the configured language only, natural local voice, no mixed-language words, NO emojis,
   no filler or hype words, short and functional like the app itself.
5. `python3 "{me}" lint "{cdir}"` until it prints ok, then `python3 "{me}" render "{cdir}"` (queues the posters for operator approval).
   Open 1-2 rendered PNGs and check the screen, text and logo are readable.
6. Append one line to `{os.path.join(PROJECT_ROOT, 'collaboration', 'media', 'content_calendar.md')}`: date | {sid} | scout ideas | screens used | status.
RULES: never publish or post anywhere; do not use Safari; do not edit the app's source code; do not write video scripts (Nova does);
finish with a short English summary listing the screens used, the ideas and the rendered posters."""


def _load_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"lastRunTs": 0, "runs": 0}


def _save_state(st):
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = STATE_PATH + f".tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=2)
    os.replace(tmp, STATE_PATH)


def dispatch(force=False, now=None, cfg=None):
    """Queue one scout run. Without force, respects enabled flag, quiet hours, interval and an already queued run."""
    import agy_ctl
    cfg = cfg or scout_cfg()
    now = now or datetime.now()
    if not force:
        if not cfg.get("enabled"):
            return None
        quiet = cfg.get("quietHours") or []
        if len(quiet) == 2 and (quiet[0] <= now.hour < quiet[1] if quiet[0] < quiet[1] else (now.hour >= quiet[0] or now.hour < quiet[1])):
            return None
        if time.time() - float(_load_state().get("lastRunTs", 0)) < float(cfg.get("intervalMinutes", 1440)) * 60:
            return None
    if agy_ctl.has_pending_command(ROLE):
        return None
    sid = f"SCOUT-{now.strftime('%Y%m%d-%H%M')}"
    cmd = agy_ctl.dispatch_command(ROLE, instruction(sid, cfg), task_id=sid, from_role="scout" if not force else "operator")
    st = _load_state()
    st.update({"lastRunTs": time.time(), "runs": int(st.get("runs", 0)) + 1, "lastRun": sid})
    _save_state(st)
    return cmd


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    verb = argv[0]
    if verb == "capture" and len(argv) > 1:
        res = capture(argv[1], reuse="--reuse" in argv)
    elif verb == "lint" and len(argv) > 1:
        errs = lint(argv[1])
        res = {"ok": not errs, "errors": errs}
    elif verb == "render" and len(argv) > 1:
        res = render(argv[1])
    elif verb == "dispatch":
        cmd = dispatch(force="--force" in argv)
        res = {"ok": bool(cmd), "command": (cmd or {}).get("id"), "task": (cmd or {}).get("task_id")}
    elif verb == "instruction" and len(argv) > 1:
        print(instruction(argv[1]))
        return 0
    else:
        print(__doc__)
        return 2
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
