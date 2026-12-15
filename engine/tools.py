#!/usr/bin/env python3
"""
AJANS Autonomous Mesh Tools
Provides safe workspace-bounded file operations, command execution, and inter-agent communication.
"""

import os
import re
import subprocess
from datetime import datetime

import workspace_cfg

STUDIO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PROJECT_ROOT = os.path.abspath(os.environ.get("AJANS_WORKSPACE") or STUDIO_ROOT)


def _effective_root():
    if PROJECT_ROOT != STUDIO_ROOT:
        return PROJECT_ROOT
    return workspace_cfg.get_active_workspace_path()


def resolve_path(rel_path):
    """Resolve path safely inside active workspace (or STUDIO_ROOT) to prevent directory traversal."""
    if not rel_path:
        raise ValueError("Empty file path")
    eff_root = _effective_root()
    candidate = os.path.abspath(rel_path if os.path.isabs(rel_path) else os.path.join(eff_root, rel_path))
    allowed_parent = os.path.dirname(eff_root)
    if not (
        candidate == eff_root
        or candidate.startswith(eff_root + os.sep)
        or candidate.startswith(STUDIO_ROOT + os.sep)
        or candidate.startswith(allowed_parent + os.sep)
    ):
        raise PermissionError(f"Access denied outside workspace: {rel_path}")
    return candidate


def read_file(path):
    try:
        target = resolve_path(path)
    except Exception as e:
        return f"Path Error: {e}"

    if not os.path.exists(target):
        return f"Error: File not found: {path}"
    try:
        with open(target, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        # Cap file reading size to protect LLM context window and token budget
        if len(content) > 12000:
            return (
                content[:6000]
                + f"\n\n... [TRUNCATED: Total {len(content):,} chars; head & tail returned for token efficiency] ...\n\n"
                + content[-6000:]
            )
        return content
    except Exception as e:
        return f"Error reading file: {e}"


def write_file(path, content, role="system"):
    try:
        target = resolve_path(path)
    except Exception as e:
        return f"Path Error: {e}"

    rel = os.path.relpath(target, _effective_root())
    if role == "backend" and rel.startswith("frontend" + os.sep):
        return "Boundary Error: Backend agents are strictly prohibited from writing to frontend/ files!"
    if role == "frontend" and rel.startswith("backend" + os.sep):
        return "Boundary Error: Frontend agents are strictly prohibited from writing to backend/ files!"
    if os.path.basename(target).startswith(".env") and role != "system":
        return "Security Error: Agents cannot overwrite .env secret files!"

    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        content_str = content if isinstance(content, str) else str(content)
        with open(target, "w", encoding="utf-8") as f:
            f.write(content_str)
        return f"Success: Wrote {len(content_str)} characters to {path}"
    except Exception as e:
        return f"Error writing file: {e}"


def edit_file(path, target_text, replacement_text, role="system"):
    try:
        target = resolve_path(path)
    except Exception as e:
        return f"Path Error: {e}"

    if not os.path.exists(target):
        return f"Error: File not found: {path}"

    rel = os.path.relpath(target, _effective_root())
    if role == "backend" and rel.startswith("frontend" + os.sep):
        return "Boundary Error: Backend agents cannot edit frontend/ files!"
    if role == "frontend" and rel.startswith("backend" + os.sep):
        return "Boundary Error: Frontend agents cannot edit backend/ files!"

    try:
        with open(target, "r", encoding="utf-8") as f:
            content = f.read()
        if target_text not in content:
            return f"Error: Target text not found in {path}"
        new_content = content.replace(target_text, replacement_text)
        with open(target, "w", encoding="utf-8") as f:
            f.write(new_content)
        return f"Success: Replaced target text in {path}"
    except Exception as e:
        return f"Error editing file: {e}"


def run_command(command, timeout_seconds=45):
    if not command or not isinstance(command, str):
        return "Error: Empty command."
    forbidden = ["rm -rf /", "git reset --hard", "git push --force", "mkfs", "dd if=", "shutdown", "reboot"]
    for f in forbidden:
        if f in command:
            return f"Security Error: Command '{command}' is prohibited by safety policy."

    try:
        res = subprocess.run(
            command,
            shell=True,
            cwd=_effective_root(),
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        output = res.stdout or ""
        if res.stderr:
            output += "\nSTDERR:\n" + res.stderr
        text_out = output.strip() if output.strip() else f"(Command executed with exit code {res.returncode})"
        if len(text_out) > 6000:
            text_out = (
                text_out[:3000]
                + f"\n\n... [TRUNCATED: Total {len(text_out):,} chars; summarized for token efficiency] ...\n\n"
                + text_out[-3000:]
            )
        return text_out
    except subprocess.TimeoutExpired:
        return f"Timeout Error: Command '{command}' timed out after {timeout_seconds} seconds."
    except Exception as e:
        return f"Execution Error: {e}"


def send_message(sender_role, recipient_role, subject, body):
    requests_dir = os.path.join(PROJECT_ROOT, "collaboration", "requests")
    os.makedirs(requests_dir, exist_ok=True)

    clean_recipient = (recipient_role or "lead").strip().lower()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"REQ_{timestamp}_{sender_role}_to_{clean_recipient}.md"
    file_path = os.path.join(requests_dir, filename)

    content = f"""# REQUEST: {subject}
- **From:** {sender_role.upper()}
- **To:** {clean_recipient.upper()}
- **Timestamp:** {datetime.now().isoformat()}
- **Status:** PENDING

## Message
{body}

---
## Response
(Awaiting response from {clean_recipient.upper()})
"""
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(content)
    return f"Success: Dispatched message card to {clean_recipient.upper()} in {filename}"


def check_inbox(my_role):
    requests_dir = os.path.join(PROJECT_ROOT, "collaboration", "requests")
    if not os.path.exists(requests_dir):
        return []

    messages = []
    suffix = f"_to_{my_role.lower()}.md"
    for fname in sorted(os.listdir(requests_dir)):
        if fname.lower().endswith(suffix):
            fpath = os.path.join(requests_dir, fname)
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    content = f.read()
                if re.search(r"[-*]\s*\*\*Status:\*\*\s*PENDING", content, re.IGNORECASE) or "Status: PENDING" in content:
                    messages.append({"file": fname, "content": content})
            except Exception:
                pass
    return messages


def reply_message(filename, reply_text, my_role):
    fpath = os.path.join(PROJECT_ROOT, "collaboration", "requests", os.path.basename(filename))
    if not os.path.exists(fpath):
        return f"Error: Message file {filename} not found."
    with open(fpath, "r", encoding="utf-8") as f:
        content = f.read()

    content = re.sub(r"([*-]\s*\*\*Status:\*\*\s*)PENDING", r"\g<1>RESOLVED", content, flags=re.IGNORECASE)
    content = content.replace("Status: PENDING", "Status: RESOLVED")
    placeholder = f"(Awaiting response from {my_role.upper()})"
    if placeholder in content:
        content = content.replace(placeholder, str(reply_text))
    else:
        content += f"\n\n## Response ({my_role.upper()})\n{reply_text}\n"
    with open(fpath, "w", encoding="utf-8") as f:
        f.write(content)
    return f"Success: Replied to {filename} and marked RESOLVED"


def update_board_task(task_id, new_status, summary=""):
    """Update task status in active workspace's board.md (supports both Markdown tables and - [ ] checkboxes)."""
    ws = workspace_cfg.get_active_workspace() if PROJECT_ROOT == STUDIO_ROOT else {"boardPath": os.path.join(PROJECT_ROOT, "collaboration", "board.md")}
    board_path = ws["boardPath"]
    if not os.path.exists(board_path):
        return "Error: board.md not found"

    with open(board_path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    status_upper = (new_status or "DONE").strip().upper()
    updated = False
    new_lines = []

    for line in lines:
        if task_id and task_id in line:
            if "|" in line:
                parts = [p.strip() for p in line.split("|")]
                if len(parts) >= 5:
                    parts[4] = status_upper
                    new_lines.append(" | ".join(parts) + "\n")
                    updated = True
                    continue
            elif re.match(r"^\s*-\s*\[[ xX~]\]", line):
                mark = "x" if status_upper in ("DONE", "COMPLETED", "PASSED") else " "
                replaced = re.sub(r"^(\s*-\s*\[)[ xX~](\])", rf"\g<1>{mark}\g<2>", line, count=1)
                if f"[{status_upper}]" not in replaced and status_upper != "DONE":
                    replaced = replaced.rstrip("\n") + f" [{status_upper}]\n"
                new_lines.append(replaced)
                updated = True
                continue
        new_lines.append(line)

    if updated:
        with open(board_path, "w", encoding="utf-8") as f:
            f.writelines(new_lines)
        return f"Success: Updated {task_id} status to {status_upper}"
    return f"Task {task_id} not found in board.md"
