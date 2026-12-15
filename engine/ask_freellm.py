#!/usr/bin/env python3
"""Ask a FreeLLM model (FreeLLMAPI on 127.0.0.1:31415) a question about local files or piped text.

The manager uses this for cheap reading work (summarising logs, reports and diffs) so the
operator's Claude quota is kept for decisions, reviews and deploys.

  python3 engine/ask_freellm.py "Which tests failed and why?" --file /tmp/test.log
  git diff | python3 engine/ask_freellm.py "Summarise this diff in 5 bullets"
  python3 engine/ask_freellm.py "..." --model opus     # opus = Kimi K3.1 Pro, sonnet = free auto (default)

The key is read from .env (FREELLMAPI_KEY) and never printed.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BASE_URL = os.environ.get("FREELLMAPI_BASE_URL", "http://127.0.0.1:31415")
MODELS = {"sonnet": "claude-sonnet-4-5", "opus": "claude-opus-4-1"}
MAX_INPUT_CHARS = 200_000


def read_key():
    key = os.environ.get("FREELLMAPI_KEY", "").strip()
    if key:
        return key
    env_path = os.path.join(ROOT, ".env")
    try:
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                if line.startswith("FREELLMAPI_KEY="):
                    return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def build_context(files, stdin_text):
    parts = []
    for path in files:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                parts.append(f"=== FILE: {path} ===\n{f.read()}")
        except OSError as exc:
            parts.append(f"=== FILE: {path} (unreadable: {exc}) ===")
    if stdin_text:
        parts.append(f"=== INPUT ===\n{stdin_text}")
    text = "\n\n".join(parts)
    if len(text) > MAX_INPUT_CHARS:
        text = text[:MAX_INPUT_CHARS // 2] + "\n\n[... middle cut ...]\n\n" + text[-MAX_INPUT_CHARS // 2:]
    return text


def ask(question, context, model, max_tokens, timeout):
    key = read_key()
    if not key:
        raise SystemExit("FREELLMAPI_KEY is missing (set it in .env).")
    prompt = question if not context else f"{question}\n\nAnswer only from the material below. Be concise.\n\n{context}"
    body = json.dumps({
        "model": MODELS.get(model, model),
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    req = urllib.request.Request(
        f"{BASE_URL}/v1/messages", data=body, method="POST",
        headers={"content-type": "application/json", "x-api-key": key, "anthropic-version": "2023-06-01"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise SystemExit(f"FreeLLM error {exc.code}: {detail}")
    except urllib.error.URLError as exc:
        raise SystemExit(f"FreeLLMAPI is not reachable at {BASE_URL} ({exc.reason}). Open the FreeLLMAPI app.")
    text = "".join(c.get("text", "") for c in data.get("content", []) if c.get("type") == "text")
    return text.strip(), data.get("model", "")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("question")
    ap.add_argument("--file", action="append", default=[], help="file to include (repeatable)")
    ap.add_argument("--model", default="sonnet", help="sonnet (free auto, default) or opus (Kimi K3.1 Pro)")
    ap.add_argument("--max-tokens", type=int, default=1500)
    ap.add_argument("--timeout", type=int, default=240)
    args = ap.parse_args()
    stdin_text = "" if sys.stdin.isatty() else sys.stdin.read()
    answer, served_by = ask(args.question, build_context(args.file, stdin_text), args.model, args.max_tokens, args.timeout)
    print(answer)
    if served_by:
        print(f"\n[freellm: {served_by}]", file=sys.stderr)


if __name__ == "__main__":
    main()
