#!/usr/bin/env python3
"""
AJANS Gemini API Client
Native zero-dependency HTTP client for Google Generative AI.
Supports tool declarations, function calling, adaptive model resolution,
resilient multi-tier fallback, and live token usage tracking.
"""

import os
import json
import urllib.request
import urllib.error
import time
from datetime import datetime
from ledger import append_usage_entry

API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

# Gemini Model Aliases & Resilient Fallbacks (Public AI Studio + Next-Gen Suite)
MODEL_ALIASES = {
    "gemini-2.5-pro": ["gemini-2.5-pro", "gemini-2.5-flash"],
    "gemini-2.5-flash": ["gemini-2.5-flash", "gemini-2.5-flash-lite"],
    "gemini-2.5-flash-lite": ["gemini-2.5-flash-lite", "gemini-2.5-flash"],
    "gemini-4-carbon": ["gemini-4-carbon", "gemini-3.1-pro-preview", "gemini-2.5-pro", "gemini-2.5-flash"],
    "gemini-4-neon": ["gemini-4-neon", "gemini-3.8-flash", "gemini-2.5-flash"],
    "gemini-4-hydrogen": ["gemini-4-hydrogen", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite", "gemini-2.5-flash"],
    "gemini-4-neon-cu": ["gemini-4-neon", "gemini-3.8-flash", "gemini-2.5-flash"],
    "gemini 4 carbon": ["gemini-4-carbon", "gemini-3.1-pro-preview", "gemini-2.5-pro", "gemini-2.5-flash"],
    "gemini 4 neon": ["gemini-4-neon", "gemini-3.8-flash", "gemini-2.5-flash"],
    "gemini 4 hydrogen": ["gemini-4-hydrogen", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite"],
}

def ts():
    return datetime.now().strftime("[%H:%M:%S] ")

TOOL_DECLARATIONS = [
    {
        "name": "read_file",
        "description": "Read the contents of a file in the workspace.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "path": {"type": "STRING", "description": "Relative file path (e.g. specs/PRD.md or backend/main.py)"}
            },
            "required": ["path"]
        }
    },
    {
        "name": "write_file",
        "description": "Write or overwrite content to a file. Directories will be created automatically.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "path": {"type": "STRING", "description": "Relative file path"},
                "content": {"type": "STRING", "description": "Full text content to write"}
            },
            "required": ["path", "content"]
        }
    },
    {
        "name": "edit_file",
        "description": "Replace an exact target snippet in an existing file with replacement text.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "path": {"type": "STRING", "description": "Relative file path"},
                "target_text": {"type": "STRING", "description": "Exact text to find"},
                "replacement_text": {"type": "STRING", "description": "Replacement text"}
            },
            "required": ["path", "target_text", "replacement_text"]
        }
    },
    {
        "name": "run_command",
        "description": "Execute a non-destructive shell command in the project root (e.g. npm test, python3 -m pytest, git status).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "command": {"type": "STRING", "description": "Shell command line to execute"}
            },
            "required": ["command"]
        }
    },
    {
        "name": "send_message",
        "description": "Send a question or specification request to another peer agent in the squad.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "recipient_role": {"type": "STRING", "description": "Target agent: lead, designer, security, backend, frontend, qa, devops, media"},
                "subject": {"type": "STRING", "description": "Brief topic summary"},
                "body": {"type": "STRING", "description": "Detailed question or coordination request"}
            },
            "required": ["recipient_role", "subject", "body"]
        }
    },
    {
        "name": "reply_message",
        "description": "Reply to a pending message from another agent and mark it resolved.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "filename": {"type": "STRING", "description": "Request filename in collaboration/requests/"},
                "reply_text": {"type": "STRING", "description": "Answer or resolution text"}
            },
            "required": ["filename", "reply_text"]
        }
    },
    {
        "name": "update_board_task",
        "description": "Update the status of a task on collaboration/board.md (e.g. TODO, IN_PROGRESS, REVIEW, DONE).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "task_id": {"type": "STRING", "description": "Task ID (e.g. SPEC-01, UX-01, SEC-01, BE-01, FE-01, QA-01, OPS-01)"},
                "new_status": {"type": "STRING", "description": "New status: IN_PROGRESS, REVIEW, DONE"}
            },
            "required": ["task_id", "new_status"]
        }
    },
    {
        "name": "dispatch_task",
        "description": "Leader Orchestrator tool: dispatch a concrete engineering task to a specialist worker (designer, security, backend, frontend, qa, devops).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "to_role": {"type": "STRING", "description": "Specialist role: designer, security, backend, frontend, qa, devops, media"},
                "task_id": {"type": "STRING", "description": "Board task ID (e.g. BE-01, FE-01, SEC-01)"},
                "instruction": {"type": "STRING", "description": "Clear, self-contained English implementation instruction"},
                "effort": {"type": "STRING", "description": "light (small/mechanical: cheapest capable model), standard (normal work, spread over all accounts), heavy (hard design/debugging/security: best model first)"}
            },
            "required": ["to_role", "instruction"]
        }
    },
    {
        "name": "graphify_refresh",
        "description": "Rebuild and return the deterministic Graphify Knowledge Graph & Anti-Repetition Checkpoint digest.",
        "parameters": {
            "type": "OBJECT",
            "properties": {}
        }
    },
    {
        "name": "git_checkpoint",
        "description": "Create a safe Git + Graphify recovery checkpoint before starting risky modifications.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "label": {"type": "STRING", "description": "English checkpoint description"}
            },
            "required": ["label"]
        }
    },
    {
        "name": "git_commit",
        "description": "Stage verified deliverables, create an English Conventional Commit with a Technical Summary, and record checkpoint.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "task_id": {"type": "STRING", "description": "Completed Task ID (e.g. BE-01)"},
                "summary": {"type": "STRING", "description": "Technical English summary of architectural and code changes"},
                "push": {"type": "BOOLEAN", "description": "Set true to also push the commit to origin on GitHub"}
            },
            "required": ["summary"]
        }
    },
    {
        "name": "git_rollback",
        "description": "Roll back broken deliverable changes to a verified Git SHA or HEAD when tests or security gates fail.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "target_sha": {"type": "STRING", "description": "Commit SHA to restore (or HEAD for working tree)"},
                "reason": {"type": "STRING", "description": "English technical reason for rollback"}
            },
            "required": ["reason"]
        }
    }
]

class GeminiClient:
    def __init__(self, api_key, model="gemini-3.8-flash", tier="MEDIUM", role="agent", system_instruction="", project_root=None):
        self.api_key = api_key
        self.role = role.lower()
        self.tier = tier.upper()
        self.primary_model = model.replace("models/", "").strip() if model else "gemini-3.8-flash"
        self.active_model = self.primary_model
        self.system_instruction = system_instruction
        self.history = []

        # Project root resolution for metrics directory
        if project_root:
            self.project_root = project_root
        else:
            self.project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        self.metrics_dir = os.path.join(self.project_root, "collaboration", "metrics")
        os.makedirs(self.metrics_dir, exist_ok=True)

        # Fallback hierarchy with public Google AI Studio & Next-Gen Gemini resolution
        self.provider = "gemini"
        clean_key = self.primary_model.lower()
        suite_candidates = MODEL_ALIASES.get(clean_key, [self.primary_model])
        candidates = suite_candidates + ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.5-flash-lite", "gemini-2.0-flash"]
        seen = set()
        self.fallbacks = [x for x in candidates if not (x in seen or seen.add(x))]

        # Ingest shared memory digest into system prompt to enforce token conservation
        memory_file = os.path.join(self.project_root, "collaboration", "memory", "shared_memory.json")
        if os.path.exists(memory_file):
            try:
                with open(memory_file, "r", encoding="utf-8") as mf:
                    mem_data = mf.read()
                mem_header = f"=== ACTIVE MEMORY & ARCHITECTURE DIGEST (DO NOT RE-READ PRD.MD) ===\n{mem_data}\n=========================================================================\n\n"
                if mem_header not in self.system_instruction:
                    self.system_instruction = mem_header + self.system_instruction
            except Exception:
                pass

        # Token accumulators
        self.accumulated_prompt_tokens = 0
        self.accumulated_output_tokens = 0
        self.accumulated_thoughts_tokens = 0
        self.accumulated_total_tokens = 0

        # Checkpoint: last saved history snapshot for resume-on-restart
        self.checkpoint_file = os.path.join(self.project_root, "collaboration", "metrics", f"{self.role}_checkpoint.json")

        # Throttle state
        self._consecutive_429 = 0
        self._last_model_switch = time.time()
        self.status = "working"
        self.current_task = ""
        self.waiting_reason = None

        self._load_existing_metrics()
        self._load_checkpoint()
        self.check_dynamic_config()

    def check_dynamic_config(self):
        """Check collaboration/metrics/<role>_config.json for dynamic model or tier updates from dashboard."""
        cfg_file = os.path.join(self.metrics_dir, f"{self.role}_config.json")
        if os.path.exists(cfg_file):
            try:
                with open(cfg_file, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    new_model = cfg.get("model")
                    if new_model and new_model != self.active_model:
                        clean_model = new_model.replace("models/", "").strip()
                        print(f"{ts()}🔄 [{self.role.upper()}] Model updated via Dashboard to: {clean_model}")
                        self.active_model = clean_model
                        self.primary_model = clean_model
                        if clean_model not in self.fallbacks:
                            self.fallbacks.insert(0, clean_model)
                    if "tier" in cfg:
                        self.tier = cfg["tier"]
            except Exception:
                pass

    def update_status(self, status="working", current_task="", waiting_reason=None, active_tool=None):
        """Update live status for dashboard tracking with heartbeat."""
        self.status = status
        self.current_task = current_task
        self.waiting_reason = waiting_reason
        now_ts = time.time()
        payload = {
            "role": self.role,
            "pid": os.getpid(),
            "provider": "gemini",
            "activeModel": self.active_model,
            "primaryModel": self.primary_model,
            "tier": self.tier,
            "status": status,  # "working", "waiting", "paused", "error"
            "currentTask": current_task,
            "waitingReason": waiting_reason,
            "activeTool": active_tool,
            "promptTokens": self.accumulated_prompt_tokens,
            "outputTokens": self.accumulated_output_tokens,
            "thoughtsTokens": self.accumulated_thoughts_tokens,
            "totalTokens": self.accumulated_total_tokens,
            "heartbeat": int(now_ts * 1000),
            "lastHeartbeat": now_ts,
            "lastUpdated": datetime.utcnow().isoformat() + "Z"
        }
        metric_file = os.path.join(self.metrics_dir, f"{self.role}.json")
        tmp_file = f"{metric_file}.tmp.{os.getpid()}"
        try:
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            os.replace(tmp_file, metric_file)
        except Exception:
            pass

    def _load_existing_metrics(self):
        metric_file = os.path.join(self.metrics_dir, f"{self.role}.json")
        if os.path.exists(metric_file):
            try:
                with open(metric_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.accumulated_prompt_tokens = data.get("promptTokens", 0)
                    self.accumulated_output_tokens = data.get("outputTokens", 0)
                    self.accumulated_thoughts_tokens = data.get("thoughtsTokens", 0)
                    self.accumulated_total_tokens = data.get("totalTokens", 0)
                    if "activeModel" in data:
                        self.active_model = data["activeModel"]
            except Exception:
                pass

    def _load_checkpoint(self):
        """Load conversation history from checkpoint for resume-after-stop."""
        if os.path.exists(self.checkpoint_file):
            try:
                with open(self.checkpoint_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    saved_history = data.get("history", [])
                    if saved_history and isinstance(saved_history, list):
                        self.history = saved_history
                        self._sanitize_history()
                        print(f"♻️  [{self.role.upper()}] Checkpoint yüklendi ({len(self.history)} turn).")
            except Exception as e:
                print(f"⚠️ [{self.role.upper()}] Checkpoint yükleme uyarısı: {e}")

    def _save_checkpoint(self):
        """Persist clean conversation history so agents can resume after a stop."""
        try:
            # Only checkpoint if history ends cleanly (not with an unresponded tool call)
            if self.history and self.history[-1].get("role") == "model":
                if any("functionCall" in p for p in self.history[-1].get("parts", [])):
                    return  # Wait until tool execution is recorded

            # Keep last 8 turns to avoid unbounded growth & reduce prompt token costs
            snapshot = self.history[-8:] if len(self.history) > 8 else self.history
            with open(self.checkpoint_file, "w", encoding="utf-8") as f:
                json.dump({"role": self.role, "history": snapshot, "savedAt": datetime.utcnow().isoformat() + "Z"}, f)
        except Exception:
            pass

    def compact_history_tool_outputs(self):
        """
        Token Conservation Invariant:
        Compact large tool outputs (> 600 chars) from earlier turns in history.
        The full output was already ingested by the model on the turn it was executed.
        This prevents accumulating 25KB PRD/source files across turns, reducing prompt tokens by ~85%.
        """
        if len(self.history) <= 2:
            return

        for turn in self.history[:-2]:
            if turn.get("role") == "user":
                parts = turn.get("parts", [])
                for p in parts:
                    if "functionResponse" in p:
                        resp = p["functionResponse"].get("response")
                        if isinstance(resp, dict) and "output" in resp:
                            out_str = str(resp["output"])
                            if len(out_str) > 600:
                                tool_name = p["functionResponse"].get("name", "tool")
                                p["functionResponse"]["response"]["output"] = (
                                    out_str[:250] +
                                    f"\n... [COMPACTED in memory ({len(out_str):,} chars). "
                                    f"Refer to memory digest or target files.]"
                                )

    def trim_history(self, max_turns=6):
        """Prevent unbounded history growth and reduce prompt token payload by 80%."""
        if len(self.history) > max_turns:
            cut_idx = len(self.history) - max_turns
            while cut_idx < len(self.history):
                t = self.history[cut_idx]
                if t.get("role") == "user" and not any("functionResponse" in p for p in t.get("parts", [])):
                    break
                cut_idx += 1
            if cut_idx < len(self.history):
                self.history = self.history[cut_idx:]
            else:
                self.history = self.history[-max_turns:]
                self._sanitize_history()

    def _save_metrics(self, last_usage):
        prompt_tk = last_usage.get("promptTokenCount", 0)
        output_tk = last_usage.get("candidatesTokenCount", 0)
        thoughts_tk = last_usage.get("thoughtsTokenCount", 0)
        total_tk = last_usage.get("totalTokenCount", 0)

        self.accumulated_prompt_tokens += prompt_tk
        self.accumulated_output_tokens += output_tk
        self.accumulated_thoughts_tokens += thoughts_tk
        self.accumulated_total_tokens += total_tk

        append_usage_entry(
            project_root=self.project_root,
            role=self.role,
            provider="gemini",
            model=self.active_model,
            prompt_tokens=prompt_tk,
            cached_tokens=last_usage.get("cachedContentTokenCount", 0),
            output_tokens=output_tk,
            thoughts_tokens=thoughts_tk,
            total_tokens=total_tk,
            turns=1,
        )

        now_ts = time.time()
        payload = {
            "role": self.role,
            "pid": os.getpid(),
            "provider": "gemini",
            "activeModel": self.active_model,
            "primaryModel": self.primary_model,
            "tier": self.tier,
            "status": self.status,
            "currentTask": self.current_task,
            "promptTokens": self.accumulated_prompt_tokens,
            "outputTokens": self.accumulated_output_tokens,
            "thoughtsTokens": self.accumulated_thoughts_tokens,
            "totalTokens": self.accumulated_total_tokens,
            "lastCallTokens": {
                "prompt": prompt_tk,
                "output": output_tk,
                "thoughts": thoughts_tk,
                "total": total_tk
            },
            "heartbeat": int(now_ts * 1000),
            "lastHeartbeat": now_ts,
            "lastUpdated": datetime.utcnow().isoformat() + "Z"
        }

        metric_file = os.path.join(self.metrics_dir, f"{self.role}.json")
        tmp_file = f"{metric_file}.tmp.{os.getpid()}"
        try:
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            os.replace(tmp_file, metric_file)
        except Exception as e:
            print(f"⚠️ [{self.role.upper()}] Could not write metrics: {e}")

    def _sanitize_history(self):
        """
        Enforce strict Gemini API turn and function call sequence invariants:
        1. Conversation MUST start with role: 'user'.
        2. Strict role alternation: user -> model -> user -> model...
        3. Every 'model' turn with functionCall(s) MUST be followed immediately by a 'user' turn with functionResponse(s).
        4. Orphan functionCalls or functionResponses are safely normalized or paired.
        5. Adjacent turns of the same role are merged.
        """
        if not self.history:
            return

        # 1. Clean turns and drop empty parts
        valid_turns = []
        for t in self.history:
            if not isinstance(t, dict):
                continue
            role = t.get("role")
            if role not in ("user", "model"):
                continue
            parts = t.get("parts", [])
            clean_parts = [p for p in parts if isinstance(p, dict) and p]
            if clean_parts:
                valid_turns.append({"role": role, "parts": clean_parts})

        if not valid_turns:
            self.history = []
            return

        # 2. Must start with 'user'
        while valid_turns and valid_turns[0]["role"] != "user":
            valid_turns.pop(0)

        if not valid_turns:
            self.history = []
            return

        # 3. Merge consecutive turns of identical role
        merged = []
        for turn in valid_turns:
            if not merged:
                merged.append(turn)
            elif merged[-1]["role"] == turn["role"]:
                merged[-1]["parts"].extend(turn["parts"])
            else:
                merged.append(turn)

        # 4. Check function call / response integrity
        sanitized = []
        for turn in merged:
            role = turn["role"]
            parts = turn["parts"]

            if role == "model":
                sanitized.append(turn)
            else:  # role == "user"
                func_responses = [p for p in parts if "functionResponse" in p]
                text_parts = [p for p in parts if "functionResponse" not in p]

                if not func_responses:
                    sanitized.append(turn)
                else:
                    prev_turn = sanitized[-1] if sanitized else None
                    if prev_turn and prev_turn["role"] == "model":
                        prev_calls = [p.get("functionCall", {}).get("name") for p in prev_turn.get("parts", []) if "functionCall" in p]
                        matched_responses = []
                        for fr in func_responses:
                            fname = fr.get("functionResponse", {}).get("name")
                            if fname in prev_calls:
                                matched_responses.append(fr)
                            else:
                                text_parts.append({"text": f"[Tool {fname} result]: {fr.get('functionResponse', {}).get('response', '')}"})

                        combined = matched_responses + text_parts
                        if combined:
                            sanitized.append({"role": "user", "parts": combined})
                    else:
                        converted = text_parts + [{"text": f"[Tool result]: {fr.get('functionResponse', {}).get('response', '')}"} for fr in func_responses]
                        if converted:
                            sanitized.append({"role": "user", "parts": converted})

        # 5. Final alternation pass
        final_history = []
        for t in sanitized:
            if not final_history:
                if t["role"] == "user":
                    final_history.append(t)
            elif final_history[-1]["role"] == t["role"]:
                final_history[-1]["parts"].extend(t["parts"])
            else:
                final_history.append(t)

        self.history = final_history

    def generate(self, user_prompt=None, include_tools=True):
        self.check_dynamic_config()
        if user_prompt:
            # Check if previous turn was a model turn with functionCall(s)!
            if self.history and self.history[-1].get("role") == "model":
                has_fc = any("functionCall" in p for p in self.history[-1].get("parts", []))
                if has_fc:
                    # Model expected functionResponses, synthesize resolution before user prompt
                    cancel_parts = []
                    for p in self.history[-1].get("parts", []):
                        if "functionCall" in p:
                            fname = p["functionCall"].get("name", "tool")
                            cancel_parts.append({
                                "functionResponse": {
                                    "name": fname,
                                    "response": {"output": "Cancelled/superceded by new operator prompt."}
                                }
                            })
                    if cancel_parts:
                        self.history.append({"role": "user", "parts": cancel_parts})

            self.history.append({
                "role": "user",
                "parts": [{"text": user_prompt}]
            })

        self._sanitize_history()
        self.compact_history_tool_outputs()
        self.trim_history(max_turns=6)

        payload = {
            "contents": self.history
        }
        if include_tools:
            payload["tools"] = [{"functionDeclarations": TOOL_DECLARATIONS}]

        if self.system_instruction:
            payload["systemInstruction"] = {
                "parts": [{"text": self.system_instruction}]
            }

        # Thinking Budget according to Reasoning Effort Tier
        # XHIGH: 8192, HIGH: 4096, MEDIUM: 2048, LOW: 1024
        budget_map = {"XHIGH": 8192, "HIGH": 4096, "MEDIUM": 2048, "LOW": 1024}
        budget = budget_map.get(self.tier, 2048)
        payload["generationConfig"] = {
            "thinkingConfig": {
                "thinkingBudget": budget
            }
        }

        req_data = json.dumps(payload).encode("utf-8")

        # Try models in fallback order
        # Active model is ALWAYS tried first!
        test_models = [self.active_model] + [m for m in self.fallbacks if m != self.active_model]

        last_error = None
        for current_model in test_models:
            url = f"{API_BASE}/{current_model}:generateContent?key={self.api_key}"
            req = urllib.request.Request(
                url,
                data=req_data,
                headers={"Content-Type": "application/json"}
            )

            try:
                with urllib.request.urlopen(req, timeout=35) as resp:
                    res_json = json.loads(resp.read().decode("utf-8"))
                    candidate = res_json.get("candidates", [{}])[0]
                    content = candidate.get("content", {})

                    if content:
                        self.history.append(content)
                        self.active_model = current_model
                        self._consecutive_429 = 0  # Reset backoff counter on success

                    usage = res_json.get("usageMetadata", {})
                    self._save_metrics(usage)
                    self._save_checkpoint()  # Persist history for resume-on-restart

                    parts = content.get("parts", [])
                    function_calls = []
                    text_response = ""

                    for p in parts:
                        if "functionCall" in p:
                            function_calls.append(p["functionCall"])
                        if "text" in p:
                            text_response += p["text"]

                    total_tk = usage.get("totalTokenCount", 0)
                    print(f"{ts()}📊 [{self.role.upper()}] Model: {current_model} | +{total_tk} tk (Total: {self.accumulated_total_tokens:,})")

                    return {
                        "text": text_response,
                        "function_calls": function_calls,
                        "model": current_model,
                        "raw": res_json
                    }

            except urllib.error.HTTPError as e:
                error_body = e.read().decode("utf-8")
                
                # Retry without thinkingConfig if unsupported by the model endpoint
                if e.code == 400 and ("thinking" in error_body.lower() or "thinkingconfig" in error_body.lower()) and "generationConfig" in payload:
                    try:
                        clean_pl = dict(payload)
                        clean_pl.pop("generationConfig", None)
                        req_clean = urllib.request.Request(url, data=json.dumps(clean_pl).encode("utf-8"), headers={"Content-Type": "application/json"})
                        with urllib.request.urlopen(req_clean, timeout=35) as clean_resp:
                            res_json = json.loads(clean_resp.read().decode("utf-8"))
                            candidate = res_json.get("candidates", [{}])[0]
                            content = candidate.get("content", {})
                            if content:
                                self.history.append(content)
                                self.active_model = current_model
                                self._consecutive_429 = 0
                            usage = res_json.get("usageMetadata", {})
                            self._save_metrics(usage)
                            self._save_checkpoint()
                            parts = content.get("parts", [])
                            total_tk = usage.get("totalTokenCount", 0)
                            print(f"{ts()}📊 [{self.role.upper()}] Model: {current_model} (standard) | +{total_tk} tk (Total: {self.accumulated_total_tokens:,})")
                            return {
                                "text": "".join(p.get("text", "") for p in parts if "text" in p),
                                "function_calls": [p["functionCall"] for p in parts if "functionCall" in p],
                                "model": current_model,
                                "raw": res_json
                            }
                    except Exception:
                        pass

                if e.code == 400 and ("function response" in error_body.lower() or "function call" in error_body.lower()):
                    print(f"{ts()}⚠️ [{self.role.upper()}] HTTP 400 detected (History format mismatch). Resetting history and self-healing...")
                    self.history = []
                    if user_prompt:
                        self.history.append({"role": "user", "parts": [{"text": user_prompt}]})
                    if os.path.exists(self.checkpoint_file):
                        try:
                            os.remove(self.checkpoint_file)
                        except Exception:
                            pass
                    # One-time clean retry
                    clean_req = json.dumps({
                        "contents": self.history if self.history else [{"role": "user", "parts": [{"text": user_prompt or "Proceed with your task."}]}],
                        "tools": [{"functionDeclarations": TOOL_DECLARATIONS}],
                        "systemInstruction": {"parts": [{"text": self.system_instruction}]} if self.system_instruction else None
                    }).encode("utf-8")
                    try:
                        req_retry = urllib.request.Request(f"{API_BASE}/{current_model}:generateContent?key={self.api_key}", data=clean_req, headers={"Content-Type": "application/json"})
                        with urllib.request.urlopen(req_retry, timeout=35) as retry_resp:
                            retry_json = json.loads(retry_resp.read().decode("utf-8"))
                            candidate = retry_json.get("candidates", [{}])[0]
                            content = candidate.get("content", {})
                            if content:
                                self.history.append(content)
                            print(f"{ts()}✅ [{self.role.upper()}] Self-healing successful! Model resumed.")
                            return {
                                "text": "".join(p.get("text", "") for p in content.get("parts", [])),
                                "function_calls": [p["functionCall"] for p in content.get("parts", []) if "functionCall" in p],
                                "model": current_model,
                                "raw": retry_json
                            }
                    except Exception as retry_err:
                        print(f"{ts()}⚠️ [{self.role.upper()}] Retry after reset failed: {retry_err}")
                        return {"error": f"HTTP 400 after reset: {retry_err}", "code": 400}

                # 404 (not yet deployed/preview), 400 (unrecognized model), 503 (high demand), or 429 limit:0
                if e.code in [404, 503] or (e.code == 429 and "limit: 0" in error_body) or (e.code == 400 and ("not found" in error_body.lower() or "not supported" in error_body.lower() or "unknown model" in error_body.lower())):
                    print(f"{ts()}⚠️ [{self.role.upper()}] Model '{current_model}' unavailable on endpoint (HTTP {e.code}). Engaging resilient suite fallback...")
                    last_error = {"error": f"Model {current_model} unavailable (HTTP {e.code})", "code": e.code}
                    continue
                elif e.code == 429:
                    self._consecutive_429 += 1
                    # Exponential backoff: 5s, 15s, 30s, 60s max
                    wait = min(5 * (2 ** (self._consecutive_429 - 1)), 60)
                    print(f"{ts()}⏳ [{self.role.upper()}] Rate limit (429) hit on '{current_model}'. Backoff {wait}s (attempt #{self._consecutive_429})...")
                    time.sleep(wait)
                    last_error = {"error": "429 Rate Limit. Backing off...", "code": 429}
                    continue
                else:
                    return {"error": f"HTTP {e.code}: {error_body}", "code": e.code}

            except Exception as e:
                print(f"{ts()}⚠️ [{self.role.upper()}] Call to '{current_model}' timed out or errored ({e}). Trying fallback...")
                last_error = {"error": str(e), "code": 500}
                continue

        return last_error or {"error": "All model fallbacks exhausted.", "code": 500}

    def append_function_result(self, tool_name, result_data, tool_call_id=None):
        part = {
            "functionResponse": {
                "name": tool_name,
                "response": {"output": str(result_data)}
            }
        }
        # In Google Gemini API, function responses MUST use role "user", never "function".
        # If multiple tool calls were executed in the same turn, group them into the single user message.
        if self.history and self.history[-1].get("role") == "user" and self.history[-1].get("parts") and "functionResponse" in self.history[-1]["parts"][0]:
            self.history[-1]["parts"].append(part)
        else:
            self.history.append({
                "role": "user",
                "parts": [part]
            })
