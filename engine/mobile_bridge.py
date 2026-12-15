#!/usr/bin/env python3
"""
AJANS iPhone-First Mobile Build & OTA Delivery Bridge (mobile_bridge.py)
Packages and delivers produced applications specifically optimized for iPhone (iOS) & Mobile:
  1. iPhone Standalone Web App (iOS Safari PWA + Crisp 180x180 PNG Apple Touch Icon + Portable ZIP)
  2. Native iOS .IPA Builder (`flutter build ios --release --no-codesign` -> `Payload/Runner.app` -> `.ipa`
     ready for AltStore, SideStore, Sideloadly, Xcode Devices, or TestFlight)
  3. Direct Physical iPhone / iOS Simulator Installation (`xcrun devicectl` / `xcrun simctl` / `flutter install`)
  4. Instant Push to iPhone via Telegram Bot (`.ipa` / `.zip` artifact + live 4G/5G Tunnel Install URL)
  5. Optional Android `.apk` fallback (`flutter build apk --release`)
"""

import os
import re
import sys
import json
import zlib
import glob
import struct
import shutil
import socket
import zipfile
import tempfile
import urllib.request
import urllib.parse
import subprocess
from datetime import datetime, timezone

import workspace_cfg

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BUILDS_DIR = os.path.join(PROJECT_ROOT, "collaboration", "builds")
MANIFEST_FILE = os.path.join(BUILDS_DIR, "builds_manifest.json")


def _resolve_target_ws(project_root=PROJECT_ROOT):
    if os.path.abspath(project_root) != PROJECT_ROOT:
        return project_root
    return workspace_cfg.get_active_workspace_path()

FLUTTER_CANDIDATES = [
    shutil.which("flutter"),
    os.path.expanduser("~/development/flutter/bin/flutter"),
    "/opt/homebrew/bin/flutter",
]


def utc_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def find_flutter():
    for c in FLUTTER_CANDIDATES:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def generate_apple_touch_icon_png(dest_path, size=180):
    """
    Generate a valid, crisp 180x180 RGBA PNG icon for iPhone Home Screen (`apple-touch-icon.png`)
    using pure Python stdlib (`zlib` + `struct`) — iOS Safari requires PNG (ignores SVG)!
    """
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    rows = []
    center = (size - 1) / 2.0
    radius = size * 0.48
    for y in range(size):
        row = bytearray([0])  # PNG filter type 0 (None)
        fy = y / float(size - 1)
        for x in range(size):
            fx = x / float(size - 1)
            # Dark obsidian-indigo gradient background with sky-blue / emerald diagonal accent ring
            r = int(14 + 42 * fx + 18 * fy)
            g = int(20 + 115 * (1.0 - fy) * 0.65 + 35 * fx)
            b = int(38 + 195 * (1.0 - fy * 0.5))
            dist = ((x - center) ** 2 + (y - center) ** 2) ** 0.5
            # Draw subtle glowing center emblem ring for crisp iOS SpringBoard visibility
            if abs(dist - size * 0.27) < size * 0.045:
                r, g, b = 56, 189, 248
            elif dist < size * 0.14:
                r, g, b = 52, 211, 153
            elif dist > radius:
                r, g, b = 11, 13, 18
            row.extend((max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)), 255))
        rows.append(bytes(row))

    raw_data = b"".join(rows)

    def _chunk(tag, payload):
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack("!I", len(payload)) + tag + payload + struct.pack("!I", crc)

    ihdr = struct.pack("!IIBBBBB", size, size, 8, 6, 0, 0, 0)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw_data, 9))
        + _chunk(b"IEND", b"")
    )
    with open(dest_path, "wb") as f:
        f.write(png_bytes)
    return dest_path


def get_lan_ip():
    for iface in ("en0", "en1"):
        try:
            out = subprocess.check_output(["ipconfig", "getifaddr", iface], text=True, stderr=subprocess.DEVNULL).strip()
            if out and not out.startswith("127."):
                return out
        except Exception:
            pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def detect_project_targets(project_root=PROJECT_ROOT):
    """Inspect active target workspace to discover iOS/iPhone & Web targets that can be built and delivered."""
    target_ws = _resolve_target_ws(project_root)
    fe_dir = os.path.join(target_ws, "frontend")
    has_flutter_root = os.path.exists(os.path.join(target_ws, "pubspec.yaml"))
    has_flutter_fe = os.path.exists(os.path.join(fe_dir, "pubspec.yaml"))
    flutter_dir = target_ws if has_flutter_root else (fe_dir if has_flutter_fe else None)

    ios_xcodeproj = (
        glob.glob(os.path.join(target_ws, "ios", "*.xcodeproj"))
        + glob.glob(os.path.join(fe_dir, "ios", "*.xcodeproj"))
    )
    html_files = glob.glob(os.path.join(fe_dir, "*.html")) if os.path.exists(fe_dir) else []

    return {
        "workspacePath": target_ws,
        "workspaceName": os.path.basename(target_ws.rstrip("/")),
        "flutterBin": find_flutter(),
        "flutterProjectDir": flutter_dir,
        "hasIosXcodeProject": len(ios_xcodeproj) > 0,
        "xcodeAvailable": os.path.exists("/usr/bin/xcrun"),
        "hasWebFrontend": len(html_files) > 0 and not flutter_dir,
        "webEntrypoints": [os.path.basename(p) for p in sorted(html_files)],
    }


def list_connected_devices():
    """
    Detect physical iPhones (USB or Wi-Fi via Xcode CoreDevice `devicectl`)
    and booted iOS Simulators first, followed by any Flutter devices.
    """
    devices = []
    seen_ids = set()

    # 1. Xcode 15+ CoreDevice (`xcrun devicectl`) — detects physical iPhones over USB & Wi-Fi!
    if os.path.exists("/usr/bin/xcrun"):
        tmp_json = os.path.join(tempfile.gettempdir(), f"ajans_ios_devs_{os.getpid()}.json")
        try:
            subprocess.run(
                ["xcrun", "devicectl", "list", "devices", "--json-output", tmp_json],
                capture_output=True,
                timeout=8,
            )
            if os.path.exists(tmp_json):
                with open(tmp_json, "r", encoding="utf-8") as f:
                    ddata = json.load(f)
                for d in ddata.get("result", {}).get("devices", []):
                    props = d.get("deviceProperties", {})
                    hw = d.get("hardwareProperties", {})
                    conn = d.get("connectionProperties", {})
                    udid = hw.get("udid") or d.get("identifier", "")
                    reality = hw.get("reality", "physical")
                    state = conn.get("tunnelState") or conn.get("pairingState") or ""
                    if udid and udid not in seen_ids and ("iphone" in str(hw.get("deviceType", "")).lower() or "ios" in str(hw.get("platform", "")).lower()):
                        seen_ids.add(udid)
                        devices.append({
                            "id": udid,
                            "name": props.get("name", "iPhone"),
                            "platform": "ios",
                            "model": hw.get("marketingName") or hw.get("productType", "iPhone"),
                            "isSimulator": reality != "physical",
                            "state": state,
                        })
        except Exception:
            pass
        finally:
            if os.path.exists(tmp_json):
                try:
                    os.remove(tmp_json)
                except Exception:
                    pass

        # 2. Booted iOS Simulators via `xcrun simctl`
        try:
            sim_out = subprocess.check_output(["xcrun", "simctl", "list", "devices", "booted", "-j"], text=True, timeout=5)
            sim_data = json.loads(sim_out)
            for runtime, rdevs in sim_data.get("devices", {}).items():
                if "iOS" not in runtime:
                    continue
                for sd in rdevs:
                    udid = sd.get("udid")
                    if udid and udid not in seen_ids:
                        seen_ids.add(udid)
                        devices.append({
                            "id": udid,
                            "name": sd.get("name", "iPhone Simulator"),
                            "platform": "ios-simulator",
                            "model": "iOS Simulator",
                            "isSimulator": True,
                            "state": sd.get("state", "Booted"),
                        })
        except Exception:
            pass

    # 3. Flutter connected iOS/mobile devices
    flutter_bin = find_flutter()
    if flutter_bin:
        try:
            res = subprocess.run([flutter_bin, "devices", "--machine"], capture_output=True, text=True, timeout=10)
            if res.returncode == 0 and res.stdout.strip().startswith("["):
                for d in json.loads(res.stdout):
                    did = d.get("id")
                    plat = str(d.get("targetPlatform", "")).lower()
                    if did and did not in seen_ids and ("ios" in plat or "android" in plat):
                        seen_ids.add(did)
                        devices.append({
                            "id": did,
                            "name": d.get("name"),
                            "platform": plat,
                            "model": d.get("sdk", ""),
                            "isSimulator": bool(d.get("emulator")),
                            "state": "connected",
                        })
        except Exception:
            pass

    # Sort physical iPhones first, then iOS Simulators, then others
    devices.sort(key=lambda x: (0 if ("ios" in x["platform"] and not x["isSimulator"]) else (1 if "ios" in x["platform"] else 2)))
    return devices


def load_builds_manifest(project_root=PROJECT_ROOT):
    mpath = os.path.join(project_root, "collaboration", "builds", "builds_manifest.json")
    if os.path.exists(mpath):
        try:
            with open(mpath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"builds": []}


def _record_build(entry, project_root=PROJECT_ROOT):
    builds_dir = os.path.join(project_root, "collaboration", "builds")
    os.makedirs(builds_dir, exist_ok=True)
    manifest = load_builds_manifest(project_root)
    manifest["builds"] = ([entry] + manifest.get("builds", []))[:20]
    manifest["updatedAt"] = utc_iso()
    with open(os.path.join(builds_dir, "builds_manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    return entry


def build_pwa_and_zip_bundle(project_root=PROJECT_ROOT):
    """
    Package the produced frontend/ app as an iPhone-ready Standalone Web App (iOS Safari WebClip / PWA)
    with a crisp 180x180 PNG Apple Touch Icon + downloadable portable .zip archive.
    """
    builds_dir = os.path.join(project_root, "collaboration", "builds")
    os.makedirs(builds_dir, exist_ok=True)
    fe_dir = os.path.join(project_root, "frontend")
    if not os.path.exists(fe_dir):
        return {"ok": False, "error": "frontend/ directory does not exist yet."}

    # Ensure dashboard/public/apple-touch-icon.png exists for iOS Safari SpringBoard
    pub_icon = os.path.join(project_root, "dashboard", "public", "apple-touch-icon.png")
    if not os.path.exists(pub_icon):
        generate_apple_touch_icon_png(pub_icon, 180)

    app_title = "AJANS iOS App"
    prd_path = os.path.join(project_root, "specs", "PRD.md")
    if os.path.exists(prd_path):
        try:
            with open(prd_path, "r", encoding="utf-8", errors="replace") as pf:
                first_ln = pf.readline().lstrip("# ").strip()
                if first_ln:
                    app_title = first_ln[:32]
        except Exception:
            pass

    ts_slug = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_name = f"iphone_webapp_bundle_{ts_slug}.zip"
    zip_path = os.path.join(builds_dir, zip_name)

    pwa_manifest = {
        "name": app_title,
        "short_name": app_title[:14],
        "start_url": "./index.html",
        "display": "standalone",
        "background_color": "#0b0d12",
        "theme_color": "#0b0d12",
        "icons": [{"src": "/apple-touch-icon.png", "sizes": "180x180", "type": "image/png"}],
    }
    pwa_manifest_path = os.path.join(fe_dir, "manifest.webmanifest")
    with open(pwa_manifest_path, "w", encoding="utf-8") as mf:
        json.dump(pwa_manifest, mf, indent=2)

    file_count = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        if os.path.exists(pub_icon):
            zf.write(pub_icon, arcname="apple-touch-icon.png")
        for root, dirs, files in os.walk(fe_dir):
            dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", "build", ".dart_tool")]
            for fname in files:
                if fname.startswith("."):
                    continue
                abs_p = os.path.join(root, fname)
                rel_p = os.path.relpath(abs_p, fe_dir)
                zf.write(abs_p, arcname=rel_p)
                file_count += 1

    size_kb = round(os.path.getsize(zip_path) / 1024, 1)
    entry = _record_build({
        "id": f"IOS_PWA_{ts_slug}",
        "kind": "ios_pwa",
        "platform": "🍎 iPhone Web App (iOS Safari PWA + ZIP)",
        "fileName": zip_name,
        "sizeKB": size_kb,
        "filesIncluded": file_count,
        "downloadUrl": f"/api/builds/download/{zip_name}",
        "liveInstallUrl": "/preview/frontend/index.html?ios_install=1",
        "createdAt": utc_iso(),
    }, project_root=project_root)
    return {
        "ok": True,
        "build": entry,
        "note": "🍎 iPhone Web App ready! Open it in Safari on your iPhone and tap Share [↑] -> Add to Home Screen.",
    }


def package_app_bundle_to_ipa(app_bundle_dir, output_ipa_path):
    """Package a compiled macOS/Xcode `*.app` directory into a valid iOS `.ipa` (`Payload/<App>.app`)."""
    app_name = os.path.basename(app_bundle_dir.rstrip("/"))
    os.makedirs(os.path.dirname(output_ipa_path), exist_ok=True)
    with zipfile.ZipFile(output_ipa_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _dirs, files in os.walk(app_bundle_dir):
            for fname in files:
                abs_p = os.path.join(root, fname)
                rel_inside_app = os.path.relpath(abs_p, app_bundle_dir)
                arcname = os.path.join("Payload", app_name, rel_inside_app)
                zf.write(abs_p, arcname=arcname)
    return output_ipa_path


def build_ios_ipa(project_root=PROJECT_ROOT):
    """
    Build a native iPhone `.ipa` package (`flutter build ios --release --no-codesign` -> `Payload/Runner.app` -> `.ipa`)
    for sideloading via AltStore / SideStore / Sideloadly / Xcode Devices, or fall back cleanly to iOS Standalone PWA!
    """
    targets = detect_project_targets(project_root)
    builds_dir = os.path.join(project_root, "collaboration", "builds")
    os.makedirs(builds_dir, exist_ok=True)
    ts_slug = datetime.now().strftime("%Y%m%d_%H%M%S")

    if targets["flutterProjectDir"] and targets["flutterBin"]:
        fdir = targets["flutterProjectDir"]
        res = subprocess.run(
            [targets["flutterBin"], "build", "ios", "--release", "--no-codesign"],
            cwd=fdir,
            capture_output=True,
            text=True,
            timeout=420,
        )
        if res.returncode != 0:
            return {"ok": False, "error": (res.stderr or res.stdout)[-400:]}
        app_dir = os.path.join(fdir, "build", "ios", "iphoneos", "Runner.app")
        if os.path.isdir(app_dir):
            ws_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", targets.get("workspaceName") or "app").strip("_").lower() or "app"
            out_name = f"{ws_slug}_ios_{ts_slug}.ipa"
            dst = os.path.join(builds_dir, out_name)
            package_app_bundle_to_ipa(app_dir, dst)
            entry = _record_build({
                "id": f"IPA_{ts_slug}",
                "kind": "ios_ipa",
                "platform": f"🍎 {targets.get('workspaceName', 'iOS')} Native .IPA (AltStore / Sideloadly / Xcode)",
                "fileName": out_name,
                "sizeKB": round(os.path.getsize(dst) / 1024, 1),
                "downloadUrl": f"/api/builds/download/{out_name}",
                "createdAt": utc_iso(),
            }, project_root=project_root)
            return {
                "ok": True,
                "build": entry,
                "note": f"🍎 Compiled {out_name} ({entry['sizeKB']} KB)! Install on iPhone via AltStore/Sideloadly or click Send .IPA to Telegram.",
            }

    # Current workspace is a Web/HTML project -> package iPhone Standalone Safari Web App!
    pwa_res = build_pwa_and_zip_bundle(project_root)
    if pwa_res.get("ok"):
        pwa_res["note"] = (
            "🍎 Current project is a Web App (no Flutter `pubspec.yaml` found). "
            "Packaged as an iPhone Standalone Web App — open on iPhone Safari and tap Share [↑] -> Add to Home Screen!"
        )
    return pwa_res


def build_android_apk(project_root=PROJECT_ROOT):
    """Optional Android .apk builder if needed for cross-platform testing."""
    targets = detect_project_targets(project_root)
    builds_dir = os.path.join(project_root, "collaboration", "builds")
    os.makedirs(builds_dir, exist_ok=True)
    ts_slug = datetime.now().strftime("%Y%m%d_%H%M%S")

    if targets["flutterProjectDir"] and targets["flutterBin"]:
        fdir = targets["flutterProjectDir"]
        res = subprocess.run(
            [targets["flutterBin"], "build", "apk", "--release"],
            cwd=fdir,
            capture_output=True,
            text=True,
            timeout=300,
        )
        if res.returncode != 0:
            return {"ok": False, "error": (res.stderr or res.stdout)[-400:]}
        apk_candidates = glob.glob(os.path.join(fdir, "build", "app", "outputs", "flutter-apk", "*.apk"))
        if apk_candidates:
            out_name = f"ajans_app_{ts_slug}.apk"
            dst = os.path.join(builds_dir, out_name)
            shutil.copy2(apk_candidates[0], dst)
            entry = _record_build({
                "id": f"APK_{ts_slug}",
                "kind": "android_apk",
                "platform": "Android Native APK",
                "fileName": out_name,
                "sizeKB": round(os.path.getsize(dst) / 1024, 1),
                "downloadUrl": f"/api/builds/download/{out_name}",
                "createdAt": utc_iso(),
            }, project_root=project_root)
            return {"ok": True, "build": entry}

    return build_pwa_and_zip_bundle(project_root)


def install_to_iphone(device_id="", live_preview_url="http://127.0.0.1:3333/preview/frontend/index.html?ios_install=1", project_root=PROJECT_ROOT):
    """
    Install produced app directly onto a connected physical iPhone (USB/Wi-Fi) or open on booted iPhone Simulator!
    """
    targets = detect_project_targets(project_root)
    devs = list_connected_devices()
    ios_devs = [d for d in devs if "ios" in str(d.get("platform", "")).lower()]
    chosen = None
    if device_id:
        chosen = next((d for d in devs if d["id"] == device_id), {"id": device_id, "name": device_id, "isSimulator": False})
    elif ios_devs:
        chosen = ios_devs[0]

    # Case 1: Native Flutter iOS project -> install binary directly to iPhone or Simulator
    if targets["flutterProjectDir"] and targets["flutterBin"] and chosen:
        cmd = [targets["flutterBin"], "install", "-d", chosen["id"]]
        res = subprocess.run(cmd, cwd=targets["flutterProjectDir"], capture_output=True, text=True, timeout=180)
        if res.returncode == 0:
            return {"ok": True, "note": f"🍎 Installed native iOS app onto {chosen['name']}!", "output": res.stdout[-350:]}
        return {"ok": False, "error": (res.stderr or res.stdout)[-350:]}

    # Case 2: Web/PWA app + Booted iPhone Simulator on Mac -> launch directly inside iPhone Simulator Safari!
    booted_sim = next((d for d in ios_devs if d.get("isSimulator")), None)
    if targets["hasWebFrontend"] and booted_sim and os.path.exists("/usr/bin/xcrun"):
        subprocess.run(["xcrun", "simctl", "openurl", booted_sim["id"], live_preview_url], capture_output=True, timeout=10)
        return {
            "ok": True,
            "note": (
                f"🍎 Launched app on {booted_sim['name']} Simulator! "
                "For your physical iPhone, scan the QR code with your iPhone Camera -> Safari Share [↑] -> Add to Home Screen."
            ),
        }

    return {
        "ok": False,
        "error": (
            "Plug your iPhone into your Mac via USB (or pair in Xcode) for native Flutter binary install — "
            "or scan the QR code with your iPhone Camera right now to install as an iOS Home Screen Web App with zero cables!"
        ),
    }


def load_telegram_credentials(project_root=PROJECT_ROOT):
    """
    Read TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID dynamically from:
      1) collaboration/metrics/telegram_config.json (saved from Dashboard UI)
      2) .env file (live reload — no server restart required!)
      3) Environment variables
    Also auto-discovers TELEGRAM_CHAT_ID via /getUpdates if user only entered TELEGRAM_BOT_TOKEN!
    """
    env_vals = {}
    env_path = os.path.join(project_root, ".env")
    if os.path.exists(env_path):
        try:
            with open(env_path, "r", encoding="utf-8", errors="replace") as f:
                for ln in f:
                    s = ln.strip()
                    if not s or s.startswith("#") or "=" not in s:
                        continue
                    k, v = s.split("=", 1)
                    env_vals[k.strip()] = v.strip().strip("'\"")
        except Exception:
            pass

    cfg_vals = {}
    cfg_path = os.path.join(project_root, "collaboration", "metrics", "telegram_config.json")
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as cf:
                cfg_vals = json.load(cf)
        except Exception:
            pass

    token = (cfg_vals.get("botToken") or env_vals.get("TELEGRAM_BOT_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = str(cfg_vals.get("chatId") or env_vals.get("TELEGRAM_CHAT_ID") or os.environ.get("TELEGRAM_CHAT_ID") or "").strip()

    # Auto-detect Chat ID from latest message sent to the bot if user only provided Bot Token!
    if token and not chat_id:
        try:
            with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getUpdates", timeout=8) as r:
                upd = json.loads(r.read().decode("utf-8"))
            for item in reversed(upd.get("result", [])):
                msg_obj = item.get("message") or item.get("my_chat_member") or {}
                cid = (msg_obj.get("chat") or {}).get("id")
                if cid:
                    chat_id = str(cid)
                    os.makedirs(os.path.dirname(cfg_path), exist_ok=True)
                    with open(cfg_path, "w", encoding="utf-8") as wf:
                        json.dump({"botToken": token, "chatId": chat_id}, wf, indent=2)
                    break
        except Exception:
            pass

    return token, chat_id


def select_preferred_build_file(file_name="", project_root=PROJECT_ROOT):
    """
    Pick the right build artifact for Telegram delivery:
      - If active project is Flutter (e.g. a Flutter mobile app), NEVER send a .zip fallback!
        Always pick the latest .ipa build, or compile a fresh .ipa automatically first.
    """
    builds_dir = os.path.join(project_root, "collaboration", "builds")
    targets = detect_project_targets(project_root)
    is_flutter = bool(targets.get("flutterProjectDir"))

    if file_name:
        cand = os.path.basename(file_name)
        cpath = os.path.join(builds_dir, cand)
        if os.path.exists(cpath) and (not is_flutter or cand.endswith(".ipa")):
            return cand, None

    manifest = load_builds_manifest(project_root)
    builds = manifest.get("builds", [])
    if is_flutter:
        for b in builds:
            fn = os.path.basename(str(b.get("fileName", "")))
            if fn.endswith(".ipa") and os.path.exists(os.path.join(builds_dir, fn)):
                return fn, None
        # No .ipa built yet for this Flutter app -> compile real .ipa now!
        ipa_res = build_ios_ipa(project_root)
        if ipa_res.get("ok") and ipa_res.get("build", {}).get("fileName"):
            return ipa_res["build"]["fileName"], None
        return "", ipa_res.get("error") or "Failed to compile .ipa build for Flutter project."

    for b in builds:
        fn = os.path.basename(str(b.get("fileName", "")))
        if fn and os.path.exists(os.path.join(builds_dir, fn)):
            return fn, None
    return "", None


def send_build_to_telegram(public_url="", file_name="", caption_extra="", project_root=PROJECT_ROOT):
    """Push live iPhone install link and native `.ipa` (never auto-converted to .zip!) directly to Telegram."""
    token, chat_id = load_telegram_credentials(project_root)
    if not token:
        return {
            "ok": False,
            "error": "Paste TELEGRAM_BOT_TOKEN inside `.env` (or in the Telegram Settings box above) first!",
        }
    if not chat_id:
        return {
            "ok": False,
            "error": "Bot Token found, but Chat ID is empty! Send '/start' to your bot on Telegram from your iPhone, then click Send again (it auto-detects your Chat ID!), OR paste TELEGRAM_CHAT_ID.",
        }

    chosen_file, build_err = select_preferred_build_file(file_name, project_root)
    if build_err and not chosen_file:
        return {"ok": False, "error": f".IPA compile failed before Telegram send: {build_err}"}

    ws_name = os.path.basename(workspace_cfg.get_active_workspace_path().rstrip("/")) or "App"
    msg = f"🍎 {ws_name} — AJANS iPhone Build Ready!\n{caption_extra}\n"
    if public_url:
        msg += f"📲 iPhone Control Panel: {public_url}\n"
    if chosen_file.endswith(".ipa"):
        msg += f"📦 Sending native iOS .IPA (`{chosen_file}`) below — open with AltStore / SideStore / Sideloadly!\n"

    data = urllib.parse.urlencode({"chat_id": chat_id, "text": msg}).encode("utf-8")
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            res_json = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return {"ok": False, "error": f"Telegram API error: {e}"}

    sent_doc_name = ""
    if chosen_file:
        fpath = os.path.join(project_root, "collaboration", "builds", os.path.basename(chosen_file))
        base_name = os.path.basename(fpath)
        if os.path.exists(fpath) and os.path.getsize(fpath) < 48 * 1024 * 1024:
            # Explicit filename + application/octet-stream + disable_content_type_detection=true
            # prevents Telegram from sniffing ZIP magic bytes (PK) and renaming .ipa -> .zip!
            c_res = subprocess.run(
                [
                    "curl", "-sS", "-X", "POST",
                    f"https://api.telegram.org/bot{token}/sendDocument",
                    "-F", f"chat_id={chat_id}",
                    "-F", f"document=@{fpath};filename={base_name};type=application/octet-stream",
                    "-F", "disable_content_type_detection=true",
                    "-F", f"caption=🍎 {base_name} (iPhone iOS Package)",
                ],
                capture_output=True,
                text=True,
                timeout=120,
            )
            try:
                doc_json = json.loads(c_res.stdout or "{}")
                if not doc_json.get("ok"):
                    return {"ok": False, "error": f"Telegram sendDocument failed: {doc_json.get('description') or c_res.stderr}"}
                sent_doc_name = doc_json.get("result", {}).get("document", {}).get("file_name") or base_name
            except Exception as e:
                return {"ok": False, "error": f"Telegram upload error: {e} ({c_res.stderr[:120]})"}

    note = f"✈️ Sent {sent_doc_name or 'build link'} to your iPhone Telegram!"
    return {"ok": True, "telegramSent": res_json.get("ok", False), "sentFile": sent_doc_name, "note": note}


def get_mobile_status(project_root=PROJECT_ROOT):
    manifest = load_builds_manifest(project_root)
    targets = detect_project_targets(project_root)
    devs = list_connected_devices()
    tg_token, tg_chat = load_telegram_credentials(project_root)
    return {
        "lanIp": get_lan_ip(),
        "cloudflaredInstalled": bool(shutil.which("cloudflared") or os.path.exists("/opt/homebrew/bin/cloudflared")),
        "telegramConfigured": bool(tg_token and tg_chat),
        "targets": targets,
        "connectedDevices": devs,
        "builds": manifest.get("builds", [])[:8],
    }


if __name__ == "__main__":
    act = sys.argv[1] if len(sys.argv) > 1 else "status"
    if act == "status":
        print(json.dumps(get_mobile_status(), indent=2))
    elif act == "icon":
        dst = sys.argv[2] if len(sys.argv) > 2 else os.path.join(PROJECT_ROOT, "dashboard", "public", "apple-touch-icon.png")
        generate_apple_touch_icon_png(dst, 180)
        print(json.dumps({"ok": True, "icon": dst}))
    elif act == "devices":
        print(json.dumps({"devices": list_connected_devices()}, indent=2))
    elif act == "build":
        kind = sys.argv[2] if len(sys.argv) > 2 else "ios_pwa"
        if kind in ("ipa", "ios"):
            print(json.dumps(build_ios_ipa(), indent=2))
        elif kind == "apk":
            print(json.dumps(build_android_apk(), indent=2))
        else:
            print(json.dumps(build_pwa_and_zip_bundle(), indent=2))
    elif act == "install":
        dev = sys.argv[2] if len(sys.argv) > 2 else ""
        url_arg = sys.argv[3] if len(sys.argv) > 3 else "http://127.0.0.1:3333/preview/frontend/index.html?ios_install=1"
        print(json.dumps(install_to_iphone(dev, url_arg), indent=2))
    elif act == "telegram":
        url_arg = sys.argv[2] if len(sys.argv) > 2 else ""
        fname_arg = sys.argv[3] if len(sys.argv) > 3 else ""
        print(json.dumps(send_build_to_telegram(url_arg, fname_arg), indent=2))
