#!/usr/bin/env bash
# start_mobile_remote.sh — Launch AJANS Studio + 4G/5G Cloudflare HTTPS Tunnel for Phone Control
set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

# 1. Ensure Dashboard Server is running on port 3333
if ! lsof -ti :3333 >/dev/null 2>&1; then
    nohup node dashboard/server.js > dashboard.log 2>&1 < /dev/null &
    sleep 1.2
fi

# 2. Trigger tunnel start via Dashboard API so PIN + URL sync automatically
echo "📱 Initializing AJANS Mobile Remote Control & OTA Build Server..."
curl -sS -X POST http://127.0.0.1:3333/api/mobile/tunnel -H "Content-Type: application/json" -d '{"action":"start"}' >/dev/null || true
sleep 3.5

python3 -c '
import urllib.request, json
with urllib.request.urlopen("http://127.0.0.1:3333/api/state", timeout=5) as r:
    st = json.loads(r.read().decode())
mb = st.get("mobileBridge", {})
print("==================================================================")
print("📱 AJANS PHONE CONTROL & OTA APP BUILD DELIVERY READY!")
print("==================================================================")
print(f"🔐 Security PIN       : {mb.get(\"pin\")}")
print(f"🏠 Same Wi-Fi URL     : {mb.get(\"lanPairUrl\")}")
if mb.get("tunnelPairUrl"):
    print(f"🌐 4G/5G Anywhere URL : {mb.get(\"tunnelPairUrl\")}")
else:
    print("🌐 4G/5G Tunnel       : Starting (check Desktop Dashboard -> 📱 Mobile)")
print("------------------------------------------------------------------")
print("Tip: Open http://localhost:3333 and click [📱 Mobile] to scan QR!")
print("==================================================================")
'
