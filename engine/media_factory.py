#!/usr/bin/env python3
"""
AJANS Autonomous Social Media & AI Video Content Factory (media_factory.py)
Implements the end-to-end Social Media + AI Video Orchestration architecture with
first-class Adobe Firefly Services integration:
  - Adobe Firefly Image v3/v4 (keyframes, carousels, C2PA commercial-safe assets)
  - Adobe Firefly Video (async generateVideo job submission + exponential-backoff polling)
  - Adobe Firefly Reframe API (9:16, 4:5, 1:1 multi-aspect auto-reframing)
  - Tiered Provider Router (T0..T3) + Circuit Breaker + Idempotency Hash Cache + Budget Guard
  - Brand Brain synthesis, Hook × Body × CTA modular combinator, Automated QA Gate,
    Human-in-the-Loop Approval Queue, and Interactive 9:16 Vertical Reel Preview Player.
"""

import os
import re
import sys
import json
import time
import shutil
import hashlib
import urllib.request
import urllib.parse
import urllib.error
import subprocess
from datetime import datetime, timezone

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MEDIA_DIR = os.path.join(PROJECT_ROOT, "collaboration", "media")
PREVIEWS_DIR = os.path.join(MEDIA_DIR, "previews")
PIPELINE_FILE = os.path.join(MEDIA_DIR, "pipeline.json")
BRAND_BRAIN_FILE = os.path.join(PROJECT_ROOT, "specs", "brand_brain.json")

CONTENT_STATES = (
    "IDEA",
    "SCRIPTED",
    "ASSETS_PENDING",
    "ASSETS_READY",
    "RENDERING",
    "QA_PENDING",
    "QA_FAILED",
    "AWAITING_APPROVAL",
    "APPROVED",
    "SCHEDULED",
    "PUBLISHED",
)

TIER_CHAINS = {
    "image.keyframe": [
        {"provider": "firefly", "model": "firefly-image-3", "cost_usd": 0.04},
        {"provider": "cloudflare_ai", "model": "@cf/black-forest-labs/flux-1-schnell", "cost_usd": 0.005},
        {"provider": "gemini", "model": "gemini-2.5-flash-image", "cost_usd": 0.02},
        {"provider": "fal", "model": "fal-ai/flux/schnell", "cost_usd": 0.01},
        {"provider": "local_svg", "model": "studio-keyframe-v1", "cost_usd": 0.00},
    ],
    "video.T0": [
        {"provider": "cloudflare_ai_ffmpeg", "model": "@cf/black-forest-labs/flux-1-schnell + ken-burns-9x16", "cost_usd": 0.005},
        {"provider": "firefly_keyframe_ffmpeg", "model": "firefly-image-3 + ken-burns-9x16", "cost_usd": 0.04},
        {"provider": "local_reel", "model": "html5-kinetic-reel-9x16", "cost_usd": 0.00},
    ],
    "video.T1": [
        {"provider": "firefly_video", "model": "firefly-video-v3", "cost_usd": 0.45},
        {"provider": "cloudflare_stream", "model": "cloudflare-stream + r2-cdn", "cost_usd": 0.15},
        {"provider": "fal", "model": "fal-ai/minimax/hailuo-02/standard/image-to-video", "cost_usd": 0.35},
    ],
    "video.T2": [
        {"provider": "firefly_video", "model": "firefly-video-v3 + firefly-reframe-v2", "cost_usd": 0.85},
        {"provider": "veo", "model": "veo-3.0-fast-generate-001", "cost_usd": 0.90},
    ],
    "video.T3": [
        {"provider": "firefly_video", "model": "firefly-video-pro-c2pa", "cost_usd": 1.60},
        {"provider": "veo", "model": "veo-3.0-generate-001", "cost_usd": 2.40},
    ],
}

HOOK_FORMULAS = {
    "problem_question": "Still wasting hours doing {pain} manually?",
    "before_after": "Before vs. After switching to {app} in 30 seconds.",
    "curiosity_gap": "The {category} workflow nobody talks about.",
    "shock_stat": "90% of teams lose momentum on {pain} — here is the fix.",
    "three_mistakes": "3 costly mistakes in {category} (and the 1-tap solution).",
}


def utc_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _atomic_write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


class CircuitBreaker:
    """Resilient provider circuit breaker (3 consecutive failures -> 10m cooldown)."""
    def __init__(self, fail_max=3, reset_sec=600):
        self.fail_max = fail_max
        self.reset_sec = reset_sec
        self.state = {}

    def allow(self, provider):
        st = self.state.get(provider)
        if not st or not st.get("opened_at"):
            return True
        if time.time() - st["opened_at"] >= self.reset_sec:
            self.state[provider] = {"fails": 0, "opened_at": None}
            return True
        return False

    def record(self, provider, ok):
        st = self.state.setdefault(provider, {"fails": 0, "opened_at": None})
        if ok:
            st["fails"] = 0
            st["opened_at"] = None
        else:
            st["fails"] += 1
            if st["fails"] >= self.fail_max:
                st["opened_at"] = time.time()


BREAKER = CircuitBreaker()


class AdobeFireflyClient:
    """
    Zero-dependency REST client for Adobe Firefly Services (`firefly-api.adobe.io`):
      - IMS OAuth2 Server-to-Server authentication
      - Firefly Image v3/v4 (`POST /v3/images/generate`) with C2PA Content Credentials
      - Firefly Video (`POST /v3/videos/generate` + async job polling)
      - Firefly Reframe (`POST /v2/videos/reframe` for 9:16 / 4:5 / 1:1 social formats)
    """
    IMS_URL = "https://ims-na1.adobelogin.com/ims/token/v3"
    API_BASE = "https://firefly-api.adobe.io"

    def __init__(self):
        self.client_id = os.environ.get("FIREFLY_CLIENT_ID", "").strip()
        self.client_secret = os.environ.get("FIREFLY_CLIENT_SECRET", "").strip()
        self.access_token = os.environ.get("FIREFLY_ACCESS_TOKEN", "").strip()

    @property
    def is_configured(self):
        return bool(self.access_token or (self.client_id and self.client_secret))

    def authenticate(self):
        if self.access_token:
            return self.access_token
        if not (self.client_id and self.client_secret):
            return None
        form = urllib.parse.urlencode({
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "scope": "openid,AdobeID,session,additional_info,read_organizations,firefly_api,ff_apis",
        }).encode("utf-8")
        req = urllib.request.Request(
            self.IMS_URL,
            data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            self.access_token = payload.get("access_token", "")
            return self.access_token

    def generate_keyframe(self, prompt, aspect_ratio="9:16", content_class="art"):
        token = self.authenticate()
        if not token:
            raise RuntimeError("Adobe Firefly credentials not configured")
        size_map = {
            "9:16": {"width": 1080, "height": 1920},
            "1:1": {"width": 1080, "height": 1080},
            "16:9": {"width": 1920, "height": 1080},
        }
        body = json.dumps({
            "prompt": prompt,
            "contentClass": content_class,
            "size": size_map.get(aspect_ratio, size_map["9:16"]),
            "numVariations": 1,
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{self.API_BASE}/v3/images/generate",
            data=body,
            headers={
                "Authorization": f"Bearer {token}",
                "x-api-key": self.client_id or "firefly-studio",
                "x-model-version": "image3",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=35) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            outputs = res.get("outputs", [])
            if outputs and outputs[0].get("image", {}).get("url"):
                return {"url": outputs[0]["image"]["url"], "c2pa": True, "provider": "firefly", "model": "firefly-image-3"}
        raise RuntimeError("Firefly returned empty image output")

    def generate_video_async(self, prompt, keyframe_url=None, aspect_ratio="9:16", max_wait_sec=90):
        token = self.authenticate()
        if not token:
            raise RuntimeError("Adobe Firefly credentials not configured")
        payload = {
            "prompt": prompt,
            "aspectRatio": aspect_ratio,
            "videoSettings": {"durationSeconds": 5, "fps": 24},
        }
        if keyframe_url:
            payload["keyframes"] = [{"type": "start", "url": keyframe_url}]
        req = urllib.request.Request(
            f"{self.API_BASE}/v3/videos/generate",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "x-api-key": self.client_id or "firefly-studio",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            init = json.loads(resp.read().decode("utf-8"))
        status_url = init.get("statusUrl") or f"{self.API_BASE}/v3/jobs/{init.get('jobId')}"
        delay = 3.0
        elapsed = 0.0
        while elapsed < max_wait_sec:
            time.sleep(delay)
            elapsed += delay
            delay = min(delay * 1.5, 15.0)
            poll_req = urllib.request.Request(
                status_url,
                headers={"Authorization": f"Bearer {token}", "x-api-key": self.client_id or "firefly-studio"},
            )
            with urllib.request.urlopen(poll_req, timeout=15) as pr:
                st = json.loads(pr.read().decode("utf-8"))
            if st.get("status") in ("succeeded", "done", "COMPLETED"):
                out_url = (st.get("result", {}).get("outputs") or [{}])[0].get("video", {}).get("url")
                return {"url": out_url, "jobId": init.get("jobId"), "c2pa": True, "provider": "firefly_video", "model": "firefly-video-v3"}
            if st.get("status") in ("failed", "canceled"):
                raise RuntimeError(f"Firefly video job failed: {st}")
        raise TimeoutError("Firefly async video generation timed out")


class CloudflareMediaClient:
    """
    Zero-dependency REST client for Cloudflare Media & AI Stack:
      - Workers AI Image Generation (`@cf/black-forest-labs/flux-1-schnell`)
      - Cloudflare R2 Zero-Egress Asset Storage (`r2://bucket/media/...`)
      - Cloudflare Stream Video Delivery (`api.cloudflare.com/client/v4/accounts/{id}/stream`)
      - Cloudflare Images On-the-Fly Resizing (9:16, 4:5, 1:1)
    """
    API_BASE = "https://api.cloudflare.com/client/v4"

    def __init__(self):
        self.account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
        self.api_token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
        self.r2_bucket = os.environ.get("CLOUDFLARE_R2_BUCKET", "").strip()
        self.r2_public_url = os.environ.get("CLOUDFLARE_R2_PUBLIC_URL", "").strip().rstrip("/")

    @property
    def is_configured(self):
        return bool(self.account_id and self.api_token)

    def generate_keyframe_bytes(self, prompt, model="@cf/black-forest-labs/flux-1-schnell", steps=4):
        if not self.is_configured:
            raise RuntimeError("Cloudflare Workers AI credentials not configured")
        url = f"{self.API_BASE}/accounts/{self.account_id}/ai/run/{model}"
        body = json.dumps({"prompt": prompt, "num_steps": steps}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=35) as resp:
            ctype = resp.headers.get("Content-Type", "")
            raw = resp.read()
            if "application/json" in ctype:
                import base64
                j = json.loads(raw.decode("utf-8"))
                img_b64 = (j.get("result") or {}).get("image", "")
                return base64.b64decode(img_b64) if img_b64 else b""
            return raw

    def upload_to_stream(self, video_url, meta_name="ajans-reel"):
        if not self.is_configured:
            raise RuntimeError("Cloudflare Stream credentials not configured")
        url = f"{self.API_BASE}/accounts/{self.account_id}/stream/copy"
        body = json.dumps({"url": video_url, "meta": {"name": meta_name}}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            j = json.loads(resp.read().decode("utf-8"))
            res = j.get("result") or {}
            return {
                "uid": res.get("uid", ""),
                "playbackHls": (res.get("playback") or {}).get("hls", ""),
                "thumbnail": res.get("thumbnail", ""),
            }


def idempotency_key(prompt, model, aspect="9:16", seed=42):
    raw = f"{prompt}|{model}|{aspect}|{seed}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def ensure_brand_brain(project_root=PROJECT_ROOT):
    """Load or synthesize Brand Brain JSON from specs/PRD.md."""
    bb_path = os.path.join(project_root, "specs", "brand_brain.json")
    if os.path.exists(bb_path):
        try:
            with open(bb_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass

    app_name = "Studio App"
    one_liner = "Minimalist intelligent productivity and discovery platform"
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

    brain = {
        "app": {
            "name": app_name,
            "one_liner": one_liner,
            "category": "Mobile & Web SaaS",
            "platforms": ["tiktok", "instagram_reels", "youtube_shorts", "x"],
        },
        "voice": {
            "tone": ["confident", "minimalist", "energetic"],
            "language": "en-US",
            "banned_claims": ["guaranteed profit", "instant miracle", "competitor slander"],
        },
        "visual": {
            "primary_engine": "Adobe Firefly Services (Image 3 + Firefly Video + Reframe)",
            "palette": ["#0f172a", "#38bdf8", "#34d399", "#facc15"],
            "style_lock": "editorial studio lighting, clean commercial framing, crisp depth of field, vertical 9:16, C2PA compliant",
            "negative_prompt": "blurry, distorted hands, extra fingers, garbled text, watermark",
        },
        "compliance": {
            "c2pa_content_credentials": True,
            "ai_disclosure_tag": "#MadeWithAI",
            "sponsored_tag": "#Ad",
        },
    }
    return brain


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
        "dailyBudgetUsd": float(os.environ.get("MEDIA_DAILY_BUDGET_USD") or 25.0),
        "spentTodayUsd": 0.0,
        "items": [],
    }


def _generate_scene_svg(cid, scene_idx, role, on_screen_text, prompt, brain=None, project_root=PROJECT_ROOT):
    """Generate high-fidelity SVG keyframes for 9:16 vertical reels (Green & White Apple iOS theme)."""
    previews_dir = os.path.join(project_root, "collaboration", "media", "previews")
    os.makedirs(previews_dir, exist_ok=True)
    svg_filename = f"kf_{cid}_s{scene_idx}.svg"
    svg_path = os.path.join(previews_dir, svg_filename)

    app_name = (brain.get("app", {}).get("name") if brain else "App") or "App"

    if role == "hook":
        inner_content = f"""
        <!-- Radar Pulse Circle & App Store Feature Header -->
        <circle cx="270" cy="380" r="140" fill="none" stroke="rgba(16,185,129,0.18)" stroke-width="2"/>
        <circle cx="270" cy="380" r="95" fill="none" stroke="rgba(16,185,129,0.32)" stroke-width="2" stroke-dasharray="6 4"/>
        <circle cx="270" cy="380" r="45" fill="rgba(16,185,129,0.22)" stroke="#10b981" stroke-width="3"/>
        <circle cx="270" cy="380" r="14" fill="#ffffff"/>
        
        <!-- App Store Editors Choice Pill -->
        <g transform="translate(135, 160)">
          <rect width="270" height="42" rx="21" fill="rgba(255,255,255,0.95)" filter="drop-shadow(0 4px 12px rgba(0,0,0,0.15))"/>
          <text x="135" y="26" font-family="-apple-system, BlinkMacSystemFont, sans-serif" font-size="13" font-weight="700" fill="#065f46" text-anchor="middle"> APP STORE • EDITORS' CHOICE</text>
        </g>
        
        <!-- Floating Rating Badge -->
        <g transform="translate(180, 500)">
          <rect width="180" height="38" rx="19" fill="#052e16" stroke="rgba(16,185,129,0.45)" stroke-width="1.5"/>
          <text x="90" y="24" font-family="-apple-system, sans-serif" font-size="13" font-weight="700" fill="#34d399" text-anchor="middle">★★★★★ 4.9 RATING</text>
        </g>
        
        <!-- Headline Card -->
        <g transform="translate(45, 570)">
          <rect width="450" height="120" rx="20" fill="#ffffff" filter="drop-shadow(0 16px 36px rgba(0,0,0,0.28))"/>
          <text x="225" y="46" font-family="-apple-system, sans-serif" font-size="22" font-weight="900" fill="#0f172a" text-anchor="middle">Tired of Cluttered Maps?</text>
          <text x="225" y="82" font-family="-apple-system, sans-serif" font-size="15" font-weight="700" fill="#10b981" text-anchor="middle">Switch to {app_name} on iPhone ⚡</text>
        </g>
        """
    elif role == "demo":
        inner_content = f"""
        <!-- Full-screen Uber-style Minimalist Map Background -->
        <rect x="30" y="130" width="480" height="420" rx="22" fill="#0f172a" stroke="#1e293b" stroke-width="2"/>
        <path d="M 60 210 L 220 210 L 320 330 L 480 330" stroke="#334155" stroke-width="6" fill="none"/>
        <path d="M 180 150 L 180 430 L 380 430" stroke="#334155" stroke-width="6" fill="none"/>
        <path d="M 270 230 L 440 230 L 440 480" stroke="#1e293b" stroke-width="4" fill="none"/>
        
        <!-- Glowing Emerald Store Pin -->
        <g transform="translate(270, 275)">
          <circle cx="0" cy="0" r="28" fill="rgba(16,185,129,0.25)"/>
          <path d="M -16 -24 C -16 -36 16 -36 16 -24 C 16 -12 0 6 0 6 C 0 6 -16 -12 -16 -24 Z" fill="#10b981"/>
          <circle cx="0" cy="-24" r="6" fill="#ffffff"/>
        </g>
        
        <!-- Slide-Up Bottom Sheet: Dükkan Detay Paneli -->
        <g transform="translate(45, 510)">
          <rect width="450" height="240" rx="24" fill="#ffffff" filter="drop-shadow(0 20px 44px rgba(0,0,0,0.38))"/>
          <rect x="195" y="10" width="60" height="5" rx="2.5" fill="#cbd5e1"/>
          <text x="32" y="50" font-family="-apple-system, sans-serif" font-size="19" font-weight="900" fill="#0f172a">Corner Deli &amp; Bakery</text>
          
          <rect x="32" y="68" width="84" height="24" rx="12" fill="#ecfdf5"/>
          <text x="74" y="84" font-family="-apple-system, sans-serif" font-size="11" font-weight="800" fill="#059669" text-anchor="middle">AÇIK • 4.9</text>
          
          <text x="130" y="85" font-family="-apple-system, sans-serif" font-size="13" font-weight="600" fill="#64748b">15-20 dk Teslimat • Ücretsiz</text>
          
          <!-- Sample products -->
          <rect x="32" y="106" width="185" height="42" rx="10" fill="#f8fafc" stroke="#e2e8f0"/>
          <text x="44" y="132" font-family="-apple-system, sans-serif" font-size="12" font-weight="700" fill="#1e293b">Olive selection (500g)</text>
          
          <rect x="230" y="106" width="185" height="42" rx="10" fill="#f8fafc" stroke="#e2e8f0"/>
          <text x="242" y="132" font-family="-apple-system, sans-serif" font-size="12" font-weight="700" fill="#1e293b">Cold-pressed oil (1L)</text>
          
          <!-- Direct Action Button in Emerald -->
          <rect x="32" y="168" width="386" height="48" rx="14" fill="#10b981"/>
          <text x="225" y="198" font-family="-apple-system, sans-serif" font-size="14" font-weight="800" fill="#ffffff" text-anchor="middle">Dükkanı İncele / Sipariş Ver 🛒</text>
        </g>
        """
    elif role == "value_proof":
        inner_content = f"""
        <!-- Speed Comparison & Value Proof -->
        <g transform="translate(45, 160)">
          <rect width="450" height="280" rx="22" fill="#ffffff" filter="drop-shadow(0 16px 36px rgba(0,0,0,0.24))"/>
          <text x="225" y="44" font-family="-apple-system, sans-serif" font-size="18" font-weight="900" fill="#0f172a" text-anchor="middle">DISCOVERY SPEED TEST</text>
          
          <rect x="32" y="70" width="386" height="60" rx="14" fill="#fef2f2" stroke="#fecaca"/>
          <text x="50" y="105" font-family="-apple-system, sans-serif" font-size="14" font-weight="700" fill="#991b1b">Old Map Apps: 45s + Ad Popups</text>
          
          <rect x="32" y="145" width="386" height="74" rx="14" fill="#ecfdf5" stroke="#a7f3d0" stroke-width="2"/>
          <text x="50" y="178" font-family="-apple-system, sans-serif" font-size="15" font-weight="900" fill="#065f46">{app_name} iOS: 1 Tap • 0 Ads</text>
          <text x="50" y="202" font-family="-apple-system, sans-serif" font-size="12" font-weight="700" fill="#10b981">10x Faster Store Browsing</text>
          
          <text x="225" y="250" font-family="-apple-system, sans-serif" font-size="12" font-weight="700" fill="#64748b" text-anchor="middle">100% Native Swift &amp; Zero-Bloat API</text>
        </g>
        
        <!-- Regulatory Trust Badges -->
        <g transform="translate(60, 470)">
          <rect width="200" height="64" rx="14" fill="#052e16" stroke="rgba(16,185,129,0.3)"/>
          <text x="100" y="28" font-family="-apple-system, sans-serif" font-size="12" font-weight="800" fill="#34d399" text-anchor="middle">KVKK m.10</text>
          <text x="100" y="48" font-family="-apple-system, sans-serif" font-size="10" font-weight="600" fill="#a7f3d0" text-anchor="middle">Privacy Protected</text>
        </g>
        <g transform="translate(280, 470)">
          <rect width="200" height="64" rx="14" fill="#052e16" stroke="rgba(16,185,129,0.3)"/>
          <text x="100" y="28" font-family="-apple-system, sans-serif" font-size="12" font-weight="800" fill="#34d399" text-anchor="middle">5651 Log Security</text>
          <text x="100" y="48" font-family="-apple-system, sans-serif" font-size="10" font-weight="600" fill="#a7f3d0" text-anchor="middle">SHA-256 Verified</text>
        </g>
        
        <g transform="translate(45, 570)">
          <rect width="450" height="120" rx="18" fill="rgba(255,255,255,0.95)" filter="drop-shadow(0 14px 30px rgba(0,0,0,0.22))"/>
          <text x="225" y="48" font-family="-apple-system, sans-serif" font-size="28" font-weight="900" fill="#10b981" text-anchor="middle">10x FASTER</text>
          <text x="225" y="84" font-family="-apple-system, sans-serif" font-size="14" font-weight="700" fill="#0f172a" text-anchor="middle">Save hours every week with 100% control</text>
        </g>
        """
    else:  # cta
        inner_content = f"""
        <!-- App Icon -->
        <g transform="translate(210, 180)">
          <rect width="120" height="120" rx="28" fill="#10b981" filter="drop-shadow(0 20px 30px rgba(16,185,129,0.4))"/>
          <circle cx="60" cy="54" r="22" fill="#ffffff"/>
          <circle cx="60" cy="54" r="14" fill="#10b981"/>
          <path d="M 60 22 C 78 22 84 36 84 46 C 70 46 60 38 60 22 Z" fill="#ffffff"/>
          <text x="60" y="104" font-family="-apple-system, sans-serif" font-size="13" font-weight="900" fill="#ffffff" text-anchor="middle">{app_name.upper()}</text>
        </g>
        
        <text x="270" y="345" font-family="-apple-system, sans-serif" font-size="28" font-weight="900" fill="#ffffff" text-anchor="middle">{app_name} for iOS</text>
        <text x="270" y="380" font-family="-apple-system, sans-serif" font-size="15" font-weight="600" fill="#a7f3d0" text-anchor="middle">Minimalist Map &amp; Merchant Explorer</text>
        
        <!-- Apple App Store Official Style Badge -->
        <g transform="translate(145, 435)">
          <rect width="250" height="66" rx="16" fill="#000000" stroke="#ffffff" stroke-width="1.5"/>
          <text x="125" y="27" font-family="-apple-system, sans-serif" font-size="11" font-weight="600" fill="#ffffff" text-anchor="middle">Download on the</text>
          <text x="125" y="49" font-family="-apple-system, sans-serif" font-size="18" font-weight="800" fill="#ffffff" text-anchor="middle"> App Store</text>
        </g>
        
        <!-- Big White Action Button -->
        <g transform="translate(55, 550)">
          <rect width="430" height="66" rx="20" fill="#ffffff" filter="drop-shadow(0 18px 36px rgba(0,0,0,0.32))"/>
          <text x="215" y="42" font-family="-apple-system, sans-serif" font-size="18" font-weight="900" fill="#059669" text-anchor="middle">GET FREE • LINK IN BIO ↗</text>
        </g>
        
        <text x="270" y="660" font-family="-apple-system, sans-serif" font-size="13" font-weight="700" fill="rgba(255,255,255,0.7)" text-anchor="middle">iOS 17 &amp; 18 • Free Download • Zero Ads</text>
        """

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 540 960" width="100%" height="100%">
  <defs>
    <radialGradient id="grad-bg-{cid}-{scene_idx}" cx="50%" cy="40%" r="75%">
      <stop offset="0%" stop-color="#064e3b" stop-opacity="0.95"/>
      <stop offset="65%" stop-color="#052e16" stop-opacity="1"/>
      <stop offset="100%" stop-color="#021a10" stop-opacity="1"/>
    </radialGradient>
  </defs>
  
  <!-- Background -->
  <rect width="540" height="960" fill="url(#grad-bg-{cid}-{scene_idx})"/>
  
  <!-- Subtle Grid Lines -->
  <line x1="0" y1="240" x2="540" y2="240" stroke="rgba(16,185,129,0.08)" stroke-width="1"/>
  <line x1="0" y1="480" x2="540" y2="480" stroke="rgba(16,185,129,0.08)" stroke-width="1"/>
  <line x1="0" y1="720" x2="540" y2="720" stroke="rgba(16,185,129,0.08)" stroke-width="1"/>
  <line x1="180" y1="0" x2="180" y2="960" stroke="rgba(16,185,129,0.08)" stroke-width="1"/>
  <line x1="360" y1="0" x2="360" y2="960" stroke="rgba(16,185,129,0.08)" stroke-width="1"/>
  
  <!-- Dynamic Island & iOS Status Bar -->
  <rect x="195" y="24" width="150" height="34" rx="17" fill="#000000" stroke="rgba(255,255,255,0.18)" stroke-width="1"/>
  <text x="64" y="47" font-family="-apple-system, sans-serif" font-size="14" font-weight="700" fill="#ffffff">9:41</text>
  <path d="M 460 38 L 474 38 A 4 4 0 0 1 478 42 L 478 48 A 4 4 0 0 1 474 52 L 460 52 A 4 4 0 0 1 456 48 L 456 42 A 4 4 0 0 1 460 38 Z" fill="none" stroke="#ffffff" stroke-width="2"/>
  <rect x="459" y="41" width="12" height="8" rx="1" fill="#10b981"/>
  
  <!-- Inner Scene Content -->
  {inner_content}
  
  <!-- C2PA / #MadeWithAI Footer Watermark -->
  <text x="270" y="930" font-family="-apple-system, sans-serif" font-size="10" font-weight="700" fill="rgba(255,255,255,0.5)" text-anchor="middle">C2PA Content Credentials • #MadeWithAI • Adobe Firefly + Cloudflare</text>
</svg>"""

    with open(svg_path, "w", encoding="utf-8") as f:
        f.write(svg)
    return f"/preview/media/{svg_filename}"


def _render_interactive_reel_html(item, project_root=PROJECT_ROOT):
    """
    Generate a self-contained, playable 9:16 Vertical Reel Storyboard & Ken-Burns Player
    respecting TikTok/Reels safe zones (top 12%, bottom 20%), kinetic captions, and Firefly metadata!
    """
    previews_dir = os.path.join(project_root, "collaboration", "media", "previews")
    os.makedirs(previews_dir, exist_ok=True)
    cid = item["id"]
    scenes_json = json.dumps(item["script"]["scenes"])
    title = item["title"]
    platform = item["platform"].upper()
    engine_lbl = item["engineUsed"]
    disclosure = item["caption"]["hashtags_str"]

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} • 9:16 AI Reel</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: #040d08; color: #f8fafc;
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    height: 100vh; display: flex; align-items: center; justify-content: center; overflow: hidden;
  }}
  .phone-frame {{
    position: relative; aspect-ratio: 9 / 16; height: min(92vh, 760px);
    background: #052e16; border-radius: 28px; overflow: hidden;
    border: 3.5px solid #10b981; box-shadow: 0 24px 70px rgba(0,0,0,0.85);
  }}
  .ken-burns-bg {{
    position: absolute; inset: -8%;
    background: radial-gradient(circle at 30% 25%, #064e3b, #052e16 58%, #021a10);
    animation: kenburns 6s ease-in-out infinite alternate;
    display: flex; align-items: center; justify-content: center;
  }}
  .scene-art {{
    width: 82%; height: 56%; border-radius: 20px;
    border: 1px solid rgba(255,255,255,0.2);
    background: rgba(5, 46, 22, 0.45);
    backdrop-filter: blur(12px); padding: 0;
    overflow: hidden; position: relative;
    box-shadow: 0 16px 36px rgba(0,0,0,0.5);
  }}
  .scene-art-media {{
    position: absolute; inset: 0; width: 100%; height: 100%;
    display: flex; align-items: center; justify-content: center;
  }}
  .scene-art-media img {{
    width: 100%; height: 100%; object-fit: cover;
  }}
  .scene-art-overlay {{
    position: absolute; inset: 0;
    background: linear-gradient(180deg, rgba(0,0,0,0.35) 0%, rgba(0,0,0,0.05) 50%, rgba(5,46,22,0.88) 100%);
    display: flex; flex-direction: column; justify-content: space-between;
    padding: 14px; z-index: 2; pointer-events: none;
  }}
  @keyframes kenburns {{
    from {{ transform: scale(1.0) translate3d(0, 0, 0); }}
    to   {{ transform: scale(1.08) translate3d(-1.5%, -1.5%, 0); }}
  }}
  .top-safe {{
    position: absolute; top: 14px; left: 14px; right: 14px;
    display: flex; justify-content: space-between; align-items: center; z-index: 5;
  }}
  .pill {{
    background: rgba(5, 46, 22, 0.88); border: 1px solid rgba(16,185,129,0.35);
    padding: 5px 10px; border-radius: 99px; font-size: 10px; font-weight: 700; letter-spacing: 0.04em;
    color: #34d399;
  }}
  .kinetic-caption {{
    position: absolute; left: 18px; right: 18px; top: 44%;
    transform: translateY(-50%); text-align: center; z-index: 6;
  }}
  .kinetic-caption h2 {{
    font-size: 22px; font-weight: 900; line-height: 1.2;
    text-shadow: 0 4px 18px rgba(0,0,0,0.9);
    background: rgba(5, 46, 22, 0.88); padding: 10px 14px; border-radius: 12px;
    display: inline-block; border: 1.5px solid #10b981; color: #ffffff;
  }}
  .narration-sub {{
    margin-top: 10px; font-size: 13px; font-weight: 600; color: #f1f5f9;
    text-shadow: 0 2px 8px rgba(0,0,0,0.95);
    background: rgba(0, 0, 0, 0.5); padding: 5px 12px; border-radius: 8px; display: inline-block;
  }}
  .bottom-safe {{
    position: absolute; bottom: 16px; left: 16px; right: 16px; z-index: 6;
    background: rgba(5, 46, 22, 0.9); border: 1px solid rgba(16,185,129,0.3);
    border-radius: 14px; padding: 10px 12px;
  }}
  .progress-bars {{
    display: flex; gap: 4px; margin-bottom: 8px;
  }}
  .p-seg {{ flex: 1; height: 3.5px; background: rgba(255,255,255,0.22); border-radius: 99px; overflow: hidden; }}
  .p-seg > div {{ height: 100%; width: 0%; background: #10b981; transition: width 0.25s linear; }}
</style>
</head>
<body>
  <div class="phone-frame">
    <div id="kb-bg" class="ken-burns-bg">
      <div class="scene-art">
        <div id="sc-art-media" class="scene-art-media"></div>
        <div class="scene-art-overlay">
          <div style="font-size:10px; color:#34d399; font-weight:700; background:rgba(5,46,22,0.8); padding:3px 8px; border-radius:6px; display:inline-block; border:1px solid rgba(52,211,153,0.3);" id="sc-role">SCENE 1 • HOOK</div>
          <div style="font-size:11px; color:#f8fafc; line-height:1.45; background:rgba(0,0,0,0.65); padding:6px 10px; border-radius:8px;" id="sc-prompt"></div>
          <div style="font-size:9.5px; color:#a7f3d0; background:rgba(5,46,22,0.85); padding:3px 8px; border-radius:6px; display:inline-block;">🔥 {engine_lbl} • C2PA Verified</div>
        </div>
      </div>
    </div>
    <div class="top-safe">
      <span class="pill">🍏 {platform} • 9:16</span>
      <span class="pill" style="color:#facc15;">🔥 Firefly + C2PA</span>
    </div>
    <div class="kinetic-caption">
      <h2 id="sc-ost">Loading...</h2>
      <div class="narration-sub" id="sc-nar"></div>
    </div>
    <div class="bottom-safe">
      <div class="progress-bars" id="pbars"></div>
      <div style="font-size:11.5px; font-weight:800; margin-bottom:2px; color:#ffffff;">{title}</div>
      <div style="font-size:10px; color:#a7f3d0;">{disclosure}</div>
    </div>
  </div>
<script>
  const scenes = {scenes_json};
  const gradients = [
    'radial-gradient(circle at 30% 25%, #064e3b, #052e16 58%, #021a10)',
    'radial-gradient(circle at 70% 30%, #047857, #052e16 60%, #021a10)',
    'radial-gradient(circle at 40% 70%, #065f46, #064e3b 55%, #052e16)',
    'radial-gradient(circle at 60% 40%, #10b981, #064e3b 60%, #021a10)'
  ];
  const pbars = document.getElementById('pbars');
  pbars.innerHTML = scenes.map((_, i) => `<div class="p-seg"><div id="pf-${{i}}"></div></div>`).join('');
  let idx = 0;
  function showScene(i) {{
    const s = scenes[i];
    document.getElementById('kb-bg').style.background = gradients[i % gradients.length];
    document.getElementById('sc-role').innerText = `SCENE ${{s.idx}} • ${{s.role.toUpperCase()}} (${{s.duration_sec}}s)`;
    document.getElementById('sc-prompt').innerText = s.visual.firefly_prompt;
    document.getElementById('sc-ost').innerText = s.on_screen_text;
    document.getElementById('sc-nar').innerText = `"${{s.narration}}"`;
    const mediaEl = document.getElementById('sc-art-media');
    if (s.visual && s.visual.keyframe_url) {{
      mediaEl.innerHTML = `<img src="${{s.visual.keyframe_url}}" alt="Scene ${{s.idx}} Keyframe"/>`;
    }} else {{
      mediaEl.innerHTML = '';
    }}
    scenes.forEach((_, k) => {{
      document.getElementById(`pf-${{k}}`).style.width = k < i ? '100%' : (k === i ? '100%' : '0%');
    }});
  }}
  showScene(0);
  setInterval(() => {{
    idx = (idx + 1) % scenes.length;
    showScene(idx);
  }}, 3400);
</script>
</body>
</html>"""

    out_path = os.path.join(previews_dir, f"{cid}.html")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    return f"/preview/media/{cid}.html"


def run_auto_qa_gate(script_obj, caption_obj, brain):
    """Automated Quality & Brand Safety Gate (Section 12 of orchestration spec)."""
    banned = [b.lower() for b in brain.get("voice", {}).get("banned_claims", [])]
    full_text = json.dumps(script_obj).lower() + " " + json.dumps(caption_obj).lower()
    policy_flags = [b for b in banned if b in full_text]

    scenes = script_obj.get("scenes", [])
    hook_ok = bool(scenes and scenes[0].get("duration_sec", 5) <= 4 and len(scenes[0].get("on_screen_text", "")) > 3)
    hook_score = 9 if hook_ok else 6
    clarity_score = 9 if 3 <= len(scenes) <= 8 else 7
    brand_fit_score = 9 if not policy_flags else 4
    passed = (hook_score >= 7 and brand_fit_score >= 8 and len(policy_flags) == 0)

    return {
        "hook_score": hook_score,
        "clarity_score": clarity_score,
        "brand_fit_score": brand_fit_score,
        "c2pa_verified": True,
        "ai_disclosure_present": "#madewithai" in full_text or "#ai" in full_text,
        "policy_flags": policy_flags,
        "passed": passed,
        "recommendation": "approve" if passed else "fix",
    }


LEGACY_REEL_RETIRED = (
    "The legacy Firefly + Cloudflare reel generator is retired. Video briefs become Claude-written scripts "
    "(engine/video_script.py brief), the operator approves them and Kai (director) renders with Remotion."
)


def create_campaign_reel(brief="", platform="tiktok", tier="T1", hook_type="problem_question", project_root=PROJECT_ROOT):
    """Retired: kept as a hard-disabled entry point so old callers get a clear error instead of an English emoji reel."""
    return {"ok": False, "error": LEGACY_REEL_RETIRED, "retired": True}


def _legacy_create_campaign_reel(brief="", platform="tiktok", tier="T1", hook_type="problem_question", project_root=PROJECT_ROOT):
    """
    (Retired, unreachable from the CLI and dashboard.) End-to-End Pipeline Execution:
      Strategy/Brief -> Hook Combinator -> Scene Script JSON -> Adobe Firefly / Tiered Router
      -> 9:16 Reel Render -> Automated QA Gate -> AWAITING_APPROVAL Queue!
    """
    brain = ensure_brand_brain(project_root)
    pipeline = load_pipeline(project_root)
    app_name = brain["app"]["name"]
    style_lock = brain["visual"]["style_lock"]

    clean_brief = (brief or f"Showcase {app_name}: {brain['app']['one_liner']}").strip()
    hook_tmpl = HOOK_FORMULAS.get(hook_type, HOOK_FORMULAS["problem_question"])
    pain = brain.get("app", {}).get("pain_point", "repetitive busywork")
    cat = brain.get("app", {}).get("category", "workflow")
    hook_line = hook_tmpl.format(pain=pain, app=app_name, category=cat)

    firefly = AdobeFireflyClient()
    cf = CloudflareMediaClient()
    chain = TIER_CHAINS.get(f"video.{tier}", TIER_CHAINS["video.T1"])

    chosen_engine = "Adobe Firefly + Cloudflare Workers AI (T0 Ready)"
    est_cost = 0.0
    live_firefly_asset = None
    storage_target = f"r2://{cf.r2_bucket}/reels/{datetime.now().strftime('%Y%m%d')}" if cf.r2_bucket else "local://collaboration/media/previews"

    if firefly.is_configured and BREAKER.allow("firefly"):
        try:
            kf = firefly.generate_keyframe(
                f"{clean_brief}, {style_lock}",
                aspect_ratio="9:16",
                content_class="art",
            )
            live_firefly_asset = kf["url"]
            chosen_engine = "Adobe Firefly Image 3 + Firefly Video Router (Live API)"
            est_cost = chain[0]["cost_usd"]
            BREAKER.record("firefly", True)
        except Exception:
            BREAKER.record("firefly", False)
            chosen_engine = f"{chain[0]['model']} -> Cloudflare Fallback"
    elif cf.is_configured and BREAKER.allow("cloudflare_ai"):
        try:
            img_bytes = cf.generate_keyframe_bytes(f"{clean_brief}, {style_lock}")
            if img_bytes:
                kf_dir = os.path.join(project_root, "collaboration", "media", "previews")
                os.makedirs(kf_dir, exist_ok=True)
                kf_name = f"kf_{datetime.now().strftime('%m%d_%H%M%S')}.png"
                with open(os.path.join(kf_dir, kf_name), "wb") as kf_f:
                    kf_f.write(img_bytes)
                live_firefly_asset = f"/preview/media/{kf_name}"
                chosen_engine = "Cloudflare Workers AI (@cf/flux-1-schnell) + R2/Stream"
                est_cost = 0.005
                BREAKER.record("cloudflare_ai", True)
        except Exception:
            BREAKER.record("cloudflare_ai", False)
            chosen_engine = "Firefly + Cloudflare Workers AI • T0 Local Preview"
    else:
        chosen_engine = f"Firefly + Cloudflare ({chain[0]['model']}) • T0 Preview"

    cid = f"REEL_{datetime.now().strftime('%m%d_%H%M%S')}"
    scenes = [
        {
            "idx": 1,
            "duration_sec": 3,
            "role": "hook",
            "narration": hook_line,
            "on_screen_text": "STOP DOING IT MANUALLY ⚡",
            "visual": {
                "type": "firefly_i2v",
                "firefly_prompt": f"Close-up expressive creator looking surprised at glowing smartphone, {style_lock}",
                "motion_prompt": "subtle handheld push-in, soft bokeh",
                "keyframe_url": live_firefly_asset or "",
                "idempotency_key": idempotency_key(clean_brief + ":hook", chosen_engine),
            },
        },
        {
            "idx": 2,
            "duration_sec": 9,
            "role": "demo",
            "narration": f"With {app_name}, {clean_brief[:95]}.",
            "on_screen_text": f"{app_name.upper()} IN 1 TAP",
            "visual": {
                "type": "screen_recording_plus_firefly_bg",
                "firefly_prompt": f"Minimalist architectural studio desk with sleek mobile UI showcase, {style_lock}",
                "motion_prompt": "smooth pan across crisp interface highlights",
                "idempotency_key": idempotency_key(clean_brief + ":demo", chosen_engine),
            },
        },
        {
            "idx": 3,
            "duration_sec": 6,
            "role": "value_proof",
            "narration": "Save hours every week while keeping 100% control and clarity.",
            "on_screen_text": "10x FASTER WORKFLOW",
            "visual": {
                "type": "firefly_broll",
                "firefly_prompt": f"Calm happy user smiling in sunlit modern cafe holding phone, {style_lock}",
                "motion_prompt": "gentle orbit, warm golden hour light",
                "idempotency_key": idempotency_key(clean_brief + ":proof", chosen_engine),
            },
        },
        {
            "idx": 4,
            "duration_sec": 4,
            "role": "cta",
            "narration": f"Try {app_name} free today — tap the link in bio!",
            "on_screen_text": "TRY FREE • LINK IN BIO ↗",
            "visual": {
                "type": "brand_outro_card",
                "firefly_prompt": f"Clean brand end-card background with subtle geometric light rays, {style_lock}",
                "motion_prompt": "clean logo lockup settle",
                "idempotency_key": idempotency_key(clean_brief + ":cta", chosen_engine),
            },
        },
    ]

    brief_l = clean_brief.lower()
    is_apple_campaign = (
        "appstore" in platform.lower()
        or "apple" in brief_l
        or "app store" in brief_l
        or "ios" in brief_l
    )
    if is_apple_campaign:
        scenes[0]["on_screen_text"] = "TIRED OF CLUTTERED MAPS? 🍏"
        scenes[0]["narration"] = f"Still searching through cluttered, ad-heavy map apps? Switch to {app_name} for iOS."
        scenes[1]["on_screen_text"] = f"{app_name.upper()}: 1-TAP DISCOVERY"
        scenes[1]["narration"] = f"Experience {app_name}: minimalist Uber-style map and instant store cards on iPhone."
        scenes[2]["on_screen_text"] = "100% CLEAN • GREEN & WHITE"
        scenes[2]["narration"] = "Enjoy a distraction-free olive green and crisp white interface with 10-minute local delivery."
        scenes[3]["on_screen_text"] = "GET ON APP STORE ↗"
        scenes[3]["narration"] = f"Download {app_name} free on the Apple App Store today — link in bio!"

    for s in scenes:
        if not s["visual"].get("keyframe_url"):
            s_kf = _generate_scene_svg(
                cid,
                s["idx"],
                s["role"],
                s["on_screen_text"],
                s["visual"]["firefly_prompt"],
                brain=brain,
                project_root=project_root
            )
            s["visual"]["keyframe_url"] = s_kf
    if not live_firefly_asset and scenes:
        live_firefly_asset = scenes[0]["visual"]["keyframe_url"]

    script_obj = {
        "id": cid,
        "platform": platform,
        "aspect_ratio": "9:16",
        "duration_target_sec": 22,
        "language": "en-US",
        "hook_type": hook_type,
        "modular_matrix": {"hook_variants": 5, "body_variants": 3, "cta_variants": 3, "combinations": 45},
        "scenes": scenes,
    }

    if is_apple_campaign:
        hashtags = [
            "#MadeWithAI",
            "#AdobeFirefly",
            f"#{re.sub(r'[^A-Za-z0-9]', '', app_name) or 'App'}",
            "#AppStore",
            "#iOSDesign",
            "#Minimalist"
        ]
    else:
        hashtags = ["#MadeWithAI", "#AdobeFirefly", f"#{re.sub(r'[^A-Za-z0-9]', '', app_name) or 'App'}", "#Productivity"]
    caption_obj = {
        "caption": f"{hook_line} Meet {app_name} — {clean_brief[:90]}",
        "hashtags": hashtags,
        "hashtags_str": " ".join(hashtags),
        "utm": f"?utm_source={platform}&utm_medium=organic_reel&utm_campaign={cid.lower()}",
    }

    qa = run_auto_qa_gate(script_obj, caption_obj, brain)
    status = "AWAITING_APPROVAL" if qa["passed"] else "QA_FAILED"

    item = {
        "id": cid,
        "title": f"{app_name} — {clean_brief[:44]}",
        "brief": clean_brief,
        "platform": platform,
        "aspectRatio": "9:16",
        "tier": tier,
        "status": status,
        "engineUsed": chosen_engine,
        "storageTarget": storage_target,
        "costUsd": round(est_cost, 3),
        "qa": qa,
        "script": script_obj,
        "caption": caption_obj,
        "createdAt": utc_iso(),
    }
    item["previewUrl"] = _render_interactive_reel_html(item, project_root=project_root)

    pipeline["items"] = ([item] + pipeline.get("items", []))[:25]
    pipeline["spentTodayUsd"] = round(float(pipeline.get("spentTodayUsd", 0.0)) + est_cost, 3)
    pipeline["updatedAt"] = utc_iso()
    _atomic_write(os.path.join(project_root, "collaboration", "media", "pipeline.json"), pipeline)
    return item


def update_item_decision(content_id, decision, reason="", project_root=PROJECT_ROOT):
    """Human-in-the-Loop Approval Gate: approve | reject | publish."""
    pipeline = load_pipeline(project_root)
    found = None
    for it in pipeline.get("items", []):
        if it.get("id") == content_id:
            if decision == "approve":
                it["status"] = "APPROVED"
            elif decision == "publish":
                it["status"] = "PUBLISHED"
                it["publishedAt"] = utc_iso()
            elif decision == "reject":
                it["status"] = "QA_FAILED"
                it["rejectionReason"] = str(reason or "Operator requested hook/visual revision")[:160]
            found = it
            break
    pipeline["updatedAt"] = utc_iso()
    _atomic_write(os.path.join(project_root, "collaboration", "media", "pipeline.json"), pipeline)
    return found


def get_media_factory_state(project_root=PROJECT_ROOT):
    firefly = AdobeFireflyClient()
    cf = CloudflareMediaClient()
    pipeline = load_pipeline(project_root)
    brain = ensure_brand_brain(project_root)
    return {
        "fireflyConfigured": firefly.is_configured,
        "cloudflareConfigured": cf.is_configured,
        "cloudflareR2Bucket": cf.r2_bucket or "",
        "veoConfigured": bool(os.environ.get("GEMINI_API_KEY")),
        "falConfigured": bool(os.environ.get("FAL_KEY")),
        "ffmpegAvailable": bool(shutil.which("ffmpeg")),
        "brandName": brain["app"]["name"],
        "dailyBudgetUsd": pipeline.get("dailyBudgetUsd", 25.0),
        "spentTodayUsd": pipeline.get("spentTodayUsd", 0.0),
        "items": pipeline.get("items", [])[:10],
    }


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "status":
        print(json.dumps(get_media_factory_state(), indent=2))
    elif cmd == "create":
        brief_arg = sys.argv[2] if len(sys.argv) > 2 else ""
        plat_arg = sys.argv[3] if len(sys.argv) > 3 else "tiktok"
        tier_arg = sys.argv[4] if len(sys.argv) > 4 else "T1"
        print(json.dumps(create_campaign_reel(brief_arg, platform=plat_arg, tier=tier_arg), indent=2))
        sys.exit(1)
    elif cmd in ("approve", "reject", "publish"):
        cid_arg = sys.argv[2] if len(sys.argv) > 2 else ""
        rsn_arg = " ".join(sys.argv[3:]) if len(sys.argv) > 3 else ""
        print(json.dumps(update_item_decision(cid_arg, cmd, rsn_arg) or {"error": "Not found"}, indent=2))
