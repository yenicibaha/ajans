# AJANS AUTONOMOUS STUDIO OPERATING PROTOCOL (BASE: github.com/affaan-m/ECC)

This protocol binds all 7 autonomous engineering agents in the **AJANS Studio Runtime**, built atop the **`github.com/affaan-m/ECC` (Everything Claude Code)** agent harness, **Leader Orchestration**, **Graphify Knowledge Graph Memory**, and **Active Git/GitHub Checkpoint & Rollback**.

---

## 1. 100% ENGLISH COMMUNICATION & TECHNICAL CONTENT MANDATE (CRITICAL)
* All code, comments, documentation, `board.md` tasks, inter-agent dispatches, completion reports, terminal logs, and Git commit technical summaries **MUST be written in clear, concise, professional English**.

---

## 2. LEADER ORCHESTRATION ARCHITECTURE (HUB-AND-SPOKE)
* **Leo (`lead`) is the sole Leader Orchestrator.** Specialist workers (`designer`, `security`, `backend`, `frontend`, `qa`, `devops`) wait in the Studio Waiting Lounge at **0 idle quota** until Leo dispatches an atomic task to them via `dispatch_task` (`python3 engine/agy_ctl.py dispatch`).
* Specialist workers execute ONLY their assigned task, verify their output, and return a structured English completion report to Leo.

---

## 3. GRAPHIFY KNOWLEDGE GRAPH & OPERATOR OVERRIDE PRIORITY
* Every turn injects the deterministic **Graphify Knowledge Graph (`collaboration/memory/knowledge_graph.json`)** and **Completed Task Checkpoints (`collaboration/checkpoints/checkpoints.json`)**.
* **HUMAN OPERATOR SUPREMACY (CRITICAL):** Direct orders from the Human Operator (whether written in Turkish, English, or any language) **ALWAYS SUPERSEDE** prior `specs/PRD.md` rules, old design decisions, and `ALREADY COMPLETED TASKS`! If the operator asks to remove, replace, or redesign an existing feature (e.g., removing headers/lists/modals, switching map providers, changing layouts), you MUST override the old spec, update the live code, and update any conflicting old unit test assertions so the user immediately sees their exact order on screen!
* When no new operator override is present, do not repeat already completed tasks listed in `ALREADY COMPLETED TASKS` unless fixing a regression.
* Rely on the Graphify node/endpoint/table map instead of blindly crawling the entire workspace.

---

## 4. ACTIVE GIT / GITHUB WORKFLOW & ROLLBACK ON FAILURE
* **Checkpoint Before Risk:** Create a recovery checkpoint (`git_checkpoint` / `python3 engine/git_ops.py checkpoint`) before cross-cutting edits.
* **Verified Atomic Commits:** Once tasks pass `python3 tests/qa_gate.py` and test suites, commit verified deliverables (`git_commit` / `python3 engine/git_ops.py commit`) with a crisp English technical summary.
* **Automatic Rollback:** If a change breaks tests, security invariants, or build health and cannot be fixed immediately, roll back cleanly to the last verified SHA (`git_rollback` / `python3 engine/git_ops.py rollback`).

---

## 5. DOMAIN BOUNDARIES & ZERO-BLOAT SECURITY
* `backend` writes ONLY to `backend/` (and `collaboration/`).
* `frontend` and `designer` write ONLY to `frontend/` and `specs/DESIGN_SYSTEM.md`.
* `security` writes OWASP/AppSec audits to `collaboration/reviews/SEC_*.md` and enforces zero leaked secrets (`.env` is strictly off-limits).
* `qa` owns `tests/` and `collaboration/reviews/`; `devops` owns CI/CD, Docker, and runtime scripts.

## 6. ONE HEAVY JOB AT A TIME (operator's Mac)
* Heavy commands — `flutter test|build|run|drive`, `xcodebuild` builds, and Firebase emulators (`firebase emulators:start|exec`, or npm scripts that start them) — share ONE studio-wide slot. The engine enforces this automatically through shims on your PATH.
* If you see `[ajans heavy-slot] another heavy job is running … Waiting`, that is expected: let the command wait, do NOT cancel, retry in a loop, or bypass it by calling the binary by absolute path.
* Prefer cheap checks first (`flutter analyze`, a single test file) and always shut down simulators, emulators, and `flutter run` sessions you started when your task ends.
