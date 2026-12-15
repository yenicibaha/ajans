#!/usr/bin/env python3
"""
AJANS Universal OpenAI-Compatible Client
Zero-dependency HTTP client supporting:
  - OpenAI (GPT-4.1, GPT-4o, o3-mini, o4-mini, Codex)
  - DeepSeek (deepseek-chat, deepseek-reasoner)
  - OpenRouter (300+ models: Claude, Gemini, Llama, Qwen, DeepSeek)
  - xAI Grok (grok-3, grok-3-mini)
  - Groq (llama-3.3-70b-versatile, qwen-qwq-32b)
  - Local AI via Ollama / LM Studio / vLLM (http://localhost:11434/v1)
Includes tool translation, history sanitization, token compaction, and atomic metrics.
"""

import os
import json
import urllib.request
import urllib.error
import time
from datetime import datetime, timezone
from ledger import append_usage_entry

PROVIDER_ENDPOINTS = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "deepseek": "https://api.deepseek.com/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "grok": "https://api.x.ai/v1/chat/completions",
    "xai": "https://api.x.ai/v1/chat/completions",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "ollama": "http://localhost:11434/v1/chat/completions",
}

PROVIDER_FALLBACKS = {
    "openai": ["gpt-4.1", "gpt-4o", "gpt-4.1-mini", "gpt-4o-mini"],
    "deepseek": ["deepseek-chat", "deepseek-reasoner"],
    "openrouter": [
        "anthropic/claude-sonnet-4-6",
        "openai/gpt-4.1-mini",
        "google/gemini-2.5-flash",
        "deepseek/deepseek-chat",
    ],
    "grok": ["grok-3", "grok-3-mini"],
    "xai": ["grok-3", "grok-3-mini"],
    "groq": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
    "ollama": ["qwen2.5-coder:14b", "qwen2.5-coder:7b", "llama3.2", "deepseek-r1:8b"],
}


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


def convert_tools_to_openai(gemini_tools):
    """Convert canonical AJANS tool declarations into OpenAI function tool schema."""
    openai_tools = []
    for gt in gemini_tools:
        name = gt.get("name")
        desc = gt.get("description", "")
        params = gt.get("parameters", {})
        props = {}
        for p_name, p_info in params.get("properties", {}).items():
            raw_type = p_info.get("type", "STRING").lower()
            if raw_type in ("int", "integer"):
                t_type = "integer"
            elif raw_type in ("float", "number"):
                t_type = "number"
            elif raw_type in ("bool", "boolean"):
                t_type = "boolean"
            elif raw_type == "string":
                t_type = "string"
            else:
                t_type = "object"
            props[p_name] = {
                "type": t_type,
                "description": p_info.get("description", ""),
            }
        openai_tools.append({
            "type": "function",
            "function": {
                "name": name,
                "description": desc,
                "parameters": {
                    "type": "object",
                    "properties": props,
                    "required": params.get("required", []),
                },
            },
        })
    return openai_tools


class OpenAICompatibleClient:
    def __init__(
        self,
        api_key="",
        model="gpt-4.1",
        provider="openai",
        tier="HIGH",
        role="agent",
        system_instruction="",
        project_root=None,
        base_url=None,
    ):
        self.provider = (provider or "openai").lower()
        self.api_key = (api_key or "").strip()
        self.role = role.lower()
        self.tier = (tier or "HIGH").upper()
        clean_model = (model or "gpt-4.1").strip()
        if clean_model.startswith("ollama/"):
            clean_model = clean_model.split("ollama/", 1)[1]
        elif clean_model.startswith("openrouter/"):
            clean_model = clean_model.split("openrouter/", 1)[1]
        self.primary_model = clean_model
        self.active_model = clean_model
        self.system_instruction = system_instruction
        self.history = []
        self._pending_tool_calls = []

        # Endpoint resolution
        if base_url:
            base = base_url.rstrip("/")
            self.api_url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        elif self.provider == "ollama" and os.environ.get("OLLAMA_BASE_URL"):
            base = os.environ["OLLAMA_BASE_URL"].rstrip("/")
            self.api_url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        elif os.environ.get("OPENAI_BASE_URL") and self.provider == "openai":
            base = os.environ["OPENAI_BASE_URL"].rstrip("/")
            self.api_url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        else:
            self.api_url = PROVIDER_ENDPOINTS.get(self.provider, PROVIDER_ENDPOINTS["openai"])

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

        candidates = [self.primary_model] + PROVIDER_FALLBACKS.get(self.provider, [])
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
                if new_model:
                    cleaned = new_model
                    if cleaned.startswith("ollama/"):
                        cleaned = cleaned.split("ollama/", 1)[1]
                    elif cleaned.startswith("openrouter/"):
                        cleaned = cleaned.split("openrouter/", 1)[1]
                    if cleaned != self.active_model:
                        print(f"{ts()}🔄 [{self.role.upper()}] {self.provider.upper()} Model updated to: {cleaned}")
                        self.active_model = cleaned
                        if cleaned not in self.fallbacks:
                            self.fallbacks.insert(0, cleaned)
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
            "provider": self.provider,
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
        prompt_tk = usage.get("prompt_tokens", 0)
        output_tk = usage.get("completion_tokens", 0)
        total_tk = usage.get("total_tokens", prompt_tk + output_tk)

        self.accumulated_prompt_tokens += prompt_tk
        self.accumulated_output_tokens += output_tk
        self.accumulated_total_tokens += total_tk
        now_ts = time.time()

        append_usage_entry(
            project_root=self.project_root,
            role=self.role,
            provider=self.provider,
            model=self.active_model,
            prompt_tokens=prompt_tk,
            output_tokens=output_tk,
            total_tokens=total_tk,
            turns=1,
        )

        payload = {
            "role": self.role,
            "pid": os.getpid(),
            "provider": self.provider,
            "activeModel": self.active_model,
            "primaryModel": self.primary_model,
            "tier": self.tier,
            "status": self.status,
            "currentTask": self.current_task,
            "promptTokens": self.accumulated_prompt_tokens,
            "outputTokens": self.accumulated_output_tokens,
            "totalTokens": self.accumulated_total_tokens,
            "lastCallTokens": {
                "prompt": prompt_tk,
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
                saved = data.get("openai_history", [])
                if saved and isinstance(saved, list):
                    self.history = saved[-16:]
                    self._sanitize_history()
                    print(f"♻️  [{self.role.upper()}] Resumed {self.provider.upper()} session ({len(self.history)} messages).")
            except Exception:
                pass

    def _save_checkpoint(self):
        try:
            if self.history and self.history[-1].get("role") == "assistant" and self.history[-1].get("tool_calls"):
                return  # Wait until tool responses are appended
            snapshot = self.history[-16:] if len(self.history) > 16 else self.history
            atomic_write_json(self.checkpoint_file, {
                "role": self.role,
                "provider": self.provider,
                "openai_history": snapshot,
                "savedAt": utc_iso(),
            })
        except Exception:
            pass

    def _sanitize_history(self):
        """Ensure every assistant tool_calls turn has matching tool responses so OpenAI endpoints never return HTTP 400."""
        if not self.history:
            return
        cleaned = []
        i = 0
        n = len(self.history)
        while i < n:
            msg = self.history[i]
            role = msg.get("role")
            if role == "assistant" and msg.get("tool_calls"):
                expected_ids = [tc.get("id") for tc in msg["tool_calls"] if tc.get("id")]
                cleaned.append(msg)
                i += 1
                found_ids = set()
                while i < n and self.history[i].get("role") == "tool":
                    t_msg = self.history[i]
                    tid = t_msg.get("tool_call_id")
                    if tid in expected_ids:
                        cleaned.append(t_msg)
                        found_ids.add(tid)
                    i += 1
                for eid in expected_ids:
                    if eid not in found_ids:
                        cleaned.append({
                            "role": "tool",
                            "tool_call_id": eid,
                            "content": "Cancelled or superseded by newer turn.",
                        })
            elif role == "tool":
                # Orphan tool message without preceding assistant tool_calls
                i += 1
            else:
                cleaned.append(msg)
                i += 1
        self.history = cleaned

    def compact_history_tool_outputs(self):
        """Compact older large tool outputs (>800 chars) to cut prompt token usage by ~80%."""
        if len(self.history) <= 4:
            return
        for msg in self.history[:-4]:
            if msg.get("role") == "tool":
                content = str(msg.get("content", ""))
                if len(content) > 800:
                    msg["content"] = (
                        content[:300]
                        + f"\n... [COMPACTED ({len(content):,} chars) for token efficiency] ..."
                    )

    def trim_history(self, max_messages=20):
        if len(self.history) > max_messages:
            cut = len(self.history) - max_messages
            while cut < len(self.history) and self.history[cut].get("role") != "user":
                cut += 1
            self.history = self.history[cut:] if cut < len(self.history) else self.history[-max_messages:]
            self._sanitize_history()

    def generate(self, user_prompt=None, include_tools=True):
        from gemini_client import TOOL_DECLARATIONS

        self.check_dynamic_config()
        self._sanitize_history()

        if user_prompt:
            self.history.append({"role": "user", "content": user_prompt})

        self.compact_history_tool_outputs()
        self.trim_history(max_messages=20)

        messages = []
        if self.system_instruction:
            messages.append({"role": "system", "content": self.system_instruction})
        messages.extend(self.history)

        openai_tools = convert_tools_to_openai(TOOL_DECLARATIONS) if include_tools else None

        headers = {"Content-Type": "application/json"}
        if self.api_key and self.provider != "ollama":
            headers["Authorization"] = f"Bearer {self.api_key}"
        elif self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        if self.provider == "openrouter":
            headers["HTTP-Referer"] = "https://github.com/yenicibaha/ajans"
            headers["X-Title"] = "AJANS Multi-Agent Squad"

        test_models = [self.active_model] + [m for m in self.fallbacks if m != self.active_model]
        last_error = None

        for current_model in test_models:
            payload = {
                "model": current_model,
                "messages": messages,
            }
            # Reasoning effort for o-series / GPT-5 models if supported
            if current_model.startswith(("o1", "o3", "o4")):
                effort_map = {"XHIGH": "high", "HIGH": "high", "MEDIUM": "medium", "LOW": "low"}
                payload["reasoning_effort"] = effort_map.get(self.tier, "medium")
            else:
                payload["max_tokens"] = 4096

            if openai_tools:
                payload["tools"] = openai_tools

            req_data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(self.api_url, data=req_data, headers=headers)

            try:
                timeout_sec = 120 if self.provider in ("ollama", "deepseek") else 60
                with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                    res_json = json.loads(resp.read().decode("utf-8"))
                    self.active_model = current_model
                    self._consecutive_429 = 0

                    choice = (res_json.get("choices") or [{}])[0]
                    msg = choice.get("message", {})
                    text_response = msg.get("content") or ""
                    raw_tool_calls = msg.get("tool_calls") or []

                    assistant_entry = {"role": "assistant", "content": text_response}
                    if raw_tool_calls:
                        assistant_entry["tool_calls"] = raw_tool_calls
                    self.history.append(assistant_entry)

                    usage = res_json.get("usage", {})
                    self._save_metrics(usage)
                    self._save_checkpoint()

                    function_calls = []
                    self._pending_tool_calls = []
                    for tc in raw_tool_calls:
                        call_id = tc.get("id") or f"call_{int(time.time() * 1000)}"
                        fn = tc.get("function", {})
                        fn_name = fn.get("name", "")
                        raw_args = fn.get("arguments", "{}")
                        if isinstance(raw_args, str):
                            try:
                                parsed_args = json.loads(raw_args) if raw_args.strip() else {}
                            except Exception:
                                parsed_args = {}
                        elif isinstance(raw_args, dict):
                            parsed_args = raw_args
                        else:
                            parsed_args = {}
                        self._pending_tool_calls.append(call_id)
                        function_calls.append({
                            "name": fn_name,
                            "args": parsed_args,
                            "id": call_id,
                        })

                    total_tk = usage.get("total_tokens", usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0))
                    print(
                        f"{ts()}📊 [{self.role.upper()}] {self.provider.upper()} ({current_model}) | "
                        f"+{total_tk} tk (Total: {self.accumulated_total_tokens:,})"
                    )
                    return {
                        "text": text_response,
                        "function_calls": function_calls,
                        "model": current_model,
                        "raw": res_json,
                    }

            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="replace")
                if e.code in (404, 400) and ("model" in body.lower() or "not found" in body.lower() or "does not exist" in body.lower()):
                    print(f"{ts()}⚠️ [{self.role.upper()}] {self.provider.upper()} model '{current_model}' unavailable. Trying fallback...")
                    last_error = {"error": f"Model {current_model} unavailable: {body[:160]}", "code": e.code}
                    continue
                elif e.code == 429:
                    self._consecutive_429 += 1
                    wait = min(5 * (2 ** (self._consecutive_429 - 1)), 60)
                    print(f"{ts()}⏳ [{self.role.upper()}] {self.provider.upper()} 429 rate limit on '{current_model}'. Backoff {wait}s...")
                    time.sleep(wait)
                    last_error = {"error": f"{self.provider.upper()} 429 Rate Limit", "code": 429}
                    continue
                else:
                    return {"error": f"{self.provider.upper()} HTTP {e.code}: {body[:240]}", "code": e.code}
            except Exception as e:
                print(f"{ts()}⚠️ [{self.role.upper()}] {self.provider.upper()} call to '{current_model}' failed ({e}).")
                last_error = {"error": str(e), "code": 500}
                continue

        return last_error or {"error": f"All {self.provider.upper()} model fallbacks exhausted.", "code": 500}

    def append_function_result(self, tool_name, result_data, tool_call_id=None):
        tid = tool_call_id
        if not tid and self._pending_tool_calls:
            tid = self._pending_tool_calls.pop(0)
        elif not tid:
            tid = f"call_{tool_name}"

        self.history.append({
            "role": "tool",
            "tool_call_id": tid,
            "name": tool_name,
            "content": str(result_data),
        })
        self._save_checkpoint()
