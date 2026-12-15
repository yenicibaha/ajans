#!/usr/bin/env python3
"""
AJANS Persistent Usage Ledger (ledger.py)
Records every LLM/CLI turn with millisecond timestamps into collaboration/metrics/usage_ledger.jsonl
so the Dashboard computes 100% exact 5-hour rolling quotas, 1-week rolling quotas, and token quotas.
"""

import os
import json
import time
from datetime import datetime, timezone


def append_usage_entry(
    project_root,
    role,
    provider,
    model,
    prompt_tokens=0,
    cached_tokens=0,
    output_tokens=0,
    thoughts_tokens=0,
    total_tokens=0,
    turns=1,
    account=None,
):
    try:
        metrics_dir = os.path.join(project_root, "collaboration", "metrics")
        os.makedirs(metrics_dir, exist_ok=True)
        ledger_path = os.path.join(metrics_dir, "usage_ledger.jsonl")

        p_tk = int(prompt_tokens or 0)
        c_tk = int(cached_tokens or 0)
        o_tk = int(output_tokens or 0)
        th_tk = int(thoughts_tokens or 0)
        tot_tk = int(total_tokens or (p_tk + o_tk + th_tk))
        net_prompt = max(0, p_tk - c_tk)

        now_ms = int(time.time() * 1000)
        entry = {
            "ts": now_ms,
            "iso": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "role": str(role).lower(),
            "provider": str(provider).lower(),
            "account": str(account) if account else None,
            "model": str(model),
            "turns": max(1, int(turns or 1)),
            "promptTokens": p_tk,
            "cachedTokens": c_tk,
            "netPromptTokens": net_prompt,
            "outputTokens": o_tk,
            "thoughtsTokens": th_tk,
            "totalTokens": tot_tk,
            "netTotalTokens": net_prompt + o_tk + th_tk,
        }
        with open(ledger_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass
