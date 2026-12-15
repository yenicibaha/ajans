# ⚡ AJANS — Antigravity CLI (`agy`) Keyless Leader-Orchestrator Guide

Run the complete **7-agent AJANS Software Studio** (built on `github.com/affaan-m/ECC`) using your local **`agy` (Google Antigravity CLI)** subscription — **zero API keys required** in `.env`!

---

## 🧠 Leader Orchestration + Waiting Lounge Architecture

1. **👑 Leader Orchestrator — Leo (`gemini-3.8-flash-high`):**
   - Runs on high-quota `gemini-3.8-flash-high`, reads the **Graphify Knowledge Graph** (`collaboration/memory/knowledge_graph.json`) and **Checkpoints** (`collaboration/checkpoints/checkpoints.json`) so completed tasks are never repeated.
   - Decomposes `specs/PRD.md` (or live `💬 Prompt Leo` directives) into atomic English tasks and dispatches them via `engine/agy_ctl.py dispatch` to the 6 specialist workers.
   - Commits verified deliverables with English Technical Summaries (`engine/git_ops.py commit`) and automatically rolls back broken changes on error (`engine/git_ops.py rollback`).
2. **🛋️ Waiting Lounge Specialist Squad (0 Idle Quota):**
   - **Maya (`designer`)**, **Vera (`security`)**, **Brock (`backend`)**, **Faye (`frontend`)**, **Quinn (`qa`)**, and **Dex (`devops`)** remain seated in the **Studio Waiting Lounge** consuming **0 quota** while idle.
   - When dispatched by Leader Leo, the specialist walks to their desk, executes in 100% English, verifies build/tests, files a report for Leo, and returns to the Waiting Lounge.

---

## 🚀 Launch Command

```bash
# Auto-detects local 'agy' CLI even when .env is completely empty:
./setup_and_run.sh

# Or explicitly:
./start_agy_squad.sh
```

Open **`http://localhost:3333`** to monitor remaining `5-Hour`, `1-Week`, and `Token` `% Left` quotas, **Employee of the Day**, **Graphify** nodes/checkpoints, and **GitHub Technical Commit Summaries + Rollback**.
