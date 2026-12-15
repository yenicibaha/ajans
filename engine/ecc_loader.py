#!/usr/bin/env python3
"""
AJANS Base Harness Loader — Powered by affaan-m/ECC (Everything Claude Code)
Maps AJANS Leader-Orchestrator & Specialist Squad roles directly onto canonical
ECC agents (.agents/agents/*.md), common engineering rules (.agents/rules/common/*.md),
skills (.agents/skills/), and workflows (.agents/workflows/).
"""

import os

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ECC_DIR = os.path.join(PROJECT_ROOT, ".agents")

ECC_ROLE_BINDINGS = {
    "lead": {
        "ecc_agents": ["chief-of-staff.md", "architect.md", "planner.md"],
        "ecc_rules": ["agents.md", "development-workflow.md", "git-workflow.md"],
        "title": "Leader Orchestrator & Principal Architect",
    },
    "designer": {
        "ecc_agents": ["a11y-architect.md", "code-simplifier.md"],
        "ecc_rules": ["coding-style.md", "patterns.md"],
        "title": "UI/UX & Design System Architect",
    },
    "security": {
        "ecc_agents": ["security-reviewer.md", "silent-failure-hunter.md"],
        "ecc_rules": ["security.md", "code-review.md"],
        "title": "AppSec & Security Compliance Officer",
    },
    "backend": {
        "ecc_agents": ["code-architect.md", "database-reviewer.md"],
        "ecc_rules": ["coding-style.md", "patterns.md", "performance.md"],
        "title": "Backend & Persistence Engineer",
    },
    "frontend": {
        "ecc_agents": ["typescript-reviewer.md", "react-reviewer.md"],
        "ecc_rules": ["coding-style.md", "patterns.md", "performance.md"],
        "title": "Frontend & Interactive UI Engineer",
    },
    "qa": {
        "ecc_agents": ["e2e-runner.md", "tdd-guide.md", "pr-test-analyzer.md"],
        "ecc_rules": ["testing.md", "code-review.md"],
        "title": "QA Automation & Verification Engineer",
    },
    "devops": {
        "ecc_agents": ["build-error-resolver.md", "commit-reviewer.md", "harness-optimizer.md"],
        "ecc_rules": ["git-workflow.md", "hooks.md", "performance.md"],
        "title": "DevOps, CI/CD & Release Reliability Engineer",
    },
    "media": {
        "ecc_agents": ["marketing-agent.md", "seo-specialist.md"],
        "ecc_rules": ["patterns.md", "security.md"],
        "title": "Marketing Team Lead: campaign planning, slogan posters & video scripts (Nova)",
    },
    "scout": {
        "ecc_agents": ["content-scout.md", "marketing-agent.md", "e2e-runner.md"],
        "ecc_rules": ["patterns.md", "security.md"],
        "title": "Content Scout: real-app screenshots to idea sets & pixel posters (Iris)",
    },
    "director": {
        "ecc_agents": ["video-director.md", "marketing-agent.md"],
        "ecc_rules": ["patterns.md", "security.md"],
        "title": "Video Director: operator-approved scripts to Remotion videos on Claude (Kai)",
    },
}


def _extract_compact_excerpt(filepath, max_chars=750):
    if not os.path.exists(filepath):
        return ""
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            raw = f.read()
        # Strip YAML frontmatter if present for token efficiency
        if raw.startswith("---"):
            parts = raw.split("---", 2)
            if len(parts) == 3:
                raw = parts[2]
        cleaned = "\n".join(ln for ln in raw.splitlines() if ln.strip())
        return cleaned[:max_chars]
    except Exception:
        return ""


def load_ecc_role_harness(role):
    """Build a compact, token-efficient ECC base harness prompt block for the given role."""
    role = (role or "lead").lower()
    binding = ECC_ROLE_BINDINGS.get(role, ECC_ROLE_BINDINGS["lead"])
    sections = [
        f"BASE SYSTEM: github.com/affaan-m/ECC (Everything Claude Code Harness)",
        f"BOUND ECC PERSONA: {binding['title']} ({', '.join(binding['ecc_agents'])})",
    ]

    agents_dir = os.path.join(ECC_DIR, "agents")
    rules_dir = os.path.join(ECC_DIR, "rules", "common")

    primary_agent = binding["ecc_agents"][0]
    agent_excerpt = _extract_compact_excerpt(os.path.join(agents_dir, primary_agent), max_chars=700)
    if agent_excerpt:
        sections.append(f"[ECC Agent Spec — {primary_agent}]\n{agent_excerpt}")

    for rule_name in binding["ecc_rules"][:2]:
        rule_excerpt = _extract_compact_excerpt(os.path.join(rules_dir, rule_name), max_chars=450)
        if rule_excerpt:
            sections.append(f"[ECC Rule — {rule_name}]\n{rule_excerpt}")

    return "\n\n".join(sections)


def get_ecc_manifest():
    """Return installed ECC base system statistics for Dashboard & diagnostics."""
    def count_entries(sub):
        p = os.path.join(ECC_DIR, sub)
        if not os.path.exists(p):
            return 0
        try:
            return len([x for x in os.listdir(p) if not x.startswith(".")])
        except Exception:
            return 0

    return {
        "baseRepo": "github.com/affaan-m/ECC",
        "installed": os.path.exists(ECC_DIR),
        "agentsCount": count_entries("agents"),
        "skillsCount": count_entries("skills"),
        "rulesCount": count_entries("rules"),
        "workflowsCount": count_entries("workflows"),
        "commandsCount": count_entries("commands"),
        "bindings": {k: v["ecc_agents"] for k, v in ECC_ROLE_BINDINGS.items()},
    }
