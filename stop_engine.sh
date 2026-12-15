#!/usr/bin/env bash
# stop_engine.sh - AJANS Graceful Stop
# Ajanları durdurur. Checkpoint'ler otomatik kaydedildiğinden
# ./setup_and_run.sh ile tam kaldıkları yerden devam edebilirler.

set -e
export PATH="/opt/homebrew/bin:$HOME/.local/bin:$PATH"

SESSION_NAME="ajans-engine"
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=========================================================="
echo "🛑 AJANS: Otonom Ekip Durduruluyor..."
echo "=========================================================="

# Dashboard sunucusunu durdur
PORT=3333
tmux kill-session -t "ajans-dashboard" 2>/dev/null || true
PIDS=$(lsof -tiTCP:$PORT -sTCP:LISTEN 2>/dev/null || true)
if [ -n "$PIDS" ]; then
    echo "🕹️  Dashboard sunucusu durduruluyor (PID: $PIDS)..."
    # shellcheck disable=SC2086
    kill -9 $PIDS 2>/dev/null || true
fi

# Tmux oturumunu ve olası arka plan Python işçilerini temiz şekilde sonlandır
if tmux has-session -t "$SESSION_NAME" 2>/dev/null; then
    echo "📡 Tmux oturumu '$SESSION_NAME' kapatılıyor..."
    tmux kill-session -t "$SESSION_NAME" 2>/dev/null || true
    echo "✅ Tmux oturumu kapatıldı."
else
    echo "ℹ️  Aktif tmux oturumu bulunamadı."
fi
pkill -f "worker.py --role" 2>/dev/null || true
# Force-stop any worker that ignored the polite signal so no duplicate survives a restart.
sleep 3
pkill -9 -f "worker.py --role" 2>/dev/null || true
for role in lead designer security backend frontend qa devops media scout director; do
    if pgrep -f "worker.py --role $role( |$)" >/dev/null 2>&1; then
        echo "   ⚠️  $role: worker is still running"
    fi
done

# Checkpoint durumunu kontrol et
CHECKPOINT_DIR="$PROJECT_DIR/collaboration/metrics"
echo ""
echo "📦 Checkpoint Durumu:"
for role in lead backend frontend qa; do
    checkpoint="$CHECKPOINT_DIR/${role}_checkpoint.json"
    if [ -f "$checkpoint" ]; then
        saved_at=$(python3 -c "import json; d=json.load(open('$checkpoint')); print(d.get('savedAt','?'))" 2>/dev/null || echo "?")
        turns=$(python3 -c "import json; d=json.load(open('$checkpoint')); print(len(d.get('history',[])))" 2>/dev/null || echo "?")
        echo "   ✅ $role: checkpoint mevcut ($turns turn, kaydedildi: $saved_at)"
    else
        echo "   ⚠️  $role: checkpoint yok (ilk kez çalışacak)"
    fi
done

echo ""
echo "=========================================================="
echo "✅ Tüm ajanlar durduruldu."
echo "   Devam etmek için: cd $PROJECT_DIR && ./setup_and_run.sh"
echo "   Ajanlar kaldıkları yerden devam edecek."
echo "=========================================================="
