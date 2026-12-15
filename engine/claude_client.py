#!/usr/bin/env python3
"""
AJANS Anthropic Claude Client
Zero-dependency HTTP client for Anthropic Messages API with Ephemeral Prompt Caching.
Supports Claude Opus 4.6, Claude Sonnet 4.6, Claude Haiku 4.5, and Claude 3.7/3.5 models.
Translates tools, handles multi-turn function calling, history compaction, token metrics, and checkpoints.
"""

import os
import json
import urllib.request
import urllib.error
import time
from datetime import datetime, timezone
from ledger import append_usage_entry

API_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"


def ts():
    return datetime.now().strftime("[%H:%M:%S] ")


def utc_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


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


def convert_tools_to_anthropic(gemini_tools):
    """Convert canonical AJANS tool declarations to Anthropic input_schema format with prompt caching."""
    anthropic_tools = []
    for gt in gemini_tools:
        name = gt.get("name")
        desc = gt.get("description", "")
        params = gt.get("parameters", {})
        props = {}
        for p_name, p_info in params.get("properties", {}).items():
            t_type = p_info.get("type", "STRING").lower()
            if t_type == "string":
                t_type = "string"
            elif t_type in ("number", "float"):
                t_type = "number"
            elif t_type in ("integer", "int"):
                t_type = "integer"
            elif t_type in ("boolean", "bool"):
                t_type = "boolean"
            else:
                t_type = "object"
            props[p_name] = {
                "type": t_type,
                "description": p_info.get("description", ""),
            }
        anthropic_tools.append({
            "name": name,
            "description": desc,
            "input_schema": {
                "type": "object",
                "properties": props,
                "required": params.get("required", []),
            },
        })
    # Cache tool schemas on Anthropic servers (~90% token savings across turns)
    if anthropic_tools:
        anthropic_tools[-1]["cache_control"] = {"type": "ephemeral"}
    return anthropic_tools


class ClaudeClient:
    def __init__(self, api_key, model="claude-sonnet-4-6", tier="HIGH", role="agent", system_instruction="", project_root=None):
        self.provider = "claude"
        self.api_key = api_key.strip() if api_key else ""
        self.role = role.lower()
        self.tier = (tier or "HIGH").upper()
        self.primary_model = (model or "claude-sonnet-4-6").strip()
        self.active_model = self.primary_model
        self.system_instruction = system_instruction
        self.history = []
        self._pending_tool_calls = []

        if project_root:
            self.project_root = project_root
        else:
            self.project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        self.metrics_dir = os.path.join(self.project_root, "collaboration", "metrics")
        os.makedirs(self.metrics_dir, exist_ok=True)
        self.checkpoint_file = os.path.join(self.metrics_dir, f"{self.role}_checkpoint.json")

        # Inject shared memory digest for token conservation
        memory_file = os.path.join(self.project_root, "collaboration", "memory", "shared_memory.json")
        if os.path.exists(memory_file):
            try:
                with open(memory_file, "r", encoding="utf-8") as mf:
                    mem_data = mf.read().strip()
                if mem_data:
                    mem_header = (
                        "=== ACTIVE MEMORY & ARCHITECTURE DIGEST (DO NOT RE-READ PRD.MD) ===\n"
                        f"{mem_data}\n"
                        "===================================================================\n\n"
                    )
                    if mem_header not in self.system_instruction:
                        self.system_instruction = mem_header + self.system_instruction
            except Exception:
                pass

        candidates = [
            self.primary_model,
            "claude-sonnet-4-6",
            "claude-3-7-sonnet-20250219",
            "claude-3-5-sonnet-20241022",
            "claude-3-5-haiku-20241022",
        ]
        seen = set()
        self.fallbacks = [x for x in candidates if x and not (x in seen or seen.add(x))]

        self.accumulated_prompt_tokens = 0
        self.accumulated_output_tokens = 0
        self.accumulated_total_tokens = 0
        self._consecutive_429 = 0
        self.status = "working"
        self.current_task = ""
        self.waiting_reason = None

        self._load_existing_metrics()
        self._load_checkpoint()

    def check_dynamic_config(self):
        cfg_file = os.path.join(self.metrics_dir, f"{self.role}_config.json")
        if os.path.exists(cfg_file):
            try:
                with open(cfg_file, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                new_model = cfg.get("model")
                if new_model and "claude" in new_model.lower() and new_model != self.active_model:
                    print(f"{ts()}🔄 [{self.role.upper()}] Claude Model updated to: {new_model}")
                    self.active_model = new_model
                    if new_model not in self.fallbacks:
                        self.fallbacks.insert(0, new_model)
                if cfg.get("tier"):
                    self.tier = str(cfg["tier"]).upper()
            except Exception:
                pass

    def update_status(self, status="working", current_task="", waiting_reason=None, active_tool=None):
        self.status = status
        self.current_task = current_task
        self.waiting_reason = waiting_reason
        now_ts = time.time()
        payload = {
            "role": self.role,
            "pid": os.getpid(),
            "provider": "claude",
            "activeModel": self.active_model,
            "primaryModel": self.primary_model,
            "tier": self.tier,
            "status": status,
            "currentTask": current_task,
            "waitingReason": waiting_reason,
            "activeTool": active_tool,
            "promptTokens": self.accumulated_prompt_tokens,
            "outputTokens": self.accumulated_output_tokens,
            "totalTokens": self.accumulated_total_tokens,
            "heartbeat": int(now_ts * 1000),
            "lastHeartbeat": now_ts,
            "lastUpdated": utc_iso(),
        }
        atomic_write_json(os.path.join(self.metrics_dir, f"{self.role}.json"), payload)

    def _load_existing_metrics(self):
        metric_file = os.path.join(self.metrics_dir, f"{self.role}.json")
        if os.path.exists(metric_file):
            try:
                with open(metric_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.accumulated_prompt_tokens = data.get("promptTokens", 0)
                self.accumulated_output_tokens = data.get("outputTokens", 0)
                self.accumulated_total_tokens = data.get("totalTokens", 0)
            except Exception:
                pass

    def _save_metrics(self, usage):
        input_tk = usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
        output_tk = usage.get("output_tokens", 0)
        cached_tk = usage.get("cache_read_input_tokens", 0)
        total_tk = input_tk + output_tk

        self.accumulated_prompt_tokens += input_tk
        self.accumulated_output_tokens += output_tk
        self.accumulated_total_tokens += total_tk
        now_ts = time.time()

        append_usage_entry(
            project_root=self.project_root,
            role=self.role,
            provider="claude",
            model=self.active_model,
            prompt_tokens=input_tk,
            cached_tokens=cached_tk,
            output_tokens=output_tk,
            total_tokens=total_tk,
            turns=1,
        )

        payload = {
            "role": self.role,
            "pid": os.getpid(),
            "provider": "claude",
            "activeModel": self.active_model,
            "primaryModel": self.primary_model,
            "tier": self.tier,
            "status": self.status,
            "currentTask": self.current_task,
            "promptTokens": self.accumulated_prompt_tokens,
            "outputTokens": self.accumulated_output_tokens,
            "totalTokens": self.accumulated_total_tokens,
            "lastCallTokens": {
                "prompt": input_tk,
                "cachedPrompt": cached_tk,
                "output": output_tk,
                "total": total_tk,
            },
            "heartbeat": int(now_ts * 1000),
            "lastHeartbeat": now_ts,
            "lastUpdated": utc_iso(),
        }
        atomic_write_json(os.path.join(self.metrics_dir, f"{self.role}.json"), payload)

    def _load_checkpoint(self):
        if os.path.exists(self.checkpoint_file):
            try:
                with open(self.checkpoint_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                saved = data.get("claude_history", [])
                if saved and isinstance(saved, list):
                    self.history = saved[-12:]
                    self._sanitize_history()
                    print(f"♻️  [{self.role.upper()}] Resumed Claude session from checkpoint ({len(self.history)} messages).")
            except Exception:
                pass

    def _save_checkpoint(self):
        try:
            if self.history and self.history[-1].get("role") == "assistant":
                content = self.history[-1].get("content", [])
                if isinstance(content, list) and any(b.get("type") == "tool_use" for b in content if isinstance(b, dict)):
                    return  # Wait until tool_result is appended
            snapshot = self.history[-14:] if len(self.history) > 14 else self.history
            atomic_write_json(self.checkpoint_file, {
                "role": self.role,
                "provider": "claude",
                "claude_history": snapshot,
                "savedAt": utc_iso(),
            })
        except Exception:
            pass

    def _sanitize_history(self):
        """Ensure strict Anthropic user/assistant alternation and paired tool_use/tool_result blocks."""
        if not self.history:
            return
        valid = []
        for msg in self.history:
            if not isinstance(msg, dict) or msg.get("role") not in ("user", "assistant"):
                continue
            c = msg.get("content")
            if not c:
                continue
            valid.append(msg)

        while valid and valid[0]["role"] != "user":
            valid.pop(0)

        # Pair orphan tool_use blocks if interrupted before tool_result
        repaired = []
        for idx, msg in enumerate(valid):
            repaired.append(msg)
            if msg["role"] == "assistant" and isinstance(msg.get("content"), list):
                tool_uses = [b.get("id") for b in msg["content"] if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("id")]
                if tool_uses:
                    next_msg = valid[idx + 1] if idx + 1 < len(valid) else None
                    existing_results = set()
                    if next_msg and next_msg["role"] == "user" and isinstance(next_msg.get("content"), list):
                        existing_results = {
                            b.get("tool_use_id")
                            for b in next_msg["content"]
                            if isinstance(b, dict) and b.get("type") == "tool_result"
                        }
                    missing = [tid for tid in tool_uses if tid not in existing_results]
                    if missing:
                        synth = [{"type": "tool_result", "tool_use_id": tid, "content": "Cancelled or superseded."} for tid in missing]
                        if next_msg and next_msg["role"] == "user":
                            if isinstance(next_msg["content"], list):
                                next_msg["content"] = synth + next_msg["content"]
                            else:
                                next_msg["content"] = synth + [{"type": "text", "text": str(next_msg["content"])}]
                        else:
                            repaired.append({"role": "user", "content": synth})

        # Merge consecutive messages of identical role
        merged = []
        for m in repaired:
            if not merged or merged[-1]["role"] != m["role"]:
                merged.append(m)
            else:
                c1 = merged[-1]["content"]
                c2 = m["content"]
                l1 = c1 if isinstance(c1, list) else [{"type": "text", "text": str(c1)}]
                l2 = c2 if isinstance(c2, list) else [{"type": "text", "text": str(c2)}]
                merged[-1]["content"] = l1 + l2

        self.history = merged

    def compact_history_tool_outputs(self):
        """Compact older large tool_result outputs (>800 chars) to conserve tokens."""
        if len(self.history) <= 3:
            return
        for msg in self.history[:-3]:
            if msg.get("role") == "user" and isinstance(msg.get("content"), list):
                for b in msg["content"]:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        txt = str(b.get("content", ""))
                        if len(txt) > 800:
                            b["content"] = txt[:300] + f"\n... [COMPACTED ({len(txt):,} chars) for token efficiency] ..."

    def trim_history(self, max_turns=16):
        if len(self.history) > max_turns:
            cut = len(self.history) - max_turns
            while cut < len(self.history):
                m = self.history[cut]
                if m.get("role") == "user":
                    c = m.get("content")
                    if not (isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c)):
                        break
                cut += 1
            self.history = self.history[cut:] if cut < len(self.history) else self.history[-max_turns:]
            self._sanitize_history()

    def generate(self, user_prompt=None, include_tools=True):
        from gemini_client import TOOL_DECLARATIONS

        self.check_dynamic_config()
        self._sanitize_history()

        if user_prompt:
            if self.history and self.history[-1].get("role") == "user":
                prev = self.history[-1]["content"]
                if isinstance(prev, list):
                    prev.append({"type": "text", "text": user_prompt})
                else:
                    self.history[-1]["content"] = f"{prev}\n\n{user_prompt}"
            else:
                self.history.append({"role": "user", "content": user_prompt})

        self.compact_history_tool_outputs()
        self.trim_history(max_turns=16)

        payload = {
            "model": self.active_model,
            "max_tokens": 4096,
            "messages": self.history,
        }
        if include_tools:
            payload["tools"] = convert_tools_to_anthropic(TOOL_DECLARATIONS)
        if self.system_instruction:
            payload["system"] = [
                {
                    "type": "text",
                    "text": self.system_instruction,
                    "cache_control": {"type": "ephemeral"},
                }
            ]

        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }

        test_models = [self.active_model] + [m for m in self.fallbacks if m != self.active_model]
        last_error = None

        for current_model in test_models:
            payload["model"] = current_model
            req_data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(API_URL, data=req_data, headers=headers)

            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    res_json = json.loads(resp.read().decode("utf-8"))
                    self.active_model = current_model
                    self._consecutive_429 = 0

                    content_blocks = res_json.get("content", [])
                    self.history.append({
                        "role": "assistant",
                        "content": content_blocks,
                    })

                    usage = res_json.get("usage", {})
                    self._save_metrics(usage)
                    self._save_checkpoint()

                    text_response = ""
                    function_calls = []
                    self._pending_tool_calls = []

                    for b in content_blocks:
                        if b.get("type") == "text":
                            text_response += b.get("text", "")
                        elif b.get("type") == "tool_use":
                            call_id = b.get("id")
                            call_name = b.get("name")
                            call_input = b.get("input", {})
                            self._pending_tool_calls.append(call_id)
                            function_calls.append({
                                "name": call_name,
                                "args": call_input,
                                "id": call_id,
                            })

                    cached_tk = usage.get("cache_read_input_tokens", 0)
                    total_tk = (
                        usage.get("input_tokens", 0)
                        + usage.get("cache_creation_input_tokens", 0)
                        + cached_tk
                        + usage.get("output_tokens", 0)
                    )
                    cache_note = f" [Cached: {cached_tk:,}]" if cached_tk else ""
                    print(f"{ts()}📊 [{self.role.upper()}] Claude ({current_model}) | +{total_tk} tk{cache_note} (Total: {self.accumulated_total_tokens:,})")

                    return {
                        "text": text_response,
                        "function_calls": function_calls,
                        "model": current_model,
                        "raw": res_json,
                    }

            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="replace")
                if e.code in (404, 400) and ("model" in body.lower() or "not_found" in body.lower()):
                    print(f"{ts()}⚠️ [{self.role.upper()}] Claude model '{current_model}' unavailable. Trying fallback...")
                    last_error = {"error": f"Model {current_model} unavailable: {body[:160]}", "code": e.code}
                    continue
                elif e.code == 429:
                    self._consecutive_429 += 1
                    wait = min(5 * (2 ** (self._consecutive_429 - 1)), 60)
                    print(f"{ts()}⏳ [{self.role.upper()}] Claude 429 rate limit on '{current_model}'. Backoff {wait}s...")
                    time.sleep(wait)
                    last_error = {"error": "Claude 429 Rate Limit", "code": 429}
                    continue
                else:
                    return {"error": f"Anthropic HTTP {e.code}: {body[:240]}", "code": e.code}
            except Exception as e:
                print(f"{ts()}⚠️ [{self.role.upper()}] Claude call to '{current_model}' failed ({e}). Trying fallback...")
                last_error = {"error": str(e), "code": 500}
                continue

        return last_error or {"error": "All Claude model fallbacks exhausted.", "code": 500}

    def append_function_result(self, tool_name, result_data, tool_call_id=None):
        tid = tool_call_id
        if not tid and self._pending_tool_calls:
            tid = self._pending_tool_calls.pop(0)
        elif not tid:
            tid = f"toolu_{tool_name}"

        tool_result_content = {
            "type": "tool_result",
            "tool_use_id": tid,
            "content": str(result_data),
        }

        if self.history and self.history[-1].get("role") == "user" and isinstance(self.history[-1].get("content"), list):
            self.history[-1]["content"].append(tool_result_content)
        else:
            self.history.append({
                "role": "user",
                "content": [tool_result_content],
            })
        self._save_checkpoint()
