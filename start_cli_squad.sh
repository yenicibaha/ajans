#!/usr/bin/env bash
# start_cli_squad.sh - Launch 4-Agent Tmux Squad using Interactive AI CLI Tools
# Supports: Claude Code (claude), OpenAI Codex CLI (codex), Gemini CLI (gemini),
#           OpenCode (opencode), and Google Antigravity CLI (agy).
# Ideal for developers using flat-rate Pro/Max subscriptions without API keys!

set -e
export PATH="/opt/homebrew/bin:$HOME/.local/bin:$PATH"

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SESSION_NAME="ajans-engine"
CLI_TOOL="${1:---claude}"

case "$CLI_TOOL" in
    --claude|claude)       TOOL_BIN="claude" ;;
    --codex|codex)         TOOL_BIN="codex" ;;
    --gemini|gemini)       TOOL_BIN="gemini" ;;
    --opencode|opencode)   TOOL_BIN="opencode" ;;
    --agy|agy)             TOOL_BIN="agy" ;;
    *)
        echo "Kullanım / Usage: ./start_cli_squad.sh [--claude | --codex | --gemini | --opencode | --agy]"
        exit 1
        ;;
esac

if ! command -v "$TOOL_BIN" >/dev/null 2>&1; then
    echo "❌ '$TOOL_BIN' CLI aracı sisteminizde bulunamadı (PATH içinde değil)."
    echo "   Lütfen ilgili AI aracının README kılavuzuna (docs/) göz atın."
    exit 1
fi

echo "=========================================================="
echo "🕹️  AJANS: 4 Ajan '$TOOL_BIN' CLI ile Başlatılıyor..."
echo "=========================================================="

cd "$PROJECT_DIR"
tmux kill-session -t "$SESSION_NAME" 2>/dev/null || true

tmux new-session -d -s "$SESSION_NAME" -n "squad" -c "$PROJECT_DIR"
PANE_LEAD="$SESSION_NAME:0.0"
PANE_QA=$(tmux split-window -h -P -F "#{pane_id}" -t "$PANE_LEAD" -c "$PROJECT_DIR")
PANE_BE=$(tmux split-window -v -P -F "#{pane_id}" -t "$PANE_LEAD" -c "$PROJECT_DIR")
PANE_FE=$(tmux split-window -v -P -F "#{pane_id}" -t "$PANE_QA" -c "$PROJECT_DIR")
tmux select-layout -t "$SESSION_NAME" tiled

LEAD_PROMPT="Read prompts/autonomous_rules.md and prompts/lead.md. You are Leo (TECH LEAD). Analyze specs/PRD.md, maintain specs/openapi.yaml and collaboration/board.md, and coordinate the squad."
QA_PROMPT="Read prompts/autonomous_rules.md and prompts/qa.md. You are Quinn (QA & SECURITY AUDITOR). Verify tests, security, and compliance for tasks on collaboration/board.md."
BE_PROMPT="Read prompts/autonomous_rules.md and prompts/backend.md. You are Brock (BACKEND ENGINEER). Implement BE-* tasks in backend/ strictly following specs/openapi.yaml."
FE_PROMPT="Read prompts/autonomous_rules.md and prompts/frontend.md. You are Faye (FRONTEND ENGINEER). Implement FE-* tasks in frontend/ following clean UI guidelines."

launch_in_pane() {
    local pane="$1"
    local prompt="$2"
    case "$TOOL_BIN" in
        claude)   tmux send-keys -t "$pane" "claude \"$prompt\"" C-m ;;
        codex)    tmux send-keys -t "$pane" "codex \"$prompt\"" C-m ;;
        gemini)   tmux send-keys -t "$pane" "gemini -p \"$prompt\"" C-m ;;
        opencode) tmux send-keys -t "$pane" "opencode --prompt \"$prompt\"" C-m ;;
        agy)      tmux send-keys -t "$pane" "agy -i \"$prompt\"" C-m ;;
    esac
}

launch_in_pane "$PANE_LEAD" "$LEAD_PROMPT"
launch_in_pane "$PANE_QA"   "$QA_PROMPT"
launch_in_pane "$PANE_BE"   "$BE_PROMPT"
launch_in_pane "$PANE_FE"   "$FE_PROMPT"

if [ -f "$PROJECT_DIR/run_dashboard.sh" ]; then
    "$PROJECT_DIR/run_dashboard.sh" >/dev/null 2>&1 || true
fi

echo "✅ 4 Ajan '$TOOL_BIN' ile başlatıldı! Dashboard: http://localhost:3333"
if [ -t 1 ]; then
    tmux attach-session -t "$SESSION_NAME" 2>/dev/null || true
fi
