#!/usr/bin/env bash
# run_dashboard.sh - AJANS 2D Pixel Office Dashboard Launcher
# Runs the lightweight Node.js server and launches the local web app on macOS.

set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT=3333

echo "🕹️ AJANS: 2D Pixel Office Cockpit Başlatılıyor..."

# 1. Eski dashboard sunucusu varsa sonlandır (tmux + LISTEN PID)
tmux kill-session -t "ajans-dashboard" 2>/dev/null || true
PIDS=$(lsof -tiTCP:$PORT -sTCP:LISTEN 2>/dev/null || true)
if [ -n "$PIDS" ]; then
    echo "Durdurulan eski dashboard PID: $PIDS"
    # shellcheck disable=SC2086
    kill -9 $PIDS 2>/dev/null || true
    sleep 0.3
fi

# 2. Node.js Dashboard Sunucusunu Kalıcı Tmux Daemon Olarak Başlat
cd "$PROJECT_DIR"
if command -v tmux >/dev/null 2>&1; then
    tmux new-session -d -s "ajans-dashboard" -c "$PROJECT_DIR" 'while true; do node dashboard/server.js >> dashboard.log 2>&1; echo "[$(date)] dashboard exited with $?, restarting" >> dashboard.log; sleep 2; done'
    sleep 0.5
    SERVER_PID=$(lsof -tiTCP:$PORT -sTCP:LISTEN 2>/dev/null | head -n 1 || echo "tmux")
else
    nohup node dashboard/server.js > dashboard.log 2>&1 &
    SERVER_PID=$!
fi
echo "✅ Dashboard sunucusu başlatıldı (PID: $SERVER_PID, Port: $PORT)"

# 3. Kısa bir bekleme ve macOS Tarayıcısında Açma
sleep 1
if command -v open >/dev/null 2>&1; then
    open "http://localhost:$PORT"
    echo "🚀 Tarayıcıda açıldı: http://localhost:$PORT"
else
    echo "Tarayıcınızdan açınız: http://localhost:$PORT"
fi
