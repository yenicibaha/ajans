#!/usr/bin/env python3
"""
AJANS Dynamic Project / Workspace Selector Engine (workspace_cfg.py)
Allows operators to point the entire 8-agent AJANS Studio at ANY local project folder
on their Mac (e.g. `~/my-app`, a Flutter iOS/Android + Node/Prisma app) via:
  - Native macOS Finder Folder Picker dialog (`osascript`)
  - 1-Click Discovered Projects Switcher in Desktop & iPhone Remote UI
  - Direct directory path input
Keeps AJANS internal metrics/commands cleanly inside `STUDIO_ROOT/collaboration/` so external
repositories are NEVER polluted with studio runtime files.
"""

import os
import re
import sys
import json
import glob
import subprocess
from datetime import datetime, timezone

STUDIO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
METRICS_DIR = os.path.join(STUDIO_ROOT, "collaboration", "metrics")
ACTIVE_WS_FILE = os.path.join(METRICS_DIR, "active_workspace.json")
WORKSPACES_STATE_DIR = os.path.join(STUDIO_ROOT, "collaboration", "workspaces")


def utc_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _slugify_path(abs_path):
    base = os.path.basename(abs_path.rstrip("/")) or "project"
    clean = re.sub(r"[^a-zA-Z0-9_-]+", "_", base).strip("_").lower()
    return clean or "project"


def detect_workspace_stack(ws_path):
    """Inspect a project folder to detect Flutter/Dart, iOS, Backend, and Web stacks."""
    ws_path = os.path.abspath(ws_path)
    fe_dir = os.path.join(ws_path, "frontend")

    flutter_dir = None
    if os.path.exists(os.path.join(ws_path, "pubspec.yaml")):
        flutter_dir = ws_path
    elif os.path.exists(os.path.join(fe_dir, "pubspec.yaml")):
        flutter_dir = fe_dir

    has_ios = bool(
        glob.glob(os.path.join(ws_path, "ios", "*.xcodeproj"))
        + glob.glob(os.path.join(fe_dir, "ios", "*.xcodeproj"))
    )
    dart_files = []
    if flutter_dir and os.path.isdir(os.path.join(flutter_dir, "lib")):
        for root, _dirs, files in os.walk(os.path.join(flutter_dir, "lib")):
            for f in files:
                if f.endswith(".dart"):
                    dart_files.append(os.path.relpath(os.path.join(root, f), ws_path))

    has_prisma = os.path.isdir(os.path.join(ws_path, "backend", "prisma")) or os.path.isdir(os.path.join(ws_path, "prisma"))
    has_backend = os.path.isdir(os.path.join(ws_path, "backend"))
    has_website = os.path.isdir(os.path.join(ws_path, "website"))
    has_git = os.path.isdir(os.path.join(ws_path, ".git"))

    parts = []
    primary_kind = "web"
    if flutter_dir:
        primary_kind = "flutter"
        parts.append("Flutter (Dart / iOS)" if has_ios else "Flutter (Dart)")
    if has_backend:
        parts.append("TypeScript/Prisma Backend" if has_prisma else "Backend API")
    if has_website:
        parts.append("Vite Website")
    if not parts:
        if glob.glob(os.path.join(fe_dir, "*.html")) or glob.glob(os.path.join(ws_path, "*.html")):
            parts.append("Web HTML/JS App")
        elif os.path.exists(os.path.join(ws_path, "package.json")):
            parts.append("Node/JS Project")
        else:
            parts.append("Software Workspace")

    return {
        "primaryKind": primary_kind,
        "stackLabel": " + ".join(parts),
        "isFlutter": bool(flutter_dir),
        "flutterDir": flutter_dir,
        "flutterRelDir": os.path.relpath(flutter_dir, ws_path) if flutter_dir else None,
        "dartFilesCount": len(dart_files),
        "sampleDartFiles": sorted(dart_files)[:18],
        "hasIos": has_ios,
        "hasBackend": has_backend,
        "hasWebsite": has_website,
        "hasGit": has_git,
    }


def _ensure_workspace_state_files(ws_path, ws_name, stack_info):
    """Ensure clean isolated board.md & PRD.md exist for external workspaces without polluting them."""
    if os.path.abspath(ws_path) == STUDIO_ROOT:
        return (
            os.path.join(STUDIO_ROOT, "collaboration", "board.md"),
            os.path.join(STUDIO_ROOT, "specs", "PRD.md"),
        )

    # If the external workspace already has its own collaboration/board.md, respect it; otherwise isolate under STUDIO_ROOT
    ext_board = os.path.join(ws_path, "collaboration", "board.md")
    ext_prd = os.path.join(ws_path, "specs", "PRD.md")
    slug = _slugify_path(ws_path)
    iso_dir = os.path.join(WORKSPACES_STATE_DIR, slug)
    os.makedirs(iso_dir, exist_ok=True)

    board_path = ext_board if os.path.exists(ext_board) else os.path.join(iso_dir, "board.md")
    prd_path = ext_prd if os.path.exists(ext_prd) else os.path.join(iso_dir, "PRD.md")

    if not os.path.exists(board_path):
        with open(board_path, "w", encoding="utf-8") as bf:
            bf.write(
                f"# 📋 AJANS Autonomous Kanban Board — {ws_name}\n\n"
                f"- **Target Workspace:** `{ws_path}`\n"
                f"- **Detected Stack:** {stack_info['stackLabel']}\n\n"
                f"## Active Tasks\n"
                f"- [x] INIT-01: Connected AJANS 8-Agent Studio to `{ws_path}` ({stack_info['stackLabel']})\n"
            )
    if not os.path.exists(prd_path):
        with open(prd_path, "w", encoding="utf-8") as pf:
            pf.write(
                f"# Product Requirements Document — {ws_name}\n\n"
                f"- **Project Name:** {ws_name}\n"
                f"- **Workspace Path:** `{ws_path}`\n"
                f"- **Tech Stack:** {stack_info['stackLabel']}\n"
                f"- **Goal:** Execute Human Operator directives directly on `{ws_path}` native source files.\n"
            )
    return board_path, prd_path


def get_active_workspace(override_root=None):
    """Return full metadata for the currently selected target project workspace."""
    if override_root and os.path.abspath(override_root) != STUDIO_ROOT:
        p = os.path.abspath(override_root)
        st = detect_workspace_stack(p)
        b_path, p_path = _ensure_workspace_state_files(p, os.path.basename(p), st)
        return {"path": p, "name": os.path.basename(p), "isExternal": True, "boardPath": b_path, "prdPath": p_path, **st}

    ws_path = STUDIO_ROOT
    if os.path.exists(ACTIVE_WS_FILE):
        try:
            with open(ACTIVE_WS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            cand = os.path.abspath(os.path.expanduser(saved.get("path", "")))
            if cand and os.path.isdir(cand):
                ws_path = cand
        except Exception:
            pass

    ws_name = os.path.basename(ws_path.rstrip("/")) or "project"
    stack = detect_workspace_stack(ws_path)
    board_path, prd_path = _ensure_workspace_state_files(ws_path, ws_name, stack)
    return {
        "path": ws_path,
        "name": ws_name,
        "slug": _slugify_path(ws_path),
        "isExternal": ws_path != STUDIO_ROOT,
        "studioRoot": STUDIO_ROOT,
        "boardPath": board_path,
        "prdPath": prd_path,
        **stack,
    }


def get_active_workspace_path(override_root=None):
    return get_active_workspace(override_root)["path"]


def set_active_workspace(target_path):
    """Switch the active target project workspace, reset stale agent conversation IDs, and rebuild Graphify."""
    if not target_path or not str(target_path).strip():
        return {"ok": False, "error": "Empty folder path."}
    resolved = os.path.abspath(os.path.expanduser(str(target_path).strip()))
    if not os.path.isdir(resolved):
        return {"ok": False, "error": f"Directory does not exist: {resolved}"}

    os.makedirs(METRICS_DIR, exist_ok=True)
    ws_name = os.path.basename(resolved.rstrip("/")) or "project"
    stack = detect_workspace_stack(resolved)
    board_path, prd_path = _ensure_workspace_state_files(resolved, ws_name, stack)

    payload = {
        "path": resolved,
        "name": ws_name,
        "stackLabel": stack["stackLabel"],
        "isFlutter": stack["isFlutter"],
        "updatedAt": utc_iso(),
    }
    with open(ACTIVE_WS_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)

    # Clear old AGY conversation checkpoints so all 8 agents start fresh on the new project!
    for ck in glob.glob(os.path.join(METRICS_DIR, "*_checkpoint.json")):
        try:
            os.remove(ck)
        except Exception:
            pass

    return {
        "ok": True,
        "workspace": get_active_workspace(),
    }


def list_candidate_workspaces():
    """Discover local project folders inside user's home directory for 1-click selection."""
    home = os.path.expanduser("~")
    candidates = []
    seen = set()

    def _add(p):
        ap = os.path.abspath(p)
        if ap in seen or not os.path.isdir(ap):
            return
        seen.add(ap)
        st = detect_workspace_stack(ap)
        candidates.append({
            "path": ap,
            "name": os.path.basename(ap.rstrip("/")),
            "stackLabel": st["stackLabel"],
            "isFlutter": st["isFlutter"],
            "hasIos": st["hasIos"],
        })

    # Active workspace first.

    try:
        for entry in sorted(os.listdir(home)):
            if entry.startswith(".") or entry in ("Library", "Pictures", "Music", "Movies", "Public", "Downloads", "Desktop", "Documents", "Applications"):
                continue
            full = os.path.join(home, entry)
            if not os.path.isdir(full):
                continue
            if any(
                os.path.exists(os.path.join(full, marker))
                for marker in ("pubspec.yaml", "package.json", "frontend", "backend", ".git")
            ):
                _add(full)
    except Exception:
        pass

    _add(STUDIO_ROOT)
    return candidates[:15]


def pick_folder_macos_finder():
    """Open native macOS Finder Choose Folder dialog and switch active workspace if chosen."""
    script = 'POSIX path of (choose folder with prompt "Select Target Project Folder for AJANS Squad:")'
    try:
        res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=120)
        if res.returncode != 0:
            return {"ok": False, "cancelled": True, "error": "Folder selection cancelled."}
        chosen = res.stdout.strip()
        if chosen and os.path.isdir(chosen):
            return set_active_workspace(chosen)
        return {"ok": False, "error": "Invalid folder selected."}
    except Exception as e:
        return {"ok": False, "error": str(e)}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "status":
        print(json.dumps({"active": get_active_workspace(), "candidates": list_candidate_workspaces()}, indent=2, ensure_ascii=False))
    elif cmd == "set" and len(sys.argv) > 2:
        print(json.dumps(set_active_workspace(sys.argv[2]), indent=2, ensure_ascii=False))
    elif cmd == "browse":
        print(json.dumps(pick_folder_macos_finder(), indent=2, ensure_ascii=False))
