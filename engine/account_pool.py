#!/usr/bin/env python3
"""
AJANS Multi-Account Pool & Role Router (engine/account_pool.py)

Spreads studio work across every AI subscription the operator owns instead of
hammering one account until it hits quota:

  - N x Antigravity (`agy`) Google accounts (free + paid), each isolated in its
    own HOME profile so their OAuth logins never collide.
  - Claude Code CLI (`claude -p`) on the operator's Claude subscription.

Routing is declared per role in `config/accounts.json` as an ordered list of
`{"use": <account id | "plan:<plan>" | "kind:<kind>">, "model": <model>}` rules.
Shared, file-locked state (`collaboration/metrics/account_pool_state.json`)
tracks in-flight calls and quota cooldowns so that when one worker burns an
account's quota, every other worker skips it immediately.

CLI:
  python3 engine/account_pool.py setup            # write default config + profile dirs
  python3 engine/account_pool.py login <id>       # interactive agy sign-in for one profile
  python3 engine/account_pool.py verify           # check every account can list models
  python3 engine/account_pool.py status           # cooldowns, in-flight, last use
  python3 engine/account_pool.py route <role>     # show the candidate order for a role
  python3 engine/account_pool.py quota [--refresh] # live remaining quota per account (agy /quota, claude /usage)
  python3 engine/account_pool.py clear [<id>]     # clear cooldowns
  python3 engine/account_pool.py unpin            # let config routing override dashboard model picks
"""

import os
import re
import sys
import json
import glob
import time
import pwd
import shutil
import fcntl
import subprocess
from contextlib import contextmanager

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CONFIG_PATH = os.path.join(PROJECT_ROOT, "config", "accounts.json")
STATE_PATH = os.path.join(PROJECT_ROOT, "collaboration", "metrics", "account_pool_state.json")
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
PROFILES_ROOT = os.path.join(REAL_HOME, ".ajans", "accounts")

# Dotfiles / dirs shared into every isolated profile HOME so tools (git, ssh,
# flutter, xcode, npm) keep working. `.gemini` is deliberately NOT shared: it
# holds the per-account agy login.
SHARED_HOME_ENTRIES = (
    ".gitconfig", ".git-credentials", ".ssh", ".config", ".zshrc", ".zprofile",
    ".bashrc", ".bash_profile", ".profile", ".npmrc", ".npm", ".pub-cache",
    ".local", ".cargo", ".nvm", ".cocoapods", ".android", ".gradle", "development",
)
SHARED_LIBRARY_ENTRIES = ("Developer", "Python")  # never share Keychains; Python = user site-packages (Pillow)

CLAUDE_MODEL_ALIASES = ("opus", "sonnet", "haiku")
# Third-party models served THROUGH agy; they draw on agy's separate "Claude and GPT" quota bucket.
AGY_3P_MODELS = (
    "claude-opus-5-5-high",
    "claude-opus-5-5-medium",
    "claude-opus-5-5-low",
    "claude-sonnet-5-5-high",
    "claude-sonnet-5-5-medium",
    "claude-sonnet-5-5-low",
    "claude-sonnet-4-6",
    "claude-opus-4-6-thinking",
    "gpt-oss-120b-medium",
)
QUOTA_FRESH_SECONDS = 1800

DEFAULT_COOLDOWNS = {
    "quota": 1800,             # agy model quota exhausted
    "claude_limit": 3600,      # Claude subscription usage window exhausted
    "needs_login": 7 * 86400,  # profile not signed in: parked until `login <id>` clears it (each try opens a browser sign-in)
    "auth_transient": 600,     # sign-in refresh failed on a network or keychain hiccup: retry soon, do not park
    "model_unavailable": 86400,
    "error": 90,               # transient CLI failure
}

DEFAULT_CONFIG = {
    "_comment": (
        "AJANS account pool. 'home': null means the current login in your real HOME. "
        "Free profiles live in ~/.ajans/accounts/<id>; sign in once with "
        "`python3 engine/account_pool.py login <id>`. Set 'enabled': false to park an account."
    ),
    "accounts": [
        {"id": "gemini-paid", "kind": "agy", "plan": "paid", "home": None, "maxConcurrent": 3, "enabled": True,
         "label": "Gemini Pro (paid) - current agy login"},
        {"id": "gemini-free-1", "kind": "agy", "plan": "free", "home": "~/.ajans/accounts/gemini-free-1", "maxConcurrent": 1, "enabled": True,
         "label": "Gemini free account #1"},
        {"id": "gemini-free-2", "kind": "agy", "plan": "free", "home": "~/.ajans/accounts/gemini-free-2", "maxConcurrent": 1, "enabled": True,
         "label": "Gemini free account #2"},
        {"id": "gemini-free-3", "kind": "agy", "plan": "free", "home": "~/.ajans/accounts/gemini-free-3", "maxConcurrent": 1, "enabled": True,
         "label": "Gemini free account #3"},
        {"id": "claude", "kind": "claude_cli", "plan": "subscription", "home": None, "maxConcurrent": 1, "enabled": True,
         "label": "Claude subscription via Claude Code CLI"},
    ],
    # Policy (operator decision 2026-11-28): Claude runs Leo; the paid Gemini Pro account carries the
    # specialists; when it is exhausted (or busy) work fails over automatically to the 3 free accounts
    # on Gemini 4 Hydrogen. Effort: xhigh only where deeper thinking pays off (design, Leo fallback),
    # high for code, medium for QA/DevOps so free quotas stretch further.
    "routing": {
        # Leo orchestrates on Claude only for as long as any Claude capacity exists: the Claude Code
        # subscription (Opus, 20% reserve kept for the operator), then the separate agy "Claude and GPT"
        # bucket on every Google account. Gemini Hydrogen is the emergency fallback, Flash 3.8 the last resort.
        "lead": [
            {"use": "claude", "model": "opus", "minRemaining": 0.2},
            {"use": "gemini-paid", "model": "claude-opus-4-6-thinking"},
            {"use": "plan:free", "model": "claude-opus-4-6-thinking"},
            {"use": "claude", "model": "sonnet", "minRemaining": 0.1},
            {"use": "gemini-paid", "model": "claude-sonnet-4-6"},
            {"use": "plan:free", "model": "claude-sonnet-4-6"},
            {"use": "gemini-paid", "model": "gemini-4-hydrogen-xhigh"},
            {"use": "plan:free", "model": "gemini-4-hydrogen-xhigh"},
            {"use": "plan:free", "model": "gemini-3.8-flash-high"},
        ],
        "security": [
            {"use": "claude", "model": "sonnet", "minRemaining": 0.2},
            {"use": "gemini-paid", "model": "claude-sonnet-4-6"},
            {"use": "plan:free", "model": "claude-sonnet-4-6"},
            {"use": "gemini-paid", "model": "gemini-4-hydrogen-high"},
            {"use": "plan:free", "model": "gemini-4-hydrogen-high"},
            {"use": "plan:free", "model": "gemini-3.8-flash-high"},
        ],
        "designer": [
            {"use": "gemini-paid", "model": "gemini-4-hydrogen-xhigh"},
            {"use": "plan:free", "model": "gemini-4-hydrogen-xhigh"},
            {"use": "plan:free", "model": "claude-sonnet-4-6"},
            {"use": "plan:free", "model": "gemini-3.8-flash-high"},
        ],
        "frontend": [
            {"use": "gemini-paid", "model": "gemini-4-hydrogen-high"},
            {"use": "plan:free", "model": "gemini-4-hydrogen-high"},
            {"use": "plan:free", "model": "claude-sonnet-4-6"},
            {"use": "plan:free", "model": "gemini-3.8-flash-high"},
        ],
        "backend": [
            {"use": "gemini-paid", "model": "gemini-4-hydrogen-high"},
            {"use": "plan:free", "model": "gemini-4-hydrogen-high"},
            {"use": "plan:free", "model": "claude-sonnet-4-6"},
            {"use": "plan:free", "model": "gemini-3.8-flash-high"},
        ],
        "qa": [
            {"use": "gemini-paid", "model": "gemini-4-hydrogen-medium"},
            {"use": "plan:free", "model": "gemini-4-hydrogen-medium"},
            {"use": "plan:free", "model": "gemini-3.8-flash-high"},
        ],
        "devops": [
            {"use": "gemini-paid", "model": "gemini-4-hydrogen-medium"},
            {"use": "plan:free", "model": "gemini-4-hydrogen-medium"},
            {"use": "plan:free", "model": "gemini-3.8-flash-high"},
        ],
        # Nova runs continuously, so she lives on the free pool and only touches the paid account
        # while it still has more than half of its Gemini quota left for engineering work.
        "media": [
            {"use": "plan:free", "model": "gemini-4-hydrogen-high", "minRemaining": 0.25},
            {"use": "gemini-paid", "model": "gemini-4-hydrogen-high", "minRemaining": 0.5},
            {"use": "plan:free", "model": "claude-sonnet-4-6"},
            {"use": "plan:free", "model": "gemini-3.8-flash-high"},
        ],
        # Iris (content scout) shares Nova's free-pool-first policy; Claude is only the fallback.
        "scout": [
            {"use": "plan:free", "model": "gemini-4-hydrogen-high", "minRemaining": 0.25},
            {"use": "gemini-paid", "model": "gemini-4-hydrogen-high", "minRemaining": 0.5},
            {"use": "claude", "model": "sonnet", "minRemaining": 0.2},
            {"use": "plan:free", "model": "gemini-3.8-flash-high"},
        ],
        # Kai (video director) renders on the Claude Code CLI only (Sonnet default, Opus per script).
        "director": [
            {"use": "claude", "model": "sonnet", "minRemaining": 0.05},
            {"use": "claude", "model": "opus", "minRemaining": 0.05},
        ],
        "default": [
            {"use": "gemini-paid", "model": "gemini-4-hydrogen-high"},
            {"use": "plan:free", "model": "gemini-4-hydrogen-high"},
            {"use": "plan:free", "model": "gemini-3.8-flash-high"},
        ],
    },
    "cooldownSeconds": DEFAULT_COOLDOWNS,
}


# ─────────────────────────────── config ────────────────────────────────

def _expand(path):
    if not path:
        return None
    if path.startswith("~"):
        path = REAL_HOME + path[1:]
    return os.path.abspath(path)


def load_config(config_path=None):
    path = config_path or CONFIG_PATH
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            cfg.setdefault("routing", DEFAULT_CONFIG["routing"])
            cfg.setdefault("cooldownSeconds", {})
            for k, v in DEFAULT_COOLDOWNS.items():
                cfg["cooldownSeconds"].setdefault(k, v)
            return cfg
        except Exception as e:
            print(f"⚠️  [ACCOUNT POOL] Invalid {path}: {e}. Using built-in defaults.")
    return json.loads(json.dumps(DEFAULT_CONFIG))


def accounts_by_id(cfg):
    return {a["id"]: a for a in cfg.get("accounts", []) if a.get("enabled", True)}


def write_default_config(force=False):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    if os.path.exists(CONFIG_PATH) and not force:
        return False
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(DEFAULT_CONFIG, f, indent=2)
    return True


# ─────────────────────────── config editing ────────────────────────────
# Used by the dashboard buttons (add account, enable/disable, reorder a role's routing). Every change is a
# read-modify-write of config/accounts.json under an exclusive lock; workers re-read the file on every turn.

GEMINI_PLANS = {
    "free": {"plan": "free", "prefix": "gemini-free", "maxConcurrent": 1, "tier": "Free Google account",
             "models": "Gemini Helium & Gemini 4 Hydrogen", "modelPrefixes": ["gemini-helium", "gemini-4-hydrogen"]},
    "pro": {"plan": "paid", "prefix": "gemini-pro", "maxConcurrent": 3, "tier": "Google AI Pro (paid)",
            "models": "Orchestrator (Neon/Carbon) · Gemini 4 Neon/Carbon · Helium · Hydrogen · Claude Opus/Sonnet 5.5"},
    "plus": {"plan": "paid", "prefix": "gemini-plus", "maxConcurrent": 2, "tier": "Google AI Plus (paid)",
             "models": "Gemini Helium & Gemini 4 Hydrogen (Plus plan)", "modelPrefixes": ["gemini-helium", "gemini-4-hydrogen"]},
}


@contextmanager
def _config_edit(config_path=None):
    path = config_path or CONFIG_PATH
    lock_path = path + ".lock"
    with open(lock_path, "a+") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            yield cfg
            tmp = f"{path}.tmp.{os.getpid()}"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
                f.write("\n")
            os.replace(tmp, path)
        finally:
            fcntl.flock(lf, fcntl.LOCK_UN)


def add_gemini_account(kind, label="", config_path=None):
    """Add a Gemini (agy) account of plan `free`, `pro` or `plus` in its own profile HOME. It starts disabled:
    sign in first (`login <id>`), then enable it. Returns the new account dict."""
    spec = GEMINI_PLANS.get(kind)
    if not spec:
        raise ValueError(f"kind must be one of {sorted(GEMINI_PLANS)}")
    with _config_edit(config_path) as cfg:
        ids = {a["id"] for a in cfg.get("accounts", [])}
        n = 1
        while f"{spec['prefix']}-{n}" in ids:
            n += 1
        aid = f"{spec['prefix']}-{n}"
        acc = {"id": aid, "kind": "agy", "plan": spec["plan"], "home": f"~/.ajans/accounts/{aid}",
               "maxConcurrent": spec["maxConcurrent"], "enabled": False, "pendingLogin": True,
               "label": label or f"{spec['tier']} #{n}", "tier": spec["tier"], "email": "", "models": spec["models"]}
        if spec.get("modelPrefixes"):
            acc["modelPrefixes"] = list(spec["modelPrefixes"])
        # Keep agy accounts together, before Claude / gateway accounts.
        accts = cfg.setdefault("accounts", [])
        last_agy = max((i for i, a in enumerate(accts) if a.get("kind") == "agy"), default=len(accts) - 1)
        accts.insert(last_agy + 1, acc)
    return acc


def set_account_enabled(account_id, enabled, config_path=None):
    with _config_edit(config_path) as cfg:
        acc = next((a for a in cfg.get("accounts", []) if a["id"] == account_id), None)
        if not acc:
            raise ValueError(f"unknown account {account_id}")
        acc["enabled"] = bool(enabled)
    return acc


def edit_routing(role, action, index=None, use=None, model=None, config_path=None):
    """Edit one role's ordered routing rules: up / down / remove <index>, or add <use> <model> [index]."""
    with _config_edit(config_path) as cfg:
        routing = cfg.setdefault("routing", {})
        if role not in routing:
            raise ValueError(f"unknown role {role}")
        rules = routing[role]
        if action in ("up", "down", "remove"):
            i = int(index)
            if not 0 <= i < len(rules):
                raise ValueError("index out of range")
            if action == "remove":
                if len(rules) == 1:
                    raise ValueError("a role needs at least one rule")
                rules.pop(i)
            else:
                j = i - 1 if action == "up" else i + 1
                if 0 <= j < len(rules):
                    rules[i], rules[j] = rules[j], rules[i]
        elif action == "add":
            names = {a["id"] for a in cfg.get("accounts", [])}
            ok_use = use in names or (use or "").startswith(("plan:", "kind:"))
            if not ok_use or not model or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,80}", model):
                raise ValueError("bad rule")
            rule = {"use": use, "model": model}
            pos = len(rules) if index is None else max(0, min(int(index), len(rules)))
            rules.insert(pos, rule)
        else:
            raise ValueError(f"unknown action {action}")
        return list(rules)


# ─────────────────────────────── state ─────────────────────────────────

def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False


@contextmanager
def _locked_state(state_path=None):
    path = state_path or STATE_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lock_f = open(path + ".lock", "a+")
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX)
        state = {"cooldowns": {}, "inflight": {}, "lastUsed": {}, "stats": {}}
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    state.update(loaded)
            except Exception:
                pass
        now = time.time()
        state["cooldowns"] = {k: v for k, v in state.get("cooldowns", {}).items() if v.get("until", 0) > now}
        state["inflight"] = {
            acct: {pid: t for pid, t in pids.items() if _pid_alive(pid)}
            for acct, pids in state.get("inflight", {}).items()
        }
        yield state
        tmp = f"{path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        os.replace(tmp, path)
    finally:
        fcntl.flock(lock_f, fcntl.LOCK_UN)
        lock_f.close()


def read_state(state_path=None):
    with _locked_state(state_path) as st:
        return json.loads(json.dumps(st))


def _cd_key(account_id, model=None):
    return f"{account_id}|{model or '*'}"


def cooldown_remaining(state, account_id, model):
    now = time.time()
    best = 0.0
    for key in (_cd_key(account_id), _cd_key(account_id, model), _cd_key(account_id, "group:" + model_group(model))):
        cd = state.get("cooldowns", {}).get(key)
        if cd:
            best = max(best, cd.get("until", 0) - now)
    return max(0.0, best)


def set_cooldown(account_id, model, reason, seconds, state_path=None):
    """model=None puts the whole account on cooldown (e.g. not signed in, Claude usage window)."""
    with _locked_state(state_path) as st:
        st["cooldowns"][_cd_key(account_id, model)] = {
            "until": time.time() + max(5, int(seconds)),
            "reason": reason[:200],
            "setAt": time.time(),
        }


def clear_cooldowns(account_id=None, state_path=None):
    with _locked_state(state_path) as st:
        if account_id:
            st["cooldowns"] = {k: v for k, v in st["cooldowns"].items() if not k.startswith(account_id + "|")}
        else:
            st["cooldowns"] = {}


def mark_start(account_id, state_path=None):
    with _locked_state(state_path) as st:
        st["inflight"].setdefault(account_id, {})[str(os.getpid())] = time.time()
        st["lastUsed"][account_id] = time.time()


def claim_candidate(candidates, state_path=None):
    """
    Atomically pick the best candidate using LIVE in-flight counts and mark it started.
    Preserves `plan_candidates` order (earliest weekly quota reset first) up to maxConcurrent,
    and spreads simultaneous workers across idle accounts when weekly reset times tie or are unknown.
    """
    if not candidates:
        return None
    with _locked_state(state_path) as st:
        now = time.time()

        def key(pair):
            idx, c = pair
            aid = c["account"]["id"]
            infl = len(st["inflight"].get(aid, {}))
            sat = infl >= int(c["account"].get("maxConcurrent", 1))
            w_rst = c.get("weeklyResetTs")
            if w_rst is None:
                w_rst = weekly_reset_ts(st, aid, c.get("model"), now=now)
            tier = c.get("tier", c.get("prio", 0))
            return (sat, tier, w_rst, infl, st["lastUsed"].get(aid, 0), idx)

        _, best = min(enumerate(candidates), key=key)
        aid = best["account"]["id"]
        st["inflight"].setdefault(aid, {})[str(os.getpid())] = time.time()
        st["lastUsed"][aid] = time.time()
        return best


def mark_end(account_id, ok=True, state_path=None):
    with _locked_state(state_path) as st:
        st["inflight"].get(account_id, {}).pop(str(os.getpid()), None)
        s = st["stats"].setdefault(account_id, {"ok": 0, "fail": 0})
        s["ok" if ok else "fail"] += 1


# ─────────────────────────────── gateways ──────────────────────────────
# A gateway account is a `claude_cli` account whose Claude Code CLI talks to a local Anthropic-compatible
# router (e.g. FreeLLMAPI on http://127.0.0.1:31415) instead of the Claude subscription:
#   {"id": "freellm", "kind": "claude_cli", "plan": "gateway",
#    "gateway": {"baseUrl": "http://127.0.0.1:31415", "keyEnv": "FREELLMAPI_KEY"}}
# Gateways are only used where a routing rule names them explicitly; `kind:claude_cli` (model overrides such
# as the director's sonnet/opus) never expands to a gateway, so real-Claude work stays on real Claude.
# A gateway whose key is missing or whose port is closed is skipped, so routing falls through untouched.

_GATEWAY_UP_CACHE = {}
GATEWAY_PROBE_TTL = 30.0


def is_gateway(account):
    return bool((account or {}).get("gateway"))


def gateway_key(account):
    gw = account.get("gateway") or {}
    return os.environ.get(gw.get("keyEnv") or "", "").strip()


def gateway_meter_url(account, start=True):
    """Base URL of the local FreeLLMAPI meter (engine/freellm_meter.py), starting it when needed.

    The meter forwards every request unchanged and records the model the gateway really routed to, its
    rate limit and monthly usage for the dashboard. Returns None (use the gateway directly) when it cannot run."""
    import socket
    gw = (account or {}).get("gateway") or {}
    if not gw.get("meterPort"):
        return None  # opt-in per account (config/accounts.json gateway.meterPort)
    port = int(gw["meterPort"])

    def is_open():
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return True
        except OSError:
            return False

    if is_open():
        return f"http://127.0.0.1:{port}"
    if not start:
        return None
    env = dict(os.environ)
    key = gateway_key(account)
    if key:
        env[gw.get("keyEnv") or "FREELLMAPI_KEY"] = key
        env["FREELLMAPI_KEY"] = key
    log_dir = os.path.join(PROJECT_ROOT, "collaboration", "metrics")
    os.makedirs(log_dir, exist_ok=True)
    with open(os.path.join(log_dir, "freellm_meter.log"), "a", encoding="utf-8") as log:
        subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "freellm_meter.py"),
                          "--port", str(port), "--upstream", gw.get("baseUrl") or "http://127.0.0.1:31415"],
                         stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, start_new_session=True)
    for _ in range(20):
        time.sleep(0.1)
        if is_open():
            return f"http://127.0.0.1:{port}"
    return None


def claude_settings_override(account, role=None, env=None, config=None):
    """`--settings` JSON that sends a Claude Code CLI run through the FreeLLMAPI meter, or None.

    User settings (`~/.claude/settings.json` "env") outrank the process environment, so when the operator points
    Claude Code itself at the FreeLLMAPI gateway, AJANS's own ANTHROPIC_BASE_URL is ignored and the meter never sees
    the traffic. A command-line `--settings` outranks user settings: it keeps the same gateway (and the operator's
    token) but goes through the meter, tagged with the role. Covers gateway accounts and any claude_cli account whose
    user settings redirect to the gateway. The key is never put on the command line."""
    env = env or os.environ
    config = config or load_config()
    gw_acc = account if is_gateway(account) else next(
        (a for a in config.get("accounts", []) if is_gateway(a) and (a.get("gateway") or {}).get("meterPort")), None)
    if not gw_acc or not (gw_acc.get("gateway") or {}).get("meterPort"):
        return None
    base = ((gw_acc.get("gateway") or {}).get("baseUrl") or "").rstrip("/")
    if not is_gateway(account):
        try:
            with open(os.path.join(env.get("HOME") or REAL_HOME, ".claude", "settings.json"), "r", encoding="utf-8") as f:
                user_base = str((json.load(f).get("env") or {}).get("ANTHROPIC_BASE_URL") or "").rstrip("/")
        except Exception:
            user_base = ""
        if not user_base or user_base != base:
            return None
    meter = gateway_meter_url(gw_acc)
    if not meter:
        return None
    out = {"ANTHROPIC_BASE_URL": meter}
    # The operator's user settings may map opus/sonnet/haiku to "auto", which skips the gateway's pinned slots
    # (e.g. opus -> Kimi K3.1 Pro on NVIDIA NIM). Gateway runs always ask for the slot model ids.
    if is_gateway(account):
        slots = (gw_acc.get("gateway") or {}).get("slots") or {}
        for alias, env_key in (("opus", "ANTHROPIC_DEFAULT_OPUS_MODEL"), ("sonnet", "ANTHROPIC_DEFAULT_SONNET_MODEL"),
                               ("haiku", "ANTHROPIC_DEFAULT_HAIKU_MODEL")):
            if slots.get(alias):
                out[env_key] = slots[alias]
        if slots.get("sonnet"):
            out["ANTHROPIC_MODEL"] = slots["sonnet"]
    if role:
        out["ANTHROPIC_CUSTOM_HEADERS"] = f"X-Ajans-Role: {role}"
    return json.dumps({"env": out})


def gateway_up(account, now=None):
    """True when the gateway has a key configured and its port accepts a TCP connection (cached 30 s)."""
    import socket
    from urllib.parse import urlparse
    if not gateway_key(account):
        return False
    url = urlparse((account.get("gateway") or {}).get("baseUrl") or "")
    host, port = url.hostname or "127.0.0.1", url.port or (443 if url.scheme == "https" else 80)
    now = now or time.time()
    hit = _GATEWAY_UP_CACHE.get((host, port))
    if hit and now - hit[0] < GATEWAY_PROBE_TTL:
        return hit[1]
    try:
        with socket.create_connection((host, port), timeout=0.5):
            up = True
    except OSError:
        up = False
        launch_gateway_app(account, now)
    _GATEWAY_UP_CACHE[(host, port)] = (now, up)
    return up


_GATEWAY_LAUNCHED = {}
GATEWAY_RELAUNCH_SECONDS = 300


def launch_gateway_app(account, now=None):
    """Open the gateway's macOS app in the background (gateway.app, e.g. "FreeLLMAPI") when its port is closed.

    At most once per 5 minutes per app; the call that finds it down still skips the gateway, a later one uses it."""
    app = ((account or {}).get("gateway") or {}).get("app")
    if not app or sys.platform != "darwin" or os.environ.get("AJANS_NO_APP_LAUNCH") == "1":
        return False
    now = now or time.time()
    if now - _GATEWAY_LAUNCHED.get(app, 0) < GATEWAY_RELAUNCH_SECONDS:
        return False
    _GATEWAY_LAUNCHED[app] = now
    try:
        subprocess.Popen(["/usr/bin/open", "-g", "-a", app], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


# ─────────────────────────────── routing ───────────────────────────────

def model_kind(model):
    m = (model or "").strip().lower()
    if not m:
        return None
    if m in AGY_3P_MODELS:
        return "agy"
    if m in CLAUDE_MODEL_ALIASES or (m.startswith("claude-") and not m.endswith(("-high", "-medium", "-low", "-xhigh"))):
        return "claude_cli"
    return "agy"


def model_group(model):
    """Quota bucket a model draws from: 'gemini' / '3p' on agy accounts, 'claude' on the Claude CLI."""
    m = (model or "").strip().lower()
    if model_kind(m) == "claude_cli":
        return "claude"
    if m in AGY_3P_MODELS or m.startswith(("claude-", "gpt-")):
        return "3p"
    return "gemini"


def _parse_iso_ts(val):
    if not val or not isinstance(val, str):
        return None
    try:
        from datetime import datetime
        return datetime.fromisoformat(val.strip().replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def _effective_bucket_remaining(bucket, fetched_at, now):
    if not isinstance(bucket, dict):
        return None
    rem = bucket.get("remaining")
    if not isinstance(rem, (int, float)):
        return None
    rst = _parse_iso_ts(bucket.get("resetAt"))
    # If the recorded reset timestamp was in the future when fetched and has now passed, the bucket has reset to 100%.
    if rst is not None and fetched_at and fetched_at < rst <= now:
        return 1.0
    return float(rem)


def weekly_reset_ts(state, account_id, model, now=None):
    """Unix timestamp when the account's weekly quota for `model` resets next
    (smaller = resets sooner = higher priority), or float('inf') when unknown/gateway."""
    now = time.time() if now is None else now
    q = (state or {}).get("quota", {}).get(account_id)
    if not q:
        return float("inf")
    fetched_at = float(q.get("fetchedAt") or 0)
    b = (q.get("groups") or {}).get(model_group(model), {}).get("weekly") or {}
    ts = _parse_iso_ts(b.get("resetAt"))
    if ts is None:
        return float("inf")
    if fetched_at and fetched_at < ts <= now:
        while ts <= now:
            ts += 7 * 86400
    return ts


def _bucket_usable_when_stale(bucket, now):
    """A depleted bucket (<2%) whose explicit `resetAt` is still in the future cannot have recovered yet,
    even if `fetchedAt` is older than QUOTA_FRESH_SECONDS (e.g. Mac slept overnight)."""
    if not isinstance(bucket, dict):
        return False
    rem = bucket.get("remaining")
    rst = _parse_iso_ts(bucket.get("resetAt"))
    return isinstance(rem, (int, float)) and rem < 0.02 and rst is not None and rst > now


def quota_remaining(state, account_id, model, now=None):
    """Lowest remaining fraction across the model's quota buckets, or None when unknown/stale."""
    now = time.time() if now is None else now
    q = state.get("quota", {}).get(account_id)
    if not q:
        return None
    fetched_at = float(q.get("fetchedAt") or 0)
    stale = (now - fetched_at) > QUOTA_FRESH_SECONDS
    buckets = q.get("groups", {}).get(model_group(model), {})
    fracs = []
    for b in buckets.values():
        if stale and not _bucket_usable_when_stale(b, now):
            continue
        eff = _effective_bucket_remaining(b, fetched_at, now)
        if eff is not None:
            fracs.append(eff)
    return min(fracs) if fracs else None


def _expand_use(use, accts):
    use = (use or "").strip()
    if use.startswith("plan:"):
        plan = use.split(":", 1)[1]
        return [a for a in accts.values() if a.get("plan") == plan]
    if use.startswith("kind:"):
        kind = use.split(":", 1)[1]
        return [a for a in accts.values() if a.get("kind") == kind and not is_gateway(a)]
    return [accts[use]] if use in accts else []


EFFORTS = ("light", "standard", "heavy")
DEFAULT_ROLE_EFFORT = {"lead": "heavy", "director": "heavy"}
LIGHT_MODEL_HINTS = ("-medium", "-low", "flash", "helium", "hydrogen", "haiku")


def window_remaining(state, account_id, model, window="5h", now=None):
    """Remaining fraction of one quota window (default the 5-hour one), or None when unknown/stale."""
    now = time.time() if now is None else now
    q = state.get("quota", {}).get(account_id)
    if not q:
        return None
    fetched_at = float(q.get("fetchedAt") or 0)
    b = q.get("groups", {}).get(model_group(model), {}).get(window) or {}
    if (now - fetched_at) > QUOTA_FRESH_SECONDS and not _bucket_usable_when_stale(b, now):
        return None
    return _effective_bucket_remaining(b, fetched_at, now)


def is_light_model(account, model):
    return is_gateway(account) or any(h in str(model).lower() for h in LIGHT_MODEL_HINTS)


def spread_candidates(cands, state, effort="standard"):
    """Prioritize accounts whose weekly quota resets soonest so expiring weekly quota is used first.

    Each account contributes its own best rule (for `light`, its cheapest one) as a lead candidate; lead candidates
    are ordered by saturation, earliest upcoming weekly reset timestamp, in-flight work, and remaining 5-hour quota.
    All other candidates follow as fallbacks. `heavy` keeps strict rule tier priority (with earliest weekly reset
    still ordered first inside each pooled tier)."""
    if effort == "heavy" or not cands:
        return cands
    now = time.time()
    by_acct = {}
    for c in cands:
        by_acct.setdefault(c["account"]["id"], []).append(c)
    leads = []
    for aid, cs in by_acct.items():
        pick = min(cs, key=lambda c: (not is_light_model(c["account"], c["model"]), c["prio"])) if effort == "light" \
            else min(cs, key=lambda c: c["prio"])
        leads.append(pick)
    inflight = lambda c: len(state.get("inflight", {}).get(c["account"]["id"], {}))

    def five_h(c):
        r = window_remaining(state, c["account"]["id"], c["model"], now=now)
        return 0.5 if r is None else r

    def w_rst(c):
        v = c.get("weeklyResetTs")
        return v if v is not None else weekly_reset_ts(state, c["account"]["id"], c["model"], now=now)

    leads.sort(key=lambda c: (c["saturated"], w_rst(c), inflight(c), -round(five_h(c), 1),
                              (not is_light_model(c["account"], c["model"])) if effort == "light" else 0, c["prio"]))
    lead_ids = {id(c) for c in leads}
    tagged_leads = [{**c, "tier": 0} for c in leads]
    rest = [{**c, "tier": 1 + int(c.get("prio", 0))} for c in cands if id(c) not in lead_ids]
    rest.sort(key=lambda c: (c["saturated"], c["prio"], w_rst(c)))
    return tagged_leads + rest


def plan_candidates(role, model_override=None, allowed_models=None, cfg=None, state=None, effort=None):
    """
    Return an ordered list of {"account": <acct dict>, "model": str, ...}.
    Cooling candidates are dropped. Saturated accounts (in-flight >= maxConcurrent)
    sink below unsaturated ones. Within each pooled tier and across spread candidates,
    accounts whose weekly quota resets soonest are prioritized first.
    """
    cfg = cfg or load_config()
    state = state if state is not None else read_state()
    now = time.time()
    accts = accounts_by_id(cfg)
    routing = cfg.get("routing", {})
    rules = list(routing.get(role) or routing.get("default") or [])

    if model_override:
        kind = model_kind(model_override)
        rules = [{"use": f"kind:{kind}", "model": model_override}] + rules

    raw = []
    min_remaining = {}
    for prio, rule in enumerate(rules):
        group = _expand_use(rule.get("use"), accts)
        rmodel = rule.get("model")
        min_remaining[(prio, rmodel)] = float(rule.get("minRemaining", 0.02))
        # Order inside a pooled group: unsaturated first, earliest weekly quota reset first, least in-flight, least recently used.
        group.sort(key=lambda a: (
            len(state.get("inflight", {}).get(a["id"], {})) >= int(a.get("maxConcurrent", 1)),
            weekly_reset_ts(state, a["id"], rmodel, now=now),
            len(state.get("inflight", {}).get(a["id"], {})),
            state.get("lastUsed", {}).get(a["id"], 0),
        ))
        for a in group:
            raw.append((prio, a, rmodel))

    seen = set()
    out = []
    for prio, a, model in raw:
        if not model:
            continue
        if model_kind(model) != a.get("kind"):
            continue
        # Accounts can declare which model families their plan offers (free Google accounts: Helium & Hydrogen).
        prefixes = a.get("modelPrefixes")
        if prefixes and not any(str(model).startswith(px) for px in prefixes):
            continue
        if allowed_models is not None and model not in allowed_models:
            continue
        key = (a["id"], model)
        if key in seen:
            continue
        seen.add(key)
        if is_gateway(a):
            if not gateway_up(a):
                continue
            # A reachable gateway has no interactive OAuth login: ignore any stale 7-day `needs_login` park.
            if not account_needs_login(state, a["id"]) and cooldown_remaining(state, a["id"], model) > 0:
                continue
        elif cooldown_remaining(state, a["id"], model) > 0:
            continue
        remaining = quota_remaining(state, a["id"], model, now=now)
        if remaining is not None and remaining < min_remaining.get((prio, model), 0.02):
            continue
        inflight = len(state.get("inflight", {}).get(a["id"], {}))
        saturated = inflight >= int(a.get("maxConcurrent", 1))
        out.append({
            "account": a,
            "model": model,
            "saturated": saturated,
            "prio": prio,
            "tier": prio,
            "remaining": remaining,
            "weeklyResetTs": weekly_reset_ts(state, a["id"], model, now=now),
        })

    out.sort(key=lambda c: (c["saturated"], c["prio"]))
    if model_override:
        return out  # an explicit model (e.g. Kai's sonnet/opus) is never traded for a spread
    effort = effort if effort in EFFORTS else DEFAULT_ROLE_EFFORT.get(role, "standard")
    return spread_candidates(out, state, effort)


def earliest_cooldown_expiry(state=None):
    state = state if state is not None else read_state()
    untils = [v.get("until", 0) for v in state.get("cooldowns", {}).values()]
    return min(untils) if untils else time.time() + 60


# ─────────────────────────── error classification ──────────────────────

_RETRY_RE = re.compile(r"(?:retry|reset|try again)[^0-9]{0,24}(\d+)\s*(s|sec|secs|seconds|m|min|mins|minutes|h|hr|hours)\b", re.I)


def classify_failure(kind, text, is_gw=False):
    """Map CLI stderr/stdout to (reason, cooldown_scope) where scope is 'model' | 'group' | 'account' | None."""
    t = (text or "").lower()
    if "could not refresh its sign-in" in t:
        return "auth_transient", "account"
    if any(k in t for k in ("please sign in", "not signed in", "not logged in", "login required", "unauthenticated", "authentication failed", "invalid api key", "run /login")):
        # Gateway routers (FreeLLMAPI) rotate multiple upstream keys: one bad upstream key is transient, never a 7-day login park.
        if is_gw:
            return "error", None
        return "needs_login", "account"
    if kind == "claude_cli" and any(k in t for k in ("usage limit", "rate limit", "limit reached", "overloaded", "429")):
        return ("error", None) if is_gw else ("claude_limit", "account")
    if any(k in t for k in ("resource_exhausted", "quota", "exhausted", "429", "rate limit", "too many requests")):
        return "quota", "group"
    if any(k in t for k in ("model not found", "unknown model", "invalid model", "unsupported model", "not available for")):
        return "model_unavailable", "model"
    return "error", None


def cooldown_seconds_for(reason, text, cfg=None):
    cfg = cfg or load_config()
    m = _RETRY_RE.search(text or "")
    if m and reason in ("quota", "claude_limit"):
        n, unit = int(m.group(1)), m.group(2).lower()
        mult = 3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1
        return max(30, min(n * mult, 6 * 3600))
    return int(cfg.get("cooldownSeconds", {}).get(reason, DEFAULT_COOLDOWNS.get(reason, 90)))


# ─────────────────────────────── live quota ────────────────────────────

_CLAUDE_USAGE_RE = re.compile(r"Current (session|week)[^:]*:\s*(\d+)%\s*used(?:\s*·\s*resets\s*([^\n]+))?", re.I)


def parse_agy_quota(raw_stdout):
    """Parse `agy -p /quota --output-format json` into {group: {window: {remaining, resetAt}}}."""
    groups = {}
    try:
        start = raw_stdout.find("{")
        data = json.loads(raw_stdout[start:]) if start != -1 else {}
    except Exception:
        return None
    for g in ((data.get("command") or {}).get("data") or {}).get("groups", []) or []:
        key = "gemini" if str(g.get("name", "")).lower().startswith("gemini") else "3p"
        for b in g.get("buckets", []) or []:
            groups.setdefault(key, {})[b.get("window") or b.get("id")] = {
                "remaining": float(b.get("remaining_fraction", 0)),
                "resetAt": b.get("reset_time"),
            }
    return groups or None


def parse_claude_usage(raw_stdout):
    """Parse Claude Code `/usage` text ("Current session: 37% used · resets ...")."""
    text = raw_stdout
    try:
        obj = json.loads(raw_stdout)
        text = obj.get("result", "") if isinstance(obj, dict) else raw_stdout
    except Exception:
        pass
    buckets = {}
    for kind, pct, reset in _CLAUDE_USAGE_RE.findall(text or ""):
        window = "5h" if kind.lower() == "session" else "weekly"
        buckets[window] = {"remaining": max(0.0, 1 - int(pct) / 100.0), "resetText": (reset or "").strip()}
    return {"claude": buckets} if buckets else None


AGY_AUTH_MARKERS = ("Print mode: triggering interactive OAuth", "consumerOAuth: starting OAuth flow")
AGY_NOT_LOGGED_IN = "AJANS: agy is not logged in for this account (it tried to open a Google sign-in page). Run: python3 engine/account_pool.py login"
# agy also falls back to the browser sign-in when a valid login merely could not be refreshed: no network (DNS) or a
# keychain read that timed out. Those must not park the account for days.
AGY_TRANSIENT_AUTH_MARKERS = ("token refresh failed due to network error", "keyringAuth: timed out")
AGY_AUTH_TRANSIENT = "AJANS: agy could not refresh its sign-in (network or keychain hiccup); the login itself is fine, retrying later."


def _agy_log_dir(env):
    return os.path.join(env.get("HOME") or REAL_HOME, ".gemini", "antigravity-cli", "log")


def _agy_auth_fallback(env, since):
    """Why an agy run started at/after `since` (same HOME) fell back to the browser OAuth.

    Returns None (it did not), "transient" (the saved login could not be refreshed: network or keychain hiccup)
    or "needs_login" (there is no usable login)."""
    d = _agy_log_dir(env)
    try:
        logs = [os.path.join(d, f) for f in os.listdir(d) if f.startswith("cli-") and f.endswith(".log")]
    except OSError:
        return None
    verdict = None
    for f in logs:
        try:
            if os.path.getmtime(f) < since - 2:
                continue
            with open(f, "r", encoding="utf-8", errors="ignore") as fh:
                text = fh.read(400_000)
        except OSError:
            continue
        if any(m in text for m in AGY_AUTH_MARKERS):
            if any(m in text for m in AGY_TRANSIENT_AUTH_MARKERS):
                verdict = verdict or "transient"
            else:
                return "needs_login"
    return verdict


def _agy_wants_browser_login(env, since):
    """True when an agy run started at/after `since` (same HOME) fell back to the interactive browser OAuth."""
    return _agy_auth_fallback(env, since) is not None


# Every browser sign-in fallback opens a Google tab in the owner's browser. While the Mac sleeps (Power Nap dark
# wakes) the network is down, the login refresh fails and agy opens a tab each time. Guard both ways:
# skip agy when Google's OAuth host is unreachable, and allow at most AGY_LOGIN_TAB_LIMIT fallbacks per window.
AGY_LOGIN_TAB_LIMIT = int(os.environ.get("AGY_LOGIN_TAB_LIMIT", "3"))
AGY_LOGIN_TAB_WINDOW = int(os.environ.get("AGY_LOGIN_TAB_WINDOW", "3600"))
AGY_LOGIN_TABS_PATH = os.path.join(PROJECT_ROOT, "collaboration", "metrics", "agy_login_tabs.json")
AGY_PAUSED_OFFLINE = "AJANS: network unreachable (Mac asleep or offline); agy not started so no sign-in tab opens. Retrying later."
AGY_PAUSED_TAB_LIMIT = "AJANS: sign-in tab limit reached for this hour; agy paused so no more Google tabs open. Retrying later."


def _network_up(host="oauth2.googleapis.com", port=443, timeout=3.0):
    import socket
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _login_tab_times():
    try:
        with open(AGY_LOGIN_TABS_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return [t for t in data if isinstance(t, (int, float)) and t > time.time() - AGY_LOGIN_TAB_WINDOW]
    except (OSError, ValueError):
        return []


def _record_login_tab():
    times = _login_tab_times() + [time.time()]
    try:
        os.makedirs(os.path.dirname(AGY_LOGIN_TABS_PATH), exist_ok=True)
        with open(AGY_LOGIN_TABS_PATH, "w", encoding="utf-8") as fh:
            json.dump(times, fh)
    except OSError:
        pass


def run_agy_guarded(cmd, env, timeout, cwd=None):
    """Run an agy command; stop it as soon as it falls back to the browser sign-in.

    A logged-out agy profile opens accounts.google.com in the browser on every non-interactive call and then waits
    forever. Returns (returncode, stdout, stderr, needs_login)."""
    import tempfile
    if len(_login_tab_times()) >= AGY_LOGIN_TAB_LIMIT:
        return 1, "", AGY_PAUSED_TAB_LIMIT + "\n" + AGY_AUTH_TRANSIENT, False
    if not _network_up():
        return 1, "", AGY_PAUSED_OFFLINE + "\n" + AGY_AUTH_TRANSIENT, False
    start = time.time()
    with tempfile.TemporaryFile("w+") as out, tempfile.TemporaryFile("w+") as err:
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=out, stderr=err, stdin=subprocess.DEVNULL,
                                text=True, start_new_session=True)
        needs_login = False
        fallback = None
        while True:
            try:
                proc.wait(timeout=2)
                break
            except subprocess.TimeoutExpired:
                pass
            fallback = _agy_auth_fallback(env, start)
            if fallback:
                needs_login = True
            if needs_login or time.time() - start > timeout:
                try:
                    os.killpg(proc.pid, 15)
                except Exception:
                    proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                if not needs_login:
                    raise subprocess.TimeoutExpired(cmd, timeout)
                break
        out.seek(0)
        err.seek(0)
        stdout, stderr = out.read(), err.read()
    if not needs_login and proc.returncode:
        fallback = _agy_auth_fallback(env, start)
    if fallback:
        _record_login_tab()
    if fallback == "transient":
        return proc.returncode or 1, stdout, (stderr + "\n" + AGY_AUTH_TRANSIENT).strip(), False
    if fallback == "needs_login":
        return proc.returncode or 1, stdout, (stderr + "\n" + AGY_NOT_LOGGED_IN).strip(), True
    return proc.returncode, stdout, stderr, False


# "OAuth: authenticated successfully as <email>" also covers "unifiedOAuth: ..." and logins restored from the keychain.
AGY_LOGIN_OK_MARKERS = ("OAuth: authenticated successfully", "Experiments refreshed after login")


def _agy_logged_in_since(env, since):
    """True when an agy log written after `since` (same HOME) records a successful sign-in."""
    d = _agy_log_dir(env)
    try:
        logs = [os.path.join(d, f) for f in os.listdir(d) if f.startswith("cli-") and f.endswith(".log")]
    except OSError:
        return False
    for f in logs:
        try:
            if os.path.getmtime(f) < since:
                continue
            with open(f, "r", encoding="utf-8", errors="ignore") as fh:
                if any(m in fh.read(800_000) for m in AGY_LOGIN_OK_MARKERS):
                    return True
        except OSError:
            continue
    return False


def unpark_signed_in_accounts(cfg=None, state_path=None):
    """Clear `needs_login` for agy accounts whose profile signed in after they were parked,
    and for gateway accounts (FreeLLMAPI) as soon as the gateway is reachable."""
    cfg = cfg or load_config()
    st = read_state(state_path)
    freed = []
    for a in cfg.get("accounts", []):
        if not account_needs_login(st, a["id"]):
            continue
        if is_gateway(a):
            if gateway_up(a):
                clear_cooldowns(a["id"], state_path=state_path)
                freed.append(a["id"])
            continue
        if a.get("kind") != "agy":
            continue
        cd = st["cooldowns"].get(_cd_key(a["id"], "*")) or {}
        if _agy_logged_in_since(env_for_account(a), float(cd.get("setAt") or 0)):
            clear_cooldowns(a["id"], state_path=state_path)
            freed.append(a["id"])
    return freed


_AGY_EMAIL_RE = re.compile(r"authenticated successfully as ([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")


def agy_profile_email(account):
    """Google account the agy profile is signed in with, from its newest sign-in log line (None if unknown)."""
    d = _agy_log_dir(env_for_account(account))
    try:
        logs = sorted((os.path.join(d, f) for f in os.listdir(d) if f.startswith("cli-") and f.endswith(".log")),
                      key=os.path.getmtime, reverse=True)
    except OSError:
        return None
    for f in logs[:40]:
        try:
            with open(f, "r", encoding="utf-8", errors="ignore") as fh:
                found = _AGY_EMAIL_RE.findall(fh.read(800_000))
        except OSError:
            continue
        if found:
            return found[-1]
    return None


def activate_signed_in_accounts(cfg=None, config_path=None):
    """Enable accounts added from the dashboard (pendingLogin) once their profile has signed in.

    Routing rules use plan:paid / plan:free, so an enabled account joins every role's pool on its next turn, for
    the app studio and the game studio alike. A profile signed in to the same Google account as an enabled account
    stays disabled (it would only share that account's quota). Returns {"enabled": [...], "duplicate": {...}}."""
    cfg = cfg or load_config(config_path)
    pending = [a for a in cfg.get("accounts", []) if a.get("pendingLogin") and a.get("kind") == "agy"]
    if not pending:
        return {"enabled": [], "duplicate": {}}
    taken = {}
    for a in cfg.get("accounts", []):
        if a.get("kind") == "agy" and a.get("enabled", True) and not a.get("pendingLogin"):
            em = agy_profile_email(a)
            if em:
                taken[em.lower()] = a["id"]
    enabled, dup = [], {}
    with _config_edit(config_path) as live:
        by_id = {a["id"]: a for a in live.get("accounts", [])}
        for a in pending:
            em = agy_profile_email(a)
            acc = by_id.get(a["id"])
            if not em or not acc:
                continue
            if em.lower() in taken:
                dup[a["id"]] = taken[em.lower()]
                acc["pendingLogin"] = "duplicate"
                continue
            acc["enabled"] = True
            acc.pop("pendingLogin", None)
            taken[em.lower()] = a["id"]
            enabled.append(a["id"])
    return {"enabled": enabled, "duplicate": dup}


def account_needs_login(state, account_id):
    cd = state.get("cooldowns", {}).get(_cd_key(account_id, "*"))
    return bool(cd and cd.get("reason") == "needs_login" and cd.get("until", 0) > time.time())


def fetch_quota(account):
    if is_gateway(account):
        return None  # the gateway tracks its own free-tier caps; failures cool it down like any account
    env = env_for_account(account)
    if account["kind"] == "agy":
        binp = find_agy_binary()
        cmd = [binp, "-p", "/quota", "--output-format", "json"] if binp else None
        parser = parse_agy_quota
    else:
        binp = find_claude_binary()
        cmd = [binp, "-p", "/usage", "--output-format", "json"] if binp else None
        parser = parse_claude_usage
    if not cmd:
        return None
    if account["kind"] == "agy":
        try:
            _, stdout, stderr, needs_login = run_agy_guarded(cmd, env, 60, cwd=PROJECT_ROOT)
        except Exception:
            return None
        if AGY_AUTH_TRANSIENT in (stderr or ""):
            set_cooldown(account["id"], None, "auth_transient", cooldown_seconds_for("auth_transient", ""))
            return None
        if needs_login:
            set_cooldown(account["id"], None, "needs_login", cooldown_seconds_for("needs_login", ""))
            return None
        return parser(stdout or "")
    try:
        res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60, cwd=PROJECT_ROOT)
    except Exception:
        return None
    return parser(res.stdout or "")


def refresh_quotas(max_age=180, cfg=None, state_path=None):
    """Fetch live quota for every enabled account whose snapshot is older than max_age seconds."""
    import threading
    cfg = cfg or load_config()
    try:
        if activate_signed_in_accounts(cfg)["enabled"]:
            cfg = load_config()
    except Exception:
        pass
    unpark_signed_in_accounts(cfg, state_path=state_path)
    st = read_state(state_path)
    now = time.time()
    # Logged-out accounts are skipped: every agy call on them opens a Google sign-in page in the browser.
    due = [a for a in accounts_by_id(cfg).values()
           if now - st.get("quota", {}).get(a["id"], {}).get("fetchedAt", 0) > max_age
           and not account_needs_login(st, a["id"])]
    results = {}

    def _one(a):
        results[a["id"]] = fetch_quota(a)

    threads = [threading.Thread(target=_one, args=(a,), daemon=True) for a in due]
    for t in threads:
        t.start()
    for t in threads:
        t.join(75)
    # Signed-in Google account per agy profile, for the dashboard (kept in the untracked state file, never in
    # config/accounts.json).
    emails = {}
    for a in accounts_by_id(cfg).values():
        if a.get("kind") == "agy":
            em = agy_profile_email(a)
            if em:
                emails[a["id"]] = em
    with _locked_state(state_path) as s2:
        s2.setdefault("emails", {}).update(emails)
        s2.setdefault("quota", {})
        for aid, groups in results.items():
            if groups:
                s2["quota"][aid] = {"fetchedAt": time.time(), "groups": groups}
    return results


def recheck_account(account_id, config_path=None, state_path=None):
    """Re-check one account now (dashboard refresh button): activate it if it was just signed in, unpark it if it
    signed in again, then fetch its live quota and signed-in email. A never-signed-in profile is not probed (each
    probe would open a Google sign-in page in the browser)."""
    try:
        activate_signed_in_accounts(config_path=config_path)
    except Exception:
        pass
    cfg = load_config(config_path)
    unpark_signed_in_accounts(cfg, state_path=state_path)
    a = next((x for x in cfg.get("accounts", []) if x.get("id") == account_id), None)
    if not a:
        raise ValueError(f"Unknown account '{account_id}'")
    out = {"ok": True, "id": account_id, "enabled": bool(a.get("enabled", True)), "signedIn": None, "email": "", "quota": False}
    if is_gateway(a):
        out["signedIn"] = gateway_up(a)
        out["message"] = "FreeLLMAPI is reachable" if out["signedIn"] else "FreeLLMAPI is not reachable"
        return out
    email = agy_profile_email(a) if a.get("kind") == "agy" else ""
    if a.get("pendingLogin") and not email:
        out["signedIn"] = False
        out["message"] = ("Not signed in yet. Press Login, finish the sign-in in Terminal (pick the plan if agy asks), "
                          "then type /exit there.")
        return out
    # The operator asked for a fresh check: drop a parked sign-in state and probe once (guarded: a logged-out
    # profile is stopped at once and parked again).
    clear_cooldowns(account_id, state_path=state_path)
    groups = fetch_quota(a)
    email = (agy_profile_email(a) if a.get("kind") == "agy" else "") or email
    st = read_state(state_path)
    with _locked_state(state_path) as s2:
        if email:
            s2.setdefault("emails", {})[account_id] = email
        if groups:
            s2.setdefault("quota", {})[account_id] = {"fetchedAt": time.time(), "groups": groups}
    out.update(email=email, quota=bool(groups), signedIn=not account_needs_login(st, account_id))
    if a.get("pendingLogin") == "duplicate":
        out["message"] = "This Google account is already in the pool; sign in with a different one."
    elif not out["signedIn"]:
        out["message"] = "Not signed in: press Login."
    elif groups:
        out["message"] = "Quota and sign-in refreshed."
    else:
        out["message"] = "Signed in, but the quota did not answer (network or keychain); it is retried automatically."
    return out


def detect_duplicate_accounts(state):
    """Two agy profiles with identical Gemini reset timestamps are the same Google account."""
    sigs = {}
    for aid, q in state.get("quota", {}).items():
        g = q.get("groups", {}).get("gemini")
        if not g:
            continue
        sig = tuple(sorted((w, (b.get("resetAt") or "")[:16]) for w, b in g.items()))
        if any(r for _, r in sig):
            sigs.setdefault(sig, []).append(aid)
    dupes = {}
    for ids in sigs.values():
        if len(ids) > 1:
            for aid in ids:
                dupes[aid] = [x for x in ids if x != aid]
    return dupes


# ─────────────────────────── profiles & binaries ───────────────────────

def ensure_profile_keychain(home):
    """
    Give each isolated profile its own empty, unlocked login keychain. Without it agy's keyring
    finds no keychain under the profile HOME and macOS shows "A keychain cannot be found to
    store 'antigravity'" (never press "Reset To Defaults" there: it targets the real keychain).
    The real user keychain search list is never modified.
    """
    kc_dir = os.path.join(home, "Library", "Keychains")
    kc = os.path.join(kc_dir, "login.keychain-db")
    if os.path.islink(kc_dir):
        return None
    env = dict(os.environ, HOME=home)
    try:
        os.makedirs(kc_dir, exist_ok=True)
        if not os.path.exists(kc):
            subprocess.run(["/usr/bin/security", "create-keychain", "-p", "", kc], env=env, capture_output=True, timeout=20)
            subprocess.run(["/usr/bin/security", "set-keychain-settings", kc], env=env, capture_output=True, timeout=20)
        subprocess.run(["/usr/bin/security", "unlock-keychain", "-p", "", kc], env=env, capture_output=True, timeout=20)
    except Exception:
        return None
    return kc


def ensure_profile_home(home):
    """Create an isolated HOME that shares tooling dotfiles but owns its own `.gemini` login."""
    home = _expand(home)
    if not home:
        return None
    os.makedirs(home, exist_ok=True)
    for name in SHARED_HOME_ENTRIES:
        src = os.path.join(REAL_HOME, name)
        dst = os.path.join(home, name)
        if os.path.exists(src) and not os.path.lexists(dst):
            try:
                os.symlink(src, dst)
            except OSError:
                pass
    lib = os.path.join(home, "Library")
    os.makedirs(lib, exist_ok=True)
    ensure_profile_keychain(home)
    for name in SHARED_LIBRARY_ENTRIES:
        src = os.path.join(REAL_HOME, "Library", name)
        dst = os.path.join(lib, name)
        if os.path.exists(src) and not os.path.lexists(dst):
            try:
                os.symlink(src, dst)
            except OSError:
                pass
    return home


PROFILE_LOGIN_FILES = (
    os.path.join(".gemini", "antigravity-cli", "antigravity-oauth-token"),
    os.path.join("Library", "Application Support", "antigravity", "credential-user-scope"),
)


def park_profile_login(home):
    """Move a profile's agy login files aside (timestamped .bak) so the next launch shows the sign-in screen."""
    stamp = int(time.time())
    parked = []
    for rel in PROFILE_LOGIN_FILES:
        f = os.path.join(home, rel)
        if os.path.exists(f) and not os.path.islink(f):
            os.replace(f, f"{f}.bak-{stamp}")
            parked.append(f)
    return parked


HEAVY_SHIM_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shims")


def env_for_account(account, role=None):
    env = dict(os.environ)
    env["HOME"] = REAL_HOME
    home = account.get("home")
    if home:
        env["HOME"] = ensure_profile_home(home)
    path_parts = [os.path.join(REAL_HOME, ".local", "bin"), "/opt/homebrew/bin", "/usr/local/bin"]
    # Heavy-job shims first: flutter test/build, xcodebuild and Firebase emulators run one at a time.
    path_parts.insert(0, HEAVY_SHIM_DIR)
    env["PATH"] = ":".join(path_parts + [env.get("PATH", "")])
    env["AJANS_AGENT"] = "1"
    env.pop("AJANS_HEAVY_LOCK_HELD", None)
    if is_gateway(account):
        # Claude Code CLI against a local Anthropic-compatible gateway: never the subscription login.
        env["ANTHROPIC_BASE_URL"] = gateway_meter_url(account) or account["gateway"].get("baseUrl", "http://127.0.0.1:31415")
        if role:
            env["ANTHROPIC_CUSTOM_HEADERS"] = f"X-Ajans-Role: {role}"
        env["ANTHROPIC_AUTH_TOKEN"] = gateway_key(account)
        env.pop("ANTHROPIC_API_KEY", None)
        env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    if role:
        env["AJANS_ROLE"] = role
    return env


def find_claude_binary():
    env_bin = os.environ.get("CLAUDE_BIN")
    if env_bin and os.access(env_bin, os.X_OK):
        return env_bin
    found = shutil.which("claude")
    if found:
        return found
    for cand in (os.path.join(REAL_HOME, ".claude", "local", "claude"), os.path.join(REAL_HOME, ".local", "bin", "claude"), "/opt/homebrew/bin/claude"):
        if os.access(cand, os.X_OK):
            return cand
    # Claude desktop app bundles the Claude Code CLI; pick the newest version.
    bundled = glob.glob(os.path.join(REAL_HOME, "Library", "Application Support", "Claude", "claude-code", "*", "*", "claude.app", "Contents", "MacOS", "claude"))

    def _ver(p):
        parts = p.split(os.sep)
        v = parts[parts.index("claude-code") + 1]
        return tuple(int(x) if x.isdigit() else 0 for x in v.split("."))

    bundled = [b for b in bundled if os.access(b, os.X_OK)]
    return max(bundled, key=_ver) if bundled else None


def find_agy_binary():
    env_bin = os.environ.get("AGY_BIN")
    if env_bin and os.access(env_bin, os.X_OK):
        return env_bin
    for cand in (shutil.which("agy"), os.path.join(REAL_HOME, ".local", "bin", "agy"), "/opt/homebrew/bin/agy", "/usr/local/bin/agy"):
        if cand and os.access(cand, os.X_OK):
            return cand
    return None


# ─────────────────────────────── CLI ───────────────────────────────────

def _fmt_secs(s):
    s = int(s)
    return f"{s // 3600}h{(s % 3600) // 60:02d}m" if s >= 3600 else f"{s // 60}m{s % 60:02d}s"


def _verify_account(a):
    env = env_for_account(a)
    if a["kind"] == "agy":
        binp = find_agy_binary()
        if not binp:
            return False, "agy binary not found"
        cmd = [binp, "models"]
    else:
        binp = find_claude_binary()
        if not binp:
            return False, "claude CLI not found (set CLAUDE_BIN)"
        cmd = [binp, "-p", "Reply with the single word OK.", "--model", "haiku", "--output-format", "json"]
    try:
        res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=90, cwd=PROJECT_ROOT)
    except subprocess.TimeoutExpired:
        return False, "timed out"
    out = (res.stdout or "") + (res.stderr or "")
    reason, _ = classify_failure(a["kind"], out)
    if res.returncode == 0 and reason != "needs_login":
        if a["kind"] == "agy":
            models = [ln.split("\t")[0] for ln in out.splitlines() if "\t" in ln]
            return True, f"{len(models)} models: {', '.join(models[:6])}"
        return True, "OK"
    return False, ("NOT SIGNED IN -> python3 engine/account_pool.py login " + a["id"]) if reason == "needs_login" else out.strip()[-200:]


def _edit_cmd(cmd, argv):
    if cmd == "add":
        acc = add_gemini_account(argv[2] if len(argv) > 2 else "", label=" ".join(argv[3:]))
        print(json.dumps({"ok": True, "account": acc}))
        return 0

    if cmd == "recheck":
        print(json.dumps(recheck_account(argv[2])))
        return 0

    if cmd in ("enable", "disable"):
        acc = set_account_enabled(argv[2], cmd == "enable")
        print(json.dumps({"ok": True, "account": acc}))
        return 0

    if cmd == "route":
        # route <role> up|down|remove <index>   |   route <role> add <use> <model> [index]
        role, action = argv[2], argv[3]
        if action == "add":
            rules = edit_routing(role, "add", index=argv[6] if len(argv) > 6 else None, use=argv[4], model=argv[5])
        else:
            rules = edit_routing(role, action, index=argv[4])
        print(json.dumps({"ok": True, "rules": rules}))
        return 0

    raise ValueError("unknown command")


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "status"
    cfg = load_config()

    if cmd in ("add", "enable", "disable", "recheck") or (cmd == "route" and len(argv) > 3):
        try:
            return _edit_cmd(cmd, argv)
        except (ValueError, IndexError, KeyError) as e:
            print(json.dumps({"ok": False, "error": str(e) or "bad arguments"}))
            return 1

    if cmd == "setup":
        created = write_default_config(force="--force" in argv)
        cfg = load_config()
        print(("✅ Wrote " if created else "ℹ️  Kept existing ") + os.path.relpath(CONFIG_PATH, PROJECT_ROOT))
        for a in cfg["accounts"]:
            if a.get("home"):
                print(f"   📁 {a['id']}: profile HOME -> {ensure_profile_home(a['home'])}")
        print("\nNext: sign in each free profile once (opens Google sign-in in your browser):")
        for a in cfg["accounts"]:
            if a.get("home") and a["kind"] == "agy":
                print(f"   python3 engine/account_pool.py login {a['id']}")
        print("Then: python3 engine/account_pool.py verify")
        return 0

    if cmd == "login":
        if len(argv) < 3:
            print("usage: account_pool.py login <account-id>")
            return 2
        # Disabled accounts can sign in too: sign in first, then set "enabled": true.
        a = next((x for x in cfg.get("accounts", []) if x.get("id") == argv[2]), None)
        if not a:
            print(f"Unknown account '{argv[2]}'.")
            return 2
        if is_gateway(a):
            gw = a["gateway"]
            print(f"🔌 {a['id']} is a gateway account, there is nothing to sign in to.")
            print(f"   1. Run FreeLLMAPI yourself (it serves {gw.get('baseUrl')}) and add provider keys in its dashboard.")
            print(f"   2. Put its unified key in .env as {gw.get('keyEnv')}=... (never commit it), then restart the engine.")
            print(f"   Status now: {'reachable' if gateway_up(a) else 'not reachable or key missing'}.")
            return 0
        env = env_for_account(a)
        binp = find_agy_binary() if a["kind"] == "agy" else find_claude_binary()
        # Profiles always get a fresh sign-in screen (use --keep to reopen the current login instead).
        fresh = "--keep" not in argv
        print(f"🔐 Sign-in for {a['id']} ({a.get('label', '')})")
        if a["kind"] == "agy" and a.get("home") and fresh:
            parked = park_profile_login(env["HOME"])
            if parked:
                print(f"   Previous login parked ({len(parked)} file(s), restorable; nothing revoked).")
            print("   Choose '1. Google OAuth' and, in the browser, pick a Google account that is NOT already used by another profile.")
            print("   Tip: if the browser auto-selects your main account, click 'Use another account'.")
        elif a["kind"] == "agy":
            print("   This is your MAIN agy login (stored in the macOS Keychain, not a profile file).")
            print("   Type /logout inside the CLI first, then sign in with the account you want.")
        elif a["kind"] == "claude_cli":
            print("   Type /login inside Claude Code and choose 'Claude account with subscription'.")
        print("   After the browser says you are signed in, come back to THIS window: if agy asks for a plan, pick it and")
        print("   wait for its prompt. Then type /exit. Keep this window open until AJANS prints the result.\n")
        if "--then-refresh" in argv:
            # Run the CLI as a child so quota and cooldowns refresh right after sign-in.
            subprocess.call([binp], env=env)
            clear_cooldowns(a["id"])
            try:
                act = activate_signed_in_accounts()
                if a["id"] in act["enabled"]:
                    print(f"\n▶ {a['id']} is now enabled and joins the pool.")
                elif a["id"] in act["duplicate"]:
                    print(f"\n⚠️ {a['id']} uses the same Google account as {act['duplicate'][a['id']]}; it stays disabled.")
            except Exception:
                pass
            refresh_quotas(max_age=0)
            ok, msg = _verify_account(a) if a["kind"] == "agy" else (True, "signed in")
            print(f"\n{'✅' if ok else '❌'} {a['id']}: {msg}")
            print("You can close this window.")
            return 0 if ok else 1
        os.execvpe(binp, [binp], env)

    if cmd == "verify":
        rc = 0
        for a in cfg["accounts"]:
            if not a.get("enabled", True):
                print(f"⏸️  {a['id']}: disabled")
                continue
            ok, msg = _verify_account(a)
            print(f"{'✅' if ok else '❌'} {a['id']:<15} {msg}")
            if ok:
                clear_cooldowns(a["id"])
            else:
                rc = 1
        return rc

    if cmd == "status":
        st = read_state()
        now = time.time()
        for a in cfg["accounts"]:
            aid = a["id"]
            infl = len(st["inflight"].get(aid, {}))
            last = st["lastUsed"].get(aid)
            stats = st["stats"].get(aid, {})
            cds = [f"{k.split('|', 1)[1]}: {v['reason']} ({_fmt_secs(v['until'] - now)})" for k, v in st["cooldowns"].items() if k.startswith(aid + "|")]
            print(f"{'⏸️ ' if not a.get('enabled', True) else '🟢' if not cds else '🧊'} {aid:<15} plan={a.get('plan'):<12} inflight={infl}/{a.get('maxConcurrent', 1)} "
                  f"ok={stats.get('ok', 0)} fail={stats.get('fail', 0)} last={'-' if not last else _fmt_secs(now - last) + ' ago'}")
            for c in cds:
                print(f"     cooldown {c}")
        return 0

    if cmd == "quota":
        if "--refresh" in argv:
            refresh_quotas(max_age=0 if "--force" in argv else 120, cfg=cfg)
        if "--quiet" in argv:
            return 0
        st = read_state()
        dupes = detect_duplicate_accounts(st)
        for a in cfg["accounts"]:
            q = st.get("quota", {}).get(a["id"])
            if not q:
                print(f"❔ {a['id']:<15} no data (run: account_pool.py quota --refresh)")
                continue
            parts = []
            for grp, wins in q["groups"].items():
                parts.append(grp + " " + " ".join(f"{w}={int(round(b['remaining'] * 100))}%" for w, b in sorted(wins.items())))
            age = _fmt_secs(time.time() - q["fetchedAt"])
            dup = f"  ⚠️ SAME ACCOUNT AS {', '.join(dupes[a['id']])}" if a["id"] in dupes else ""
            print(f"📊 {a['id']:<15} {' | '.join(parts)}  ({age} ago){dup}")
        return 0

    if cmd == "route":
        role = argv[2] if len(argv) > 2 else "lead"
        now = time.time()
        st = read_state()
        for i, c in enumerate(plan_candidates(role, cfg=cfg, state=st), 1):
            w_ts = c.get("weeklyResetTs", float("inf"))
            w_rem = window_remaining(st, c["account"]["id"], c["model"], window="weekly", now=now)
            w_info = ""
            if w_ts < float("inf"):
                pct = f"weekly={int(round(w_rem * 100))}% " if w_rem is not None else ""
                w_info = f"  ({pct}resets in {_fmt_secs(max(0, w_ts - now))})"
            print(f"{i}. {c['account']['id']:<15} {c['model']:<30}{w_info}{'  (busy)' if c['saturated'] else ''}")
        return 0

    if cmd == "clear":
        clear_cooldowns(argv[2] if len(argv) > 2 else None)
        print("✅ Cooldowns cleared.")
        return 0

    if cmd == "unpin":
        mdir = os.path.dirname(STATE_PATH)
        for f in glob.glob(os.path.join(mdir, "*_config.json")):
            try:
                with open(f, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if data.pop("pinned", None):
                    with open(f, "w", encoding="utf-8") as fh:
                        json.dump(data, fh, indent=2)
            except Exception:
                pass
        print("✅ Dashboard model pins cleared; config/accounts.json routing is authoritative again.")
        return 0

    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
