# CLAUDE.md — AJANS Studio Instructions (Base: github.com/affaan-m/ECC)

Welcome to **AJANS**, the Universal Multi-AI Autonomous Software Studio powered by **`github.com/affaan-m/ECC` (Everything Claude Code)**, **Leader Orchestration**, **Graphify Knowledge Graph Memory**, and **Active GitHub Checkpoints & Rollback**.

## Core Architecture & Modules
- **Base Harness (`.agents/` & `engine/ecc_loader.py`):** Maps all 7 studio roles (`lead`, `designer`, `security`, `backend`, `frontend`, `qa`, `devops`) onto canonical `affaan-m/ECC` sub-agents, skills, and engineering rules.
- **Multi-Account Pool (`engine/account_pool.py` & `config/accounts.json`):** Routes each role across Claude Code CLI, the paid Gemini account and 3 isolated free Gemini profiles with shared quota cooldowns, automatic failover and requeue ([docs/README_ACCOUNT_POOL.md](docs/README_ACCOUNT_POOL.md)).
- **Leader Orchestrator (`prompts/lead.md` & `engine/agy_ctl.py`):** **Leo (`lead`)** is the sole Hub-and-Spoke Orchestrator; specialist workers remain in the **Studio Waiting Lounge** at 0 idle quota until dispatched by Leo.
- **Graphify Knowledge Graph & Checkpoints (`engine/graphify_mem.py`):** Deterministic AST/endpoint/table knowledge graph (`collaboration/memory/knowledge_graph.json`) + completed task ledger (`collaboration/checkpoints/checkpoints.json`) preventing context bloat and task repetition.
- **Active Git & Rollback (`engine/git_ops.py`):** Creates pre-task recovery checkpoints, commits verified deliverables with English Technical Summaries (`collaboration/metrics/git_commits.jsonl`), pushes to GitHub when configured, and rolls back automatically on failure.
- **2D Studio Dashboard (`dashboard/`):** Full-English minimalist architectural studio on `http://localhost:3333` featuring Fullscreen mode, Waiting Lounge seating, Wall-Framed Live Previews, Simple `% Left` Quotas, Employee of the Day, and Git Commit Technical Summaries with 1-click Rollback.

## Binding Rules
1. **100% English Mandate:** Write all code, specs, commits, logs, and reports in crisp English.
2. **Zero-Bloat & Secret Hygiene:** No unnecessary dependencies; never commit secrets to `.env`.
3. **Verification:** Run `python3 tests/test_multi_ai_engine.py` and `python3 tests/qa_gate.py` before pushing.
