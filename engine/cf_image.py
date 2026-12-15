#!/usr/bin/env python3
"""Cloudflare Workers AI image generation (flux-2-klein) for Nova — no npm needed.

Credentials: env CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN
or `~/.cf-ai-suite/credentials.json` ({"account_id", "api_token"}), written by the operator with
`node <cf-ai-suite>/setup.mjs`. The token is never printed or logged.

Free plan: 10,000 neurons/day (reset 00:00 UTC). klein-4b ≈ 104 neurons per 1024² image.
A local daily cap (config/marketing.json → cloudflare.maxImagesPerDay) keeps us well inside it.

Usage:
  cf_image.py check
  cf_image.py generate "<prompt>" <out.png> [--size 1080x1920] [--model klein-4b|klein-9b] [--seed N]
Exit codes: 0 ok, 2 usage/not configured, 3 daily cap reached, 1 API error.
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(ENGINE_DIR)
USAGE_PATH = os.path.join(PROJECT_ROOT, "collaboration", "media", "cf_usage.json")
MARKETING_CFG = os.path.join(PROJECT_ROOT, "config", "marketing.json")
API_BASE = "https://api.cloudflare.com/client/v4"
MODELS = {
    "klein-4b": "@cf/black-forest-labs/flux-2-klein-4b",
    "klein-9b": "@cf/black-forest-labs/flux-2-klein-9b",
}
NEURONS_PER_MP = {"klein-4b": 104.0, "klein-9b": 1364.0}  # per 1024x1024
DEFAULT_MAX_PER_DAY = 40


def credentials():
    acct = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "")
    if not (acct and token):
        home = os.environ.get("CF_AI_SUITE_HOME") or os.path.join(os.path.expanduser("~"), ".cf-ai-suite")
        real_home = os.path.join("/Users", os.environ.get("USER", ""), ".cf-ai-suite")
        for base in (home, real_home):
            try:
                with open(os.path.join(base, "credentials.json"), "r", encoding="utf-8") as f:
                    data = json.load(f)
                acct = acct or data.get("account_id", "")
                token = token or data.get("api_token", "")
                if acct and token:
                    break
            except Exception:
                continue
    return (acct, token) if acct and token else (None, None)


def _max_per_day():
    try:
        with open(MARKETING_CFG, "r", encoding="utf-8") as f:
            return int(json.load(f).get("cloudflare", {}).get("maxImagesPerDay", DEFAULT_MAX_PER_DAY))
    except Exception:
        return DEFAULT_MAX_PER_DAY


def _usage_today():
    day = time.strftime("%Y-%m-%d", time.gmtime())
    try:
        with open(USAGE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
    if data.get("day") != day:
        data = {"day": day, "images": 0, "neurons": 0.0}
    return data


def _record(neurons):
    data = _usage_today()
    data["images"] += 1
    data["neurons"] = round(data["neurons"] + neurons, 1)
    os.makedirs(os.path.dirname(USAGE_PATH), exist_ok=True)
    tmp = USAGE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, USAGE_PATH)
    return data


def _clamp(v):
    v = max(256, min(2048, int(v)))
    return int(round(v / 16.0) * 16)


def _multipart(fields):
    boundary = "ajans" + uuid.uuid4().hex
    body = b""
    for k, v in fields.items():
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n").encode("utf-8")
    body += f"--{boundary}--\r\n".encode("utf-8")
    return body, f"multipart/form-data; boundary={boundary}"


def generate(prompt, out_path, width=1080, height=1920, model="klein-4b", seed=None):
    acct, token = credentials()
    if not acct:
        return {"ok": False, "code": 2, "error": "Cloudflare not configured (operator: run cf-ai-suite setup.mjs)."}
    used = _usage_today()
    cap = _max_per_day()
    if used["images"] >= cap:
        return {"ok": False, "code": 3, "error": f"Daily Cloudflare image cap reached ({cap})."}
    if model not in MODELS:
        return {"ok": False, "code": 2, "error": f"Unknown model {model}; use klein-4b or klein-9b."}
    w, h = _clamp(width), _clamp(height)
    fields = {"prompt": prompt[:2048], "width": str(w), "height": str(h)}
    if seed is not None:
        fields["seed"] = str(seed)
    body, ctype = _multipart(fields)
    req = urllib.request.Request(f"{API_BASE}/accounts/{acct}/ai/run/{MODELS[model]}", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            raw = res.read()
            rtype = res.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode("utf-8", "replace").replace(token, "***")
        return {"ok": False, "code": 1, "error": f"HTTP {e.code}: {detail}"}
    except Exception as e:
        return {"ok": False, "code": 1, "error": str(e).replace(token, "***")}
    if "json" in rtype:
        data = json.loads(raw.decode("utf-8"))
        img = (data.get("result") or {}).get("image") or data.get("image")
        if not img:
            return {"ok": False, "code": 1, "error": "No image in response: " + json.dumps(data)[:200]}
        raw = base64.b64decode(img)
    if not (raw[:4] == b"\x89PNG" or raw[:3] == b"\xff\xd8\xff" or raw[8:12] == b"WEBP"):
        return {"ok": False, "code": 1, "error": "Response is not an image."}
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(raw)
    neurons = NEURONS_PER_MP[model] * (w * h) / (1024 * 1024)
    usage = _record(neurons)
    return {"ok": True, "path": os.path.abspath(out_path), "width": w, "height": h, "model": MODELS[model],
            "neurons": round(neurons, 1), "imagesToday": usage["images"], "capPerDay": cap}


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "check":
        acct, _ = credentials()
        used = _usage_today()
        if not acct:
            print("❌ Cloudflare not configured. Operator: set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN (see engine/cf_image.py)")
            return 2
        print(f"✅ Cloudflare Workers AI configured (account {acct[:6]}…). Images today: {used['images']}/{_max_per_day()}")
        return 0
    if argv[0] == "generate" and len(argv) >= 3:
        prompt, out = argv[1], argv[2]
        opts = {"width": 1080, "height": 1920, "model": "klein-4b", "seed": None}
        rest = argv[3:]
        for i, a in enumerate(rest):
            if a == "--size" and i + 1 < len(rest):
                opts["width"], opts["height"] = (int(x) for x in rest[i + 1].lower().split("x"))
            elif a == "--model" and i + 1 < len(rest):
                opts["model"] = rest[i + 1]
            elif a == "--seed" and i + 1 < len(rest):
                opts["seed"] = int(rest[i + 1])
        res = generate(prompt, out, **opts)
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else res.get("code", 1)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
