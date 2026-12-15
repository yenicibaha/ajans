#!/usr/bin/env python3
"""FreeLLMAPI meter: a pass-through proxy that records which model the gateway really used.

Claude Code CLI (and the voiceover helper) talk to `http://127.0.0.1:31416` instead of the gateway at
`:31415`. Every request is forwarded unchanged and streamed back; the meter only reads response headers
(`X-Routed-Via`, `X-RateLimit-*`, `X-Fallback-Attempts`) and refreshes `/v1/usage` once a minute, then writes
`collaboration/metrics/freellm_live.json` for the dashboard's account card. Nothing is stored about the
request body except the requested model name, and the API key is never written anywhere.

  python3 engine/freellm_meter.py [--port 31416] [--upstream http://127.0.0.1:31415]
"""
import argparse
import http.client
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(ENGINE_DIR)
LIVE_PATH = os.path.join(PROJECT_ROOT, "collaboration", "metrics", "freellm_live.json")
DEFAULT_PORT = 31416
DEFAULT_UPSTREAM = "http://127.0.0.1:31415"
RECORDED_PATHS = ("/v1/messages", "/v1/chat/completions", "/v1/completions", "/v1/responses",
                  "/v1/audio/speech", "/v1/tts")
HOP_HEADERS = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade",
               "proxy-authorization", "proxy-authenticate", "host", "content-length"}
ROLE_HEADER = "x-ajans-role"
USAGE_EVERY_S = 60
RECENT_MAX = 20

_lock = threading.Lock()
_state = {"updatedAt": 0, "last": None, "byRole": {}, "recent": [], "rateLimit": None, "usage": None}
_last_auth = {"value": None}


def _write_state():
    os.makedirs(os.path.dirname(LIVE_PATH), exist_ok=True)
    tmp = f"{LIVE_PATH}.tmp.{os.getpid()}.{threading.get_ident()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_state, f, indent=2)
    os.replace(tmp, LIVE_PATH)


def _load_state():
    try:
        with open(LIVE_PATH, "r", encoding="utf-8") as f:
            prev = json.load(f)
        for k in _state:
            if k in prev:
                _state[k] = prev[k]
    except Exception:
        pass


def routed_from_headers(headers):
    """`X-Routed-Via: kilo/nvidia/nemotron-...:free` -> ("kilo", "nvidia/nemotron-...:free")."""
    via = (headers.get("X-Routed-Via") or "").strip()
    if not via:
        return None, None
    platform, _, model = via.partition("/")
    return platform or None, model or via


def record(path, requested, role, status, headers, now=None):
    now = now or time.time()
    platform, model = routed_from_headers(headers)
    entry = {"at": now, "path": path, "requested": requested, "role": role or "", "status": status,
             "platform": platform, "model": model,
             "fallbacks": int(headers.get("X-Fallback-Attempts") or 0)}
    rl = None
    if headers.get("X-RateLimit-Limit"):
        try:
            rl = {"limit": int(headers["X-RateLimit-Limit"]), "remaining": int(headers.get("X-RateLimit-Remaining") or 0),
                  "resetAt": int(headers.get("X-RateLimit-Reset") or 0), "at": now}
        except ValueError:
            rl = None
    with _lock:
        if model:
            _state["last"] = entry
            if role:
                _state["byRole"][role] = entry
        _state["recent"] = ([entry] + _state["recent"])[:RECENT_MAX]
        if rl:
            _state["rateLimit"] = rl
        _state["updatedAt"] = now
        _write_state()
    return entry


def refresh_usage(upstream, auth):
    u = urlparse(upstream)
    conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=10)
    try:
        conn.request("GET", "/v1/usage", headers={"Authorization": auth})
        resp = conn.getresponse()
        body = resp.read()
        if resp.status != 200:
            return None
        usage = json.loads(body)
    finally:
        conn.close()
    with _lock:
        _state["usage"] = usage
        _state["usage"]["fetchedAt"] = time.time()
        _write_state()
    return usage


def _usage_loop(upstream):
    while True:
        auth = _last_auth["value"] or (f"Bearer {os.environ['FREELLMAPI_KEY']}" if os.environ.get("FREELLMAPI_KEY") else None)
        if auth:
            try:
                refresh_usage(upstream, auth)
            except Exception:
                pass
        time.sleep(USAGE_EVERY_S)


def make_handler(upstream):
    up = urlparse(upstream)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _proxy(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else None
            role = self.headers.get(ROLE_HEADER) or ""
            fwd = {k: v for k, v in self.headers.items() if k.lower() not in HOP_HEADERS and k.lower() != ROLE_HEADER}
            if self.headers.get("Authorization"):
                _last_auth["value"] = self.headers["Authorization"]
            requested = ""
            if body and self.path.split("?")[0] in RECORDED_PATHS:
                try:
                    requested = str(json.loads(body).get("model") or "")
                except Exception:
                    requested = ""
            conn = http.client.HTTPConnection(up.hostname, up.port or 80, timeout=900)
            try:
                conn.request(self.command, self.path, body=body, headers=fwd)
                resp = conn.getresponse()
            except Exception as exc:
                conn.close()
                msg = json.dumps({"error": {"type": "meter_upstream_error", "message": str(exc)[:200]}}).encode()
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(msg)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(msg)
                self.close_connection = True
                return
            if self.path.split("?")[0] in RECORDED_PATHS:
                try:
                    record(self.path.split("?")[0], requested, role, resp.status, resp.headers)
                except Exception as exc:
                    print(f"meter: could not record {self.path}: {exc!r}", file=sys.stderr, flush=True)
            # Close-delimited body: streams SSE chunk by chunk without re-framing.
            self.send_response(resp.status, resp.reason)
            for k, v in resp.getheaders():
                if k.lower() not in HOP_HEADERS:
                    self.send_header(k, v)
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                while True:
                    chunk = resp.read1(65536) if hasattr(resp, "read1") else resp.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                conn.close()
                self.close_connection = True

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = _proxy

    return Handler


def port_open(port, host="127.0.0.1", timeout=0.3):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def main(argv):
    ap = argparse.ArgumentParser(description="FreeLLMAPI pass-through meter")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--upstream", default=DEFAULT_UPSTREAM)
    args = ap.parse_args(argv)
    if port_open(args.port):
        print(f"freellm_meter already listening on {args.port}")
        return 0
    _load_state()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(args.upstream))
    srv.daemon_threads = True
    threading.Thread(target=_usage_loop, args=(args.upstream,), daemon=True).start()
    print(f"freellm_meter on 127.0.0.1:{args.port} -> {args.upstream}")
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
