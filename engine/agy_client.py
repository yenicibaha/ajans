#!/usr/bin/env python3
"""
AJANS Pooled Native-CLI Client (agy + Claude Code CLI)

Zero-API-key client that executes autonomous turns through locally signed-in CLIs:
  - Antigravity CLI (`agy`) on any number of Google accounts, each isolated in its
    own HOME profile (see engine/account_pool.py).
  - Claude Code CLI (`claude -p`) on the operator's Claude subscription.

Every turn asks the account pool for an ordered (account, model) candidate list for
this role, runs the first healthy one, and on quota / login / model failures puts
that account (or account+model) on a shared cooldown so sibling workers skip it.
Conversation / session IDs are kept per account, since they never transfer across logins.
"""

import os
import json
import time
import threading
import subprocess
from datetime import datetime, timezone
from ledger import append_usage_entry
import workspace_cfg
import account_pool


# Models exposed by `agy models` (validated 2026-12-19 across paid Pro + free profiles).
AGY_KNOWN_MODELS = (
    # Orchestrator (Planner + Executor hybrid on paid Google AI Pro / Ultra / Enterprise)
    "gemini-pro-orchestrator-neon",
    "gemini-pro-orchestrator",
    # Gemini 4 Neon (Paid Pro / Ultra / Enterprise)
    "gemini-4-neon-xhigh",
    "gemini-4-neon-high",
    "gemini-4-neon-medium",
    "gemini-4-neon-low",
    # Gemini 4 Carbon (Paid Pro / Ultra / Enterprise)
    "gemini-4-carbon-high",
    "gemini-4-carbon-medium",
    "gemini-4-carbon-low",
    # Gemini Helium (All plans including Free & Plus; fast high-efficiency default)
    "gemini-helium-xhigh",
    "gemini-helium-high",
    "gemini-helium-medium",
    "gemini-helium-low",
    # Gemini 4 Hydrogen (All plans including Free & Plus)
    "gemini-4-hydrogen-xhigh",
    "gemini-4-hydrogen-high",
    "gemini-4-hydrogen-medium",
    "gemini-4-hydrogen-low",
    # Claude 5.5 served via AGY ("Claude and GPT" 3p quota bucket on paid plans)
    "claude-opus-5-5-high",
    "claude-opus-5-5-medium",
    "claude-opus-5-5-low",
    "claude-sonnet-5-5-high",
    "claude-sonnet-5-5-medium",
    "claude-sonnet-5-5-low",
    # Legacy / Enterprise AGY models kept for backward compatibility
    "gemini-3.8-flash-high",
    "gemini-3.8-flash-medium",
    "gemini-3.8-flash-low",
    "claude-sonnet-4-6",
    "claude-opus-4-6-thinking",
    "gpt-oss-120b-medium",
)

# Legacy fallback order (used only when the pool yields nothing at all).
AGY_HIGH_QUOTA_FALLBACKS = [
    "gemini-helium-high",
    "gemini-4-hydrogen-high",
    "gemini-helium-medium",
    "gemini-4-hydrogen-medium",
]

# Legacy Free Tier Mode constants (the toggle is retired: paid -> free failover is automatic now).
FREE_TIER_MODELS = (
    "gemini-helium-xhigh",
    "gemini-helium-high",
    "gemini-helium-medium",
    "gemini-helium-low",
    "gemini-4-hydrogen-xhigh",
    "gemini-4-hydrogen-high",
    "gemini-4-hydrogen-medium",
    "gemini-4-hydrogen-low",
)

FREE_TIER_ROLE_MODELS = {
    "lead": "gemini-helium-xhigh",
    "designer": "gemini-helium-xhigh",
    "security": "gemini-helium-high",
    "backend": "gemini-helium-high",
    "frontend": "gemini-helium-high",
    "qa": "gemini-helium-medium",
    "devops": "gemini-helium-medium",
    "media": "gemini-helium-high",
    "scout": "gemini-helium-high",
}

# Bare, display, typo or retired names -> real `agy models` ids.
# Neon, Carbon, Helium, Orchestrator and Claude 5.5 are real `agy models` ids: never downgrade them.
AGY_MODEL_ALIASES = {
    # Orchestrator (Carbon & Neon)
    "orchestrator": "gemini-pro-orchestrator",
    "orchestrator-carbon": "gemini-pro-orchestrator",
    "orchestrator (carbon)": "gemini-pro-orchestrator",
    "gemini-pro-orchestrator-carbon": "gemini-pro-orchestrator",
    "orchestrator-neon": "gemini-pro-orchestrator-neon",
    "orchestrator (neon)": "gemini-pro-orchestrator-neon",
    # Gemini Helium (including common 'hellium' / 'gemini-4-helium' spellings & display labels)
    "helium": "gemini-helium-high",
    "hellium": "gemini-helium-high",
    "gemini-helium": "gemini-helium-high",
    "gemini-hellium": "gemini-helium-high",
    "gemini-4-helium": "gemini-helium-high",
    "helium-xhigh": "gemini-helium-xhigh",
    "helium-high": "gemini-helium-high",
    "helium-medium": "gemini-helium-medium",
    "helium-low": "gemini-helium-low",
    "hellium-xhigh": "gemini-helium-xhigh",
    "hellium-high": "gemini-helium-high",
    "hellium-medium": "gemini-helium-medium",
    "hellium-low": "gemini-helium-low",
    "gemini-hellium-xhigh": "gemini-helium-xhigh",
    "gemini-hellium-high": "gemini-helium-high",
    "gemini-hellium-medium": "gemini-helium-medium",
    "gemini-hellium-low": "gemini-helium-low",
    "gemini-4-helium-xhigh": "gemini-helium-xhigh",
    "gemini-4-helium-high": "gemini-helium-high",
    "gemini-4-helium-medium": "gemini-helium-medium",
    "gemini-4-helium-low": "gemini-helium-low",
    "gemini helium (xhigh)": "gemini-helium-xhigh",
    "gemini helium (high)": "gemini-helium-high",
    "gemini helium (medium)": "gemini-helium-medium",
    "gemini helium (low)": "gemini-helium-low",
    # Gemini 4 Neon / Carbon / Hydrogen short & display names
    "gemini-4-neon": "gemini-4-neon-high",
    "gemini neon (xhigh)": "gemini-4-neon-xhigh",
    "gemini neon (high)": "gemini-4-neon-high",
    "gemini neon (medium)": "gemini-4-neon-medium",
    "gemini neon (low)": "gemini-4-neon-low",
    "gemini-4-carbon": "gemini-4-carbon-high",
    "gemini carbon (high)": "gemini-4-carbon-high",
    "gemini carbon (medium)": "gemini-4-carbon-medium",
    "gemini carbon (low)": "gemini-4-carbon-low",
    "gemini-4-hydrogen": "gemini-4-hydrogen-high",
    "gemini hydrogen (xhigh)": "gemini-4-hydrogen-xhigh",
    "gemini hydrogen (high)": "gemini-4-hydrogen-high",
    "gemini hydrogen (medium)": "gemini-4-hydrogen-medium",
    "gemini hydrogen (low)": "gemini-4-hydrogen-low",
    # Legacy / Enterprise & Claude shorthand
    "flash-3.8": "gemini-3.8-flash-high",
    "gemini-3.8-flash": "gemini-3.8-flash-high",
    "gemini-4-argon": "gemini-pro-orchestrator-argon",
    "gemini-4-argon-high": "gemini-pro-orchestrator-argon",
    "claude-sonnet-5-5": "claude-sonnet-5-5-high",
    "claude-opus-5-5": "claude-opus-5-5-high",
    "claude-sonnet": "sonnet",
    "claude-opus": "opus",
}

LEAD_TURN_TIMEOUT = int(os.environ.get("AJANS_LEAD_TURN_TIMEOUT", "600"))
WORKER_TURN_TIMEOUT = int(os.environ.get("AJANS_WORKER_TURN_TIMEOUT", "2700"))
SESSION_ROTATE_TURNS = 10


def normalize_model(model):
    m = (model or "").strip()
    return AGY_MODEL_ALIASES.get(m.lower(), m)


def ts():
    return datetime.now().strftime("[%H:%M:%S] ")


def utc_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def find_agy_binary():
    return account_pool.find_agy_binary()


def atomic_write_json(path, data):
    tmp_path = f"{path}.tmp.{os.getpid()}"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass


def parse_agy_json_output(raw_stdout):
    """Extract the JSON result object from agy --output-format json output safely."""
    if not raw_stdout:
        return None
    lines = [ln.strip() for ln in raw_stdout.splitlines() if ln.strip()]
    for ln in reversed(lines):
        # Strip any leading terminal spinner characters before '{'
        brace_idx = ln.find("{")
        if brace_idx != -1:
            candidate = ln[brace_idx:]
            try:
                obj = json.loads(candidate)
                if isinstance(obj, dict) and ("response" in obj or "status" in obj or "conversation_id" in obj):
                    return obj
            except Exception:
                pass
    # Fallback: try full string brace slice
    first = raw_stdout.find("{")
    last = raw_stdout.rfind("}")
    if first != -1 and last > first:
        try:
            return json.loads(raw_stdout[first:last + 1])
        except Exception:
            pass
    return None


def parse_claude_json_output(raw_stdout):
    """Extract the final `{"type": "result", ...}` object from `claude -p --output-format json`."""
    if not raw_stdout:
        return None
    try:
        obj = json.loads(raw_stdout.strip())
        if isinstance(obj, list):
            obj = next((o for o in reversed(obj) if isinstance(o, dict) and o.get("type") == "result"), None)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    for ln in reversed([l for l in raw_stdout.splitlines() if l.strip().startswith("{")]):
        try:
            obj = json.loads(ln)
            if isinstance(obj, dict) and obj.get("type") == "result":
                return obj
        except Exception:
            pass
    return None


class AgyClient:
    """Executes autonomous turns via pooled local CLIs (agy accounts + Claude Code) without API keys."""

    is_native_cli_agent = True  # Signals worker.py that the CLI executes file/bash tools natively

    def __init__(self, model="gemini-3.8-flash-high", tier="HIGH", role="lead", system_instruction="", project_root=None):
        self.provider = "agy"
        self.agy_bin = find_agy_binary()
        self.claude_bin = account_pool.find_claude_binary()
        if not self.agy_bin and not self.claude_bin:
            raise RuntimeError("Neither Antigravity CLI ('agy') nor Claude Code CLI ('claude') was found.")

        self.role = role.lower()
        self.tier = (tier or "HIGH").upper()
        norm_model = normalize_model(model) or "gemini-3.8-flash-high"
        self.primary_model = norm_model
        self.active_model = norm_model
        self.active_account = None
        self.system_instruction = system_instruction
        self.sessions = {}  # account_id -> {"id": str, "turns": int}
        self._last_ws_path = None
        self._dashboard_override = None

        if project_root:
            self.project_root = project_root
        else:
            self.project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        self.metrics_dir = os.path.join(self.project_root, "collaboration", "metrics")
        os.makedirs(self.metrics_dir, exist_ok=True)
        # A second worker of the same role keeps its own session and status files.
        instance = int(os.environ.get("AJANS_WORKER_INSTANCE", "1") or 1)
        self.state_key = self.role if instance <= 1 else f"{self.role}-{instance}"
        self.checkpoint_file = os.path.join(self.metrics_dir, f"{self.state_key}_checkpoint.json")

        candidates = [self.primary_model] + AGY_HIGH_QUOTA_FALLBACKS
        seen = set()
        self.fallbacks = [x for x in candidates if x and not (x in seen or seen.add(x))]

        self.accumulated_prompt_tokens = 0
        self.accumulated_output_tokens = 0
        self.accumulated_thoughts_tokens = 0
        self.accumulated_total_tokens = 0
        self.status = "working"
        self.current_task = ""
        self.waiting_reason = None

        self._load_existing_metrics()
        self._load_checkpoint()
        self.check_dynamic_config()

    # Back-compat: older code reads/writes a single conversation_id.
    @property
    def conversation_id(self):
        s = self.sessions.get(self.active_account or "")
        return s["id"] if s else None

    def is_free_tier_only(self):
        # Retired: the account pool fails over paid -> free Hydrogen automatically.
        return False

    def check_dynamic_config(self):
        """
        A dashboard per-role model pick (`<role>_config.json`) overrides pool routing only when the
        operator explicitly pinned it from the agent drawer (`"pinned": true`).
        """
        cfg_file = os.path.join(self.metrics_dir, f"{self.role}_config.json")
        self._dashboard_override = None
        if os.path.exists(cfg_file):
            try:
                with open(cfg_file, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                new_model = normalize_model(cfg.get("model"))
                if new_model and cfg.get("pinned"):
                    self._dashboard_override = new_model
                    if new_model != self.active_model:
                        print(f"{ts()}🔄 [{self.role.upper()}] Dashboard pinned model: {new_model}")
                        self.active_model = new_model
                if cfg.get("tier"):
                    self.tier = str(cfg["tier"]).upper()
            except Exception:
                pass
        if self.is_free_tier_only():
            preferred = FREE_TIER_ROLE_MODELS.get(self.role, "gemini-3.8-flash-high")
            if self.active_model not in FREE_TIER_MODELS:
                print(f"{ts()}⚡ [{self.role.upper()}] Free Tier Mode: {self.active_model} ➔ {preferred}")
                self.active_model = preferred
            self.fallbacks = [preferred] + [m for m in FREE_TIER_MODELS if m != preferred]
        else:
            candidates = [self.active_model, self.primary_model] + AGY_HIGH_QUOTA_FALLBACKS
            seen = set()
            self.fallbacks = [x for x in candidates if x and not (x in seen or seen.add(x))]

    def _status_payload(self, status, current_task, waiting_reason=None, active_tool=None):
        now_ts = time.time()
        return {
            "role": self.role,
            "pid": os.getpid(),
            "provider": "agy",
            "account": self.active_account,
            "activeModel": self.active_model,
            "primaryModel": self.primary_model,
            "conversationId": self.conversation_id,
            "tier": self.tier,
            "status": status,
            "currentTask": current_task,
            "waitingReason": waiting_reason,
            "activeTool": active_tool,
            "promptTokens": self.accumulated_prompt_tokens,
            "outputTokens": self.accumulated_output_tokens,
            "thoughtsTokens": self.accumulated_thoughts_tokens,
            "totalTokens": self.accumulated_total_tokens,
            "heartbeat": int(now_ts * 1000),
            "lastHeartbeat": now_ts,
            "lastUpdated": utc_iso(),
        }

    def update_status(self, status="working", current_task="", waiting_reason=None, active_tool=None):
        self.status = status
        self.current_task = current_task
        self.waiting_reason = waiting_reason
        atomic_write_json(
            os.path.join(self.metrics_dir, f"{self.state_key}.json"),
            self._status_payload(status, current_task, waiting_reason, active_tool),
        )

    def _load_existing_metrics(self):
        metric_file = os.path.join(self.metrics_dir, f"{self.state_key}.json")
        if os.path.exists(metric_file):
            try:
                with open(metric_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.accumulated_prompt_tokens = data.get("promptTokens", 0)
                self.accumulated_output_tokens = data.get("outputTokens", 0)
                self.accumulated_thoughts_tokens = data.get("thoughtsTokens", 0)
                self.accumulated_total_tokens = data.get("totalTokens", 0)
            except Exception:
                pass

    def _load_checkpoint(self):
        if os.path.exists(self.checkpoint_file):
            try:
                with open(self.checkpoint_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                sessions = data.get("sessions")
                if isinstance(sessions, dict):
                    self.sessions = {k: v for k, v in sessions.items() if isinstance(v, dict) and v.get("id")}
                    if self.sessions:
                        print(f"♻️  [{self.role.upper()}] Resumed sessions on: {', '.join(self.sessions)}")
            except Exception:
                pass

    def _save_checkpoint(self):
        atomic_write_json(self.checkpoint_file, {
            "role": self.role,
            "provider": "agy",
            "sessions": self.sessions,
            "activeAccount": self.active_account,
            "activeModel": self.active_model,
            "savedAt": utc_iso(),
        })

    def reset_conversation(self):
        """Drop every per-account session so the next turn starts compact and fast."""
        self.sessions = {}
        self._last_ws_path = None

    def _save_metrics(self, usage, model, num_turns=1):
        in_tk = usage.get("input_tokens", 0) or 0
        out_tk = usage.get("output_tokens", 0) or 0
        think_tk = usage.get("thinking_tokens", 0) or 0
        cached_tk = (usage.get("cache_read_tokens", 0) or usage.get("cache_read_input_tokens", 0) or 0)
        tot_tk = usage.get("total_tokens", 0) or (in_tk + out_tk + think_tk + cached_tk)

        self.accumulated_prompt_tokens += in_tk
        self.accumulated_output_tokens += out_tk
        self.accumulated_thoughts_tokens += think_tk
        self.accumulated_total_tokens += tot_tk

        append_usage_entry(
            project_root=self.project_root,
            role=self.role,
            provider="claude" if account_pool.model_kind(model) == "claude_cli" else "agy",
            model=model,
            prompt_tokens=in_tk,
            cached_tokens=cached_tk,
            output_tokens=out_tk,
            thoughts_tokens=think_tk,
            total_tokens=tot_tk,
            turns=num_turns,
            account=self.active_account,
        )
        payload = self._status_payload(self.status, self.current_task)
        payload["lastCallTokens"] = {"prompt": in_tk, "cachedPrompt": cached_tk, "output": out_tk, "thoughts": think_tk, "total": tot_tk}
        atomic_write_json(os.path.join(self.metrics_dir, f"{self.state_key}.json"), payload)

    # ─────────────────────────── single CLI invocation ───────────────────────────

    def _build_prompt(self, account_id, prompt_body):
        if not self.sessions.get(account_id) and self.system_instruction:
            return f"{self.system_instruction}\n\n=== CURRENT DIRECTIVE ===\n{prompt_body}"
        return prompt_body

    def _run_once(self, account, model, prompt_body, include_tools, target_ws, timeout):
        """Run one CLI turn. Returns (ok, result_dict_or_None, raw_text)."""
        aid = account["id"]
        session = self.sessions.get(aid)
        full_prompt = self._build_prompt(aid, prompt_body)
        env = account_pool.env_for_account(account, role=self.role)

        if account["kind"] == "claude_cli":
            if not self.claude_bin:
                return False, None, "claude CLI not found"
            cmd = [self.claude_bin, "-p", "--output-format", "json", "--model", model]
            meter_settings = account_pool.claude_settings_override(account, role=self.role, env=env)
            if meter_settings:
                cmd.extend(["--settings", meter_settings])
            if include_tools:
                cmd.append("--dangerously-skip-permissions")
            cmd.extend(["--add-dir", self.project_root])
            if session:
                cmd.extend(["--resume", session["id"]])
            res = subprocess.run(cmd, input=full_prompt, cwd=target_ws, env=env, capture_output=True, text=True, timeout=timeout)
            parsed = parse_claude_json_output(res.stdout)
            raw = (res.stderr or "") + "\n" + (res.stdout or "")
            if parsed and not parsed.get("is_error") and parsed.get("subtype", "success") == "success":
                usage = parsed.get("usage", {}) or {}
                return True, {
                    "text": parsed.get("result", ""),
                    "session_id": parsed.get("session_id"),
                    "usage": usage,
                    "num_turns": parsed.get("num_turns", 1),
                }, raw
            if parsed and parsed.get("result"):
                raw = str(parsed.get("result")) + "\n" + raw
            return False, None, raw

        if not self.agy_bin:
            return False, None, "agy binary not found"
        cmd = [self.agy_bin, "-p", full_prompt, "--model", model, "--output-format", "json", "--disable-slash-commands"]
        if include_tools:
            cmd.append("--dangerously-skip-permissions")
        if target_ws != self.project_root:
            cmd.extend(["--add-dir", self.project_root])
        if session:
            cmd.extend(["--conversation", session["id"]])
        # Guarded: a logged-out profile makes agy open a Google sign-in page and wait; stop at once instead.
        _, stdout, stderr, _ = account_pool.run_agy_guarded(cmd, env, timeout, cwd=target_ws)
        parsed = parse_agy_json_output(stdout)
        raw = (stderr or "") + "\n" + (stdout or "")
        if parsed and parsed.get("status") == "SUCCESS":
            return True, {
                "text": parsed.get("response", ""),
                "session_id": parsed.get("conversation_id"),
                "usage": parsed.get("usage", {}) or {},
                "num_turns": parsed.get("num_turns", 1),
            }, raw
        if isinstance(parsed, dict) and parsed.get("error"):
            raw = str(parsed.get("error")) + "\n" + raw
        return False, None, raw

    # ─────────────────────────────── main entry ──────────────────────────────────

    def generate(self, user_prompt=None, include_tools=True, model_override=None, fresh_session=False, effort=None):
        self.check_dynamic_config()
        target_ws = workspace_cfg.get_active_workspace_path(self.project_root)
        if self._last_ws_path and self._last_ws_path != target_ws:
            self.reset_conversation()
        self._last_ws_path = target_ws
        if fresh_session:
            self.sessions = {}
        for aid in list(self.sessions):
            if self.sessions[aid].get("turns", 0) >= SESSION_ROTATE_TURNS:
                self.sessions.pop(aid, None)

        prompt_body = user_prompt or "Continue executing your active task."
        override = normalize_model(model_override) if model_override else self._dashboard_override
        allowed = list(FREE_TIER_MODELS) if self.is_free_tier_only() else None
        if allowed is not None and override and override not in allowed:
            override = None

        pool_cfg = account_pool.load_config()
        candidates = account_pool.plan_candidates(self.role, model_override=override, allowed_models=allowed, cfg=pool_cfg,
                                                  effort=effort)
        if not candidates:
            state = account_pool.read_state()
            retry_at = account_pool.earliest_cooldown_expiry(state)
            wait_s = max(0, int(retry_at - time.time()))
            msg = f"All accounts for role '{self.role}' are cooling down (next free in ~{wait_s}s)."
            print(f"{ts()}🧊 [{self.role.upper()}] {msg}")
            return {"error": msg, "code": 429, "quota_exhausted": True, "retry_at": retry_at}

        timeout = LEAD_TURN_TIMEOUT if self.role == "lead" else WORKER_TURN_TIMEOUT
        stop_hb = threading.Event()

        def _heartbeat_loop():
            while not stop_hb.wait(8.0):
                self.update_status(
                    status="working",
                    current_task=self.current_task or f"{self.active_account} ({self.active_model}) executing...",
                    active_tool="cli-agent",
                )

        hb_thread = threading.Thread(target=_heartbeat_loop, daemon=True)
        hb_thread.start()

        last_error = None
        quota_only = True
        try:
            pending = list(candidates)
            while pending:
                cand = account_pool.claim_candidate(pending)  # atomic pick + in-flight mark
                pending.remove(cand)
                account, model = cand["account"], cand["model"]
                aid = account["id"]
                self.active_account, self.active_model = aid, model
                ok = False
                try:
                    ok, out, raw = self._run_once(account, model, prompt_body, include_tools, target_ws, timeout)
                    if not ok and self.sessions.get(aid):
                        reason, _ = account_pool.classify_failure(account["kind"], raw, is_gw=account_pool.is_gateway(account))
                        if reason == "error":
                            # Stale/foreign session id -> retry once from a clean session on the same account.
                            print(f"{ts()}♻️  [{self.role.upper()}] Resetting stale session on {aid} and retrying...")
                            self.sessions.pop(aid, None)
                            ok, out, raw = self._run_once(account, model, prompt_body, include_tools, target_ws, timeout)
                except subprocess.TimeoutExpired:
                    account_pool.mark_end(aid, ok=False)
                    print(f"{ts()}⚠️ [{self.role.upper()}] Turn timed out after {timeout}s on {aid}/{model}.")
                    # The CLI may have half-applied edits; do not replay the task on another account.
                    return {"error": f"Turn timeout ({timeout}s) on {aid}/{model}", "code": 504}
                except Exception as e:
                    account_pool.mark_end(aid, ok=False)
                    last_error = {"error": f"{aid}/{model}: {e}", "code": 500}
                    quota_only = False
                    continue

                account_pool.mark_end(aid, ok=ok)
                if ok:
                    prev = self.sessions.get(aid, {"turns": 0})
                    if out.get("session_id"):
                        self.sessions[aid] = {"id": out["session_id"], "turns": prev.get("turns", 0) + 1}
                    self._save_metrics(out["usage"], model, num_turns=out.get("num_turns", 1))
                    self._save_checkpoint()
                    usage = out["usage"]
                    tot_tk = usage.get("total_tokens", 0) or (usage.get("input_tokens", 0) + usage.get("output_tokens", 0))
                    print(f"{ts()}⚡ [{self.role.upper()}] {aid} ({model}) | {out.get('num_turns', 1)} turns | +{tot_tk:,} tk")
                    return {"text": out["text"], "function_calls": [], "model": model, "account": aid, "raw": out}

                reason, scope = account_pool.classify_failure(account["kind"], raw, is_gw=account_pool.is_gateway(account))
                secs = account_pool.cooldown_seconds_for(reason, raw, pool_cfg)
                if scope:
                    target = model if scope == "model" else ("group:" + account_pool.model_group(model)) if scope == "group" else None
                    account_pool.set_cooldown(aid, target, reason, secs)
                    if reason == "quota":
                        # Pull live quota so routing knows the real reset time immediately.
                        threading.Thread(target=account_pool.refresh_quotas, kwargs={"max_age": 30}, daemon=True).start()
                    print(f"{ts()}🧊 [{self.role.upper()}] {aid}/{model}: {reason} -> cooldown {secs}s, trying next account...")
                else:
                    account_pool.set_cooldown(aid, model, reason, secs)
                    print(f"{ts()}⚠️ [{self.role.upper()}] {aid}/{model} failed: {raw.strip()[-200:]}")
                if reason not in ("quota", "claude_limit", "needs_login"):
                    quota_only = False
                last_error = {"error": f"{aid}/{model}: {reason}: {raw.strip()[-240:]}", "code": 429 if scope else 500}

            if last_error and quota_only:
                last_error["quota_exhausted"] = True
                last_error["retry_at"] = account_pool.earliest_cooldown_expiry()
            return last_error or {"error": "All pooled accounts failed.", "code": 500}
        finally:
            stop_hb.set()

    def append_function_result(self, tool_name, result_data, tool_call_id=None):
        # Native CLI agent handles tool results internally
        pass
