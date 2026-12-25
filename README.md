<p align="center"><img src="docs/images/cover.png" alt="AJANS: ten AI agents, one operator and a live office dashboard"></p>

<p align="center"><b>AI agents build, you decide.</b></p>

<p align="center"><a href="#quick-start">Quick start</a> · <a href="#how-it-works">How it works</a> · <a href="#the-agents">The agents</a> · <a href="#the-dashboard">The dashboard</a> · <a href="#safety">Safety</a></p>

AJANS is a multi-agent software studio that runs on the model subscriptions and free API quotas you already have.
A lead agent plans the work and hands out tasks. Nine specialist agents design, build, review, test and market the
product. One human operator watches and steers everything from a local web dashboard.

It has been used to build a production Flutter and Firebase app: more than 350 board tasks across 22 waves of work,
with security reviews, QA gates, simulator screenshots and marketing material along the way.

## Contents

- [Why it exists](#why-it-exists)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [The agents](#the-agents)
- [Accounts and routing](#accounts-and-routing)
- [Free models through FreeLLMAPI](#free-models-through-freellmapi)
- [The dashboard](#the-dashboard)
- [Game Center](#game-center)
- [Safety](#safety)
- [Tests](#tests)
- [Repository layout](#repository-layout)
- [License](#license)

## Why it exists

Three practical problems shaped the design.

| Problem | What AJANS does about it |
|---|---|
| Subscriptions have 5-hour and weekly limits. Using one account at a time burns through each window in turn. | An account pool sends tasks to several accounts in parallel, so their 5-hour windows run down together. Cooldowns, failover and requeueing are automatic. |
| Not every task needs the strongest model. | The lead agent tags each task `light`, `standard` or `heavy`. The router picks a cheap model for light work and the best model only for heavy work. |
| Autonomous agents break things. | Git checkpoints before risky work, rollbacks limited to the files a failed task touched, a QA gate, a security reviewer, and operator approval for anything that would be published. |

## Requirements

- macOS or Linux, Python 3.9 or newer, Node.js 18 or newer, and `tmux`.
- At least one model source:
  - [Antigravity CLI](docs/README_AGY.md) (`agy`), signed in with a Google account. No API key needed.
  - Claude Code CLI.
  - An API key for Gemini, OpenAI, Anthropic, OpenRouter, DeepSeek, Groq or xAI.
  - A local [FreeLLMAPI](https://github.com/tashfeenahmed/freellmapi) gateway.
  - A local Ollama install.

## Quick start

```bash
git clone https://github.com/yenicibaha/ajans.git
cd ajans
cp .env.example .env     # optional: API keys; CLI logins work without it
./setup_and_run.sh --turbo
```

Open `http://localhost:3333`, write a directive for the lead agent, and the team picks it up.

To run only the dashboard:

```bash
./run_dashboard.sh
```

## How it works

```mermaid
flowchart LR
    OP([Operator]) -->|directive| LEO[Leo, lead]
    LEO -->|task + effort| Q[(command queue)]
    Q --> W[Specialists: design, backend, frontend,<br/>security, QA, devops]
    W -->|report| LEO
    W -.->|model call| POOL[Account pool:<br/>paid Gemini, free Gemini,<br/>Claude CLI, FreeLLMAPI]
    LEO --> MKT[Marketing: Nova, Iris, Kai]
    MKT -->|scripts, posters, video<br/>for approval| OP
```

- **Hub and spoke.** Leo is the only agent that plans. He keeps the task board, dispatches small self-contained
  tasks (`engine/agy_ctl.py`) and reviews the reports. Specialists use no quota while they wait.
- **Locked task claims.** Workers claim a command atomically and hold it under a lease. Work left behind by a crashed
  worker is recovered. A task that fails twice goes back to the operator instead of looping.
- **Knowledge graph** (`engine/graphify_mem.py`). A deterministic map of files, endpoints and tables plus a ledger of
  finished tasks, so agents do not redo work or carry the whole repository in their context.
- **Git safety net** (`engine/git_ops.py`). Checkpoints before risky work, Conventional Commits with a short technical
  summary, and one-click rollback from the dashboard.
- **Heavy-job lock** (`engine/heavy_lock.py`). Simulators, Flutter builds, Firebase emulators and video renders run one
  at a time, so ten agents can share one laptop.

## The agents

| Agent | Role | Responsibility |
|---|---|---|
| Leo | `lead` | Plans waves, keeps the board, dispatches tasks with an effort level, reviews and commits |
| Maya | `designer` | Design system, tokens, accessibility, Apple HIG checks |
| Vera | `security` | Threat reviews, auth and Firestore rules, secret hygiene |
| Brock | `backend` | APIs, Cloud Functions, data model, unit tests |
| Faye | `frontend` | App UI in Flutter or web, widget tests |
| Quinn | `qa` | QA gate, integration and regression tests |
| Dex | `devops` | CI, builds, release readiness |
| Nova | `media` | Campaign plans, slogan posters, video scripts |
| Iris | `scout` | Runs the real app in a simulator against local emulators and captures current screens |
| Kai | `director` | Renders video scripts with Remotion, only after the operator approves them |

`backend` and `frontend` can run two workers each on a shared queue. Roles map onto personas, skills and rules from
[affaan-m/ECC](https://github.com/affaan-m/ECC), vendored in `.agents/`.

## Accounts and routing

Accounts and routing live in `config/accounts.json` and are read by `engine/account_pool.py` on every turn.

- **Accounts.** Each Antigravity account runs in its own profile directory, so several Google accounts can be signed
  in at once. Supported plans: Gemini free, Google AI Pro, Google AI Plus, the Claude CLI, and gateway accounts such
  as FreeLLMAPI.
- **Routing.** Every role has an ordered list of rules such as `plan:paid` with `gemini-4-neon-high`, or `freellm`
  with the `opus` slot. Rules that name a plan cover every account on that plan, so a newly added account joins all
  roles without editing the rules.
- **Parallel spread.** For `standard` and `light` tasks, each account offers its own best rule. Idle accounts with the
  most 5-hour quota left go first. `heavy` tasks keep strict rule order, best model first.
- **Live quota.** Remaining 5-hour and weekly quota is read from each account every few minutes. An account is skipped
  while it is below its threshold or on cooldown.
- **Sign-in handling.** If an Antigravity profile is logged out, the call is stopped as soon as it tries to open a
  Google sign-in page, and the account is parked. It comes back by itself once the profile signs in again.
- **New accounts.** An account added from the dashboard starts disabled. It turns on after its profile signs in. A
  profile signed in to a Google account that is already in the pool stays off, because it would only share that
  account's quota.

Command line equivalents:

```bash
python3 engine/account_pool.py status              # cooldowns and in-flight work
python3 engine/account_pool.py quota --refresh     # live quota per account
python3 engine/account_pool.py add pro             # add a Google AI Pro profile (free | pro | plus)
python3 engine/account_pool.py login gemini-pro-1  # sign it in
python3 engine/account_pool.py route qa up 1       # move the qa role's second rule up (0-based index)
```

More detail: [docs/README_ACCOUNT_POOL.md](docs/README_ACCOUNT_POOL.md).

## Free models through FreeLLMAPI

When paid quota runs low, AJANS falls back to free models through a local
[FreeLLMAPI](https://github.com/tashfeenahmed/freellmapi) gateway on `127.0.0.1:31415`. The gateway pools free
provider keys such as NVIDIA NIM, Kilo, Groq, OpenRouter and Google AI Studio.

- **Pinned slots.** Agents ask the gateway for its `opus`, `sonnet` and `haiku` slots (`gateway.slots` in
  `config/accounts.json`), never for `auto`. Each slot is pinned in FreeLLMAPI, for example `opus` to Kimi K3.1 Pro on
  NVIDIA NIM, so hard work gets a strong model rather than whatever the router picks.
- **Real model names.** A pass-through meter (`engine/freellm_meter.py`, port `31416`) reads the gateway's
  `X-Routed-Via` header. The dashboard shows the model an agent actually ran, for example `moonshotai/kimi-k3.1-pro`,
  instead of the slot it asked for, together with the rate limit and monthly usage per provider key. The meter never
  stores request bodies or keys.
- **Starts on demand.** If the FreeLLMAPI app is not running, AJANS opens it in the background.

Setup: install FreeLLMAPI, add provider keys on its Keys page, pin the slots, and put its key in `.env` as
`FREELLMAPI_KEY`.

## The dashboard

`dashboard/` is a Node server with a single-page UI on `http://localhost:3333`.

- **Office view.** Agents move from the lounge to their desks while they work. Click an agent for its log or to switch
  its model.
- **Account cards.** The signed-in Google email, 5-hour and weekly quota with the time each one resets, cooldowns, and
  which agents use the account. Gateway cards show the routed model, rate limit and monthly usage.
- **Add, enable, disable.** Add a Gemini Free, Pro or Plus account in one click. AJANS creates the profile and opens a
  sign-in window.
- **Model priority per agent.** Each agent's ordered rules, with buttons to move, remove or add a rule. Changes apply
  on the agent's next turn.
- **Work progress.** Board completion per wave, active commands, and git commits with rollback.
- **Marketing desk.** Approve or reject video scripts (choosing Sonnet or Opus for the render), posters and final
  videos.
- **Collapsible panels.** Any panel can be folded away. The layout is remembered across reloads.
- **Phone control.** A small web app over a Cloudflare tunnel for steering the studio and installing builds from a
  phone ([guide](docs/README_MOBILE_CONTROL.md)).

## Game Center

Game Center is a smaller second studio for Unity 6 (C#) games. It shares the account pool and
cooldowns with AJANS but is organised differently.

| | App studio | Game Center |
|---|---|---|
| Producer | Leo, an AJANS agent | Claude in Claude Code, talking to the operator |
| Workers | Specialists in tmux panes | Gemini specialists for gameplay, physics, tools, QA and design, run as Antigravity sub-agents |
| Isolation | Scoped rollback in one checkout | One git worktree and branch per task; the producer reviews each branch before merging |
| Limits | QA gate and security review | Per-role path allowlists. Agents never edit Unity scenes, prefabs, `.meta` files or project settings; they describe the editor steps instead |

The Game Center server lives in the game's own repository (`studio/`, port `3340`). The dashboard's Game Center tab
shows its office, tasks and accounts next to the app studio.

## Safety

- Nothing is published without the operator. Agents never post. Scripts, posters and videos wait for approval.
- A failed task restores only the files it changed. Marketing roles never touch the app repository.
- A task gets at most two fix rounds, then it goes to the operator.
- `.env` is ignored by git, and a test fails if it is ever tracked. Gateway keys are passed through environment
  variables, never on the command line or in logs. Signed-in emails are kept in an untracked state file.

## Tests

```bash
python3 tests/test_multi_ai_engine.py   # engine unit tests
python3 tests/qa_gate.py                # repository QA gate
```

Both run before every push.

## Repository layout

```text
engine/         orchestration, workers, account pool, git operations, marketing pipeline
dashboard/      Node server and the single-page dashboard
prompts/        role prompts
config/         accounts.json (accounts and routing), marketing.json
collaboration/  shared studio state: board, requests, reviews, memory
tests/          engine unit tests and QA gate
.agents/        ECC personas, skills and rules
docs/           provider guides (several are written in Turkish)
```

Provider guides: [Antigravity](docs/README_AGY.md), [Claude](docs/README_CLAUDE.md), [Gemini](docs/README_GEMINI.md),
[OpenAI](docs/README_OPENAI.md), [OpenRouter](docs/README_OPENROUTER.md),
[DeepSeek, Grok, Groq](docs/README_DEEPSEEK_GROK_GROQ.md), [Ollama](docs/README_OLLAMA_LOCAL.md),
[Cursor and Windsurf](docs/README_CURSOR_WINDSURF.md).

## License

[MIT](LICENSE)
