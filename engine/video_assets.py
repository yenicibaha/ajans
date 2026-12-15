#!/usr/bin/env python3
"""Video asset factory: Gemini (via agy CLI, pooled accounts) generates scene
images, a voiceover provider reads each scene; Kai (Claude + Remotion) only edits and assembles.

Outputs into the campaign directory (cdir):
  scene_NN.png   - pixel-style 9:16 scene art, no text, no people
  vo_NN.mp3/wav  - voiceover per scene: `videoAds.tts` first (freellm = local FreeLLMAPI
                   /v1/audio/speech, agy = Gemini CLI), ElevenLabs fallback
  assets.json    - manifest consumed by the Remotion render instruction
Scenes without audio are marked captionsOnly so the edit never uses `say`.
"""
import argparse
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

PALETTE = "#4A7C3F, #2F5227, #C8A951, #F4F1E8, #1A1A1A, accent #D7263D"
AGY_TIMEOUT = 600


def _log(msg):
    print(f"[video_assets] {msg}", flush=True)


def _run_agy(prompt, cdir, model, expected):
    """Run one agy job through the account pool; True if `expected` exists after."""
    import account_pool
    import agy_client

    agy_bin = account_pool.find_agy_binary()
    if not agy_bin:
        _log("agy binary not found")
        return False
    candidates = account_pool.plan_candidates("media", model_override=model)
    for _ in range(max(1, len(candidates))):
        cand = account_pool.claim_candidate(candidates)
        if not cand:
            break
        account, use_model = cand["account"], cand["model"]
        acc_id = account.get("id") if isinstance(account, dict) else account
        cmd = [agy_bin, "-p", prompt, "--model", use_model, "--output-format", "json",
               "--disable-slash-commands", "--dangerously-skip-permissions"]
        ok = False
        retry_elsewhere = False
        try:
            rc, out, err, _ = account_pool.run_agy_guarded(cmd, account_pool.env_for_account(account, "media"),
                                                           AGY_TIMEOUT, cwd=str(cdir))
            proc = subprocess.CompletedProcess(cmd, rc, out, err)
            parsed = agy_client.parse_agy_json_output(proc.stdout or "") or {}
            ok = parsed.get("status") == "SUCCESS" and Path(cdir, expected).exists()
            if not ok:
                reason, scope = account_pool.classify_failure(
                    "error", (proc.stderr or "") + str(parsed.get("response", "")))
                if reason in ("quota", "rate_limit"):
                    account_pool.set_cooldown(acc_id, use_model if scope == "model" else None,
                                              reason, 900)
                    retry_elsewhere = True
                else:
                    # Same model on another account fails the same way (e.g. no file written): stop here.
                    _log(f"agy did not produce {expected} on {acc_id} ({reason}); not retrying other accounts")
        except subprocess.TimeoutExpired:
            _log(f"agy timeout on {acc_id}")
        except Exception as exc:  # keep the pipeline alive
            _log(f"agy error on {acc_id}: {exc}")
        finally:
            account_pool.mark_end(acc_id, ok=ok)
        if ok:
            return True
        candidates = [c for c in candidates if c is not cand]
        if not candidates or not retry_elsewhere:
            break
    return False


def _image_prompt(scene, idx):
    return (f"Generate ONE image file and save it exactly as scene_{idx:02d}.png in the "
            f"current directory. Vertical 9:16 (1080x1920). Pixel-art style. "
            f"Palette strictly: {PALETTE}. Absolutely no text, letters, logos or people. "
            f"Scene: {scene.get('visual', '')}. Do not reply with anything but DONE.")


def _tts_prompt(scene, idx, cfg):
    return (f"Use your text-to-speech capability to synthesize this {cfg.get('language', 'Turkish')} "
            f"voiceover with a warm natural voice and save it exactly as vo_{idx:02d}.wav "
            f"in the current directory. Text: \"{scene.get('voiceover', '')}\". "
            f"Reply only DONE.")


def _elevenlabs(text, out_path):
    key = os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        return False
    voice = os.environ.get("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
        data=json.dumps({"text": text, "model_id": "eleven_multilingual_v2"}).encode(),
        headers={"xi-api-key": key, "Content-Type": "application/json",
                 "Accept": "audio/mpeg"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            Path(out_path).write_bytes(resp.read())
        return True
    except Exception as exc:
        _log(f"ElevenLabs failed: {type(exc).__name__}")
        return False


def _project_env(name):
    """Value of `name` from the environment, else from the studio `.env` (never logged)."""
    val = os.environ.get(name, "").strip()
    if val or not name:
        return val
    try:
        for line in (ENGINE_DIR.parent / ".env").read_text(encoding="utf-8", errors="replace").splitlines():
            k, sep, v = line.strip().partition("=")
            if sep and k.strip() == name:
                return v.strip().strip("'\"").strip()
    except OSError:
        pass
    return ""


def _freellm_gateway():
    """(baseUrl, key) of the `freellm` gateway account (config/accounts.json) when its key is set and its port is open."""
    import socket
    from urllib.parse import urlparse
    import account_pool
    try:
        accounts = account_pool.load_config().get("accounts", [])
    except Exception:
        return None
    acc = next((a for a in accounts if a.get("id") == "freellm" and a.get("gateway")), None)
    if not acc or not acc.get("enabled", True):
        return None
    gw = acc["gateway"]
    key = _project_env(gw.get("keyEnv") or "")
    base = (gw.get("baseUrl") or "").rstrip("/")
    url = urlparse(base)
    if not key or not url.hostname:
        return None
    try:
        with socket.create_connection((url.hostname, url.port or (443 if url.scheme == "https" else 80)), timeout=0.5):
            pass
    except OSError:
        return None
    # Through the meter when it is configured, so the dashboard shows which TTS model the gateway used.
    meter = account_pool.gateway_meter_url(acc)
    return (meter or base), key


def _audio_from_json(raw):
    """Some gateways answer JSON instead of audio bytes: accept base64 audio or a URL to fetch."""
    import base64
    try:
        doc = json.loads(raw.decode("utf-8"))
    except Exception:
        return b""
    if isinstance(doc.get("data"), list) and doc["data"]:
        doc = doc["data"][0]
    for k in ("b64_json", "audio", "data"):
        if isinstance(doc.get(k), str):
            try:
                return base64.b64decode(doc[k])
            except Exception:
                pass
    if str(doc.get("url", "")).startswith(("http://", "https://")):
        try:
            with urllib.request.urlopen(doc["url"], timeout=120) as resp:
                return resp.read()
        except Exception:
            return b""
    return b""


AUDIO_EXTS = ("mp3", "wav", "ogg", "flac")


def _pcm_to_wav(data, rate):
    import io
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data)
    return buf.getvalue()


def _audio_format(data, ctype):
    """(extension, bytes) from the audio's magic bytes: the gateway's providers answer MP3, WAV or raw PCM."""
    import re
    ctype = (ctype or "").lower()
    if data[:4] == b"RIFF":
        return "wav", data
    if data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "mp3", data
    if data[:4] == b"OggS":
        return "ogg", data
    if data[:4] == b"fLaC":
        return "flac", data
    if "pcm" in ctype or "l16" in ctype:  # raw 16-bit mono PCM (Gemini TTS, 24 kHz by default)
        m = re.search(r"rate=(\d+)", ctype)
        return "wav", _pcm_to_wav(data, int(m.group(1)) if m else 24000)
    return "mp3", data


def _freellm_tts(text, cdir, idx, cfg):
    """Voiceover through the local FreeLLMAPI router (OpenAI-compatible POST /v1/audio/speech).
    Returns the saved file name (vo_NN.<real format>) or None."""
    gw = _freellm_gateway()
    if not gw:
        _log("FreeLLMAPI not running or FREELLMAPI_KEY missing; no freellm voiceover")
        return None
    base, key = gw
    body = {"model": cfg.get("ttsModel") or "auto", "input": text,
            "voice": cfg.get("ttsVoice") or "alloy", "response_format": "mp3"}
    req = urllib.request.Request(base + "/v1/audio/speech", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "X-Ajans-Role": "media",
                                          "Accept": "audio/mpeg"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data, ctype = resp.read(), resp.headers.get("Content-Type", "")
    except Exception as exc:
        _log(f"freellm voiceover failed: {type(exc).__name__} {getattr(exc, 'code', '')}".rstrip())
        return None
    if "json" in ctype:
        data, ctype = _audio_from_json(data), ""
    if len(data or b"") < 1024:
        _log("freellm returned no usable audio")
        return None
    ext, data = _audio_format(data, ctype)
    name = f"vo_{idx:02d}.{ext}"
    Path(cdir, name).write_bytes(data)
    return name


def _voiceover(scene, idx, cdir, cfg, chain, broken, model):
    """First provider in `chain` that yields audio; a provider that fails once is skipped for later scenes."""
    for ext in AUDIO_EXTS:
        if (cdir / f"vo_{idx:02d}.{ext}").exists():
            return f"vo_{idx:02d}.{ext}"
    text = scene.get("voiceover", "")
    for provider in chain:
        if provider in broken:
            continue
        if provider == "agy":
            name = f"vo_{idx:02d}.wav"
            ok = _run_agy(_tts_prompt(scene, idx, cfg), cdir, model, name)
        elif provider == "freellm":
            name = _freellm_tts(text, cdir, idx, cfg)
            ok = bool(name)
        elif provider == "elevenlabs":
            name = f"vo_{idx:02d}.mp3"
            ok = _elevenlabs(text, cdir / name)
        else:
            ok = False
        if ok:
            return name
        broken.add(provider)
    return None


def generate(cdir, script, cfg, dry_run=False):
    """Create scene images + voiceover for every scene; write assets.json."""
    cdir = Path(cdir)
    cdir.mkdir(parents=True, exist_ok=True)
    image_model = cfg.get("imageModel")  # None -> media role default Gemini model
    tts = cfg.get("tts", "agy")
    chain = [tts] + [p for p in ("elevenlabs",) if p != tts]  # voiceover providers in order
    broken = set()
    scenes_out = []
    for i, scene in enumerate(script.get("scenes", []), start=1):
        img = f"scene_{i:02d}.png"
        entry = {"index": i, "duration": scene.get("duration", 3),
                 "on_screen": scene.get("on_screen", ""),
                 "voiceover": scene.get("voiceover", ""),
                 "image": None, "audio": None, "captionsOnly": True}
        if dry_run:
            _log(f"[dry-run] scene {i}: image via agy({image_model}), tts={tts}")
        else:
            if (cdir / img).exists() or _run_agy(_image_prompt(scene, i), cdir, image_model, img):
                entry["image"] = img
            if entry["voiceover"]:
                entry["audio"] = _voiceover(scene, i, cdir, cfg, chain, broken, image_model)
            entry["captionsOnly"] = entry["audio"] is None
        scenes_out.append(entry)
    manifest = {"palette": PALETTE, "imageModel": image_model, "tts": tts,
                "scenes": scenes_out}
    if not dry_run:
        (cdir / "assets.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main():
    ap = argparse.ArgumentParser(description="Generate Gemini video assets via agy")
    ap.add_argument("cdir")
    ap.add_argument("--script", help="path to video_script.json (default: cdir/video_script.json)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    script_path = Path(args.script or Path(args.cdir) / "video_script.json")
    script = json.loads(script_path.read_text(encoding="utf-8"))
    try:
        import video_script
        cfg = video_script.video_cfg()
    except Exception:
        cfg = {}
    manifest = generate(args.cdir, script, cfg, dry_run=args.dry_run)
    _log(f"{len(manifest['scenes'])} scenes processed")


if __name__ == "__main__":
    main()
