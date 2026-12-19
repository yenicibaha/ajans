# Multi-Account Pool & Role Routing

AJANS spreads work across every AI subscription you own instead of draining one account until it hits quota.

| Account id | CLI | Plan | Default use |
|---|---|---|---|
| `claude` | Claude Code CLI (`claude -p`) | subscription | Leo (lead, Opus), Vera (security, Sonnet) |
| `gemini-paid` | `agy`, your normal login | paid | Maya (designer), fallback for everyone |
| `gemini-free-1..3` | `agy`, isolated profile HOME | free | Brock, Faye, Quinn, Dex, Nova (rotated) |

Routing lives in [`config/accounts.json`](../config/accounts.json): each role has an ordered list of `{"use", "model"}` rules.
`use` can be an account id, `plan:free` (rotates all free accounts) or `kind:agy` / `kind:claude_cli`.

## One-time setup

```bash
python3 engine/account_pool.py setup                 # config + isolated profile dirs
python3 engine/account_pool.py login gemini-free-1   # sign in with free Google account #1
python3 engine/account_pool.py login gemini-free-2
python3 engine/account_pool.py login gemini-free-3
python3 engine/account_pool.py login claude          # type /login inside Claude Code
python3 engine/account_pool.py verify                # every account should show ✅
```

`gemini-paid` uses your existing `agy` login in your real HOME. If that login is actually a free account,
swap the `home` values in `config/accounts.json` so the paid account is the one with `"home": null`.

## How it behaves

- **Earliest-weekly-reset priority:** accounts whose weekly quota resets soonest (`weekly.resetAt`) are consumed first so expiring weekly quota is used before later-resetting accounts; ties break by least in-flight and least recently used.
- **Shared cooldowns:** a quota error cools down that account+model for every worker
  (`collaboration/metrics/account_pool_state.json`); a login or Claude usage-limit error cools down the whole account.
- **No wasted work:** if every account is cooling down, the task is requeued until the first one frees up — no rollback, no ERROR.
- **Orphan recovery:** a `RUNNING` command whose worker died (or exceeded `AJANS_COMMAND_LEASE_SECONDS`, default 3600)
  is requeued up to `AJANS_MAX_COMMAND_ATTEMPTS` (default 3), then closed with a report so Leo never waits forever.
- **Scoped rollback:** a failed task restores only the tracked files it changed, never other workers' edits.
- **Dashboard model picks** win only when saved after `config/accounts.json`. `python3 engine/account_pool.py unpin` hands control back to the config.
- **Free Tier Mode** (dashboard toggle) limits routing to Gemini Flash/Hydrogen models, so it also skips Claude.

## Free LLM gateway (FreeLLMAPI)

Extra capacity, not a quality upgrade: the best models (Claude Opus/Sonnet, Gemini Hydrogen) stay first in every chain.
The `freellm` account is a `claude_cli` account with a `gateway` block: its Claude Code CLI talks to a local
[FreeLLMAPI](https://github.com/tashfeenahmed/freellmapi) router (`ANTHROPIC_BASE_URL=http://127.0.0.1:31415`) that spreads
requests over the free tiers you add keys for.

- **Where it is used:** scout, qa, devops, frontend, backend, designer, media and default, just before the last-resort
  `gemini-3.8-flash` rule. Never for `lead`, `security` or `director`, and a `sonnet`/`opus` model override
  (`kind:claude_cli`) never lands on a gateway.
- **Video voiceover:** `engine/video_assets.py` reads each approved scene through the same gateway
  (`POST /v1/audio/speech`, `videoAds.tts = "freellm"` with `ttsModel` / `ttsVoice` in `config/marketing.json`).
  If the gateway is down the scenes stay captions-only (ElevenLabs is the fallback when its key is set).
- **Off until ready:** skipped while its port is closed or `FREELLMAPI_KEY` is unset, so nothing changes until you run it.
- **Setup (you):** install and run FreeLLMAPI, add provider keys in its dashboard, map the `sonnet` family to `auto` on
  Keys → Anthropic, put the unified key in `.env` as `FREELLMAPI_KEY=...` (never commit it), restart the engine.
  `python3 engine/account_pool.py login freellm` prints the status.
- **Caveats:** FreeLLMAPI is meant for personal experimentation; each provider's own terms still apply.

## Day-to-day

```bash
python3 engine/account_pool.py status        # cooldowns, in-flight calls, success/fail per account
python3 engine/account_pool.py route lead    # candidate order for a role right now
python3 engine/account_pool.py clear         # clear cooldowns after a quota reset
python3 engine/agy_ctl.py recover            # reclaim orphaned commands manually
```
