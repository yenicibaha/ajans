#!/usr/bin/env python3
"""
AJANS Active Git & GitHub Operations Engine (git_ops.py)
Provides autonomous agents and the Dashboard with:
  1. Safe Git Checkpoints before risky operations
  2. Scoped Conventional Commits with rich English Technical Summaries
  3. Automatic & One-Click Rollback on test/QA failure (non-destructive revert/restore)
  4. Optional GitHub Remote Push sync
"""

import os
import re
import sys
import json
import time
import subprocess
from datetime import datetime, timezone

import graphify_mem
import workspace_cfg

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
METRICS_DIR = os.path.join(PROJECT_ROOT, "collaboration", "metrics")
COMMITS_LOG_FILE = os.path.join(METRICS_DIR, "git_commits.jsonl")


def _target_git_root(project_root=PROJECT_ROOT):
    if os.path.abspath(project_root) != PROJECT_ROOT:
        return project_root
    ws_path = workspace_cfg.get_active_workspace_path()
    # If external workspace has a .git repo (at root or inside frontend/), use it; otherwise graceful no-op for git CLI
    if os.path.isdir(os.path.join(ws_path, ".git")):
        return ws_path
    if os.path.isdir(os.path.join(ws_path, "frontend", ".git")):
        return os.path.join(ws_path, "frontend")
    return ws_path

# Paths never staged automatically by autonomous app commits
PROTECTED_PREFIXES = (".env", "collaboration/metrics/", "collaboration/commands/", "collaboration/inbox/", "collaboration/checkpoints/")


def utc_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _run_git(args, timeout=25, cwd=PROJECT_ROOT):
    try:
        res = subprocess.run(
            ["git"] + list(args),
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode, (res.stdout or "").strip(), (res.stderr or "").strip()
    except Exception as e:
        return 1, "", str(e)


def get_head_sha(short=True, project_root=PROJECT_ROOT):
    groot = _target_git_root(project_root)
    flag = ["--short", "HEAD"] if short else ["HEAD"]
    code, out, _ = _run_git(["rev-parse"] + flag, cwd=groot)
    return out if code == 0 else ""


def get_repo_meta(project_root=PROJECT_ROOT):
    groot = _target_git_root(project_root)
    code, branch, _ = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=groot)
    if code != 0:
        return {
            "branch": f"{os.path.basename(groot)} (local)",
            "remoteUrl": "",
            "headSha": "local",
            "dirtyFiles": 0,
        }
    _, remote_url, _ = _run_git(["remote", "get-url", "origin"], cwd=groot)
    _, status_out, _ = _run_git(["status", "--porcelain"], cwd=groot)
    dirty_count = len([ln for ln in status_out.splitlines() if ln.strip()])
    return {
        "branch": branch or "main",
        "remoteUrl": remote_url or "",
        "headSha": get_head_sha(short=True, project_root=project_root),
        "dirtyFiles": dirty_count,
    }


def _append_commit_ledger(entry, project_root=PROJECT_ROOT):
    os.makedirs(os.path.join(project_root, "collaboration", "metrics"), exist_ok=True)
    path = os.path.join(project_root, "collaboration", "metrics", "git_commits.jsonl")
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def create_git_checkpoint(label, role="lead", project_root=PROJECT_ROOT):
    """Record current verified HEAD SHA + Knowledge Graph state as a rollback target."""
    sha = get_head_sha(short=False, project_root=project_root)
    cp = graphify_mem.save_named_checkpoint(
        label=label,
        role=role,
        git_sha=sha[:12] if sha else "",
        notes="Verified Git recovery checkpoint",
        project_root=project_root,
    )
    return cp


def _parse_diff_stat(sha, project_root=PROJECT_ROOT):
    code, out, _ = _run_git(["show", "--numstat", "--format=", sha], cwd=project_root)
    files = []
    ins, dels = 0, 0
    if code == 0 and out:
        for ln in out.splitlines():
            parts = ln.split("\t")
            if len(parts) == 3:
                a, d, fname = parts
                if a.isdigit():
                    ins += int(a)
                if d.isdigit():
                    dels += int(d)
                files.append(fname)
    return files, ins, dels


def generate_technical_summary(subject, files, ins, dels, extra_notes=""):
    """Synthesize a crisp English technical summary of a commit."""
    domains = sorted({f.split("/")[0] for f in files if "/" in f} | {"root" for f in files if "/" not in f})
    dom_str = ", ".join(domains[:4]) if domains else "workspace"
    notes_clean = " ".join(str(extra_notes or "").split())[:180]
    base = f"Modified {len(files)} file(s) across [{dom_str}] (+{ins}/-{dels} lines)."
    if notes_clean and notes_clean.lower() != subject.lower():
        return f"{base} {notes_clean}"
    return base


def commit_task_deliverables(task_id, role, summary, paths=None, push=None, project_root=PROJECT_ROOT):
    """
    Stage safe deliverables, create an English Conventional Commit with a Technical Summary,
    update Graphify + Checkpoints, and optionally push to GitHub.
    """
    target_paths = paths or ["specs", "backend", "frontend", "tests", "collaboration/board.md", "DIRECTORY_STRUCTURE.md"]
    existing_targets = [p for p in target_paths if os.path.exists(os.path.join(project_root, p))]
    if not existing_targets:
        return {"ok": False, "reason": "No deliverable paths present to stage."}

    _run_git(["add", "--"] + existing_targets, cwd=project_root)
    # Unstage any protected secret/runtime files just in case
    for prot in PROTECTED_PREFIXES:
        _run_git(["reset", "HEAD", "--", prot], cwd=project_root)

    _, staged_out, _ = _run_git(["diff", "--cached", "--name-only"], cwd=project_root)
    staged_files = [f.strip() for f in staged_out.splitlines() if f.strip()]
    if not staged_files:
        return {"ok": True, "skipped": True, "reason": "Working tree already clean for deliverable paths."}

    # Secret safety check on staged diff
    _, diff_text, _ = _run_git(["diff", "--cached"], cwd=project_root)
    if re.search(r"(sk-ant-api03-[A-Za-z0-9_-]{20,}|AIzaSy[A-Za-z0-9_-]{30,}|ghp_[A-Za-z0-9]{30,})", diff_text):
        _run_git(["reset", "HEAD"], cwd=project_root)
        return {"ok": False, "error": "Blocked commit: potential secret key pattern detected in staged diff!"}

    scope = role.lower()
    clean_sum = " ".join(str(summary or "implement verified task deliverables").split())
    first_sentence = clean_sum.split(".")[0][:72]
    tag_prefix = f"[{task_id}] " if task_id else ""
    subject = f"feat({scope}): {tag_prefix}{first_sentence}"

    code, _, err = _run_git(["commit", "-m", subject], cwd=project_root)
    if code != 0:
        return {"ok": False, "error": err or "git commit failed"}

    sha_full = get_head_sha(short=False, project_root=project_root)
    sha_short = sha_full[:7]
    files, ins, dels = _parse_diff_stat(sha_full, project_root=project_root)
    tech_summary = generate_technical_summary(subject, files, ins, dels, clean_sum)

    should_push = push if push is not None else (os.environ.get("AJANS_AUTO_PUSH", "").lower() in ("1", "true", "yes"))
    pushed = False
    push_msg = ""
    if should_push:
        meta = get_repo_meta(project_root)
        p_code, p_out, p_err = _run_git(["push", "origin", meta["branch"]], timeout=30, cwd=project_root)
        pushed = (p_code == 0)
        push_msg = p_out or p_err

    record = {
        "type": "commit",
        "sha": sha_full,
        "shortSha": sha_short,
        "role": scope,
        "taskId": task_id or "",
        "subject": subject,
        "technicalSummary": tech_summary,
        "files": files[:20],
        "filesCount": len(files),
        "insertions": ins,
        "deletions": dels,
        "pushed": pushed,
        "timestamp": utc_iso(),
        "ts": int(time.time() * 1000),
    }
    _append_commit_ledger(record, project_root=project_root)
    graphify_mem.record_completed_task(task_id or sha_short, scope, clean_sum, files_touched=files, git_sha=sha_short, project_root=project_root)
    create_git_checkpoint(f"{task_id or scope.upper()}: {first_sentence}", role=scope, project_root=project_root)
    record["pushOutput"] = push_msg[:200]
    return {"ok": True, "commit": record}


def rollback_on_failure(target_sha="", reason="Automated rollback due to verification failure", scope_paths=None, project_root=PROJECT_ROOT):
    """
    Safe Rollback Mechanism:
      - If uncommitted broken edits exist in target paths (backend/, frontend/, specs/), restores them to HEAD (or target_sha).
      - If target_sha is a specific commit to revert or restore to, checks out deliverable paths from target_sha and records a clean revert commit!
      - Never uses destructive `git reset --hard` on untracked user framework files!
    """
    paths = scope_paths or ["backend", "frontend", "specs"]
    existing = [p for p in paths if os.path.exists(os.path.join(project_root, p))]
    ref = (target_sha or "HEAD").strip()

    # Validate ref safely
    code, resolved_sha, _ = _run_git(["rev-parse", "--verify", ref], cwd=project_root)
    if code != 0:
        return {"ok": False, "error": f"Invalid rollback target ref: {ref}"}

    if existing:
        c_code, _, c_err = _run_git(["checkout", resolved_sha, "--"] + existing, cwd=project_root)
        if c_code != 0:
            return {"ok": False, "error": c_err or "git checkout rollback failed"}

    # Check if restoration staged changes relative to HEAD (when rolling back to an older SHA)
    _, staged_out, _ = _run_git(["diff", "--cached", "--name-only"], cwd=project_root)
    restored_files = [f.strip() for f in staged_out.splitlines() if f.strip()]
    new_sha = resolved_sha[:7]

    if restored_files:
        msg = f"revert(rollback): restore deliverables to {resolved_sha[:7]} ({reason[:60]})"
        if _run_git(["commit", "-m", msg], cwd=project_root)[0] == 0:
            new_sha = get_head_sha(short=True, project_root=project_root)

    entry = {
        "type": "rollback",
        "sha": resolved_sha,
        "shortSha": new_sha,
        "targetSha": resolved_sha[:7],
        "role": "lead",
        "taskId": "ROLLBACK",
        "subject": f"Rollback to {resolved_sha[:7]}",
        "technicalSummary": f"Restored {', '.join(existing) or 'workspace'} to verified state {resolved_sha[:7]}. Reason: {reason}",
        "files": restored_files,
        "filesCount": len(restored_files),
        "insertions": 0,
        "deletions": 0,
        "pushed": False,
        "timestamp": utc_iso(),
        "ts": int(time.time() * 1000),
    }
    _append_commit_ledger(entry, project_root=project_root)
    graphify_mem.build_knowledge_graph(project_root=project_root)
    return {"ok": True, "rollback": entry}


def dirty_tracked_files(project_root=PROJECT_ROOT):
    """Return the set of tracked files with uncommitted changes in the active workspace repo."""
    root = _target_git_root(project_root)
    code, out, _ = _run_git(["status", "--porcelain", "--untracked-files=no"], cwd=root)
    if code != 0:
        return set()
    files = set()
    for ln in out.splitlines():
        path = ln[3:].strip()
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        if path:
            files.add(path.strip('"'))
    return files


def rollback_task_changes(before_dirty, reason="Task failed", project_root=PROJECT_ROOT):
    """
    Concurrency-safe rollback: restore ONLY tracked files that were clean before this task
    started and are dirty now. Other workers' in-progress edits and files that were already
    dirty before the task are never touched; untracked new files are left for review.
    """
    root = _target_git_root(project_root)
    touched = sorted(dirty_tracked_files(project_root) - set(before_dirty or ()))
    touched = [f for f in touched if not f.startswith(PROTECTED_PREFIXES)]
    if not touched:
        return {"ok": True, "restored": [], "note": "No task-owned tracked edits to restore."}
    code, _, err = _run_git(["checkout", "HEAD", "--"] + touched, cwd=root)
    entry = {
        "type": "rollback",
        "sha": get_head_sha(short=False, project_root=project_root),
        "shortSha": get_head_sha(short=True, project_root=project_root),
        "role": "lead",
        "taskId": "ROLLBACK",
        "subject": "Scoped task rollback",
        "technicalSummary": f"Restored {len(touched)} task-owned file(s) to HEAD. Reason: {reason}",
        "files": touched,
        "filesCount": len(touched),
        "insertions": 0,
        "deletions": 0,
        "pushed": False,
        "timestamp": utc_iso(),
    }
    if code == 0:
        _append_commit_ledger(entry, project_root=project_root)
    return {"ok": code == 0, "restored": touched, "error": err if code else ""}


def get_technical_commit_history(limit=12, project_root=PROJECT_ROOT):
    """Return combined agent ledger commits + live git log technical summaries in English."""
    ledger_by_sha = {}
    ledger_path = os.path.join(project_root, "collaboration", "metrics", "git_commits.jsonl")
    rollbacks = []
    if os.path.exists(ledger_path):
        try:
            with open(ledger_path, "r", encoding="utf-8") as f:
                for ln in f:
                    if not ln.strip():
                        continue
                    d = json.loads(ln)
                    if d.get("type") == "rollback":
                        rollbacks.append(d)
                    elif d.get("shortSha"):
                        ledger_by_sha[d["shortSha"]] = d
        except Exception:
            pass

    code, out, _ = _run_git(
        ["log", f"-n{int(limit)}", "--pretty=format:%H|%h|%an|%aI|%s"],
        cwd=project_root,
    )
    commits = []
    if code == 0 and out:
        for ln in out.splitlines():
            parts = ln.split("|", 4)
            if len(parts) < 5:
                continue
            full_sha, short_sha, author, iso_ts, subj = parts
            if short_sha in ledger_by_sha:
                commits.append(ledger_by_sha[short_sha])
            else:
                files, ins, dels = _parse_diff_stat(full_sha, project_root=project_root)
                commits.append({
                    "type": "commit",
                    "sha": full_sha,
                    "shortSha": short_sha,
                    "author": author,
                    "role": "lead",
                    "taskId": "",
                    "subject": subj,
                    "technicalSummary": generate_technical_summary(subj, files, ins, dels),
                    "files": files[:12],
                    "filesCount": len(files),
                    "insertions": ins,
                    "deletions": dels,
                    "pushed": True,
                    "timestamp": iso_ts,
                })

    return {
        "repo": get_repo_meta(project_root),
        "commits": commits,
        "rollbacks": rollbacks[-8:],
    }


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "history"
    if action == "history":
        print(json.dumps(get_technical_commit_history(), indent=2))
    elif action == "checkpoint":
        lbl = sys.argv[2] if len(sys.argv) > 2 else "CLI Checkpoint"
        print(json.dumps(create_git_checkpoint(lbl), indent=2))
    elif action == "commit":
        tid = sys.argv[2] if len(sys.argv) > 2 else ""
        role_arg = sys.argv[3] if len(sys.argv) > 3 else "lead"
        msg_arg = " ".join(sys.argv[4:]) if len(sys.argv) > 4 else "Verified task update"
        print(json.dumps(commit_task_deliverables(tid, role_arg, msg_arg), indent=2))
    elif action == "rollback":
        sha_arg = sys.argv[2] if len(sys.argv) > 2 else "HEAD"
        rsn = " ".join(sys.argv[3:]) if len(sys.argv) > 3 else "Operator/Agent rollback"
        print(json.dumps(rollback_on_failure(sha_arg, rsn), indent=2))
    elif action == "push":
        meta = get_repo_meta()
        c, o, e = _run_git(["push", "origin", meta["branch"]], timeout=30)
        print(json.dumps({"ok": c == 0, "branch": meta["branch"], "output": o or e}, indent=2))
