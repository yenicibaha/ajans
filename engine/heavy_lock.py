#!/usr/bin/env python3
"""Studio-wide "heavy job" slot: only one CPU/GPU-heavy build or test runs at a time.

Agents get `engine/shims` prepended to PATH (see account_pool.env_for_account). The shims
route `flutter`, `xcodebuild`, `xcrun`, `firebase`, `npx` and `npm` through `shim`, which decides
whether the invocation is heavy (Flutter test/build/run/drive, Xcode builds, Simulator boots,
Firebase emulators, Remotion renders) and, if so, waits for the shared slot before running the real binary.
Iris (`scout`) runs her whole simulator + emulator capture through `heavy_lock.py run --`, and Kai
(`director`) renders through `npx remotion render` / `npm run <script with remotion render>`, so
simulator, Flutter and Remotion work never overlap.

- The slot is an fcntl lock: the kernel releases it when the holder dies, so it never goes stale.
- Re-entrant: children of a holder (e.g. `flutter test` inside `firebase emulators:exec`) get
  AJANS_HEAVY_LOCK_HELD=1 and run straight through, so nested jobs cannot deadlock.
- Waiters give up after HEAVY_LOCK_MAX_WAIT seconds and run anyway, so a stuck holder never
  blocks the studio forever.
- Outside agents (AJANS_AGENT unset) the shims are pure passthrough.

CLI:
  heavy_lock.py status
  heavy_lock.py run -- <cmd> [args...]     # force-run a command inside the slot
  heavy_lock.py shim <tool> [args...]      # used by engine/shims/*
"""
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import time

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(ENGINE_DIR)
SHIM_DIR = os.path.join(ENGINE_DIR, "shims")
METRICS_DIR = os.path.join(PROJECT_ROOT, "collaboration", "metrics")
LOCK_PATH = os.environ.get("AJANS_HEAVY_LOCK_PATH") or os.path.join(METRICS_DIR, "heavy_job.lock")
HELD_ENV = "AJANS_HEAVY_LOCK_HELD"
POLL_SECONDS = 3.0
NOTICE_EVERY_SECONDS = 60.0

FLUTTER_HEAVY = {"test", "build", "run", "drive", "install"}
XCODEBUILD_LIGHT = {"-version", "-showsdks", "-list", "-showBuildSettings", "-showdestinations",
                    "-help", "-usage", "-license", "-checkFirstLaunchStatus", "-runFirstLaunch"}
NPM_SCRIPT_CMDS = {"test", "t", "run", "run-script"}


def max_wait_seconds():
    try:
        return float(os.environ.get("HEAVY_LOCK_MAX_WAIT", "2700"))
    except ValueError:
        return 2700.0


def _state_path():
    return LOCK_PATH + ".json"


def _say(msg):
    sys.stderr.write(f"[ajans heavy-slot] {msg}\n")
    sys.stderr.flush()


def read_state():
    try:
        with open(_state_path(), "r", encoding="utf-8") as f:
            st = json.load(f)
    except Exception:
        return None
    pid = st.get("pid")
    try:
        os.kill(int(pid), 0)
    except Exception:
        return None
    return st


def _write_state(cmd):
    st = {
        "pid": os.getpid(),
        "role": os.environ.get("AJANS_ROLE") or "unknown",
        "cmd": " ".join(cmd)[:200],
        "since": time.time(),
    }
    tmp = _state_path() + f".tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f)
    os.replace(tmp, _state_path())


def _clear_state():
    st = read_state()
    if st is None or st.get("pid") == os.getpid():
        try:
            os.remove(_state_path())
        except OSError:
            pass


def acquire(cmd, max_wait=None):
    """Return an open fd holding the slot, or None when the wait timed out."""
    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    fd = os.open(LOCK_PATH, os.O_RDWR | os.O_CREAT, 0o644)
    max_wait = max_wait_seconds() if max_wait is None else max_wait
    start = time.time()
    last_notice = -NOTICE_EVERY_SECONDS
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _write_state(cmd)
            if time.time() - start > 1:
                _say(f"slot acquired after {int(time.time() - start)}s: {' '.join(cmd)[:120]}")
            return fd
        except BlockingIOError:
            pass
        waited = time.time() - start
        if waited >= max_wait:
            _say(f"waited {int(waited)}s; running anyway so the studio is never blocked.")
            os.close(fd)
            return None
        if waited - last_notice >= NOTICE_EVERY_SECONDS:
            st = read_state() or {}
            held = int(time.time() - st.get("since", time.time()))
            _say(f"another heavy job is running ({st.get('role', '?')}: {st.get('cmd', '?')[:90]}, {held}s). "
                 f"Waiting so builds/tests run one at a time; do not cancel this command.")
            last_notice = waited
        time.sleep(POLL_SECONDS)


def release(fd):
    if fd is None:
        return
    _clear_state()
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def run_in_slot(cmd):
    """Run cmd (list) inside the slot, forwarding signals and the exit code."""
    if os.environ.get(HELD_ENV) == "1":
        return _exec_or_run(cmd, None)
    fd = acquire(cmd)
    try:
        return _exec_or_run(cmd, fd)
    finally:
        release(fd)


def _exec_or_run(cmd, fd):
    env = dict(os.environ)
    env[HELD_ENV] = "1"
    try:
        proc = subprocess.Popen(cmd, env=env)  # close_fds default: children never inherit the lock fd
    except FileNotFoundError:
        _say(f"command not found: {cmd[0]}")
        return 127

    def _forward(signum, _frame):
        try:
            proc.send_signal(signum)
        except Exception:
            pass

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _forward)
    rc = proc.wait()
    return 128 - rc if rc < 0 else rc  # negative = killed by signal


# ── shim classification ─────────────────────────────────────────────────────

def _first_positional(args):
    for a in args:
        if not a.startswith("-"):
            return a
    return None


def _npm_script_uses_emulators(args):
    sub = _first_positional(args)
    if sub not in NPM_SCRIPT_CMDS:
        return False
    if sub in ("test", "t"):
        name = "test"
    else:
        rest = args[args.index(sub) + 1:]
        name = _first_positional(rest)
        if not name:
            return False
    prefix = None
    for i, a in enumerate(args):
        if a in ("--prefix", "-C") and i + 1 < len(args):
            prefix = args[i + 1]
    pkg = os.path.join(prefix or os.getcwd(), "package.json")
    try:
        with open(pkg, "r", encoding="utf-8") as f:
            scripts = json.load(f).get("scripts", {})
    except Exception:
        return False
    return "emulators:" in str(scripts.get(name, ""))


def _npm_script_renders_remotion(args):
    sub = _first_positional(args)
    if sub not in ("run", "run-script"):
        return False
    rest = args[args.index(sub) + 1:]
    name = _first_positional(rest)
    if not name:
        return False
    try:
        with open(os.path.join(os.getcwd(), "package.json"), "r", encoding="utf-8") as f:
            script = str(json.load(f).get("scripts", {}).get(name, ""))
    except Exception:
        return False
    return "remotion render" in script


def is_heavy(tool, args):
    if tool == "flutter":
        return _first_positional(args) in FLUTTER_HEAVY
    if tool == "xcodebuild":
        return bool(args) and not any(a in XCODEBUILD_LIGHT for a in args)
    if tool in ("firebase", "npx"):
        if tool == "npx" and "remotion" in args and "render" in args:
            return True
        return any(a.startswith("emulators:start") or a.startswith("emulators:exec") for a in args)
    if tool == "npm":
        return _npm_script_uses_emulators(args) or _npm_script_renders_remotion(args)
    if tool == "xcrun":
        # Booting a Simulator or an xcodebuild through xcrun is heavy; screenshots/listing stay light.
        if args[:2] == ["simctl", "boot"]:
            return True
        if args and args[0] == "xcodebuild":
            return is_heavy("xcodebuild", args[1:])
        return False
    return False


def resolve_real(tool):
    shim = os.path.realpath(SHIM_DIR)
    parts = [p for p in os.environ.get("PATH", "").split(os.pathsep)
             if p and os.path.realpath(p) != shim]
    return shutil.which(tool, path=os.pathsep.join(parts))


def shim_main(tool, args):
    real = resolve_real(tool)
    if not real:
        _say(f"{tool}: real binary not found on PATH")
        return 127
    cmd = [real] + args
    if os.environ.get("AJANS_AGENT") != "1" or os.environ.get(HELD_ENV) == "1" or not is_heavy(tool, args):
        os.execv(real, cmd)
    return run_in_slot(cmd)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "status":
        st = read_state()
        if not st:
            print("Heavy slot: free")
        else:
            print(f"Heavy slot: held by {st.get('role')} (pid {st.get('pid')}) for "
                  f"{int(time.time() - st.get('since', time.time()))}s: {st.get('cmd')}")
        return 0
    if argv[0] == "run":
        cmd = argv[2:] if len(argv) > 1 and argv[1] == "--" else argv[1:]
        if not cmd:
            print("usage: heavy_lock.py run -- <cmd> [args...]")
            return 2
        return run_in_slot(cmd)
    if argv[0] == "shim" and len(argv) >= 2:
        return shim_main(argv[1], argv[2:])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
