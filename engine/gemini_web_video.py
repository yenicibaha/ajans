#!/usr/bin/env python3
"""
AJANS Gemini-Web Video Bridge (engine/gemini_web_video.py)

Veo has no free API, but the operator's Google AI Pro plan can generate video inside the Gemini
web app. This tool lets Nova drive the operator's own, already signed-in Safari session:

  1. opens https://gemini.google.com/app in a new Safari tab,
  2. types the video prompt and sends it,
  3. waits for the generated <video>, downloads it in chunks via JavaScript,
  4. saves it as clip_NN.mp4 inside the campaign folder (video_render.py then adds captions/VO).

One-time operator setup (the tool never changes these settings itself):
  - Safari > Settings > Advanced > "Show features for web developers", then
    Develop menu > "Allow JavaScript from Apple Events".
  - Approve the macOS prompt "<Terminal> wants to control Safari" the first time.
  - Be signed in to gemini.google.com in Safari with the paid Google AI Pro account.

Usage:
  python3 engine/gemini_web_video.py check
  python3 engine/gemini_web_video.py generate "<prompt>" <campaign_dir> [clip_name.mp4] [--dry-run]

Daily cap: config/marketing.json -> geminiWebVideo.maxClipsPerDay (default 3), tracked in
collaboration/media/gemini_web_usage.json, because video shares the Gemini app's 5-hour meter.
"""

import os
import sys
import json
import time
import base64
import tempfile
import subprocess
from datetime import datetime

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
USAGE_PATH = os.path.join(PROJECT_ROOT, "collaboration", "media", "gemini_web_usage.json")
MARKETING_CFG = os.path.join(PROJECT_ROOT, "config", "marketing.json")
GEMINI_URL = "https://gemini.google.com/app"
TAG_JS_VAR = "__ajansVideoJob"


def _cfg():
    try:
        with open(MARKETING_CFG, "r", encoding="utf-8") as f:
            return (json.load(f) or {}).get("geminiWebVideo", {}) or {}
    except Exception:
        return {}


def _usage():
    try:
        with open(USAGE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"byDay": {}}


def _bump_usage():
    u = _usage()
    day = datetime.now().strftime("%Y-%m-%d")
    u.setdefault("byDay", {})[day] = int(u["byDay"].get(day, 0)) + 1
    os.makedirs(os.path.dirname(USAGE_PATH), exist_ok=True)
    with open(USAGE_PATH, "w", encoding="utf-8") as f:
        json.dump(u, f, indent=2)


def clips_left_today():
    cap = int(_cfg().get("maxClipsPerDay", 3))
    return max(0, cap - int(_usage().get("byDay", {}).get(datetime.now().strftime("%Y-%m-%d"), 0)))


def _osa(script, timeout=60):
    res = subprocess.run(["osascript", "-"], input=script, capture_output=True, text=True, timeout=timeout)
    if res.returncode != 0:
        raise RuntimeError((res.stderr or "osascript failed").strip())
    return (res.stdout or "").strip()


def _as_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _js_in_job_tab(job, js, timeout=60):
    """Run JS in the Safari tab tagged with this job id (search only gemini.google.com tabs)."""
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
        tf.write(js)
        js_path = tf.name
    try:
        script = f'''
set js to read POSIX file {_as_str(js_path)} as «class utf8»
tell application "Safari"
  repeat with w in windows
    repeat with t in tabs of w
      if (URL of t as text) contains "gemini.google.com" then
        set tagged to ""
        try
          set tagged to (do JavaScript "window.{TAG_JS_VAR} || ''" in t) as text
        end try
        if tagged is {_as_str(job)} then return (do JavaScript js in t) as text
      end if
    end repeat
  end repeat
end tell
return "__NO_TAB__"
'''
        return _osa(script, timeout=timeout)
    finally:
        os.remove(js_path)


def check():
    """Verify Safari automation + JS-from-Apple-Events without opening anything new."""
    try:
        out = _osa('tell application "Safari" to return (count of windows) as text', timeout=20)
    except Exception as e:
        return False, f"Cannot control Safari ({e}). Approve the macOS Automation prompt for your terminal app."
    try:
        _osa('''tell application "Safari"
  if (count of windows) is 0 then make new document with properties {URL:"about:blank"}
  return (do JavaScript "1+1" in current tab of front window) as text
end tell''', timeout=20)
    except Exception as e:
        if "Allow JavaScript from Apple Events" in str(e) or "JavaScript" in str(e):
            return False, "Enable Safari > Develop > 'Allow JavaScript from Apple Events' (one-time, operator only)."
        return False, str(e)
    return True, f"Safari automation OK ({out} window(s)). Clips left today: {clips_left_today()}"


FILL_JS = r"""
(function(prompt){
  const box = document.querySelector('rich-textarea .ql-editor, div.ql-editor[contenteditable="true"], [contenteditable="true"][role="textbox"], textarea');
  if (!box) return 'NO_INPUT';
  box.focus();
  if (box.tagName === 'TEXTAREA') { box.value = prompt; }
  else { box.innerHTML = ''; const p = document.createElement('p'); p.textContent = prompt; box.appendChild(p); }
  box.dispatchEvent(new InputEvent('input', {bubbles: true}));
  window.__ajansVideosBefore = document.querySelectorAll('video').length;
  return 'FILLED';
})(%s)
"""

SEND_JS = r"""
(function(){
  const btn = document.querySelector('button[aria-label*="Send" i], button[aria-label*="Gönder" i], button.send-button, button[data-test-id="send-button"]');
  if (!btn || btn.disabled) return 'NO_SEND_BUTTON';
  btn.click();
  return 'SENT';
})()
"""

POLL_JS = r"""
(function(){
  const vids = Array.from(document.querySelectorAll('video'));
  const before = window.__ajansVideosBefore || 0;
  const body = document.body.innerText || '';
  if (/limit|reached your|try again later|sınır|daha sonra tekrar/i.test(body.slice(-1500)) && vids.length <= before) return 'LIMIT';
  if (vids.length <= before) return 'WAIT';
  const v = vids[vids.length - 1];
  const src = v.currentSrc || v.src || (v.querySelector('source') || {}).src || '';
  return src ? 'READY ' + src : 'WAIT';
})()
"""

FETCH_JS = r"""
(function(src){
  window.__ajansB64 = null; window.__ajansErr = null;
  fetch(src, {credentials: 'include'}).then(r => r.blob()).then(b => {
    const fr = new FileReader();
    fr.onload = () => { window.__ajansB64 = String(fr.result).split(',')[1] || ''; };
    fr.onerror = () => { window.__ajansErr = 'read'; };
    fr.readAsDataURL(b);
  }).catch(e => { window.__ajansErr = String(e); });
  return 'STARTED';
})(%s)
"""


def generate(prompt, campaign_dir, clip_name="clip_01.mp4", dry_run=False, max_wait=600):
    if not dry_run and clips_left_today() <= 0:
        return {"ok": False, "error": "Daily Gemini web video cap reached (config/marketing.json geminiWebVideo.maxClipsPerDay)."}
    ok, msg = check()
    if not ok:
        return {"ok": False, "error": msg}
    os.makedirs(campaign_dir, exist_ok=True)
    job = f"ajans-{int(time.time())}"

    _osa(f'''tell application "Safari"
  if (count of windows) is 0 then
    make new document with properties {{URL:{_as_str(GEMINI_URL)}}}
  else
    tell front window to set current tab to (make new tab with properties {{URL:{_as_str(GEMINI_URL)}}})
  end if
  delay 6
  do JavaScript "window.{TAG_JS_VAR} = {_as_str(job)[1:-1]}; 'ok'" in current tab of front window
end tell''', timeout=60)

    res = _js_in_job_tab(job, FILL_JS % json.dumps(prompt))
    if res != "FILLED":
        return {"ok": False, "error": f"Gemini page not ready ({res}). Make sure you are signed in to gemini.google.com in Safari."}
    if dry_run:
        return {"ok": True, "dryRun": True, "note": "Prompt typed into Gemini (not sent)."}
    time.sleep(1.0)
    res = _js_in_job_tab(job, SEND_JS)
    if res != "SENT":
        return {"ok": False, "error": f"Could not press Send in Gemini ({res})."}
    _bump_usage()

    deadline = time.time() + max_wait
    src = ""
    while time.time() < deadline:
        time.sleep(10)
        state = _js_in_job_tab(job, POLL_JS)
        if state.startswith("READY "):
            src = state[6:]
            break
        if state == "LIMIT":
            return {"ok": False, "error": "Gemini reports a usage limit; try again after the 5-hour meter resets."}
        if state == "__NO_TAB__":
            return {"ok": False, "error": "The Gemini tab was closed."}
    if not src:
        return {"ok": False, "error": f"No video appeared within {max_wait}s."}

    _js_in_job_tab(job, FETCH_JS % json.dumps(src))
    b64 = ""
    for _ in range(60):
        time.sleep(2)
        size = _js_in_job_tab(job, "String(window.__ajansB64 ? window.__ajansB64.length : (window.__ajansErr ? 'ERR ' + window.__ajansErr : -1))")
        if size.startswith("ERR"):
            return {"ok": False, "error": f"Download failed in page: {size}", "src": src}
        if size.lstrip("-").isdigit() and int(size) > 0:
            total = int(size)
            chunk = 900_000
            parts = [_js_in_job_tab(job, f"window.__ajansB64.slice({i}, {i + chunk})", timeout=120) for i in range(0, total, chunk)]
            b64 = "".join(parts)
            break
    if not b64:
        return {"ok": False, "error": "Timed out reading the video bytes.", "src": src}

    out = os.path.join(campaign_dir, clip_name)
    with open(out, "wb") as f:
        f.write(base64.b64decode(b64))
    _js_in_job_tab(job, "window.__ajansB64 = null; 'ok'")
    return {"ok": True, "clip": out, "bytes": os.path.getsize(out)}


def main(argv):
    if len(argv) < 2 or argv[1] not in ("check", "generate"):
        print(__doc__)
        return 2
    if argv[1] == "check":
        ok, msg = check()
        print(("✅ " if ok else "❌ ") + msg)
        return 0 if ok else 1
    if len(argv) < 4:
        print('usage: gemini_web_video.py generate "<prompt>" <campaign_dir> [clip_name.mp4] [--dry-run]')
        return 2
    clip = next((a for a in argv[4:] if a.endswith(".mp4")), "clip_01.mp4")
    out = generate(argv[2], argv[3], clip, dry_run="--dry-run" in argv)
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
