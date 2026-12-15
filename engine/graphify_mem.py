#!/usr/bin/env python3
"""
AJANS Graphify Knowledge Graph & Anti-Repetition Checkpoint Engine (graphify_mem.py)
Inspired by Graphify (graphify-labs/graphify) + ECC Continuous Memory:
  1. Builds a deterministic AST/structural Knowledge Graph across code, SQL schemas,
     OpenAPI contracts, and specs — zero vector-DB bloat, zero repeated file crawling.
  2. Tracks Episodic Completed Work & State Checkpoints so agents NEVER forget what
     was already built and NEVER repeat finished tasks across cycles or restarts.
"""

import os
import re
import ast
import sys
import json
import time
import hashlib
from datetime import datetime, timezone

import workspace_cfg

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MEMORY_DIR = os.path.join(PROJECT_ROOT, "collaboration", "memory")
CHECKPOINTS_DIR = os.path.join(PROJECT_ROOT, "collaboration", "checkpoints")
GRAPH_FILE = os.path.join(MEMORY_DIR, "knowledge_graph.json")
CHECKPOINTS_FILE = os.path.join(CHECKPOINTS_DIR, "checkpoints.json")

SCAN_DIRS = ("lib", "src", "specs", "backend", "frontend", "website", "tests")
IGNORE_NAMES = {"node_modules", ".git", "__pycache__", "dist", "build", ".dart_tool", ".venv", "venv", "ios", "android", "macos", "web", "linux", "windows", ".vite"}


def utc_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _atomic_write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _parse_python_symbols(content):
    symbols, imports = [], []
    try:
        tree = ast.parse(content)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                symbols.append(f"fn:{node.name}")
            elif isinstance(node, ast.ClassDef):
                symbols.append(f"class:{node.name}")
            elif isinstance(node, ast.Import):
                for n in node.names:
                    imports.append(n.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.append(node.module.split(".")[0])
    except Exception:
        pass
    return symbols[:25], sorted(set(imports))[:15]


def _parse_js_ts_symbols(content):
    fns = re.findall(r"(?:function\s+([A-Za-z0-9_]+)|(?:const|let|var)\s+([A-Za-z0-9_]+)\s*=\s*(?:async\s*)?\()", content)
    classes = re.findall(r"class\s+([A-Za-z0-9_]+)", content)
    routes = re.findall(r"\b(?:app|router)\.(get|post|put|patch|delete)\(\s*['\"]([^'\"]+)['\"]", content, re.I)
    reqs = re.findall(r"(?:require\(\s*['\"]([^'\"]+)['\"]\s*\)|from\s+['\"]([^'\"]+)['\"])", content)

    symbols = [f"class:{c}" for c in classes]
    for a, b in fns:
        name = a or b
        if name:
            symbols.append(f"fn:{name}")
    endpoints = [f"{m.upper()} {p}" for m, p in routes]
    imports = sorted({(a or b) for a, b in reqs if (a or b)})
    return symbols[:25], endpoints[:20], imports[:15]


def _parse_dart_symbols(content):
    classes = re.findall(r"class\s+([A-Za-z0-9_]+)", content)
    imps = re.findall(r"import\s+['\"]([^'\"]+)['\"]", content)
    symbols = [f"widget:{c}" if ("Screen" in c or "Widget" in c or "Sheet" in c or "Dialog" in c) else f"class:{c}" for c in classes]
    return symbols[:25], sorted(set(imps))[:15]


def _parse_sql_tables(content):
    sql_tbls = re.findall(r"CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?\s+[`\"']?([A-Za-z0-9_]+)[`\"']?", content, re.I)
    prisma_models = re.findall(r"^\s*model\s+([A-Za-z0-9_]+)\s*\{", content, re.M)
    return sql_tbls + prisma_models


def _parse_openapi_paths(content):
    return [m.strip().rstrip(":") for m in re.findall(r"^\s{2}(/[A-Za-z0-9_/{}-]+:)", content, re.M)]


def build_knowledge_graph(project_root=PROJECT_ROOT):
    """Scan workspace deterministically and materialize a compact Knowledge Graph."""
    scan_root = workspace_cfg.get_active_workspace_path() if os.path.abspath(project_root) == PROJECT_ROOT else project_root
    storage_root = PROJECT_ROOT if os.path.abspath(project_root) == PROJECT_ROOT else project_root
    nodes = []
    edges = []

    for d in SCAN_DIRS:
        abs_d = os.path.join(scan_root, d)
        if not os.path.exists(abs_d):
            continue
        for root, dirs, files in os.walk(abs_d):
            dirs[:] = [x for x in dirs if x not in IGNORE_NAMES and not x.startswith(".")]
            for fname in sorted(files):
                if fname.startswith(".") or fname.endswith((".png", ".jpg", ".jpeg", ".webp", ".ico", ".lock", ".g.dart", ".freezed.dart")):
                    continue
                fpath = os.path.join(root, fname)
                rel = os.path.relpath(fpath, scan_root).replace("\\", "/")
                try:
                    stat = os.stat(fpath)
                    if stat.st_size > 250_000:
                        continue
                    with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                        content = f.read()
                except Exception:
                    continue

                ext = os.path.splitext(fname)[1].lower()
                node = {
                    "id": rel,
                    "domain": d,
                    "type": ext.lstrip(".") or "file",
                    "bytes": len(content),
                    "sha1": hashlib.sha1(content.encode("utf-8", errors="ignore")).hexdigest()[:10],
                    "symbols": [],
                    "endpoints": [],
                    "tables": [],
                }

                if ext == ".py":
                    syms, imps = _parse_python_symbols(content)
                    node["symbols"] = syms
                    for imp in imps:
                        edges.append({"from": rel, "to": imp, "rel": "imports"})
                elif ext in (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"):
                    syms, eps, imps = _parse_js_ts_symbols(content)
                    node["symbols"] = syms
                    node["endpoints"] = eps
                    for imp in imps:
                        edges.append({"from": rel, "to": imp, "rel": "imports"})
                    for ep in eps:
                        edges.append({"from": rel, "to": ep, "rel": "serves_endpoint"})
                elif ext == ".dart":
                    syms, imps = _parse_dart_symbols(content)
                    node["symbols"] = syms
                    for imp in imps:
                        edges.append({"from": rel, "to": imp, "rel": "imports"})
                elif ext in (".sql", ".prisma"):
                    tbls = _parse_sql_tables(content)
                    node["tables"] = tbls
                    for tb in tbls:
                        edges.append({"from": rel, "to": f"table:{tb}", "rel": "defines_table"})
                elif fname in ("openapi.yaml", "openapi.yml"):
                    paths = _parse_openapi_paths(content)
                    node["endpoints"] = paths
                    for p in paths:
                        edges.append({"from": rel, "to": p, "rel": "contracts_path"})
                elif ext == ".html":
                    titles = re.findall(r"<title>([^<]+)</title>", content, re.I)
                    scripts = re.findall(r"<script[^>]+src=['\"]([^'\"]+)['\"]", content, re.I)
                    if titles:
                        node["symbols"] = [f"page:{titles[0].strip()[:50]}"]
                    for sc in scripts:
                        edges.append({"from": rel, "to": sc, "rel": "loads_script"})

                nodes.append(node)

    graph = {
        "workspacePath": scan_root,
        "updatedAt": utc_iso(),
        "ts": int(time.time() * 1000),
        "nodeCount": len(nodes),
        "edgeCount": len(edges),
        "nodes": nodes,
        "edges": edges[:200],
    }
    _atomic_write(os.path.join(storage_root, "collaboration", "memory", "knowledge_graph.json"), graph)
    return graph


def load_checkpoint_store(project_root=PROJECT_ROOT):
    cp_path = os.path.join(project_root, "collaboration", "checkpoints", "checkpoints.json")
    if os.path.exists(cp_path):
        try:
            with open(cp_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"completedTasks": [], "checkpoints": []}


def record_completed_task(task_id, role, summary, files_touched=None, git_sha="", project_root=PROJECT_ROOT):
    """Persist completed work so Orchestrator & Workers never repeat it."""
    store = load_checkpoint_store(project_root)
    completed = store.get("completedTasks", [])
    clean_summary = " ".join(str(summary or "").split())[:260]
    entry = {
        "taskId": str(task_id or f"TASK-{int(time.time())}").strip(),
        "role": str(role).lower(),
        "summary": clean_summary,
        "files": list(files_touched or [])[:15],
        "gitSha": str(git_sha or "")[:12],
        "completedAt": utc_iso(),
    }
    # Deduplicate by taskId if updated
    completed = [c for c in completed if c.get("taskId") != entry["taskId"]]
    completed.append(entry)
    store["completedTasks"] = completed[-80:]
    _atomic_write(os.path.join(project_root, "collaboration", "checkpoints", "checkpoints.json"), store)
    return entry


def save_named_checkpoint(label, role="lead", git_sha="", notes="", project_root=PROJECT_ROOT):
    """Record a verifiable project checkpoint linking Knowledge Graph + Git SHA."""
    graph = build_knowledge_graph(project_root)
    store = load_checkpoint_store(project_root)
    cps = store.get("checkpoints", [])
    cp_id = f"CP_{len(cps) + 1:03d}"
    cp = {
        "id": cp_id,
        "label": str(label or "Milestone Checkpoint")[:90],
        "role": str(role).lower(),
        "gitSha": str(git_sha or "")[:12],
        "graphNodes": graph["nodeCount"],
        "graphEdges": graph["edgeCount"],
        "completedTasksCount": len(store.get("completedTasks", [])),
        "notes": str(notes or "")[:200],
        "createdAt": utc_iso(),
        "ts": int(time.time() * 1000),
    }
    cps.append(cp)
    store["checkpoints"] = cps[-50:]
    _atomic_write(os.path.join(project_root, "collaboration", "checkpoints", "checkpoints.json"), store)
    return cp


def build_agent_memory_digest(role="lead", project_root=PROJECT_ROOT, operator_override=False):
    """
    Generate a compact Graphify + Checkpoint context block injected into Leader & Worker prompts.
    When `operator_override=True` (direct Human Operator order), omits anti-repetition restrictions
    so Leader & Specialists freely execute, override, or re-verify whatever the operator asked for!
    """
    graph_path = os.path.join(project_root, "collaboration", "memory", "knowledge_graph.json")
    if os.path.exists(graph_path):
        try:
            with open(graph_path, "r", encoding="utf-8") as f:
                graph = json.load(f)
        except Exception:
            graph = build_knowledge_graph(project_root)
    else:
        graph = build_knowledge_graph(project_root)

    store = load_checkpoint_store(project_root)
    completed = store.get("completedTasks", [])
    checkpoints = store.get("checkpoints", [])

    header = (
        "=== GRAPHIFY CODEBASE MAP (OPERATOR OVERRIDE MODE — RE-DISPATCH & MODIFY FREELY) ==="
        if operator_override
        else "=== GRAPHIFY KNOWLEDGE GRAPH & CHECKPOINT MEMORY ==="
    )
    lines = [
        header,
        f"Graph State: {graph.get('nodeCount', 0)} nodes, {graph.get('edgeCount', 0)} edges",
    ]

    # Summarize key nodes concisely
    for n in graph.get("nodes", [])[:22]:
        extras = []
        if n.get("endpoints"):
            extras.append("endpoints=" + ",".join(n["endpoints"][:4]))
        if n.get("tables"):
            extras.append("tables=" + ",".join(n["tables"][:4]))
        if n.get("symbols"):
            extras.append("symbols=" + ",".join(n["symbols"][:4]))
        meta = f" ({'; '.join(extras)})" if extras else ""
        lines.append(f"  • {n['id']}{meta}")

    if completed:
        if operator_override:
            lines.append("\nPREVIOUS HISTORY (FOR CONTEXT ONLY — DO NOT SKIP DISPATCHING THE OPERATOR'S NEW ORDER!):")
        else:
            lines.append("\nALREADY COMPLETED TASKS (Avoid redundant background re-runs unless fixing bugs or executing a new task):")
        for c in completed[-8:]:
            sha_tag = f" [commit {c['gitSha']}]" if c.get("gitSha") else ""
            lines.append(f"  ✓ [{c['taskId']}] ({c['role'].upper()}){sha_tag}: {c['summary'][:140]}")

    if checkpoints:
        last_cp = checkpoints[-1]
        lines.append(f"\nLATEST VERIFIED CHECKPOINT: {last_cp['id']} — {last_cp['label']} (Git SHA: {last_cp.get('gitSha') or 'working-tree'})")

    return "\n".join(lines)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    if cmd == "build":
        g = build_knowledge_graph()
        print(json.dumps({"status": "ok", "nodes": g["nodeCount"], "edges": g["edgeCount"]}, indent=2))
    elif cmd == "digest":
        print(build_agent_memory_digest())
    elif cmd == "checkpoint":
        lbl = " ".join(sys.argv[2:]) if len(sys.argv) > 2 else "Manual CLI Checkpoint"
        print(json.dumps(save_named_checkpoint(lbl), indent=2))
    else:
        print(json.dumps(load_checkpoint_store(), indent=2))
