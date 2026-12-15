#!/usr/bin/env bash
# setup_and_run.sh - AJANS Universal Autonomous Multi-Agent Squad Bootstrapper
# Works on macOS, Linux, and Windows WSL2 with Claude, Gemini, OpenAI, DeepSeek, OpenRouter, Grok, Groq, or Ollama.

set -e

export PATH="/opt/homebrew/bin:$HOME/.local/bin:$PATH"

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=========================================================="
echo "🕹️  AJANS: Universal Autonomous Multi-Agent Squad"
echo "=========================================================="

cd "$PROJECT_DIR"

# 1. Ensure workspace collaboration & spec directories exist
mkdir -p "$PROJECT_DIR"/specs
mkdir -p "$PROJECT_DIR"/collaboration/{requests,decisions,alerts,metrics,memory,inbox,reviews}
mkdir -p "$PROJECT_DIR"/backend "$PROJECT_DIR"/frontend

# 2. Initialize git repository if cloned as zip without .git
if [ ! -d ".git" ]; then
    echo "📦 Git deposu ilklendiriliyor (main)..."
    git init -b main
    git config user.name "AJANS Orchestrator" 2>/dev/null || true
    git config user.email "orchestrator@local" 2>/dev/null || true
fi

# 3. Optional Git Worktrees (enable with --worktrees for parallel branch isolation)
if [[ "$*" == *"--worktrees"* ]]; then
    BACKEND_DIR="$PROJECT_DIR/../ajans-backend"
    FRONTEND_DIR="$PROJECT_DIR/../ajans-frontend"
    [ ! -d "$BACKEND_DIR" ] && (git worktree add "$BACKEND_DIR" -b feat/backend 2>/dev/null || git worktree add "$BACKEND_DIR" feat/backend 2>/dev/null || true)
    [ ! -d "$FRONTEND_DIR" ] && (git worktree add "$FRONTEND_DIR" -b feat/frontend 2>/dev/null || git worktree add "$FRONTEND_DIR" feat/frontend 2>/dev/null || true)
fi

# 4. Start the Multi-AI Autonomous Engine
exec "$PROJECT_DIR/engine/start_engine.sh" "$@"
