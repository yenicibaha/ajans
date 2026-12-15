#!/usr/bin/env python3
"""
AJANS Antigravity (agy) Manager-Worker Command Bus (agy_ctl.py)
Allows the continuous Manager agent (Leo on gemini-3.8-flash-high) to dispatch concrete
tasks/commands to specialist agy worker agents (backend, frontend, qa), monitor active
commands, and collect completion reports — with zero wasted idle quota.
"""

import os
import sys
import json
import time
import argparse
from datetime import datetime, timezone

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
COMMANDS_DIR = os.path.join(PROJECT_ROOT, "collaboration", "commands")
REPORTS_DIR = os.path.join(COMMANDS_DIR, "reports")
REQUESTS_DIR = os.path.join(PROJECT_ROOT, "collaboration", "requests")

VALID_ROLES = ("backend", "frontend", "qa", "security", "designer", "devops", "media", "scout", "director")

# A RUNNING command whose worker process died, or that exceeded this lease, is reclaimed.
COMMAND_LEASE_SECONDS = int(os.environ.get("AJANS_COMMAND_LEASE_SECONDS", "3600"))
MAX_COMMAND_ATTEMPTS = int(os.environ.get("AJANS_MAX_COMMAND_ATTEMPTS", "3"))


def utc_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_iso(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False


def atomic_write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


EFFORTS = ("light", "standard", "heavy")


def dispatch_command(to_role, instruction, task_id="", model="", from_role="lead", effort=""):
    to_role = to_role.strip().lower()
    if to_role not in VALID_ROLES:
        raise ValueError(f"Invalid target role '{to_role}'. Must be one of: {VALID_ROLES}")

    role_dir = os.path.join(COMMANDS_DIR, to_role)
    os.makedirs(role_dir, exist_ok=True)
    os.makedirs(REQUESTS_DIR, exist_ok=True)

    ts_slug = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:19]
    cmd_id = f"CMD_{ts_slug}_{to_role}"
    cmd_path = os.path.join(role_dir, f"{cmd_id}.json")
    req_filename = f"REQ_{ts_slug[:15]}_{from_role}_to_{to_role}.md"
    req_path = os.path.join(REQUESTS_DIR, req_filename)

    title = f"{task_id}: {instruction[:50]}" if task_id else instruction[:60]
    payload = {
        "id": cmd_id,
        "from": from_role,
        "to": to_role,
        "task_id": task_id,
        "model": model.strip() if model else "",
        # Manager's call on how strong a model the task needs (account_pool.spread_candidates).
        "effort": effort if effort in EFFORTS else "",
        "instruction": instruction.strip(),
        "request_file": req_filename,
        "status": "PENDING",
        "createdAt": utc_iso(),
    }
    atomic_write_json(cmd_path, payload)

    # Mirror into collaboration/requests/ so 2D Pixel Office Mesh Feed displays it live!
    req_md = f"""# REQUEST: {title}
- **From:** {from_role.upper()}
- **To:** {to_role.upper()}
- **Command-ID:** {cmd_id}
- **Timestamp:** {utc_iso()}
- **Status:** PENDING

## Dispatched Instruction
{instruction.strip()}

---
## Response
(Awaiting execution from {to_role.upper()})
"""
    with open(req_path, "w", encoding="utf-8") as rf:
        rf.write(req_md)

    return payload


def archive_completed_commands(role=None):
    """Move finished DONE/ERROR command JSONs into an archive/ subfolder so role_dir stays clean and O(1) to scan."""
    roles = [role.lower()] if role else list(VALID_ROLES)
    moved = 0
    for r in roles:
        role_dir = os.path.join(COMMANDS_DIR, r)
        if not os.path.exists(role_dir):
            continue
        arch_dir = os.path.join(role_dir, "archive")
        for fname in os.listdir(role_dir):
            if not fname.endswith(".json"):
                continue
            fpath = os.path.join(role_dir, fname)
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("status") in ("DONE", "ERROR", "CANCELLED"):
                    os.makedirs(arch_dir, exist_ok=True)
                    os.replace(fpath, os.path.join(arch_dir, fname))
                    moved += 1
            except Exception:
                pass
    return moved


def has_pending_command(role):
    """Check strictly whether at least one PENDING command exists for `role` (ignores DONE/ERROR files)."""
    role_dir = os.path.join(COMMANDS_DIR, role.lower())
    if not os.path.exists(role_dir):
        return False
    for fname in os.listdir(role_dir):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(role_dir, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("status") == "PENDING" and data.get("notBefore", 0) <= time.time():
                return True
        except Exception:
            pass
    return False


def has_unread_reports():
    """Return True if at least one unread worker report awaits Leader Leo."""
    if not os.path.exists(REPORTS_DIR):
        return False
    for fname in os.listdir(REPORTS_DIR):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(REPORTS_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not data.get("read_by_lead"):
                return True
        except Exception:
            pass
    return False


def pop_next_pending_command(role):
    """Fetch the oldest PENDING command for a worker role and mark it RUNNING.
    Several workers of one role may poll the same queue, so the claim runs under a file lock."""
    role_dir = os.path.join(COMMANDS_DIR, role.lower())
    if not os.path.exists(role_dir):
        return None
    import fcntl
    with open(os.path.join(role_dir, ".claim.lock"), "a") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            return _pop_next_pending_locked(role_dir)
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _pop_next_pending_locked(role_dir):
    for fname in sorted(os.listdir(role_dir)):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(role_dir, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("status") == "PENDING":
                if data.get("notBefore", 0) > time.time():
                    continue
                data["status"] = "RUNNING"
                data["startedAt"] = utc_iso()
                data["workerPid"] = os.getpid()
                data["attempts"] = int(data.get("attempts", 0)) + 1
                atomic_write_json(fpath, data)
                return data
            elif data.get("status") in ("DONE", "ERROR", "CANCELLED"):
                arch_dir = os.path.join(role_dir, "archive")
                os.makedirs(arch_dir, exist_ok=True)
                os.replace(fpath, os.path.join(arch_dir, fname))
        except Exception:
            pass
    return None


def complete_command(cmd_data, summary, status="DONE"):
    """Mark a dispatched command finished, resolve its Mesh Feed card, and file a report for the Manager."""
    role = cmd_data.get("to", "worker").lower()
    cmd_id = cmd_data.get("id", f"CMD_{int(time.time())}")
    role_dir = os.path.join(COMMANDS_DIR, role)
    cmd_path = os.path.join(role_dir, f"{cmd_id}.json")

    cmd_data["status"] = status
    cmd_data["completedAt"] = utc_iso()
    cmd_data["summary"] = str(summary)[:4000]
    if os.path.exists(role_dir):
        arch_dir = os.path.join(role_dir, "archive")
        os.makedirs(arch_dir, exist_ok=True)
        atomic_write_json(os.path.join(arch_dir, f"{cmd_id}.json"), cmd_data)
        if os.path.exists(cmd_path):
            try:
                os.remove(cmd_path)
            except Exception:
                pass

    # Resolve Mesh Feed card
    req_file = cmd_data.get("request_file")
    if req_file:
        req_path = os.path.join(REQUESTS_DIR, req_file)
        if os.path.exists(req_path):
            try:
                with open(req_path, "r", encoding="utf-8") as rf:
                    content = rf.read()
                content = content.replace("**Status:** PENDING", "**Status:** RESOLVED")
                placeholder = f"(Awaiting execution from {role.upper()})"
                short_rep = str(summary)[:1500]
                if placeholder in content:
                    content = content.replace(placeholder, short_rep)
                else:
                    content += f"\n\n## Response ({role.upper()})\n{short_rep}\n"
                with open(req_path, "w", encoding="utf-8") as rf:
                    rf.write(content)
            except Exception:
                pass

    # Write unread report for Manager (Leo)
    os.makedirs(REPORTS_DIR, exist_ok=True)
    rep_path = os.path.join(REPORTS_DIR, f"REP_{cmd_id}.json")
    atomic_write_json(rep_path, {
        "command_id": cmd_id,
        "from_role": role,
        "task_id": cmd_data.get("task_id", ""),
        "status": status,
        "instruction": cmd_data.get("instruction", ""),
        "summary": str(summary)[:3000],
        "read_by_lead": False,
        "completedAt": utc_iso(),
    })


def requeue_command(cmd_data, not_before=0.0, note=""):
    """Put a RUNNING command back to PENDING (e.g. every account is on quota cooldown)."""
    role = cmd_data.get("to", "worker").lower()
    cmd_path = os.path.join(COMMANDS_DIR, role, f"{cmd_data.get('id')}.json")
    cmd_data["status"] = "PENDING"
    cmd_data["notBefore"] = float(not_before or 0)
    cmd_data.pop("workerPid", None)
    if note:
        cmd_data.setdefault("history", []).append({"at": utc_iso(), "note": note[:300]})
    atomic_write_json(cmd_path, cmd_data)
    return cmd_data


def recover_stale_commands(role=None, lease_seconds=None, is_task_done=None):
    """
    Reclaim RUNNING commands orphaned by a crashed/restarted worker or stuck past the lease.
    Commands under the retry budget go back to PENDING; the rest are closed as ERROR with a
    report so Leader Leo is never left waiting forever on a ghost task.
    Returns a list of (command_id, action) tuples.
    """
    lease = COMMAND_LEASE_SECONDS if lease_seconds is None else lease_seconds
    roles = [role.lower()] if role else list(VALID_ROLES)
    actions = []
    now = time.time()
    for r in roles:
        role_dir = os.path.join(COMMANDS_DIR, r)
        if not os.path.exists(role_dir):
            continue
        for fname in sorted(os.listdir(role_dir)):
            if not fname.endswith(".json"):
                continue
            fpath = os.path.join(role_dir, fname)
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue
            if data.get("status") != "RUNNING":
                continue
            pid = data.get("workerPid")
            owner_dead = (not pid) or (not _pid_alive(pid))
            expired = (now - _parse_iso(data.get("startedAt"))) > lease
            if not owner_dead and not expired:
                continue
            why = "worker process gone" if owner_dead else f"lease of {lease}s expired"
            if is_task_done and data.get("task_id") and is_task_done(data["task_id"]):
                # Work already landed (board shows [x]); never replay a finished task.
                complete_command(data, f"Already completed on the board before reclaim ({why}).", status="DONE")
                actions.append((data.get("id"), "already-done"))
                continue
            if int(data.get("attempts", 1)) < MAX_COMMAND_ATTEMPTS:
                requeue_command(data, note=f"Reclaimed: {why}")
                actions.append((data.get("id"), "requeued"))
            else:
                complete_command(data, f"Abandoned after {data.get('attempts')} attempts ({why}). Re-dispatch a smaller task.", status="ERROR")
                actions.append((data.get("id"), "failed"))
    return actions


def consume_unread_reports():
    """Return all unread worker completion reports for Manager (Leo) and mark them read."""
    if not os.path.exists(REPORTS_DIR):
        return []
    reports = []
    for fname in sorted(os.listdir(REPORTS_DIR)):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(REPORTS_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not data.get("read_by_lead"):
                data["read_by_lead"] = True
                atomic_write_json(fpath, data)
                reports.append(data)
        except Exception:
            pass
    return reports


def get_active_commands_summary():
    """Return counts and details of PENDING or RUNNING worker commands."""
    active = []
    if not os.path.exists(COMMANDS_DIR):
        return active
    for role in VALID_ROLES:
        role_dir = os.path.join(COMMANDS_DIR, role)
        if not os.path.exists(role_dir):
            continue
        for fname in sorted(os.listdir(role_dir)):
            if not fname.endswith(".json"):
                continue
            try:
                with open(os.path.join(role_dir, fname), "r", encoding="utf-8") as f:
                    d = json.load(f)
                if d.get("status") in ("PENDING", "RUNNING"):
                    active.append({
                        "id": d.get("id"),
                        "to": role,
                        "task_id": d.get("task_id", ""),
                        "status": d.get("status"),
                        "instruction": d.get("instruction", "")[:80],
                    })
            except Exception:
                pass
    return active


def main():
    parser = argparse.ArgumentParser(description="AJANS Manager-Worker Command Controller")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_disp = sub.add_parser("dispatch", help="Dispatch a command from Manager (Leo) to an agy worker")
    p_disp.add_argument("--to", required=True, choices=list(VALID_ROLES), help="Target worker role")
    p_disp.add_argument("--instruction", required=True, help="Detailed task instructions for the worker")
    p_disp.add_argument("--task-id", default="", help="Optional board task ID (e.g. BE-01, FE-01, QA-01)")
    p_disp.add_argument("--model", default="", help="Optional agy model override (e.g. gemini-3.8-flash-high)")
    p_disp.add_argument("--effort", default="", choices=["", "light", "standard", "heavy"],
                        help="light: small/mechanical task, cheapest capable model; standard: normal work spread over all accounts; heavy: hard work, best model first")

    sub.add_parser("status", help="Show active pending/running worker commands")
    p_rec = sub.add_parser("recover", help="Reclaim orphaned RUNNING commands")
    p_rec.add_argument("--lease", type=int, default=None, help="Lease seconds (default AJANS_COMMAND_LEASE_SECONDS)")

    args = parser.parse_args()
    if args.cmd == "dispatch":
        res = dispatch_command(args.to, args.instruction, task_id=args.task_id, model=args.model, effort=args.effort)
        print(f"✅ Dispatched command {res['id']} to {args.to.upper()} (Task: {args.task_id or 'N/A'})")
    elif args.cmd == "status":
        active = get_active_commands_summary()
        print(json.dumps({"active_commands": active, "count": len(active)}, indent=2, ensure_ascii=False))
    elif args.cmd == "recover":
        acts = recover_stale_commands(lease_seconds=args.lease)
        print(json.dumps({"recovered": acts}, indent=2))


if __name__ == "__main__":
    main()
