# 🍎 AJANS — iPhone Remote Control & iOS App Build Delivery Guide

Control your entire **8-Agent AJANS Software & Firefly Video Studio** straight from your **iPhone** — over local Wi-Fi OR from anywhere over **4G/5G** — and install produced apps directly onto your iPhone.

---

## 🚀 1. Pair Your iPhone in 5 Seconds

### Option A — From Desktop Dashboard (`http://localhost:3333`)
1. Click **`📱 Mobile & Builds`** in the top header.
2. Open your **iPhone Camera** and point it at the **QR Code**:
   - **Same Wi-Fi:** Opens `http://<MAC_IP>:3333/mobile?key=...` instantly in Safari.
   - **Anywhere (4G/5G):** Click **`🌐 Start 4G/5G Tunnel`** to spin up an encrypted **Cloudflare Quick Tunnel (`https://*.trycloudflare.com/mobile?key=...`)** — zero router port-forwarding or account required!
3. In iPhone Safari, tap **Share `[↑]` ➔ Add to Home Screen** to pin **AJANS** onto your iPhone Home Screen with its native `180x180` PNG Apple Touch Icon!

### Option B — One-Command Terminal Launcher
```bash
./start_mobile_remote.sh
```

---

## 📲 2. Installing Produced Apps onto Your iPhone (4 iOS Paths)

Inside the **`📲 App Builds`** tab on your iPhone (or **`📱 Mobile & Builds`** on Mac), you have **4 iPhone-ready delivery methods**:

1. **🍎 Instant iPhone Home Screen App (iOS Safari Standalone PWA — Works Immediately with Zero Apple Developer Fee):**
   - Tap any produced app under **`🍎 Install Produced App on iPhone`** to open it in Safari.
   - AJANS automatically injects `apple-mobile-web-app-capable`, `black-translucent` notch styling, and `/apple-touch-icon.png`, plus a guided banner: **Tap Safari Share `[↑]` ➔ Add to Home Screen**!
2. **📦 Native iOS `.IPA` Builder (`🍎 Build iOS .IPA`):**
   - For Flutter iOS apps (`pubspec.yaml`), compiles `flutter build ios --release --no-codesign` and packages `Payload/Runner.app` into a real `.ipa` (`collaboration/builds/ajans_iphone_*.ipa`) ready for **AltStore, SideStore, Sideloadly, or Xcode Devices**!
3. **📱 Direct USB / Wi-Fi iPhone & Simulator Install (`xcrun devicectl` + `flutter install`):**
   - Detects your plugged-in or Xcode-paired physical iPhone (or booted iOS Simulator on Mac) and installs/launches directly.
4. **✈️ Send to iPhone via Telegram (`TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`):**
   - Pushes the live 4G/5G Safari install link + compiled `.ipa` / `.zip` artifact straight to Telegram on your iPhone!
