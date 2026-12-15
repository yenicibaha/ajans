#!/usr/bin/env bash
# watch_alerts.sh - Ajanların insan onayı isteklerini ve kota uyarılarını dinler
# collaboration/alerts/ dizininde PENDING_*.md oluştuğunda hemen macOS bildirimi gönderir.

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ALERTS_DIR="$PROJECT_DIR/collaboration/alerts"

mkdir -p "$ALERTS_DIR"

echo "🔔 Alarm dinleyici aktif: $ALERTS_DIR izleniyor..."

# Son kontrol edilen dosyaları takip et
while true; do
    for alert_file in "$ALERTS_DIR"/PENDING_*.md; do
        if [ -f "$alert_file" ]; then
            TITLE=$(grep -m 1 "^# " "$alert_file" | sed 's/^# //' || echo "İnsan Onayı Gerekli")
            DESC=$(grep -m 1 "^**Özet:**" "$alert_file" | sed 's/^\*\*Özet:\*\* //' || echo "Yeni bir onay veya limit uyarısı var.")
            
            "$PROJECT_DIR/notify_human.sh" "🚨 $TITLE" "$DESC"
            
            # Bildirimin tekrar tekrar çalmasını önlemek için dosyayı bildirildi olarak işaretle
            NEW_NAME="${alert_file/PENDING_/NOTIFIED_}"
            mv "$alert_file" "$NEW_NAME"
        fi
    done
    sleep 3
done
