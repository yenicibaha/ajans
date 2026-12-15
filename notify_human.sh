#!/usr/bin/env bash
# notify_human.sh - macOS Masaüstü Bildirimi ve Sesli Uyarı
# Kullanım: ./notify_human.sh "Başlık" "Mesaj İçeriği"

TITLE="${1:-Gemini Yazılım Ekibi Bildirimi}"
MESSAGE="${2:-Kritik bir onay veya kota uyarısı var. Lütfen terminalleri kontrol edin!}"

# 1. macOS Masaüstü Banner Bildirimi
osascript -e "display notification \"$MESSAGE\" with title \"$TITLE\" sound name \"Glass\"" 2>/dev/null

# 2. Terminal Beep / Ses
afplay /System/Library/Sounds/Glass.aiff 2>/dev/null || afplay /System/Library/Sounds/Ping.aiff 2>/dev/null || tput bel

echo "[BİLDİRİM GÖNDERİLDİ]: $TITLE - $MESSAGE"
