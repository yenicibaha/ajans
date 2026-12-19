#!/usr/bin/env python3
"""
AJANS Reels & Marketing Pipeline State Store (engine/media_factory.py)

Clean, lightweight pipeline state manager for Reels Studio v2 (Remotion 9:16),
Nova (slogan posters & scripts), Iris (real-app scout), and Kai (video director).
The legacy Adobe Firefly / English SVG reel generator is permanently retired.
"""

import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MEDIA_DIR = os.path.join(PROJECT_ROOT, "collaboration", "media")
PREVIEWS_DIR = os.path.join(MEDIA_DIR, "previews")
PIPELINE_FILE = os.path.join(MEDIA_DIR, "pipeline.json")
BRAND_BRAIN_FILE = os.path.join(PROJECT_ROOT, "specs", "brand_brain.json")

LEGACY_REEL_RETIRED = (
    "The legacy Firefly + Cloudflare reel generator is retired. Use Reels Studio "
    "(engine/reels_studio.py or engine/video_script.py brief) to draft, edit, and render 9:16 Remotion Reels."
)


def utc_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _atomic_write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def ensure_brand_brain(project_root=PROJECT_ROOT):
    """Load Brand Brain JSON or synthesize clean defaults from specs/PRD.md."""
    bb_path = os.path.join(project_root, "specs", "brand_brain.json")
    if os.path.exists(bb_path):
        try:
            with open(bb_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass

    app_name = "Zeytin"
    one_liner = "İzmir sürpriz paket ve gıda kurtarma platformu"
    prd_path = os.path.join(project_root, "specs", "PRD.md")
    if os.path.exists(prd_path):
        try:
            with open(prd_path, "r", encoding="utf-8", errors="replace") as f:
                txt = f.read()
            m_name = re.search(r"\*\*Project Name:\*\*\s*([^\n]+)", txt, re.I) or re.search(r"^#\s+([^\n]+)", txt, re.M)
            m_goal = re.search(r"\*\*Goal:\*\*\s*([^\n]+)", txt, re.I)
            if m_name:
                app_name = re.sub(r"Product Requirements Document|\(PRD\)", "", m_name.group(1), flags=re.I).strip() or app_name
            if m_goal:
                one_liner = m_goal.group(1).strip()[:160]
        except Exception:
            pass

    return {
        "app": {
            "name": app_name,
            "one_liner": one_liner,
            "category": "Mobile Marketplace",
            "platforms": ["instagram_reels", "tiktok", "youtube_shorts"],
        },
        "voice": {
            "tone": ["warm", "local", "honest"],
            "language": "tr",
            "banned_claims": ["guaranteed profit", "instant miracle", "competitor slander"],
        },
        "visual": {
            "primary_engine": "AJANS Reels Studio v2 (Remotion 9:16 + Pooled Gemini/Orchestrator/Helium + FreeLLM TTS)",
            "palette": ["#4A7C3F", "#2F5227", "#C8A951", "#F4F1E8", "#1A1A1A", "#D7263D"],
        },
    }


def load_pipeline(project_root=PROJECT_ROOT):
    p_file = os.path.join(project_root, "collaboration", "media", "pipeline.json")
    if os.path.exists(p_file):
        try:
            with open(p_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "updatedAt": utc_iso(),
        "dailyBudgetUsd": float(os.environ.get("MEDIA_DAILY_BUDGET_USD") or 0.0),
        "spentTodayUsd": 0.0,
        "items": [],
    }


def create_campaign_reel(brief="", platform="tiktok", tier="T1", hook_type="problem_question", project_root=PROJECT_ROOT):
    """Hard-disabled legacy Firefly entry point kept so old callers fail closed cleanly."""
    return {"ok": False, "error": LEGACY_REEL_RETIRED, "retired": True}


def update_item_decision(content_id, decision, reason="", project_root=PROJECT_ROOT):
    """Operator decision gate: approve | reject | publish | delete (immutable item update)."""
    pipeline = load_pipeline(project_root)
    items = list(pipeline.get("items", []))
    if decision == "delete":
        filtered = [it for it in items if it.get("id") != content_id]
        if len(filtered) == len(items):
            return None
        next_pipe = {**pipeline, "items": filtered, "updatedAt": utc_iso()}
        _atomic_write(os.path.join(project_root, "collaboration", "media", "pipeline.json"), next_pipe)
        return {"ok": True, "id": content_id, "deleted": True}

    found = None
    next_items = []
    for it in items:
        if it.get("id") == content_id:
            updated = dict(it)
            if decision == "approve":
                updated["status"] = "APPROVED"
                updated["approvedAt"] = utc_iso()
            elif decision == "publish":
                updated["status"] = "PUBLISHED"
                updated["publishedAt"] = utc_iso()
            elif decision == "reject":
                updated["status"] = "QA_FAILED"
                updated["rejectionReason"] = str(reason or "Operator requested revision")[:160]
            found = updated
            next_items.append(updated)
        else:
            next_items.append(it)
    if found is not None:
        next_pipe = {**pipeline, "items": next_items, "updatedAt": utc_iso()}
        _atomic_write(os.path.join(project_root, "collaboration", "media", "pipeline.json"), next_pipe)
    return found


def get_media_factory_state(project_root=PROJECT_ROOT):
    pipeline = load_pipeline(project_root)
    brain = ensure_brand_brain(project_root)
    items = pipeline.get("items", [])
    remotion_ready = os.path.exists(
        os.path.join(project_root, "collaboration", "media", "remotion", "src", "UniversalReel.tsx")
    )
    return {
        "studioVersion": "2.0",
        "remotionReady": remotion_ready,
        "ffmpegAvailable": bool(shutil.which("ffmpeg") or os.path.exists("/opt/homebrew/bin/ffmpeg")),
        "cloudflareConfigured": bool(os.environ.get("CLOUDFLARE_ACCOUNT_ID") and os.environ.get("CLOUDFLARE_API_TOKEN")),
        "freellmConfigured": bool(os.environ.get("FREELLMAPI_KEY")),
        "brandName": brain["app"]["name"],
        "dailyBudgetUsd": pipeline.get("dailyBudgetUsd", 0.0),
        "spentTodayUsd": pipeline.get("spentTodayUsd", 0.0),
        "counts": {
            "scriptsWaiting": sum(1 for i in items if i.get("status") == "AWAITING_SCRIPT_APPROVAL"),
            "rendering": sum(1 for i in items if i.get("status") in ("SCRIPT_REQUESTED", "SCRIPT_APPROVED", "RENDERING")),
            "reviewWaiting": sum(1 for i in items if i.get("status") == "AWAITING_APPROVAL"),
            "videosReady": sum(1 for i in items if i.get("kind") == "video" and i.get("videoUrl")),
        },
        "items": items[:20],
    }


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "status":
        print(json.dumps(get_media_factory_state(), indent=2, ensure_ascii=False))
    elif cmd == "create":
        brief_arg = sys.argv[2] if len(sys.argv) > 2 else ""
        plat_arg = sys.argv[3] if len(sys.argv) > 3 else "tiktok"
        tier_arg = sys.argv[4] if len(sys.argv) > 4 else "T1"
        print(json.dumps(create_campaign_reel(brief_arg, platform=plat_arg, tier=tier_arg), indent=2, ensure_ascii=False))
        sys.exit(1)
    elif cmd in ("approve", "reject", "publish", "delete"):
        cid_arg = sys.argv[2] if len(sys.argv) > 2 else ""
        rsn_arg = " ".join(sys.argv[3:]) if len(sys.argv) > 3 else ""
        res = update_item_decision(cid_arg, cmd, rsn_arg)
        print(json.dumps(res or {"ok": False, "error": "Not found"}, indent=2, ensure_ascii=False))
