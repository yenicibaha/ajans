#!/usr/bin/env python3
"""
AJANS Universal Autonomous Worker Daemon
Executes continuous, self-driving multi-agent software engineering loops across:
  - Antigravity CLI ('agy') — ZERO API KEYS REQUIRED! Continuous 'gemini-3.8-flash-high' Manager
    commanding specialist agy workers (backend, frontend, qa) via agy_ctl command bus!
  - Anthropic Claude (claude-opus-4-6, claude-sonnet-4-6, claude-haiku-4-5)
  - Google Gemini API (gemini-2.5-pro, gemini-2.5-flash, gemini-4-carbon, gemini-4-neon)
  - OpenAI / Codex (gpt-4.1, gpt-4o, o3-mini, o4-mini)
  - DeepSeek (deepseek-chat, deepseek-reasoner)
  - OpenRouter (300+ models via single API key)
  - xAI Grok & Groq LPU
  - Local AI via Ollama / LM Studio / vLLM (100% offline & free)
"""

import os
import sys
import time
import json
import signal
import atexit
import subprocess
import argparse
import re
from datetime import datetime, timezone

from gemini_client import GeminiClient
from claude_client import ClaudeClient
from openai_client import OpenAICompatibleClient
from agy_client import AgyClient, find_agy_binary
import agy_ctl
import account_pool
import ecc_loader
import graphify_mem
import git_ops
import workspace_cfg
import apple_hig
import tools
import scout as scout_mod
import video_script

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

SUPPORTED_PROVIDERS = ("agy", "gemini", "claude", "openai", "deepseek", "openrouter", "grok", "groq", "ollama")

DEFAULT_ROLE_MODELS = {
    "agy": {
        # Fallback models only: real per-role routing (accounts + models) lives in config/accounts.json.
        "lead": "gemini-pro-orchestrator-neon", # Leader Orchestrator (see config/accounts.json)
        "designer": "gemini-helium-xhigh",      # Multimodal UI/UX & Design System
        "security": "sonnet",                   # AppSec, OWASP & Auth Analysis (Claude)
        "backend": "gemini-pro-orchestrator-neon",  # Systems, SQL & API Engineering
        "frontend": "gemini-pro-orchestrator-neon", # Interactive Client UI Coding
        "qa": "gemini-helium-medium",           # E2E, Contract & Test Verification
        "devops": "gemini-helium-medium",       # Lean CI/CD, Docker & Infra Scripts
        "media": "gemini-helium-high",          # Marketing Team Lead (Nova)
        "scout": "gemini-helium-high",          # Content Scout (Iris): real-app screenshots -> idea sets + posters
        "director": "sonnet",                   # Video Director (Kai): Claude + Remotion, operator-approved scripts only
    },
    "gemini": {
        "lead": "gemini-2.5-pro",
        "designer": "gemini-2.5-flash",
        "security": "gemini-2.5-pro",
        "backend": "gemini-2.5-pro",
        "frontend": "gemini-2.5-flash",
        "qa": "gemini-2.5-pro",
        "devops": "gemini-2.5-flash-lite",
        "media": "gemini-2.5-flash",
        "scout": "gemini-2.5-flash",
        "director": "gemini-2.5-flash",
    },
    "claude": {
        "lead": "claude-sonnet-4-6",
        "designer": "claude-sonnet-4-6",
        "security": "claude-sonnet-4-6",
        "backend": "claude-sonnet-4-6",
        "frontend": "claude-sonnet-4-6",
        "qa": "claude-sonnet-4-6",
        "devops": "claude-sonnet-4-6",
        "media": "claude-sonnet-4-6",
        "scout": "claude-sonnet-4-6",
        "director": "claude-sonnet-4-6",
    },
    "openai": {
        "lead": "gpt-4.1",
        "designer": "gpt-4.1-mini",
        "security": "o4-mini",
        "backend": "gpt-4.1",
        "frontend": "gpt-4.1-mini",
        "qa": "o4-mini",
        "devops": "gpt-4.1-mini",
        "media": "gpt-4.1-mini",
        "scout": "gpt-4.1-mini",
        "director": "gpt-4.1-mini",
    },
    "deepseek": {
        "lead": "deepseek-reasoner",
        "designer": "deepseek-chat",
        "security": "deepseek-reasoner",
        "backend": "deepseek-chat",
        "frontend": "deepseek-chat",
        "qa": "deepseek-reasoner",
        "devops": "deepseek-chat",
        "media": "deepseek-chat",
        "scout": "deepseek-chat",
        "director": "deepseek-chat",
    },
    "openrouter": {
        "lead": "anthropic/claude-sonnet-4-6",
        "designer": "google/gemini-2.5-flash",
        "security": "anthropic/claude-sonnet-4-6",
        "backend": "deepseek/deepseek-chat",
        "frontend": "google/gemini-2.5-flash",
        "qa": "openai/gpt-4.1-mini",
        "devops": "deepseek/deepseek-chat",
        "media": "google/gemini-2.5-flash",
        "scout": "google/gemini-2.5-flash",
        "director": "google/gemini-2.5-flash",
    },
    "grok": {
        "lead": "grok-3",
        "designer": "grok-3-mini",
        "security": "grok-3",
        "backend": "grok-3",
        "frontend": "grok-3-mini",
        "qa": "grok-3",
        "devops": "grok-3-mini",
        "media": "grok-3-mini",
        "scout": "grok-3-mini",
        "director": "grok-3-mini",
    },
    "groq": {
        "lead": "llama-3.3-70b-versatile",
        "designer": "llama-3.3-70b-versatile",
        "security": "llama-3.3-70b-versatile",
        "backend": "llama-3.3-70b-versatile",
        "frontend": "llama-3.3-70b-versatile",
        "qa": "llama-3.3-70b-versatile",
        "devops": "llama-3.3-70b-versatile",
        "media": "llama-3.3-70b-versatile",
        "scout": "llama-3.3-70b-versatile",
        "director": "llama-3.3-70b-versatile",
    },
    "ollama": {
        "lead": "qwen2.5-coder:14b",
        "designer": "qwen2.5-coder:7b",
        "security": "qwen2.5-coder:14b",
        "backend": "qwen2.5-coder:14b",
        "frontend": "qwen2.5-coder:7b",
        "qa": "qwen2.5-coder:14b",
        "devops": "qwen2.5-coder:7b",
        "media": "qwen2.5-coder:7b",
        "scout": "qwen2.5-coder:7b",
        "director": "qwen2.5-coder:7b",
    },
}

DEFAULT_ROLE_TIERS = {
    "lead": "HIGH",
    "designer": "HIGH",
    "security": "HIGH",
    "backend": "HIGH",
    "frontend": "HIGH",
    "qa": "HIGH",
    "devops": "MEDIUM",
    "media": "HIGH",
    "scout": "HIGH",
    "director": "HIGH",
}

PROVIDER_ENV_PREFIX = {
    "gemini": "GEMINI_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "grok": "XAI_API_KEY",
    "groq": "GROQ_API_KEY",
    "ollama": "OLLAMA_API_KEY",
    "agy": "AGY_CLI",
}


def ts():
    return datetime.now().strftime("[%H:%M:%S] ")


def utc_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def load_env_file():
    candidates = [
        os.path.join(PROJECT_ROOT, ".env"),
        os.path.join(os.getcwd(), ".env"),
    ]
    for c in candidates:
        if os.path.exists(c):
            try:
                with open(c, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        line = line.strip()
                        if not line or line.startswith("#") or "=" not in line:
                            continue
                        k, v = line.split("=", 1)
                        k = k.strip()
                        v = v.strip().strip("'\"").strip()
                        if k and v and not os.environ.get(k):
                            os.environ[k] = v
                break
            except Exception:
                pass


def get_api_key(provider, role):
    load_env_file()
    if provider == "agy":
        return "agy" if find_agy_binary() else None
    if provider == "ollama":
        return "ollama"
    prefix = PROVIDER_ENV_PREFIX.get(provider, "OPENAI_API_KEY")
    role_key = os.environ.get(f"{prefix}_{role.upper()}", "").strip()
    if role_key:
        return role_key
    global_key = os.environ.get(prefix, "").strip()
    if global_key:
        return global_key
    return None


def infer_provider_from_model(model_name):
    if not model_name:
        return None
    m = model_name.strip().lower()
    if (
        m.startswith("agy/")
        or m.startswith("gemini-pro-orchestrator")
        or m.startswith(("orchestrator", "gemini-helium", "gemini-hellium", "helium", "hellium", "gemini-4-helium"))
    ):
        return "agy"
    if m.endswith(("-high", "-medium", "-low", "-xhigh")) and (
        m.startswith("gemini-helium-")
        or m.startswith("gemini-3.8-flash-")
        or m.startswith("gemini-4-")
        or m.startswith("claude-sonnet-5-5-")
        or m.startswith("claude-opus-5-5-")
        or m.startswith("gpt-oss-")
    ):
        return "agy"
    if m.startswith("ollama/") or (":" in m and "/" not in m):
        return "ollama"
    if m.startswith("openrouter/") or ("/" in m and not m.startswith("models/")):
        return "openrouter"
    if "claude" in m or "sonnet" in m or "haiku" in m or "opus" in m:
        return "claude"
    if m.startswith(("gpt-", "o1", "o3", "o4", "codex")):
        return "openai"
    if "deepseek" in m:
        return "deepseek"
    if m.startswith("grok"):
        return "grok"
    if m.startswith(("llama-", "mixtral-", "qwen-")):
        return "groq"
    if "gemini" in m:
        return "gemini"
    return None


def auto_detect_provider(role):
    load_env_file()
    env_prov = os.environ.get(f"AI_PROVIDER_{role.upper()}") or os.environ.get("AI_PROVIDER")
    if env_prov:
        norm = env_prov.strip().lower()
        if norm == "antigravity":
            norm = "agy"
        if norm in SUPPORTED_PROVIDERS:
            return norm

    # Check if any cloud API key is configured in .env
    for prov in ("claude", "gemini", "openai", "deepseek", "openrouter", "grok", "groq"):
        if get_api_key(prov, role):
            return prov

    # Zero-API-key automatic fallback: if 'agy' CLI is installed, use AGY automatically!
    if find_agy_binary():
        return "agy"

    if os.environ.get("OLLAMA_BASE_URL") or os.environ.get("USE_OLLAMA", "").lower() in ("1", "true", "yes"):
        return "ollama"

    return "gemini"


def build_client(role, provider=None, model=None, tier=None):
    load_env_file()
    inferred = infer_provider_from_model(model)
    active_provider = (provider or inferred or auto_detect_provider(role)).lower()
    if active_provider == "anthropic":
        active_provider = "claude"
    elif active_provider == "antigravity":
        active_provider = "agy"
    elif active_provider == "xai":
        active_provider = "grok"
    elif active_provider == "local":
        active_provider = "ollama"

    selected_tier = (tier or os.environ.get(f"AI_TIER_{role.upper()}") or DEFAULT_ROLE_TIERS.get(role, "HIGH")).upper()
    role_env_model = os.environ.get(f"AI_MODEL_{role.upper()}") or os.environ.get("AI_MODEL")
    raw_model = model or role_env_model or DEFAULT_ROLE_MODELS.get(active_provider, {}).get(role, "gemini-helium-high")
    if raw_model.startswith("agy/"):
        raw_model = raw_model.split("agy/", 1)[1]

    model_prov = infer_provider_from_model(raw_model)
    if model_prov and not provider:
        active_provider = model_prov

    system_inst = load_system_instruction(role)

    if active_provider == "agy":
        if not find_agy_binary() and not account_pool.find_claude_binary():
            print("❌ [CRITICAL ERROR] Neither 'agy' (Antigravity CLI) nor 'claude' (Claude Code CLI) found on this machine!")
            print("   Install Antigravity CLI or configure an API key in .env.")
            sys.exit(1)
        return AgyClient(
            model=raw_model,
            tier=selected_tier,
            role=role,
            system_instruction=system_inst,
            project_root=PROJECT_ROOT,
        )

    api_key = get_api_key(active_provider, role)
    if not api_key and active_provider != "ollama":
        # Last-chance auto-fallback to agy if user has agy installed and no API keys!
        if find_agy_binary():
            print(f"ℹ️  [{role.upper()}] No {active_provider.upper()} API key found; falling back to local 'agy' CLI (gemini-helium-high)!")
            return AgyClient(
                model=DEFAULT_ROLE_MODELS["agy"].get(role, "gemini-helium-high"),
                tier=selected_tier,
                role=role,
                system_instruction=system_inst,
                project_root=PROJECT_ROOT,
            )
        prefix = PROVIDER_ENV_PREFIX.get(active_provider, "API_KEY")
        print(f"❌ [CRITICAL ERROR] No API key found for provider '{active_provider.upper()}' (role: {role})!")
        print(f"   Add {prefix}=your_key_here to .env, OR install 'agy' / Ollama for API-keyless execution.")
        sys.exit(1)

    if active_provider == "claude":
        return ClaudeClient(
            api_key=api_key,
            model=raw_model,
            tier=selected_tier,
            role=role,
            system_instruction=system_inst,
            project_root=PROJECT_ROOT,
        )
    elif active_provider == "gemini":
        return GeminiClient(
            api_key=api_key,
            model=raw_model,
            tier=selected_tier,
            role=role,
            system_instruction=system_inst,
            project_root=PROJECT_ROOT,
        )
    else:
        return OpenAICompatibleClient(
            api_key=api_key,
            model=raw_model,
            provider=active_provider,
            tier=selected_tier,
            role=role,
            system_instruction=system_inst,
            project_root=PROJECT_ROOT,
        )


def maybe_hotswap_client(role, current_client):
    cfg_file = os.path.join(PROJECT_ROOT, "collaboration", "metrics", f"{role}_config.json")
    if not os.path.exists(cfg_file):
        return current_client
    try:
        with open(cfg_file, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        target_model = cfg.get("model")
        target_provider = cfg.get("provider") or infer_provider_from_model(target_model)
        target_tier = cfg.get("tier")
        current_provider = getattr(current_client, "provider", "gemini")

        if target_provider and target_provider != current_provider:
            if get_api_key(target_provider, role):
                print(f"{ts()}🔀 [{role.upper()}] Hot-swapping engine: {current_provider.upper()} ➔ {target_provider.upper()} ({target_model})")
                return build_client(role, provider=target_provider, model=target_model, tier=target_tier)
    except Exception:
        pass
    return current_client


def load_system_instruction(role):
    # prompts/local/<role>.md (untracked) replaces the generic prompt with the operator's product-specific one.
    local_prompt = os.path.join(PROJECT_ROOT, "prompts", "local", f"{role}.md")
    prompt_file = local_prompt if os.path.exists(local_prompt) else os.path.join(PROJECT_ROOT, "prompts", f"{role}.md")
    rules_file = os.path.join(PROJECT_ROOT, "prompts", "autonomous_rules.md")

    instruction = (
        f"YOU ARE THE {role.upper()} AGENT IN THE AJANS AUTONOMOUS SOFTWARE STUDIO.\n"
        "LANGUAGE MANDATE: Operate, think, log, and write all deliverables and commits in 100% English.\n\n"
    )
    instruction += "=== ECC BASE HARNESS (github.com/affaan-m/ECC) ===\n" + ecc_loader.load_ecc_role_harness(role) + "\n"
    if os.path.exists(rules_file):
        with open(rules_file, "r", encoding="utf-8") as f:
            instruction += "\n=== OPERATIONAL PROTOCOL ===\n" + f.read()
    if os.path.exists(prompt_file):
        with open(prompt_file, "r", encoding="utf-8") as f:
            instruction += f"\n=== YOUR SPECIFIC ROLE ({role.upper()}) ===\n" + f.read()

    return instruction


def task_done_on_board(task_id):
    """True when the active workspace board already marks `task_id` as finished (`- [x] <ID>`)."""
    if not task_id:
        return False
    try:
        board_path = workspace_cfg.get_active_workspace()["boardPath"]
        with open(board_path, "r", encoding="utf-8") as f:
            pat = re.compile(r"^\s*-\s*\[[xX]\]\s*\**" + re.escape(task_id) + r"(?![\w-])", re.M)
            return bool(pat.search(f.read()))
    except Exception:
        return False


SKIP_MARKER = "SKIPPED by operator"


def task_skipped_on_board(task_id):
    """True when the operator skipped `task_id` from the dashboard (board line carries SKIP_MARKER)."""
    if not task_id:
        return False
    try:
        board_path = workspace_cfg.get_active_workspace()["boardPath"]
        with open(board_path, "r", encoding="utf-8") as f:
            pat = re.compile(r"^\s*-\s*\[[xX]\]\s*\**" + re.escape(task_id) + r"(?![\w-]).*" + re.escape(SKIP_MARKER), re.M)
            return bool(pat.search(f.read()))
    except Exception:
        return False


# ── Nova: Marketing Team Lead autopilot ──────────────────────────────────────
MARKETING_CFG_PATH = os.path.join(PROJECT_ROOT, "config", "marketing.json")
MARKETING_STATE_PATH = os.path.join(PROJECT_ROOT, "collaboration", "media", "autopilot_state.json")
CAMPAIGNS_DIR = os.path.join(PROJECT_ROOT, "collaboration", "media", "previews", "campaigns")


def marketing_audience():
    """Who customer-facing copy speaks to (config/marketing.json "audience", e.g. a city or a niche)."""
    return load_marketing_cfg().get("audience") or "the target audience"


def load_marketing_cfg():
    try:
        with open(MARKETING_CFG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"enabled": False}


def _load_marketing_state():
    try:
        with open(MARKETING_STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"lastRunTs": 0, "postsByDay": {}}


def poster_pipeline_rules(cid, mcfg):
    """Slogan-poster campaigns: one language, code-rendered text, optional Cloudflare/Gemini backgrounds."""
    cdir = os.path.join(CAMPAIGNS_DIR, cid)
    poster = os.path.join(PROJECT_ROOT, "engine", "poster_render.py")
    cfimg = os.path.join(PROJECT_ROOT, "engine", "cf_image.py")
    trends_dir = os.path.join(PROJECT_ROOT, "collaboration", "media", "trends")
    spec = os.path.join(PROJECT_ROOT, mcfg.get("appSpecPath", "collaboration/media/brand/app_spec.md"))
    lang = mcfg.get("contentLanguage", "tr")
    pc = mcfg.get("posters", {}) or {}
    count = int(pc.get("perCampaign", 4))
    formats = pc.get("formats", ["story", "feed"])
    tr = mcfg.get("trendResearch", {}) or {}
    today = datetime.now().strftime("%Y-%m-%d")
    trend_step = ""
    if tr.get("enabled"):
        trend_step = f"""0. TREND RESEARCH ({mcfg.get('targetMarket', 'target market')}): if `{trends_dir}/{today}.md` does not exist yet, research what is
   trending now ({', '.join(tr.get('focus', []))}) with your web search tool and save findings with source links there. Reuse it today.
   Pick ONE trend/phrase that fits the brand honestly; never ride tragedies, politics or sensitive news.
"""
    va = mcfg.get("videoAds", {}) or {}
    video_step = ""
    if va.get("enabled", True):
        vs = os.path.join(PROJECT_ROOT, "engine", "video_script.py")
        video_step = f"""7. VIDEO AD SCRIPT (the operator approves it before anything is rendered): write `{cdir}/video_script.json` for ONE 15–25 s
   vertical ad on the same angle: {{"id": "{cid}", "title", "language": "{lang}", "concept", "music_mood", "hook_score",
   "scenes": [3–6 × {{"duration": s, "on_screen": "≤6 words", "voiceover": "one sentence", "visual": "what we see/animate"}}],
   "cta", "captions": {{"instagram", "tiktok"}}, "hashtags"}} — same ONE-language rule. Then run `python3 "{vs}" submit "{cdir}"`.
   If it answers that scripts are already waiting, skip this step. Do NOT render video yourself; Claude renders it after approval.
"""
    return f"""SLOGAN POSTER CAMPAIGN (campaign id `{cid}`) — operator decision: posters instead of slideshow videos.
SOURCE OF TRUTH: `{spec}`. Only promote what the spec and the shipped board support. Never invent prices, ratings, user counts or
testimonials.
{trend_step}1. Create `{cdir}`.
2. Write {count} slogans. ONE LANGUAGE ONLY: every customer-facing word (slogan, subline, badge, cta, captions, hashtags) in natural `{lang}`
   for {marketing_audience()}, no mixed-language puns. Slogan ≤ 6 words, punchy, witty, local; subline ≤ 8 words;
   badge ≤ 3 words (optional); cta ≤ 3 words. Each poster a different angle (price, benefit, local angle, partner, how it works).
3. Backgrounds (TEXT-FREE photos, no logos, no real people's faces), in this order:
   a) Cloudflare Workers AI: `python3 "{cfimg}" generate "<rich photo prompt, warm natural light, local setting, brand colors,
      empty lower third for text, no text>" "{cdir}/bg_NN.png" --size 1080x1920` (check first with `python3 "{cfimg}" check`; it has a daily cap).
   b) If Cloudflare is not configured or capped: your built-in Gemini image generation tool → save as `{cdir}/bg_NN.png`.
   c) If neither works: omit "background" — the renderer draws a branded gradient.
4. Write `{cdir}/posters.json`: {{"id": "{cid}", "title", "language": "{lang}", "pillar", "formats": {json.dumps(formats)},
   "cloudflare": true|false, "hook_score": 1-10 honest, "posters": [{{"background": "bg_NN.png", "slogan", "subline", "badge", "cta"}}],
   "captions": {{"instagram": "...", "tiktok": "..."}}, "hashtags": [5-8 {lang} hashtags]}}.
5. Render and queue for approval: `python3 "{poster}" "{cdir}"`. Open 1–2 of the PNGs and check the text is readable and correct;
   if a slogan wraps badly, shorten it and re-render.
6. Append one line to `{os.path.join(PROJECT_ROOT, 'collaboration', 'media', 'content_calendar.md')}`: date | {cid} | posters | pillar | trend | status.
{video_step}RULES: never publish or post anywhere; do not use Safari; finish with a short English summary listing the posters and background sources."""


def marketing_pipeline_rules(cid, mcfg=None):
    """Shared production rules for every Nova campaign (autopilot or Leo's MKT-* dispatch)."""
    mcfg = mcfg or load_marketing_cfg()
    if mcfg.get("outputFormat", "posters") != "video":
        return poster_pipeline_rules(cid, mcfg)
    cdir = os.path.join(CAMPAIGNS_DIR, cid)
    render = os.path.join(PROJECT_ROOT, "engine", "video_render.py")
    gweb = os.path.join(PROJECT_ROOT, "engine", "gemini_web_video.py")
    trends_dir = os.path.join(PROJECT_ROOT, "collaboration", "media", "trends")
    spec = os.path.join(PROJECT_ROOT, mcfg.get("appSpecPath", "collaboration/media/brand/app_spec.md"))
    lang = mcfg.get("contentLanguage", "en")
    platforms = ", ".join(mcfg.get("platforms", ["tiktok", "instagram_reels", "youtube_shorts"]))
    gw = mcfg.get("geminiWebVideo", {}) or {}
    tr = mcfg.get("trendResearch", {}) or {}
    today = datetime.now().strftime("%Y-%m-%d")
    trend_step = ""
    if tr.get("enabled"):
        trend_step = f"""0. TREND RESEARCH ({mcfg.get('targetMarket', 'target market')}): if `{trends_dir}/{today}.md` does not exist yet, use your web search tool
   to research what is trending RIGHT NOW: {', '.join(tr.get('focus', []))}. Note concrete formats, sounds, hooks, memes, hashtags and local
   events (with dates) you could adapt, and save the findings with source links to `{trends_dir}/{today}.md`. Reuse that file for later
   campaigns today. Pick ONE trend that fits the brand honestly; never ride tragedies, politics or sensitive news.
"""
    video_step = ""
    if gw.get("enabled"):
        video_step = f"""   b) GEMINI WEB VIDEO (operator-approved; uses the operator's own signed-in Safari + Gemini app): for the HOOK scene and at most
      {gw.get('clipsPerCampaign', 2)} other key scenes, write a rich cinematic Veo prompt (subject, action, camera move, lens, lighting, setting
      local to the audience when relevant, mood, "vertical 9:16 framing, subject centered", no on-screen text, no logos, no real people's likeness) and run
      `python3 "{gweb}" generate "<prompt>" "{cdir}" clip_NN.mp4`. Use the returned clip as that scene's "video". It is capped per day;
      if it fails or the cap is reached, fall back to (c) for that scene. Never retry the same failing prompt more than once.
"""
    return f"""CAMPAIGN PRODUCTION PIPELINE (campaign id `{cid}`):
SOURCE OF TRUTH for the product: `{spec}` (read sections 1-2 and the user-facing screens; brand colors #4A7C3F / #C8A951 / #F5F5F0, font Nunito).
Only promote what this spec and the shipped board actually support.
{trend_step}1. Create the folder `{cdir}`.
2. Write `{cdir}/storyboard.json` with keys: id="{cid}", title, brief, trend (which trend you adapted and why), hook_score (1-10, honest),
   voice="{mcfg.get('voice', 'Samantha')}", scenes=[4-6 items of {{"image": "scene_NN.png" or "video": "clip_NN.mp4", "duration": seconds,
   "text": "<=7 word on-screen line", "voiceover": "one spoken sentence"}}] (Hook 0-3s that stops the scroll -> Body -> clear CTA; 15-30s total),
   captions={{one per platform: {platforms}}}, hashtags (5-8, local + niche + #MadeWithAI), store_whats_new.
   Customer-facing text (text, voiceover, captions, hashtags) MUST be natural, native-sounding language `{lang}` ({marketing_audience()}, warm and witty,
   not corporate); everything else in English.
3. Visuals, in priority order:
   a) REAL app footage when an iOS Simulator is booted with the app: `xcrun simctl io booted screenshot {cdir}/scene_NN.png` or
      `xcrun simctl io booted recordVideo --codec h264 {cdir}/clip_NN.mp4` (stop after a few seconds).
{video_step}   c) Your built-in Gemini IMAGE GENERATION tool: vertical 9:16 (1080x1920), photoreal, warm natural light, brand palette,
      NO text baked into the image, no fake people endorsing the app. Save/copy each result to `{cdir}/scene_NN.png`.
4. Render the real MP4: `python3 "{render}" "{cdir}"` (Ken Burns motion, safe-zone captions, voiceover; queues it as AWAITING_APPROVAL).
5. Append one line to `{os.path.join(PROJECT_ROOT, 'collaboration', 'media', 'content_calendar.md')}`: date | {cid} | pillar | trend | title | status.
RULES: never publish or post anywhere yourself; never invent testimonials, ratings, prices or claims the app does not support;
in Safari only use gemini.google.com through the provided tool (no other sites, no account or settings changes);
finish with a short English summary listing the files you produced and which visuals came from Gemini web video."""


def recent_app_changes(repo, days=14, limit=20):
    """Feature/fix commit subjects of the app repo, newest first: what Nova should talk about."""
    try:
        out = subprocess.run(["git", "-C", repo, "log", f"--since={days} days ago", "--no-merges", "--format=%ad %s",
                              "--date=short", "-n", "200"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return []
    lines = [ln.strip() for ln in out.splitlines() if re.search(r"\b(feat|fix)\b", ln)]
    return [ln[:150] for ln in lines[:limit]]


def build_autopilot_instruction(cid, mcfg):
    ws = workspace_cfg.get_active_workspace()
    recent_done = []
    try:
        with open(ws["boardPath"], "r", encoding="utf-8") as f:
            recent_done = [ln.strip()[:160] for ln in f if re.match(r"^\s*-\s*\[[xX]\]", ln)][-10:]
    except Exception:
        pass
    past = []
    try:
        with open(os.path.join(PROJECT_ROOT, "collaboration", "media", "pipeline.json"), "r", encoding="utf-8") as f:
            past = [f"{i.get('id')}: {i.get('title')}" for i in json.load(f).get("items", [])[:10]]
    except Exception:
        pass
    app_changes = recent_app_changes(ws["path"])
    pillars = mcfg.get("pillars") or ["feature spotlight"]
    st = _load_marketing_state()
    pillar = pillars[int(st.get("runs", 0)) % len(pillars)]
    return f"""[MARKETING TEAM LEAD AUTOPILOT] You are NOVA, Marketing Team Lead for the app in `{ws['path']}` ({ws['stackLabel']}).
Your job is to keep a steady flow of high-quality short-form video posts that grow this app.

CONTEXT TO READ FIRST (do not modify app code):
- Product: `{ws['prdPath']}` and the app sources under `{ws['path']}` (skim, do not read everything).
- Brand brain: `{os.path.join(PROJECT_ROOT, 'specs', 'brand_brain.json')}` (create or refine it if missing: positioning, audience, tone, colors).
- What changed in the app in the last 14 days (its git history; THE MAIN SOURCE for this run, the app looks and works like this now):
{chr(10).join('  ' + x for x in app_changes) or '  (no recent commits)'}
- Recently closed board tasks:
{chr(10).join('  ' + x for x in recent_done) or '  (none recorded)'}
- Base every claim, screen and feature on the app as it is today. Never reuse an earlier campaign's screenshots or describe removed flows.
- Already produced campaigns (do NOT repeat their angle or hook):
{chr(10).join('  ' + x for x in past) or '  (none yet)'}

THIS RUN'S CONTENT PILLAR: {pillar}

{marketing_pipeline_rules(cid, mcfg)}"""


def is_script_brief_task(task_id):
    """Operator video briefs (`MKT-BRIEF-<ts>-SCRIPT`) only produce a script; they never run the poster pipeline."""
    return bool(task_id) and task_id.startswith("MKT-BRIEF-") and task_id.endswith("-SCRIPT")


def media_script_rule():
    return (
        "Act as Marketing Team Lead. This is a SCRIPT-WRITING task: follow the instruction exactly. "
        "Write only the video_script.json it names, in the campaign folder it names (never a folder named after this task ID), "
        "then run the submit command it gives. Make no posters, images or videos."
    )


APP_READ_ONLY_ROLES = ("media", "scout", "director")


def autopilot_disabled():
    """AJANS_NO_AUTOPILOT=1 lets a single worker run queued tasks without self-dispatching new campaigns (tests, one-off runs)."""
    return os.environ.get("AJANS_NO_AUTOPILOT", "").strip() == "1"


def maybe_schedule_marketing_autopilot():
    """Nova self-dispatches one campaign per interval (quiet hours, daily cap and pause respected)."""
    if autopilot_disabled():
        return None
    mcfg = load_marketing_cfg()
    if not mcfg.get("enabled"):
        return None
    now = datetime.now()
    quiet = mcfg.get("quietHours") or []
    if len(quiet) == 2 and (quiet[0] <= now.hour < quiet[1] if quiet[0] < quiet[1] else (now.hour >= quiet[0] or now.hour < quiet[1])):
        return None
    st = _load_marketing_state()
    day = now.strftime("%Y-%m-%d")
    if int(st.get("postsByDay", {}).get(day, 0)) >= int(mcfg.get("maxPostsPerDay", 3)):
        return None
    if time.time() - float(st.get("lastRunTs", 0)) < float(mcfg.get("intervalMinutes", 240)) * 60:
        return None
    if agy_ctl.has_pending_command("media"):
        return None
    cid = f"MKT-AUTO-{now.strftime('%Y%m%d-%H%M')}"
    instr = build_autopilot_instruction(cid, mcfg)
    cmd = agy_ctl.dispatch_command(to_role="media", instruction=instr, task_id=cid, from_role="media")
    st["lastRunTs"] = time.time()
    st["runs"] = int(st.get("runs", 0)) + 1
    st.setdefault("postsByDay", {})[day] = int(st["postsByDay"].get(day, 0)) + 1
    st["postsByDay"] = {k: v for k, v in st["postsByDay"].items() if k >= (now.strftime("%Y-%m-") + "01")}
    st["lastCampaign"] = cid
    os.makedirs(os.path.dirname(MARKETING_STATE_PATH), exist_ok=True)
    with open(MARKETING_STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=2)
    print(f"{ts()}📣 [NOVA AUTOPILOT] Scheduled {cid}")
    return cmd


def parse_and_dispatch_tags(text):
    """Safety net: parse <DISPATCH to='role' task='ID' model='...'>instruction</DISPATCH> tags from Leader output."""
    if not text:
        return 0
    pattern = re.compile(
        r"<DISPATCH\s+[^>]*to=[\"']?(designer|security|backend|frontend|qa|devops|media|scout|director)[\"']?(?:\s+task=[\"']?([^\"'>\s]+)[\"']?)?(?:\s+model=[\"']?([^\"'>\s]+)[\"']?)?[^>]*>(.*?)</DISPATCH>",
        re.IGNORECASE | re.DOTALL,
    )
    count = 0
    for match in pattern.finditer(text):
        to_role, task_id, model_ov, instr = match.groups()
        if instr and instr.strip():
            cmd = agy_ctl.dispatch_command(
                to_role=to_role,
                instruction=instr.strip(),
                task_id=task_id or "",
                model=model_ov or "",
                from_role="lead",
            )
            print(f"{ts()}📡 [LEADER DISPATCHED] -> {to_role.upper()} ({cmd['id']})")
            count += 1
    return count


def is_parent_session_alive():
    """Detect orphaned workers if parent process died (PPID=1) or managed tmux session closed."""
    if os.getppid() == 1:
        return False
    tmux_sess = os.environ.get("AJANS_TMUX_SESSION", "").strip()
    if tmux_sess:
        res = subprocess.run(["tmux", "has-session", "-t", tmux_sess], capture_output=True)
        if res.returncode != 0:
            return False
    return True


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _worker_instance_of(pid):
    """Instance number a running worker.py was started with (1 when it has no --instance flag)."""
    try:
        cmd = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    except Exception:
        return 1
    m = re.search(r"--instance[ =](\d+)", cmd)
    return int(m.group(1)) if m else 1


def acquire_role_pid_lock(role, instance=1):
    """Ensure at most ONE worker.py process runs per role and instance; cleanly terminate any stale duplicate."""
    metrics_dir = os.path.join(PROJECT_ROOT, "collaboration", "metrics")
    os.makedirs(metrics_dir, exist_ok=True)
    pid_file = os.path.join(metrics_dir, f"{role}.pid" if instance <= 1 else f"{role}-{instance}.pid")
    my_pid = os.getpid()

    if os.path.exists(pid_file):
        try:
            with open(pid_file, "r", encoding="utf-8") as f:
                old_pid = int(f.read().strip())
            if old_pid > 0 and old_pid != my_pid:
                os.kill(old_pid, signal.SIGTERM)
                time.sleep(0.2)
        except Exception:
            pass
    # Make sure no older worker of this role survives (a stuck one once kept running and double-executed tasks).
    try:
        out = subprocess.run(["pgrep", "-f", f"worker.py --role {role} "], capture_output=True, text=True).stdout.split()
        others = [int(p) for p in out if p.isdigit() and int(p) != my_pid and _worker_instance_of(int(p)) == instance]
        for pid in others:
            try:
                os.kill(pid, signal.SIGTERM)
            except Exception:
                pass
        deadline = time.time() + 3
        while others and time.time() < deadline:
            others = [p for p in others if _pid_alive(p)]
            time.sleep(0.2)
        for pid in others:
            try:
                os.kill(pid, signal.SIGKILL)
                print(f"{ts()}🧹 [{role.upper()}] Force-stopped stale duplicate worker pid {pid}.")
            except Exception:
                pass
    except Exception:
        pass

    with open(pid_file, "w", encoding="utf-8") as f:
        f.write(str(my_pid))

    def _cleanup_pid():
        try:
            if os.path.exists(pid_file):
                with open(pid_file, "r", encoding="utf-8") as f:
                    cur = int(f.read().strip())
                if cur == my_pid:
                    os.remove(pid_file)
        except Exception:
            pass

    atexit.register(_cleanup_pid)

    def _handle_term(signum, _frame):
        _cleanup_pid()
        print(f"\n🛑 [{role.upper()}] Received signal {signum}, shutting down cleanly.")
        sys.exit(0)

    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        try:
            signal.signal(sig, _handle_term)
        except Exception:
            pass


def run_agy_hierarchical_loop(role, client):
    """
    Hierarchical Antigravity (agy) Orchestration Loop:
      - LEAD (Manager on gemini-3.8-flash-high): Runs continuously, inspects PRD & board.md,
        dispatches concrete commands to backend/frontend/qa agy workers, and reviews their reports!
      - WORKERS (backend, frontend, qa): Wait in 0-quota standby until commanded by LEAD (or operator),
        then execute autonomously via agy CLI and report back to LEAD!
    """
    agy_ctl.archive_completed_commands(role if role != "lead" else None)
    # Reclaim commands orphaned by a previous crash/restart so Leo never waits on a ghost task.
    for cmd_id, action in agy_ctl.recover_stale_commands(None if role == "lead" else role, is_task_done=task_done_on_board):
        print(f"{ts()}♻️  [{role.upper()}] Reclaimed orphaned command {cmd_id}: {action}")
    init_ws = workspace_cfg.get_active_workspace()
    last_ws_path = init_ws["path"]
    prd_path = init_ws["prdPath"]
    board_path_watch = init_ws["boardPath"]
    last_prd_mtime = os.path.getmtime(prd_path) if os.path.exists(prd_path) else 0
    last_board_mtime = os.path.getmtime(board_path_watch) if os.path.exists(board_path_watch) else 0
    cycle = 0
    last_loop_mono = 0.0
    last_status_sig = None

    # Anti-runaway guards so Leader Leo NEVER loops infinitely once started!
    consecutive_quota_errors = 0
    zero_dispatch_streak = 0
    auto_wave_turns = 0
    idle_board_ack = False
    MAX_AUTO_WAVE_TURNS = 4

    while True:
        # Hard anti-spin guard: guarantee at least 0.8s elapsed between consecutive loop iterations!
        elapsed_mono = time.monotonic() - last_loop_mono
        if cycle > 0 and elapsed_mono < 0.8:
            time.sleep(0.8 - elapsed_mono)
        last_loop_mono = time.monotonic()

        if not is_parent_session_alive():
            print(f"{ts()}🛑 [{role.upper()}] Parent tmux session closed; exiting worker cleanly.")
            return None

        cur_ws = workspace_cfg.get_active_workspace()
        prd_path = cur_ws["prdPath"]
        board_path_watch = cur_ws["boardPath"]
        if cur_ws["path"] != last_ws_path:
            print(f"{ts()}📂 [{role.upper()}] Active workspace switched -> {cur_ws['path']} ({cur_ws['stackLabel']})")
            last_ws_path = cur_ws["path"]
            last_prd_mtime = os.path.getmtime(prd_path) if os.path.exists(prd_path) else 0
            last_board_mtime = os.path.getmtime(board_path_watch) if os.path.exists(board_path_watch) else 0
            last_status_sig = None
            consecutive_quota_errors = 0
            zero_dispatch_streak = 0
            auto_wave_turns = 0
            idle_board_ack = False
            if hasattr(client, "reset_conversation"):
                client.reset_conversation()

        cycle += 1
        was_paused = False
        while check_control_state(role) == "PAUSE":
            was_paused = True
            if not is_parent_session_alive():
                return None
            client.update_status(
                status="paused",
                current_task="Paused in Waiting Lounge",
                waiting_reason="Press RESUME or send a new directive to continue.",
            )
            last_status_sig = ("paused",)
            time.sleep(2.0)

        if was_paused:
            # Operator explicitly resumed -> reset runaway/quota counters for a clean single wave!
            consecutive_quota_errors = 0
            zero_dispatch_streak = 0
            auto_wave_turns = 0
            idle_board_ack = False
            last_status_sig = None

        client = maybe_hotswap_client(role, client)
        if getattr(client, "provider", "agy") != "agy":
            # User hot-swapped from agy to an API provider via Dashboard
            return client

        client.check_dynamic_config()

        # Direct operator inquiry from Dashboard ("Hesap Sor / Gönder") resets wave budget!
        if check_human_prompt(role, client):
            last_status_sig = None
            consecutive_quota_errors = 0
            zero_dispatch_streak = 0
            auto_wave_turns = 0
            idle_board_ack = False
            continue

        if role == "lead":
            # ── CONTINUOUS FLASH 3.8 MANAGER (LEO) ──────────────────────────
            unread_reports = agy_ctl.consume_unread_reports()
            active_cmds = agy_ctl.get_active_commands_summary()
            should_work, board_reason = check_should_agent_work("lead")

            curr_prd_mtime = os.path.getmtime(prd_path) if os.path.exists(prd_path) else 0
            curr_board_mtime = os.path.getmtime(board_path_watch) if os.path.exists(board_path_watch) else 0
            prd_changed = curr_prd_mtime > last_prd_mtime
            board_changed = curr_board_mtime > last_board_mtime
            if prd_changed:
                last_prd_mtime = curr_prd_mtime
                idle_board_ack = False
                auto_wave_turns = 0
            if board_changed and not active_cmds:
                last_board_mtime = curr_board_mtime

            if unread_reports:
                idle_board_ack = False

            # If workers are actively running Leo's commands and no new report arrived yet -> monitor locally at 0 quota!
            if active_cmds and cycle % 20 == 0:
                for cmd_id, action in agy_ctl.recover_stale_commands(is_task_done=task_done_on_board):
                    print(f"{ts()}♻️  [LEADER LEO] Reclaimed stale command {cmd_id}: {action}")
                active_cmds = agy_ctl.get_active_commands_summary()
                unread_reports = unread_reports or agy_ctl.consume_unread_reports()

            if active_cmds and not unread_reports and not prd_changed:
                running_desc = ", ".join(f"{c['to'].upper()}({c['task_id'] or c['status']})" for c in active_cmds)
                sig = ("waiting_active", running_desc)
                if last_status_sig != sig:
                    client.update_status(
                        status="waiting",
                        current_task=f"Orchestrating active workers: {running_desc}",
                        waiting_reason=f"Waiting in Lounge for worker reports: {running_desc}",
                    )
                    print(f"{ts()}👁️  [LEADER LEO MONITORING]: Active dispatches -> {running_desc}")
                    last_status_sig = sig
                elif cycle % 15 == 0:
                    client.update_status(
                        status="waiting",
                        current_task=f"Orchestrating active workers: {running_desc}",
                        waiting_reason=f"Waiting in Lounge for worker reports: {running_desc}",
                    )
                for _ in range(12):
                    time.sleep(0.4)
                    if check_control_state(role) == "PAUSE" or not is_parent_session_alive():
                        break
                    if os.path.exists(os.path.join(PROJECT_ROOT, "collaboration", "inbox", role, "human_prompt.json")):
                        break
                    if agy_ctl.has_unread_reports():
                        break
                continue

            # If Sprint 100% done OR wave settled cleanly (`idle_board_ack`) -> sit calmly in Waiting Lounge at 0 quota!
            if (not should_work or idle_board_ack) and not unread_reports and not prd_changed:
                wait_msg = (
                    "Sprint 100% Complete (Seated in Waiting Lounge)"
                    if not should_work
                    else "Wave settled — Seated in Waiting Lounge (Awaiting next prompt)"
                )
                sig = ("waiting_done", wait_msg)
                if last_status_sig != sig:
                    client.update_status(
                        status="waiting",
                        current_task=wait_msg,
                        waiting_reason="Standing by cleanly in Waiting Lounge for new PRD or Leader prompt.",
                    )
                    print(f"{ts()}✅ [LEADER LEO STANDBY]: {wait_msg}")
                    last_status_sig = sig
                elif cycle % 15 == 0:
                    client.update_status(
                        status="waiting",
                        current_task=wait_msg,
                        waiting_reason="Standing by cleanly in Waiting Lounge for new PRD or Leader prompt.",
                    )
                for _ in range(15):
                    time.sleep(0.4)
                    if check_control_state(role) == "PAUSE" or not is_parent_session_alive():
                        break
                    if os.path.exists(os.path.join(PROJECT_ROOT, "collaboration", "inbox", role, "human_prompt.json")):
                        break
                continue

            # Manager has orchestration work to do! Refresh Graphify Knowledge Graph + Checkpoint Digest
            graphify_mem.build_knowledge_graph(PROJECT_ROOT)
            memory_digest = graphify_mem.build_agent_memory_digest("lead", PROJECT_ROOT)

            reports_block = ""
            if unread_reports:
                reports_block = "\n=== NEW WORKER COMPLETION REPORTS ===\n" + json.dumps(unread_reports, indent=2, ensure_ascii=False) + "\n"

            manager_task_desc = "Reviewing worker reports, committing verified work & dispatching next tasks" if unread_reports else board_reason
            client.update_status(status="working", current_task=manager_task_desc, active_tool="leader-orchestrator")
            print(f"{ts()}👑 [LEADER ORCHESTRATOR LEO WORKING]: {manager_task_desc}")

            agy_ctl_script = os.path.join(PROJECT_ROOT, "engine", "agy_ctl.py")
            git_ops_script = os.path.join(PROJECT_ROOT, "engine", "git_ops.py")
            flutter_note = (
                f"\nCRITICAL FLUTTER WORKSPACE RULE: `{cur_ws['path']}` is a native **Flutter (Dart)** mobile app (`{cur_ws.get('flutterRelDir') or 'frontend'}/lib/**/*.dart`)! "
                "Always dispatch `frontend` / `designer` to edit real `.dart` widgets/screens — NEVER HTML demo files!"
                if cur_ws.get("isFlutter")
                else ""
            )
            manager_prompt = f"""[LEADER ORCHESTRATOR WAVE {auto_wave_turns + 1}/{MAX_AUTO_WAVE_TURNS}] You are LEO, the Leader Orchestrator running on {client.active_model}.
ACTIVE TARGET PROJECT: {cur_ws['path']} ({cur_ws['stackLabel']})
ACTIVE BOARD FILE: {cur_ws['boardPath']}
ACTIVE PRD FILE: {cur_ws['prdPath']}{flutter_note}
OPERATE IN 100% ENGLISH.

{memory_digest}
{reports_block}
YOUR LEADER ORCHESTRATION DUTIES IN THIS TURN:
1. Inspect `{cur_ws['prdPath']}` and `{cur_ws['boardPath']}`. Mark any finished or superseded tasks as `[x]`.
2. Review any worker completion reports above and checkpoint verified changes via:
   `python3 "{git_ops_script}" checkpoint "<Summary>"`
3. If unblocked work remains for specialists, dispatch atomic tasks now via:
   `python3 "{agy_ctl_script}" dispatch --to <role> --task-id <ID> --instruction "Detailed English instructions for {cur_ws['path']}..."`
4. GROWTH LOOP: When a worker report verifies a user-facing feature or milestone, also dispatch `media` (task id `MKT-<feature>`)
   with a launch brief: the feature's user benefit, target audience, one 9:16 short-video script (hook / body / CTA), post captions
   for TikTok, Instagram Reels and YouTube Shorts, and App Store / Play Store "What's New" copy. Never dispatch marketing for
   unverified or internal-only work, and dispatch at most one MKT task per feature.
5. IMPORTANT: If all current user-requested work is done and verified, mark remaining wave tasks `[x]` and state clearly that the wave is complete so the studio returns cleanly to standby!
   Do NOT write `backend/` or `frontend/` code yourself — orchestrate your specialists!
"""
            res = client.generate(manager_prompt, include_tools=True)
            last_board_mtime = os.path.getmtime(board_path_watch) if os.path.exists(board_path_watch) else last_board_mtime
            if "error" in res:
                err_str = str(res["error"])
                is_quota = bool(res.get("quota_exhausted")) or any(
                    k in err_str.lower() for k in ("quota", "exhausted", "429", "limit")
                )
                print(f"⚠️ [LEADER LEO ERROR]: {err_str}")
                if is_quota and res.get("retry_at"):
                    # Every pooled account is cooling down: sleep until the first one frees up.
                    wait_s = int(max(30, min(res["retry_at"] - time.time(), 3600)))
                    client.update_status(
                        status="waiting",
                        current_task=f"All accounts cooling down (~{wait_s // 60} min)",
                        waiting_reason=err_str,
                    )
                    print(f"{ts()}🧊 [LEADER LEO] All accounts on cooldown; resuming in ~{wait_s}s.")
                    for _ in range(wait_s):
                        time.sleep(1.0)
                        if check_control_state(role) == "PAUSE" or not is_parent_session_alive():
                            break
                        if os.path.exists(os.path.join(PROJECT_ROOT, "collaboration", "inbox", role, "human_prompt.json")):
                            break
                    continue
                if is_quota:
                    consecutive_quota_errors += 1
                    if consecutive_quota_errors >= 2:
                        # Auto-pause Leader Leo permanently until quota resets or operator switches model/resumes!
                        ctrl_path = os.path.join(PROJECT_ROOT, "collaboration", "metrics", "lead_control.json")
                        try:
                            with open(ctrl_path, "w", encoding="utf-8") as cf:
                                json.dump({"command": "PAUSE", "reason": "AGY quota exhausted — auto-paused", "timestamp": time.time()}, cf, indent=2)
                        except Exception:
                            pass
                        print(f"{ts()}🛑 [LEADER LEO AUTO-PAUSED]: Quota exhausted across fallback models. Press Resume or Switch Model to continue.")
                        client.update_status(
                            status="paused",
                            current_task="Auto-Paused: AGY Quota Exhausted",
                            waiting_reason="All fallback models hit quota. Click Resume or switch model in Terminal Drawer.",
                        )
                        continue
                    client.update_status(
                        status="error",
                        current_task="Quota Cooldown (Waiting 90s...)",
                        waiting_reason=f"{err_str} — waiting 90s before auto-pause.",
                    )
                    for _ in range(90):
                        time.sleep(1.0)
                        if check_control_state(role) == "PAUSE" or not is_parent_session_alive():
                            break
                        if os.path.exists(os.path.join(PROJECT_ROOT, "collaboration", "inbox", role, "human_prompt.json")):
                            break
                    continue

                client.update_status(status="error", current_task=f"Error: {err_str[:45]}", waiting_reason=err_str)
                time.sleep(15)
                continue

            consecutive_quota_errors = 0
            auto_wave_turns += 1
            reply_txt = res.get("text", "")
            tag_dispatches = parse_and_dispatch_tags(reply_txt) if reply_txt else 0
            if reply_txt:
                print(f"💬 [LEADER LEO]: {reply_txt.strip()[:600]}")

            post_active = agy_ctl.get_active_commands_summary()
            post_reports = agy_ctl.has_unread_reports()
            if not post_active and not post_reports and tag_dispatches == 0:
                zero_dispatch_streak += 1
            else:
                zero_dispatch_streak = 0

            if (zero_dispatch_streak >= 2 and not post_active and not post_reports) or (auto_wave_turns >= MAX_AUTO_WAVE_TURNS and not post_active):
                idle_board_ack = True
                print(f"{ts()}🛑 [LEADER LEO WAVE COMPLETE]: Settling cleanly into Waiting Lounge after {auto_wave_turns} turn(s).")
                client.update_status(
                    status="waiting",
                    current_task="Wave settled — Seated in Waiting Lounge",
                    waiting_reason="Leader wave finished cleanly. Send a new prompt to resume orchestration.",
                )

            time.sleep(2)

        else:
            # ── SPECIALIST WORKER (DESIGNER / SECURITY / BACKEND / FRONTEND / QA / DEVOPS / MEDIA) ──
            if role == "media":
                try:
                    maybe_schedule_marketing_autopilot()
                except Exception as e:
                    print(f"{ts()}⚠️ [NOVA AUTOPILOT] {e}")
            elif role == "scout" and not autopilot_disabled():
                try:
                    if scout_mod.dispatch():
                        print(f"{ts()}🔎 [IRIS AUTOPILOT] Scheduled a scout run")
                except Exception as e:
                    print(f"{ts()}⚠️ [IRIS AUTOPILOT] {e}")
            cmd = agy_ctl.pop_next_pending_command(role)
            if not cmd:
                sig = ("worker_idle",)
                if last_status_sig != sig or cycle % 12 == 0:
                    client.update_status(
                        status="waiting",
                        current_task="Seated in Waiting Lounge (0 Quota)",
                        waiting_reason="Waiting in Lounge for Leader Orchestrator Leo dispatch...",
                    )
                    last_status_sig = sig
                for _ in range(12):
                    time.sleep(0.4)
                    if check_control_state(role) == "PAUSE" or not is_parent_session_alive():
                        break
                    if os.path.exists(os.path.join(PROJECT_ROOT, "collaboration", "inbox", role, "human_prompt.json")):
                        break
                    if agy_ctl.has_pending_command(role):
                        break
                continue
            last_status_sig = None

            task_id = cmd.get("task_id", "")
            instr = cmd.get("instruction", "")
            model_ov = cmd.get("model") or None
            if task_id and task_skipped_on_board(task_id):
                agy_ctl.complete_command(cmd, f"{task_id} was skipped by the operator on the dashboard; not executed.", status="DONE")
                print(f"{ts()}⏭️  [{role.upper()}] {task_id} skipped by operator — not executed.")
                continue
            if task_id and int(cmd.get("attempts", 1)) > 1 and task_done_on_board(task_id):
                agy_ctl.complete_command(cmd, f"{task_id} is already marked [x] on the board; skipped replay.", status="DONE")
                print(f"{ts()}⏭️  [{role.upper()}] {task_id} already done on board — skipped replay.")
                continue
            if role == "media" and task_id.startswith("MKT-VIDEO-"):
                # Video rendering moved to Kai (director); hand over render tasks queued for Nova before the switch.
                moved = agy_ctl.dispatch_command("director", instr, task_id=task_id, model=model_ov or "", from_role=cmd.get("from") or "operator")
                agy_ctl.complete_command(cmd, f"{task_id} handed over to the director ({moved['id']}); Nova no longer renders video.", status="DONE")
                print(f"{ts()}🎬 [MEDIA] {task_id} handed over to DIRECTOR ({moved['id']}).")
                continue
            if role == "director":
                gate_ok, gate_why, _vid = video_script.director_gate(task_id)
                if not gate_ok:
                    agy_ctl.complete_command(cmd, f"Director refused {task_id or cmd.get('id')}: {gate_why}.", status="DONE")
                    print(f"{ts()}⛔ [DIRECTOR] {task_id or cmd.get('id')} refused: {gate_why}")
                    continue
                if getattr(client, "is_free_tier_only", lambda: False)():
                    agy_ctl.requeue_command(cmd, not_before=time.time() + 600, note="Free Tier Mode blocks Claude; the director waits.")
                    client.update_status(status="waiting", current_task=f"{task_id} waits: Free Tier Mode blocks Claude",
                                         waiting_reason="Turn off Free Tier Mode so Kai can render on Claude.")
                    time.sleep(5)
                    continue
                model_ov = video_script.normalize_model(model_ov)
                video_script.mark_rendering(task_id)
            headline = f"[{task_id}] {instr[:48]}" if task_id else instr[:55]

            # Save pre-task recovery checkpoint + load Graphify memory slice (with operator_override so workers always execute!)
            git_ops.create_git_checkpoint(f"Pre-{task_id or role.upper()}", role=role, project_root=PROJECT_ROOT)
            before_dirty = git_ops.dirty_tracked_files(PROJECT_ROOT)
            worker_memory = graphify_mem.build_agent_memory_digest(role, PROJECT_ROOT, operator_override=True)

            by = {"media": "NOVA AUTOPILOT", "scout": "IRIS AUTOPILOT", "operator": "OPERATOR"}.get(cmd.get("from"), "LEADER LEO")
            print(f"\n{ts()}🫡 [{role.upper()} DISPATCHED BY {by}]: {headline}")
            client.update_status(status="working", current_task=headline, waiting_reason=None, active_tool="ecc-worker")

            fe_rule = (
                f"Target project `{cur_ws['path']}` is a **Flutter (Dart)** app! Modify ONLY real Dart/Flutter files inside `{cur_ws.get('flutterDir') or 'frontend'}/lib/` (and `pubspec.yaml` if needed) — NEVER create/edit HTML files! Run `flutter analyze` inside `{cur_ws.get('flutterDir')}` to verify."
                if cur_ws.get("isFlutter")
                else "Write UI code ONLY inside `frontend/`."
            )
            qa_rule = (
                f"Verify `{cur_ws['path']}` by running `flutter analyze` (and `flutter test` if present) inside `{cur_ws.get('flutterDir')}`!"
                if cur_ws.get("isFlutter")
                else f"Run test suites and `python3 \"{os.path.join(PROJECT_ROOT, 'tests', 'qa_gate.py')}\"`; report exact findings in English."
            )
            hig_inject = ""
            if role in ("designer", "frontend"):
                try:
                    hig_inject = "\n" + apple_hig.build_designer_hig_prompt_block() + "\n"
                except Exception:
                    hig_inject = ""

            domain_rules = {
                "backend": f"Write backend code ONLY inside `{os.path.join(cur_ws['path'], 'backend')}`.",
                "frontend": fe_rule,
                "designer": fe_rule,
                "security": f"Audit OWASP Top 10, auth, and secret hygiene across `{cur_ws['path']}`.",
                "qa": qa_rule,
                "devops": "Maintain Docker, CI/CD workflows, health checks, and build scripts cleanly.",
                "media": (
                    # Script-writing briefs get no poster pipeline: its `campaigns/<task_id>` folder made Nova write
                    # video_script.json into `MKT-BRIEF-*-SCRIPT/` instead of the brief's campaign folder.
                    media_script_rule()
                    if is_script_brief_task(task_id)
                    else "Act as Marketing Team Lead. Unless the instruction already follows the pipeline below, produce the campaign with it.\n"
                    + marketing_pipeline_rules(task_id if task_id.startswith("MKT") else f"MKT-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
                ),
                "scout": (
                    "Act as Iris, the Content Scout. Unless the instruction already follows it, run the scout procedure below. "
                    "Never publish, never edit app source code, never render video.\n"
                    + scout_mod.instruction(task_id if task_id.startswith("SCOUT-") else f"SCOUT-{datetime.now().strftime('%Y%m%d-%H%M')}")
                ),
                "director": (
                    "Act as Kai, the Video Director. Render ONLY the operator-approved script named in the instruction with Remotion, "
                    "exactly as approved. Never publish or post; never edit app source code; never change the script."
                ),
            }
            domain_rule = domain_rules.get(role, "Execute within your assigned domain boundaries.")
            worker_prompt = f"""[COMMAND FROM LEADER ORCHESTRATOR LEO]
Active Target Project: {cur_ws['path']} ({cur_ws['stackLabel']})
Active Board File: {cur_ws['boardPath']}
Command ID: {cmd.get('id')}
Task ID: {task_id or 'Assigned Task'}
Target Role: {role.upper()}
OPERATE IN 100% ENGLISH.

{worker_memory}
{hig_inject}
INSTRUCTION TO EXECUTE NOW:
{instr}

MANDATORY RULES:
1. {domain_rule}
2. Verify your work by running analyzer/build/test checks before finishing.
3. Conclude with a concise English technical summary of exact files created/modified in `{cur_ws['path']}` and verification results (citing `[HIG: <page>.json]` beside every UI design decision!).
"""
            gen_kwargs = {"effort": cmd.get("effort") or None} if getattr(client, "provider", "") == "agy" else {}
            res = client.generate(worker_prompt, include_tools=True, model_override=model_ov, **gen_kwargs)
            if "error" in res and res.get("quota_exhausted"):
                # Nothing ran: every account is cooling down. Requeue instead of failing or rolling back.
                retry_at = float(res.get("retry_at") or (time.time() + 300))
                agy_ctl.requeue_command(cmd, not_before=retry_at, note=str(res["error"]))
                wait_min = max(1, int((retry_at - time.time()) // 60))
                print(f"{ts()}🧊 [{role.upper()}] All accounts cooling down; {task_id or cmd.get('id')} requeued (~{wait_min} min).")
                client.update_status(
                    status="waiting",
                    current_task=f"Requeued {task_id or 'task'} — accounts cooling (~{wait_min} min)",
                    waiting_reason=str(res["error"]),
                )
            elif "error" in res:
                err_str = str(res["error"])
                print(f"⚠️ [{role.upper()} EXECUTION ERROR — SCOPED ROLLBACK OF THIS TASK'S EDITS]: {err_str}")
                # Marketing roles never edit the app repo: a rollback there would only wipe other workers' or the
                # operator's edits made while this task ran.
                rb = {} if role in APP_READ_ONLY_ROLES else git_ops.rollback_task_changes(
                    before_dirty, reason=f"{role} execution error on {task_id}: {err_str[:80]}", project_root=PROJECT_ROOT)
                rb_note = f" Restored {len(rb.get('restored', []))} file(s)." if rb.get("restored") else ""
                agy_ctl.complete_command(cmd, f"Execution failed: {err_str}.{rb_note}", status="ERROR")
                client.update_status(status="error", current_task=f"Error: {err_str[:45]}", waiting_reason=err_str)
                time.sleep(5)
            else:
                summary_txt = res.get("text", "").strip() or f"{role.upper()} completed task {task_id}."
                graphify_mem.record_completed_task(task_id or cmd.get("id"), role, summary_txt, project_root=PROJECT_ROOT)
                graphify_mem.build_knowledge_graph(PROJECT_ROOT)
                agy_ctl.complete_command(cmd, summary_txt, status="DONE")
                print(f"{ts()}✅ [{role.upper()} REPORTED TO LEADER LEO]: {headline}")
                client.update_status(
                    status="waiting",
                    current_task=f"Completed {task_id or 'task'} (Seated in Lounge)",
                    waiting_reason="Report delivered to Leader Leo. Waiting in Lounge...",
                )


def json_summary(args):
    if not isinstance(args, dict):
        return str(args)[:60]
    s = {}
    for k, v in args.items():
        if isinstance(v, str) and len(v) > 55:
            s[k] = v[:52] + "..."
        else:
            s[k] = v
    return str(s)


def run_tool_call(call, role):
    name = call.get("name")
    args = call.get("args", {}) or {}
    print(f"{ts()}🔧 [{role.upper()} TOOL CALL] -> {name}({json_summary(args)})")

    try:
        if name == "read_file":
            return tools.read_file(args.get("path"))
        elif name == "write_file":
            return tools.write_file(args.get("path"), args.get("content"), role=role)
        elif name == "edit_file":
            return tools.edit_file(args.get("path"), args.get("target_text"), args.get("replacement_text"), role=role)
        elif name == "run_command":
            return tools.run_command(args.get("command"))
        elif name == "send_message":
            return tools.send_message(role, args.get("recipient_role"), args.get("subject"), args.get("body"))
        elif name == "reply_message":
            return tools.reply_message(args.get("filename"), args.get("reply_text"), role)
        elif name == "update_board_task":
            return tools.update_board_task(args.get("task_id"), args.get("new_status"))
        elif name == "dispatch_task":
            if role != "lead":
                return "Orchestration Error: Only Leader Orchestrator (lead) can dispatch tasks."
            d = agy_ctl.dispatch_command(
                to_role=args.get("to_role", ""),
                instruction=args.get("instruction", ""),
                task_id=args.get("task_id", ""),
                from_role="lead",
                effort=args.get("effort", ""),
            )
            return json.dumps(d)
        elif name == "graphify_refresh":
            graphify_mem.build_knowledge_graph(PROJECT_ROOT)
            return graphify_mem.build_agent_memory_digest(role, PROJECT_ROOT)
        elif name == "git_checkpoint":
            return json.dumps(git_ops.create_git_checkpoint(args.get("label", "Agent Checkpoint"), role=role, project_root=PROJECT_ROOT))
        elif name == "git_commit":
            return json.dumps(git_ops.commit_task_deliverables(args.get("task_id", ""), role, args.get("summary", ""), push=args.get("push"), project_root=PROJECT_ROOT))
        elif name == "git_rollback":
            return json.dumps(git_ops.rollback_on_failure(args.get("target_sha", "HEAD"), args.get("reason", "Verification failed"), project_root=PROJECT_ROOT))
        else:
            return f"Unknown tool: {name}"
    except Exception as e:
        err_msg = f"Tool execution failed for '{name}': {e}"
        print(f"{ts()}⚠️ [{role.upper()} TOOL ERROR]: {err_msg}")
        return err_msg


def check_control_state(role):
    control_files = [
        os.path.join(PROJECT_ROOT, "collaboration", "metrics", "squad_control.json"),
        os.path.join(PROJECT_ROOT, "collaboration", "metrics", f"{role}_control.json"),
    ]
    for cf in control_files:
        if os.path.exists(cf):
            try:
                with open(cf, "r", encoding="utf-8") as f:
                    cmd_data = json.load(f)
                if cmd_data.get("command", "").upper() == "PAUSE":
                    return "PAUSE"
            except Exception:
                pass
    return "RUN"


def _format_attachments_block(attachments):
    """Build a readable prompt block for operator-uploaded files (images, screenshots, PDFs, code/docs)."""
    if not attachments:
        return ""
    lines = ["\n=== OPERATOR ATTACHED FILES (INSPECT DIRECTLY) ==="]
    text_exts = (".txt", ".md", ".json", ".dart", ".js", ".ts", ".tsx", ".css", ".html", ".yaml", ".yml", ".sql", ".csv", ".py", ".sh")
    for att in attachments[:8]:
        fpath = att.get("path", "")
        fname = att.get("name", os.path.basename(fpath))
        size_kb = att.get("sizeKB", "?")
        lines.append(f"- File: `{fname}` ({size_kb} KB) -> Local path: `{fpath}`")
        if fpath and os.path.exists(fpath) and fname.lower().endswith(text_exts):
            try:
                with open(fpath, "r", encoding="utf-8", errors="replace") as af:
                    snippet = af.read(4000)
                lines.append(f"  Content preview of `{fname}`:\n```\n{snippet}\n```")
            except Exception:
                pass
    lines.append("Inspect attached images/screenshots/PDFs directly at the local paths above when designing or implementing!")
    return "\n".join(lines) + "\n"


def update_prompt_history_entry(prompt_id, status, reply="", dispatched_tasks=None):
    """Persist prompt execution status & Leo's reply into collaboration/metrics/prompt_history.json."""
    if not prompt_id:
        return
    hist_path = os.path.join(PROJECT_ROOT, "collaboration", "metrics", "prompt_history.json")
    try:
        items = []
        if os.path.exists(hist_path):
            with open(hist_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                items = data.get("prompts", []) if isinstance(data, dict) else []
        for it in items:
            if it.get("id") == prompt_id:
                it["status"] = status
                if reply:
                    it["reply"] = str(reply)[:6000]
                if dispatched_tasks is not None:
                    it["dispatchedTasks"] = dispatched_tasks
                it["completedAt"] = utc_iso()
                break
        tmp = f"{hist_path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as wf:
            json.dump({"prompts": items[:80]}, wf, indent=2, ensure_ascii=False)
        os.replace(tmp, hist_path)
    except Exception:
        pass


def ensure_operator_order_dispatched(user_query, attachments=None):
    """
    Deterministic Python guarantee: if Leader Leo finishes processing a Human Operator order
    without creating any PENDING worker command (e.g. mistakenly claiming 'already done'),
    automatically create a board task and dispatch concrete commands to the appropriate specialists!
    """
    q_clean = (user_query or "").strip()
    if not q_clean and not attachments:
        return []
    # Skip auto-dispatch only for pure short status inquiries (unless files were attached)
    if not attachments and len(q_clean) < 28 and re.match(r"^(status|durum|ne durumda|neler oldu|rapor|merhaba|selam|hi|hello)\b", q_clean.lower()):
        return []

    active_now = agy_ctl.get_active_commands_summary()
    if active_now:
        return []

    ql = q_clean.lower()
    targets = []
    if any(k in ql for k in ("tiktok", "reel", "firefly", "video", "kampanya", "instagram", "shorts", "marketing")):
        targets.append("media")
    if any(k in ql for k in ("database", "sqlite", "sql", "endpoint", "backend", "api/", "tablo", "prisma", "sipariş")):
        targets.append("backend")
    if any(k in ql for k in ("owasp", "security", "güvenlik", "pentest", "token leak")):
        targets.append("security")
    if any(k in ql for k in ("docker", "ci/cd", "github action", "deploy")):
        targets.append("devops")
    if any(k in ql for k in ("apple", "hig", "human-interface-guidelines", "sf symbol", "sf-symbols", "typography", "materials", "tab-bars", "lists-and-tables", "ui'cı", "tasar", "design")):
        if "designer" not in targets:
            targets.append("designer")
    if not targets or any(k in ql for k in ("map", "harita", "fullscreen", "tam ekran", "popup", "overlay", "store", "dükkan", "ui", "ux", "css", "html", "ekran", "buton", "uber", "white", "beyaz", "apple", "hig", "sf symbol", "tasar", "sipariş")):
        if "frontend" not in targets:
            targets.append("frontend")
        if "qa" not in targets:
            targets.append("qa")

    att_note = _format_attachments_block(attachments)
    ws = workspace_cfg.get_active_workspace()
    op_id = f"OP-{datetime.now().strftime('%H%M%S')}"
    board_path = ws["boardPath"]
    try:
        with open(board_path, "a", encoding="utf-8") as bf:
            bf.write(f"\n- [ ] {op_id}: Execute & verify Human Operator directive: {q_clean[:140]}\n")
    except Exception:
        pass

    dispatched_list = []
    for role_target in targets:
        t_id = f"{role_target.upper()[:2]}-{op_id}"
        if role_target == "designer":
            instr = (
                f"Target project is `{ws['path']}` ({ws['stackLabel']}). "
                f"Read Apple Human Interface Guidelines strictly from the official JSON endpoints "
                f"(`https://developer.apple.com/tutorials/data/design/human-interface-guidelines.json` and `/SAYFA.json` for at least `layout`, `typography`, `color`, `tab-bars`, `lists-and-tables`, `sf-symbols`, `materials` — or run `python3 {PROJECT_ROOT}/engine/apple_hig.py digest`). "
                f"Design / update UI tokens & screens for:\n\"{q_clean}\"\n"
                f"Use SF Symbols (`CupertinoIcons`), Apple System Colors, and System Font (`.SF Pro`). "
                f"Beside EVERY design decision, cite which Apple HIG JSON page it came from (`[HIG: <page>.json]`).{att_note}"
            )
        elif role_target == "frontend":
            if ws.get("isFlutter"):
                instr = (
                    f"Target project is Flutter app `{ws['path']}` (`{ws.get('flutterDir')}/lib/`). "
                    f"Execute this Human Operator directive directly on the real Flutter `.dart` files (NEVER HTML!):\n\"{q_clean}\"\n{att_note}"
                    f"Run `flutter analyze` in `{ws.get('flutterDir')}` and mark `{op_id}` `[x]` in `{board_path}`."
                )
            else:
                instr = (
                    f"Execute and verify this Human Operator directive inside `{ws['path']}/frontend/`:\n\"{q_clean}\"\n{att_note}"
                    f"Also mark `{op_id}` `[x]` in `{board_path}` once verified."
                )
        elif role_target == "qa":
            if ws.get("isFlutter"):
                instr = (
                    f"Audit Flutter app `{ws.get('flutterDir')}` against this Human Operator directive:\n\"{q_clean}\"\n"
                    f"Run `flutter analyze` in `{ws.get('flutterDir')}` and mark `{op_id}` `[x]` in `{board_path}`."
                )
            else:
                instr = (
                    f"Run verification suites on `{ws['path']}` against this Human Operator directive:\n\"{q_clean}\"\n"
                    f"Ensure `{op_id}` is marked `[x]` in `{board_path}`."
                )
        else:
            instr = f"Execute and verify this Human Operator directive in `{ws['path']}` (`{role_target}` domain):\n\"{q_clean}\"\n{att_note}"

        cmd = agy_ctl.dispatch_command(to_role=role_target, instruction=instr, task_id=t_id, from_role="lead")
        print(f"{ts()}📡 [AUTO-DISPATCH ENFORCER] -> {role_target.upper()} ({cmd['id']})")
        dispatched_list.append(cmd)

    return dispatched_list


def check_human_prompt(role, client):
    inbox_dir = os.path.join(PROJECT_ROOT, "collaboration", "inbox", role)
    prompt_file = os.path.join(inbox_dir, "human_prompt.json")
    if os.path.exists(prompt_file):
        prompt_id = ""
        try:
            with open(prompt_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            os.remove(prompt_file)
            user_query = data.get("text", "")
            prompt_id = data.get("promptId", "")
            attachments = data.get("attachments", []) or []
            if prompt_id:
                update_prompt_history_entry(prompt_id, "orchestrating")

            att_names = f" [+{len(attachments)} file(s)]" if attachments else ""
            print(f"\n🚨 [{role.upper()}] DIRECT OPERATOR INQUIRY{att_names}:")
            print(f'   "{user_query}"')
            if hasattr(client, "update_status"):
                client.update_status(status="working", current_task="Processing Leader/Operator directive...")

            att_block = _format_attachments_block(attachments)
            extra_mgr_note = ""
            is_lead_directive = (role == "lead")
            is_media_directive = (role == "media")
            ws_now = workspace_cfg.get_active_workspace()
            agy_ctl_script = os.path.join(PROJECT_ROOT, "engine", "agy_ctl.py")
            if is_lead_directive:
                mem_slice = graphify_mem.build_agent_memory_digest("lead", PROJECT_ROOT, operator_override=True)
                stack_note = (
                    f"\nACTIVE TARGET WORKSPACE: `{ws_now['path']}` ({ws_now['stackLabel']})\n"
                    f"ACTIVE BOARD FILE: `{ws_now['boardPath']}`\n"
                    + (
                        f"FLUTTER MANDATE: `{ws_now['path']}` is a **Flutter (Dart)** mobile app (`{ws_now.get('flutterDir')}/lib/**/*.dart`)! "
                        "Instruct `frontend` / `designer` to edit ONLY real `.dart` files (e.g. `map_screen.dart`, `main_screen.dart`) — NEVER HTML files!\n"
                        if ws_now.get("isFlutter")
                        else ""
                    )
                )
                if getattr(client, "provider", "") == "agy":
                    extra_mgr_note = (
                        f"{stack_note}\n{mem_slice}\n"
                        "\nCRITICAL LEADER ORCHESTRATOR MANDATE (FAST <15s LIVE DISPATCH):\n"
                        "- This Human Operator order OVERRIDES ALL prior PRD rules and completed tasks!\n"
                        "- YOU ARE STRICTLY FORBIDDEN FROM SAYING 'Already implemented' OR 'Dispatches Issued: None'!\n"
                        "- If the order mentions UI, design, Apple HIG JSON, SF Symbols, colors, or typography, include `designer` alongside `frontend`!\n"
                        "- DO NOT read `frontend/` / `backend/` files or run test suites yourself — delegate immediately in ONE fast step so your workers start within 15 seconds:\n"
                        f"  1) Append a `[ ]` task to `{ws_now['boardPath']}`.\n"
                        f"  2) IMMEDIATELY run `python3 \"{agy_ctl_script}\" dispatch --to <designer|frontend|backend|qa|media> --task-id <ID> --instruction \"...\"` (pass any attached file paths so specialists can inspect them)!"
                    )
                else:
                    extra_mgr_note = (
                        f"\n{mem_slice}\n"
                        "\nCRITICAL LEADER ORCHESTRATOR MANDATE: You MUST NOT skip dispatching! "
                        "Add a `[ ]` task to `collaboration/board.md`, call `git_checkpoint`, and call `dispatch_task` for at least one specialist worker!"
                    )
            elif is_media_directive:
                vs_path = os.path.join(PROJECT_ROOT, "engine", "video_script.py")
                extra_mgr_note = (
                    "\nIMPORTANT MARKETING TEAM LEAD ACTION (100% ENGLISH):\n"
                    "Plan or produce the campaign with the slogan-poster pipeline (`engine/poster_render.py`). "
                    f"For a VIDEO request never render yourself and never use the retired Firefly reel generator: run "
                    f"`python3 \"{vs_path}\" brief \"<the operator's request>\"`, which queues a Claude script-writing task; "
                    "the operator approves the script and Kai (director) renders it with Remotion."
                )
            elif role == "director":
                extra_mgr_note = (
                    "\nIMPORTANT VIDEO DIRECTOR RULE: you render only scripts the operator approved in the dashboard "
                    "(pipeline status SCRIPT_APPROVED). Answer questions and report status, but do not render anything unapproved."
                )
            else:
                extra_mgr_note = (
                    f"\nIMPORTANT {role.upper()} SPECIALIST ACTION:\n"
                    "Execute this operator instruction directly inside your domain using file & command tools, update tests if needed, and verify!"
                )

            accountability_prompt = f"""
[HIGH PRIORITY - HUMAN OPERATOR ORDER TO {role.upper()}]
Operator order (MUST be actively dispatched & verified — NEVER skip as 'already done'):
"{user_query}"
{att_block}{extra_mgr_note}
Respond concisely in clear English covering exact dispatches issued and actions taken.
"""
            if getattr(client, "provider", "") == "agy":
                res = client.generate(accountability_prompt, include_tools=True, fresh_session=True)
            else:
                res = client.generate(accountability_prompt, include_tools=True)
                process_turn(client, res, role)

            if "error" in res and is_lead_directive:
                err_str = str(res["error"])
                # Even if Leo's own LLM model hit quota, auto-dispatch to specialists right away instead of dropping the order!
                auto_cmds = ensure_operator_order_dispatched(user_query, attachments=attachments)
                routed_ids = [c["id"] for c in auto_cmds]
                explanation = (
                    f"⚠️ Leader Leo model hit limit ({err_str}), so order was auto-routed directly to specialists: {', '.join(routed_ids)}"
                    if auto_cmds
                    else f"⚠️ Leader Leo could not run due to model limit: {err_str}"
                )
                update_prompt_history_entry(prompt_id, "dispatched" if auto_cmds else "error", explanation, routed_ids)
                reply_file = os.path.join(PROJECT_ROOT, "collaboration", "metrics", f"{role}_human_reply.json")
                with open(reply_file, "w", encoding="utf-8") as rf:
                    json.dump({"query": user_query, "reply": explanation, "timestamp": utc_iso()}, rf, indent=2)
                return True

            explanation = res.get("text", "")
            if is_lead_directive and getattr(client, "provider", "") == "agy" and explanation:
                parse_and_dispatch_tags(explanation)

            dispatched_ids = [c["id"] for c in agy_ctl.get_active_commands_summary()]
            # Hard Python guarantee: if Lead STILL issued 0 dispatches on an actionable operator prompt, auto-dispatch immediately!
            if is_lead_directive and not dispatched_ids:
                auto_cmds = ensure_operator_order_dispatched(user_query, attachments=attachments)
                if auto_cmds:
                    dispatched_ids = [c["id"] for c in auto_cmds]
                    routed_str = ", ".join(f"{c['to'].upper()} ({c['id']})" for c in auto_cmds)
                    explanation = (explanation + f"\n\n📡 **Auto-Dispatched to Squad:** {routed_str}").strip()

            if not explanation:
                explanation = f"Active Task: {getattr(client, 'current_task', None) or 'Synchronizing with board.md'}. Operating normally."
            print(f"\n{ts()}📢 [{role.upper()} REPORT]:\n{explanation}\n")
            update_prompt_history_entry(prompt_id, "dispatched" if dispatched_ids else "done", explanation, dispatched_ids)
            reply_file = os.path.join(PROJECT_ROOT, "collaboration", "metrics", f"{role}_human_reply.json")
            with open(reply_file, "w", encoding="utf-8") as rf:
                json.dump({
                    "query": user_query,
                    "reply": explanation,
                    "attachments": [a.get("name") for a in attachments],
                    "timestamp": utc_iso(),
                }, rf, indent=2)
            return True
        except Exception as e:
            print(f"⚠️ [{role.upper()}] Human prompt error: {e}")
            if prompt_id:
                update_prompt_history_entry(prompt_id, "error", str(e))
    return False


def check_should_agent_work(role):
    ws = workspace_cfg.get_active_workspace()
    board_path = ws["boardPath"]
    board = ""
    if os.path.exists(board_path):
        with open(board_path, "r", encoding="utf-8") as f:
            board = f.read()

    openapi_exists = ws["isExternal"] or os.path.exists(os.path.join(ws["path"], "specs", "openapi.yaml"))
    lines = board.splitlines()

    if role == "lead":
        if not ws["isExternal"]:
            structure_exists = os.path.exists(os.path.join(ws["path"], "DIRECTORY_STRUCTURE.md"))
            if not openapi_exists or not structure_exists:
                return True, "Initial architecture setup: PRD analysis, contracts & task orchestration"

        has_pending_tasks = any(("- [ ]" in l or "TODO" in l or "IN_PROGRESS" in l) for l in lines)
        if has_pending_tasks:
            return True, f"Orchestrating {ws['name']} tasks & dispatching specialist workers"

        return False, f"All {ws['name']} tasks completed. Standing by in Waiting Lounge."

    elif role == "backend":
        if not openapi_exists:
            return False, "Waiting for Tech Lead to publish specs/openapi.yaml."
        has_be_tasks = any("BE-" in l and ("- [ ]" in l or "TODO" in l or "IN_PROGRESS" in l) for l in lines)
        if has_be_tasks:
            return True, "Implementing Backend API & persistence tasks (BE-*)"
        return False, "No active TODO/IN_PROGRESS BE-* tasks on collaboration/board.md."

    elif role == "frontend":
        if not openapi_exists:
            return False, "Waiting for Tech Lead to publish specs/openapi.yaml."
        has_fe_tasks = any("FE-" in l and ("- [ ]" in l or "TODO" in l or "IN_PROGRESS" in l) for l in lines)
        if has_fe_tasks:
            return True, "Implementing Frontend UI tasks (FE-*)"
        return False, "No active TODO/IN_PROGRESS FE-* tasks on collaboration/board.md."

    elif role == "qa":
        has_review_tasks = any("QA-" in l and ("- [ ]" in l or "TODO" in l or "IN_PROGRESS" in l or "REVIEW" in l) for l in lines)
        if has_review_tasks:
            return True, "Running QA test suites, security & compliance audits (QA-*)"
        return False, "Waiting for tasks ready for QA review."

    return True, "Autonomous execution"


def run_agent_loop(role, provider=None, tier=None, model=None):
    client = build_client(role, provider=provider, model=model, tier=tier)

    print("============================================================")
    print(f"🚀 AJANS AUTONOMOUS WORKER: {role.upper()}")
    print(f"   Provider: {getattr(client, 'provider', 'ai').upper()} | Tier: {getattr(client, 'tier', 'HIGH')}")
    print(f"   Active Model: {client.active_model} | Root: {PROJECT_ROOT}")
    if getattr(client, "provider", "") == "agy":
        mode_desc = "👑 CONTINUOUS MANAGER (Claude-first)" if role == "lead" else "🫡 COMMAND-DRIVEN AGY WORKER (0 Idle Quota)"
        print(f"   AGY Architecture: {mode_desc}")
    print("============================================================\n")

    step_count = 0
    boot_needed = True

    while True:
        try:
            # Delegate to hierarchical Manager-Worker loop whenever provider is 'agy'
            if getattr(client, "provider", "") == "agy":
                swapped = run_agy_hierarchical_loop(role, client)
                if swapped is not None:
                    client = swapped
                    boot_needed = True
                    continue
                break

            step_count += 1

            while check_control_state(role) == "PAUSE":
                if hasattr(client, "update_status"):
                    client.update_status(
                        status="paused",
                        current_task="Paused by operator (PAUSED)",
                        waiting_reason="Press RESUME in Dashboard to continue.",
                    )
                print(f"{ts()}⏸️  [{role.upper()} PAUSED]: Waiting for operator RESUME...")
                time.sleep(3)

            client = maybe_hotswap_client(role, client)
            if getattr(client, "provider", "") == "agy":
                continue
            if hasattr(client, "check_dynamic_config"):
                client.check_dynamic_config()

            if boot_needed:
                boot_needed = False
                should_work, init_reason = check_should_agent_work(role)
                inbox_now = tools.check_inbox(role)
                if should_work or inbox_now:
                    if hasattr(client, "update_status"):
                        client.update_status(status="working", current_task=init_reason)
                    boot_prompt = f"""
Agent {role.upper()} online ({client.active_model}).
1. Check unread messages in your inbox if any.
2. TOKEN CONSERVATION MANDATE: Rely on pre-loaded shared_memory.json digest; avoid re-reading large spec files unnecessarily.
3. Inspect collaboration/board.md for your assigned {role.upper()} tasks.
4. Execute concrete next steps via tool calls and verify with tests.
"""
                    turn_response = client.generate(boot_prompt)
                    process_turn(client, turn_response, role)

            time.sleep(3)

            if check_human_prompt(role, client):
                continue

            inbox = tools.check_inbox(role)
            if inbox:
                if hasattr(client, "update_status"):
                    client.update_status(status="working", current_task=f"Processing message: {inbox[0]['file']}")
                for msg in inbox:
                    print(f"{ts()}📩 [{role.upper()}] Incoming message: {msg['file']}")
                    prompt = (
                        f"You received an inter-agent request ({msg['file']}):\n{msg['content']}\n"
                        "Act on it using tool calls, then invoke reply_message to mark it RESOLVED."
                    )
                    res = client.generate(prompt)
                    process_turn(client, res, role)

                    fpath = os.path.join(tools.PROJECT_ROOT, "collaboration", "requests", msg["file"])
                    if os.path.exists(fpath):
                        with open(fpath, "r", encoding="utf-8") as rf:
                            fc = rf.read()
                        if re.search(r"[-*]\s*\*\*Status:\*\*\s*PENDING", fc, re.IGNORECASE) or "Status: PENDING" in fc:
                            tools.reply_message(msg["file"], f"Acknowledged & processed by {role.upper()}.", role)
                continue

            should_work, reason = check_should_agent_work(role)
            if not should_work:
                if hasattr(client, "update_status"):
                    client.update_status(status="waiting", current_task="Standby", waiting_reason=reason)
                print(f"{ts()}⏳ [{role.upper()} STANDBY]: {reason}")
                wait_max = 12
                for _ in range(wait_max):
                    if check_control_state(role) == "PAUSE":
                        break
                    if os.path.exists(os.path.join(PROJECT_ROOT, "collaboration", "inbox", role, "human_prompt.json")):
                        break
                    time.sleep(1)
                continue

            if hasattr(client, "update_status"):
                client.update_status(status="working", current_task=reason, waiting_reason=None)
            print(f"{ts()}⚡ [{role.upper()} WORKING]: {reason}")
            ping_prompt = (
                f"[Cycle {step_count}] Active objective: {reason}\n"
                f"Role: {role.upper()} | Provider: {getattr(client, 'provider', 'ai').upper()} | Model: {client.active_model}\n"
                "Check collaboration/board.md and execute the next concrete engineering step using tool calls."
            )
            res = client.generate(ping_prompt)
            process_turn(client, res, role)

        except KeyboardInterrupt:
            print(f"\n🛑 [{role.upper()}] Worker stopped by user.")
            break
        except Exception as e:
            import traceback
            print(f"\n💥 [{role.upper()} EXCEPTION]: {e}\n{traceback.format_exc()}")
            if hasattr(client, "update_status"):
                client.update_status(status="error", current_task=f"Error: {str(e)[:45]}", waiting_reason=str(e))
            time.sleep(8)


def process_turn(client, response, role):
    if not response:
        return

    if "error" in response:
        err_str = str(response["error"])
        print(f"⚠️ [{role.upper()} ERROR]: {err_str}")
        if hasattr(client, "update_status"):
            client.update_status(status="error", current_task=f"Error: {err_str[:45]}", waiting_reason=err_str)
        time.sleep(10)
        return

    calls = response.get("function_calls", [])
    max_substeps = 8
    substep = 0

    while calls and substep < max_substeps:
        substep += 1
        for call in calls:
            tool_name = call.get("name")
            call_id = call.get("id")
            if hasattr(client, "update_status"):
                client.update_status(
                    status="working",
                    current_task=getattr(client, "current_task", "Executing tool"),
                    active_tool=tool_name,
                )
            res_data = run_tool_call(call, role)
            client.append_function_result(tool_name, res_data, tool_call_id=call_id)

        time.sleep(1.5)

        next_turn = client.generate()
        if "error" in next_turn:
            err_str = str(next_turn["error"])
            print(f"⚠️ [{role.upper()} ERROR]: {err_str}")
            if hasattr(client, "update_status"):
                client.update_status(status="error", current_task=f"Error: {err_str[:45]}", waiting_reason=err_str)
            time.sleep(10)
            break
        calls = next_turn.get("function_calls", [])
        if next_turn.get("text"):
            print(f"💬 [{role.upper()}]: {next_turn['text'].strip()}")

    if response.get("text"):
        print(f"💬 [{role.upper()}]: {response['text'].strip()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AJANS Universal Multi-AI & AGY Autonomous Agent Worker")
    parser.add_argument("--role", required=True, choices=["lead", "designer", "security", "backend", "frontend", "qa", "devops", "media", "scout", "director"], help="Agent role")
    parser.add_argument(
        "--provider",
        choices=list(SUPPORTED_PROVIDERS) + ["antigravity", "anthropic", "xai", "local"],
        help="AI provider (agy, gemini, claude, openai, deepseek, openrouter, grok, groq, ollama)",
    )
    parser.add_argument("--tier", choices=["xhigh", "high", "medium", "low"], help="Reasoning effort tier")
    parser.add_argument("--model", type=str, help="Explicit model name override (e.g. gemini-3.8-flash-high, claude-sonnet-4-6)")
    parser.add_argument("--instance", type=int, default=1, help="Extra worker of the same role (2, 3...) sharing its task queue")
    parser.add_argument("--turbo", action="store_true", help=argparse.SUPPRESS)  # retired no-op, kept so old launch commands still work
    args = parser.parse_args()
    if args.instance > 1 and args.role == "lead":
        parser.error("Only one lead runs.")
    os.environ["AJANS_WORKER_INSTANCE"] = str(args.instance)
    acquire_role_pid_lock(args.role, args.instance)

    while True:
        try:
            if not is_parent_session_alive():
                break
            run_agent_loop(args.role, provider=args.provider, tier=args.tier, model=args.model)
            break
        except (KeyboardInterrupt, SystemExit):
            print(f"\n🛑 [{args.role.upper()}] Worker stopped cleanly.")
            break
        except Exception as e:
            import traceback
            print(f"\n💥 [{args.role.upper()} SUPERVISOR CAUGHT ERROR]: {e}\n{traceback.format_exc()}")
            try:
                err_path = os.path.join(PROJECT_ROOT, "collaboration", "metrics", f"{args.role}.json")
                with open(err_path, "w", encoding="utf-8") as ef:
                    json.dump({
                        "role": args.role,
                        "status": "error",
                        "currentTask": f"Supervisor Error: {str(e)[:45]}",
                        "waitingReason": str(e),
                        "heartbeat": int(time.time() * 1000),
                        "lastHeartbeat": time.time(),
                        "lastUpdated": utc_iso(),
                    }, ef, indent=2)
            except Exception:
                pass
            print(f"⏳ [{args.role.upper()}] Supervisor retrying in 10 seconds...")
            time.sleep(10)
