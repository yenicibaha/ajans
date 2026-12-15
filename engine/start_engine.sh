#!/usr/bin/env bash
# start_engine.sh - AJANS Universal Multi-AI & Antigravity (agy) Autonomous Squad Engine
# Launches 4 continuous, self-driving AI workers in tmux + the 2D Pixel Office Dashboard.
# Supported Providers: agy (API-keyless!) | claude | gemini | openai | deepseek | openrouter | grok | groq | ollama

set -e

export PATH="/opt/homebrew/bin:$HOME/.local/bin:$PATH"

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SESSION_NAME="ajans-engine"

cd "$PROJECT_DIR"

# 1. Load .env cleanly if present
if [ -f "$PROJECT_DIR/.env" ]; then
    set -a
    # shellcheck disable=SC1091
    source "$PROJECT_DIR/.env" 2>/dev/null || true
    set +a
fi

# 2. Parse CLI arguments
PROVIDER="${AI_PROVIDER:-}"
CUSTOM_MODEL="${AI_MODEL:-}"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --provider)
            PROVIDER="$2"
            shift 2
            ;;
        --agy|--antigravity)
            PROVIDER="agy"
            shift
            ;;
        --claude|--anthropic)
            PROVIDER="claude"
            shift
            ;;
        --gemini)
            PROVIDER="gemini"
            shift
            ;;
        --openai|--codex|--gpt)
            PROVIDER="openai"
            shift
            ;;
        --deepseek)
            PROVIDER="deepseek"
            shift
            ;;
        --openrouter)
            PROVIDER="openrouter"
            shift
            ;;
        --grok|--xai)
            PROVIDER="grok"
            shift
            ;;
        --groq)
            PROVIDER="groq"
            shift
            ;;
        --ollama|--local)
            PROVIDER="ollama"
            shift
            ;;
        --model)
            CUSTOM_MODEL="$2"
            shift 2
            ;;
        --turbo)
            # Retired: turbo only shortened idle polling. Accepted as a no-op for old commands.
            shift
            ;;
        *)
            shift
            ;;
    esac
done

# 3. Auto-detect provider: check API keys first, then automatically use local 'agy' CLI if installed!
if [ -z "$PROVIDER" ]; then
    if [ -n "$ANTHROPIC_API_KEY" ] || [ -n "$ANTHROPIC_API_KEY_LEAD" ]; then
        PROVIDER="claude"
    elif [ -n "$GEMINI_API_KEY" ] || [ -n "$GEMINI_API_KEY_LEAD" ]; then
        PROVIDER="gemini"
    elif [ -n "$OPENAI_API_KEY" ] || [ -n "$OPENAI_API_KEY_LEAD" ]; then
        PROVIDER="openai"
    elif [ -n "$DEEPSEEK_API_KEY" ]; then
        PROVIDER="deepseek"
    elif [ -n "$OPENROUTER_API_KEY" ]; then
        PROVIDER="openrouter"
    elif [ -n "$XAI_API_KEY" ]; then
        PROVIDER="grok"
    elif [ -n "$GROQ_API_KEY" ]; then
        PROVIDER="groq"
    elif command -v agy >/dev/null 2>&1 || [ -x "$HOME/.local/bin/agy" ]; then
        PROVIDER="agy"
    elif [ -n "$OLLAMA_BASE_URL" ] || [ "$USE_OLLAMA" = "true" ]; then
        PROVIDER="ollama"
    fi
fi

# 4. Validate chosen provider
check_key() {
    case "$1" in
        agy)        command -v agy >/dev/null 2>&1 || [ -x "$HOME/.local/bin/agy" ] ;;
        claude)     [ -n "$ANTHROPIC_API_KEY" ] || [ -n "$ANTHROPIC_API_KEY_LEAD" ] ;;
        gemini)     [ -n "$GEMINI_API_KEY" ] || [ -n "$GEMINI_API_KEY_LEAD" ] ;;
        openai)     [ -n "$OPENAI_API_KEY" ] || [ -n "$OPENAI_API_KEY_LEAD" ] ;;
        deepseek)   [ -n "$DEEPSEEK_API_KEY" ] || [ -n "$DEEPSEEK_API_KEY_LEAD" ] ;;
        openrouter) [ -n "$OPENROUTER_API_KEY" ] || [ -n "$OPENROUTER_API_KEY_LEAD" ] ;;
        grok)       [ -n "$XAI_API_KEY" ] || [ -n "$XAI_API_KEY_LEAD" ] ;;
        groq)       [ -n "$GROQ_API_KEY" ] || [ -n "$GROQ_API_KEY_LEAD" ] ;;
        ollama)     return 0 ;;
        *)          return 1 ;;
    esac
}

if [ -z "$PROVIDER" ] || ! check_key "$PROVIDER"; then
    echo "=========================================================="
    echo "⚠️  AJANS: Çalıştırma Yöntemi Bulunamadı"
    echo "=========================================================="
    echo "API anahtarınız yoksa 'agy' (Antigravity CLI) veya 'Ollama' kurabilir,"
    echo "ya da '.env' dosyasına tercih ettiğiniz AI anahtarını ekleyebilirsiniz:"
    echo ""
    echo "  • AGY (API'siz):  agy login  ➔ ./setup_and_run.sh --agy"
    echo "  • Claude:         ANTHROPIC_API_KEY=... ➔ ./setup_and_run.sh --claude"
    echo "  • Gemini:         GEMINI_API_KEY=...    ➔ ./setup_and_run.sh --gemini"
    echo "  • OpenAI:         OPENAI_API_KEY=...    ➔ ./setup_and_run.sh --openai"
    echo "  • Ollama (Yerel): ./setup_and_run.sh --ollama"
    echo "=========================================================="
    exit 1
fi

echo "=========================================================="
echo "🕹️  AJANS: Otonom Çoklu-Ajan Motoru Başlatılıyor..."
if [ "$PROVIDER" = "agy" ]; then
    echo "   Mod: ⚡ ANTIGRAVITY CLI (API Anahtarsız / Abonelik Modu)"
    echo "   👑 Routing: config/accounts.json (python3 engine/account_pool.py status)"
    echo "   🫡 Squad (Maya, Vera, Brock, Faye, Quinn, Dex, Nova, Iris [Scout], Kai [Video Director]): Waiting Lounge Specialists"
else
    echo "   Sağlayıcı (Provider): $(echo "$PROVIDER" | tr '[:lower:]' '[:upper:]')"
fi
echo "=========================================================="

mkdir -p "$PROJECT_DIR/collaboration/metrics" "$PROJECT_DIR/collaboration/commands/reports"
echo '{"command": "RUN"}' > "$PROJECT_DIR/collaboration/metrics/squad_control.json"

# 5. Terminate existing session & any stray worker.py processes cleanly (checkpoints are preserved)
tmux kill-session -t "$SESSION_NAME" 2>/dev/null || true
pkill -f "engine/worker.py" 2>/dev/null || true
sleep 0.3

# 6. Create 10-pane Tmux Grid (Lead, Designer, Security, Backend, Frontend, QA, DevOps, Media, Scout, Director)
tmux new-session -d -s "$SESSION_NAME" -n "squad" -c "$PROJECT_DIR"
tmux set-environment -t "$SESSION_NAME" AJANS_TMUX_SESSION "$SESSION_NAME"
PANE_LEAD="$SESSION_NAME:0.0"
PANE_UX=$(tmux split-window -h -P -F "#{pane_id}" -t "$PANE_LEAD" -c "$PROJECT_DIR")
PANE_SEC=$(tmux split-window -h -P -F "#{pane_id}" -t "$PANE_UX" -c "$PROJECT_DIR")
PANE_BE=$(tmux split-window -v -P -F "#{pane_id}" -t "$PANE_LEAD" -c "$PROJECT_DIR")
PANE_FE=$(tmux split-window -v -P -F "#{pane_id}" -t "$PANE_UX" -c "$PROJECT_DIR")
PANE_QA=$(tmux split-window -v -P -F "#{pane_id}" -t "$PANE_SEC" -c "$PROJECT_DIR")
PANE_OPS=$(tmux split-window -v -P -F "#{pane_id}" -t "$PANE_QA" -c "$PROJECT_DIR")
PANE_MEDIA=$(tmux split-window -v -P -F "#{pane_id}" -t "$PANE_FE" -c "$PROJECT_DIR")
tmux select-layout -t "$SESSION_NAME" tiled
PANE_SCOUT=$(tmux split-window -v -P -F "#{pane_id}" -t "$PANE_MEDIA" -c "$PROJECT_DIR")
tmux select-layout -t "$SESSION_NAME" tiled
PANE_DIRECTOR=$(tmux split-window -v -P -F "#{pane_id}" -t "$PANE_BE" -c "$PROJECT_DIR")
tmux select-layout -t "$SESSION_NAME" tiled

MODEL_ARG=""
if [ -n "$CUSTOM_MODEL" ]; then
    MODEL_ARG="--model $CUSTOM_MODEL"
fi

COMMON_FLAGS="--provider $PROVIDER $MODEL_ARG"

tmux send-keys -t "$PANE_LEAD"  "clear && AJANS_TMUX_SESSION=$SESSION_NAME python3 engine/worker.py --role lead --tier high $COMMON_FLAGS" C-m
tmux send-keys -t "$PANE_UX"    "clear && AJANS_TMUX_SESSION=$SESSION_NAME python3 engine/worker.py --role designer --tier high $COMMON_FLAGS" C-m
tmux send-keys -t "$PANE_SEC"   "clear && AJANS_TMUX_SESSION=$SESSION_NAME python3 engine/worker.py --role security --tier high $COMMON_FLAGS" C-m
tmux send-keys -t "$PANE_BE"    "clear && AJANS_TMUX_SESSION=$SESSION_NAME python3 engine/worker.py --role backend --tier high $COMMON_FLAGS" C-m
tmux send-keys -t "$PANE_FE"    "clear && AJANS_TMUX_SESSION=$SESSION_NAME python3 engine/worker.py --role frontend --tier high $COMMON_FLAGS" C-m
tmux send-keys -t "$PANE_QA"    "clear && AJANS_TMUX_SESSION=$SESSION_NAME python3 engine/worker.py --role qa --tier high $COMMON_FLAGS" C-m
tmux send-keys -t "$PANE_OPS"   "clear && AJANS_TMUX_SESSION=$SESSION_NAME python3 engine/worker.py --role devops --tier medium $COMMON_FLAGS" C-m
tmux send-keys -t "$PANE_MEDIA" "clear && AJANS_TMUX_SESSION=$SESSION_NAME python3 engine/worker.py --role media --tier high $COMMON_FLAGS" C-m
tmux send-keys -t "$PANE_SCOUT" "clear && AJANS_TMUX_SESSION=$SESSION_NAME python3 engine/worker.py --role scout --tier high $COMMON_FLAGS" C-m
tmux send-keys -t "$PANE_DIRECTOR" "clear && AJANS_TMUX_SESSION=$SESSION_NAME python3 engine/worker.py --role director --tier high $COMMON_FLAGS" C-m

# Second backend and frontend workers share their role's queue (claims are file-locked) so Leo can run two tasks per role at once.
tmux new-window -d -t "$SESSION_NAME" -n "extra" -c "$PROJECT_DIR"
PANE_BE2="$SESSION_NAME:extra.0"
PANE_FE2=$(tmux split-window -h -P -F "#{pane_id}" -t "$PANE_BE2" -c "$PROJECT_DIR")
tmux send-keys -t "$PANE_BE2" "clear && AJANS_TMUX_SESSION=$SESSION_NAME python3 engine/worker.py --role backend --instance 2 --tier high $COMMON_FLAGS" C-m
tmux send-keys -t "$PANE_FE2" "clear && AJANS_TMUX_SESSION=$SESSION_NAME python3 engine/worker.py --role frontend --instance 2 --tier high $COMMON_FLAGS" C-m

# 7. Launch 2D Pixel Office Dashboard
if [ -f "$PROJECT_DIR/run_dashboard.sh" ]; then
    echo "🕹️  2D Pixel Office Dashboard başlatılıyor (http://localhost:3333)..."
    "$PROJECT_DIR/run_dashboard.sh" >/dev/null 2>&1 || true
fi

echo "=========================================================="
echo "✅ AJANS Otonom Ekibi Çalışıyor!"
echo "   • 2D Pixel Office:   http://localhost:3333"
echo "   • Canlı Terminaller: tmux attach -t $SESSION_NAME"
echo "   • Görev Kaynağı:     specs/PRD.md & collaboration/board.md"
echo "   • Durdur (Kayıtlı):  ./stop_engine.sh"
echo "=========================================================="

if [ -t 1 ] && [ "${NO_ATTACH:-0}" != "1" ]; then
    tmux attach-session -t "$SESSION_NAME" 2>/dev/null || true
fi
