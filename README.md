<p align="center"><img src="docs/images/cover.png" alt="AJANS: ten AI agents, one operator and a live office dashboard"></p>

<p align="center"><b>AI agents build, you decide.</b></p>

<p align="center"><a href="#quick-start">Quick start</a> · <a href="#built-on-ecc">Built on ECC</a> · <a href="#using-it">Using it</a> · <a href="#how-it-works">How it works</a> · <a href="#under-the-hood">Under the hood</a> · <a href="#the-agents">The agents</a> · <a href="#the-dashboard">The dashboard</a> · <a href="#safety">Safety</a></p>

AJANS is a multi-agent software studio that runs on the model subscriptions and free API quotas you already have.
A lead agent plans the work and hands out tasks. Nine specialist agents design, build, review, test and market the
product. One human operator watches and steers everything from a local web dashboard.

Its agent knowledge comes from [ECC (Everything Claude Code)](https://github.com/affaan-m/ECC) by Affaan Mustafa. AJANS
adds the parts that turn those personas into a running team: a task queue, account routing, memory, rollback and a
dashboard.

It has been used to build a production Flutter and Firebase app: more than 350 board tasks across 22 waves of work,
with security reviews, QA gates, simulator screenshots and marketing material along the way.

## Contents

- [Why it exists](#why-it-exists)
- [Built on ECC](#built-on-ecc)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Using it](#using-it)
- [How it works](#how-it-works)
- [Under the hood](#under-the-hood)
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

## Built on ECC

[ECC](https://github.com/affaan-m/ECC) is an MIT-licensed collection of agent personas, skills, rules and commands for
coding tools such as Claude Code, Codex and Cursor. AJANS started from it, and a copy is kept in `.agents/`.

| In `.agents/` | Amount | What it is |
|---|---|---|
| `agents/` | 73 | Personas such as planner, security reviewer and TDD guide. 71 come from ECC; `content-scout` and `video-director` were added for AJANS |
| `skills/` | 300+ | Step-by-step know-how: Flutter patterns, security review, SEO, Remotion and many more |
| `rules/` | 22 sets | Coding, testing, security and Git rules: one common set plus sets per language or framework |
| `commands/` | 98 | Ready-made slash commands, mirrored in `workflows/` for tools that read that folder |

**How a persona reaches an agent.** `engine/ecc_loader.py` binds every AJANS role to ECC files. Before a turn, it takes a
short excerpt of the role's main persona (up to 700 characters) and of its first two rules (up to 450 each), so the base
prompt stays small. The skills and commands are not pasted into prompts. They stay on disk for the coding tools that can
read them.

| Role | ECC personas bound to it |
|---|---|
| `lead` | chief-of-staff, architect, planner |
| `designer` | a11y-architect, code-simplifier |
| `security` | security-reviewer, silent-failure-hunter |
| `backend` | code-architect, database-reviewer |
| `frontend` | typescript-reviewer, react-reviewer |
| `qa` | e2e-runner, tdd-guide, pr-test-analyzer |
| `devops` | build-error-resolver, commit-reviewer, harness-optimizer |
| `media` | marketing-agent, seo-specialist |
| `scout` | content-scout, marketing-agent, e2e-runner |
| `director` | video-director, marketing-agent |

**What each side brings**

| ECC | AJANS |
|---|---|
| Who an agent is and which rules it follows | When it runs, on which account and with which model |
| Skills, commands and coding standards | Task queue with leases, retries and reports |
| Works inside one coding tool | Ten roles working at once, each in its own process |
| | Knowledge graph, scoped rollback, heavy-job lock, dashboard and marketing pipeline |

The idea of a code graph as memory is inspired by [Graphify](https://github.com/graphify-labs/graphify). The version here
is a small implementation of its own.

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
./setup_and_run.sh
```

Open `http://localhost:3333`, write a directive for the lead agent, and the team picks it up.

The launcher picks a provider by itself: it uses the first API key it finds in `.env`, then a signed-in `agy`. To choose
one yourself:

```bash
./setup_and_run.sh --agy        # Antigravity CLI, no API key
./setup_and_run.sh --claude     # also: --gemini --openai --deepseek --openrouter --grok --groq
./setup_and_run.sh --ollama     # local models
```

```bash
./run_dashboard.sh              # dashboard only
tmux attach -t ajans-engine     # watch the agents' terminals
./stop_engine.sh                # stop; the board and task history are kept
```

## Using it

1. **Choose a project.** Pick a folder in the dashboard. AJANS detects the stack (Flutter, Node.js with Prisma, web) and
   keeps its own runtime files in its `collaboration/` folder, not in your repository.
2. **Describe the goal.** Write it in `specs/PRD.md`, or send a directive to Leo from the dashboard. Files can be attached.
3. **Leo plans.** He splits the goal into small tasks on the board and gives each one a role and an effort level.
4. **Specialists work.** They wait without using quota, take a task from their queue, do it and report back.
5. **Quinn and Vera check.** Failed work goes back for a fix, or its files are restored.
6. **You decide.** Pause, skip a task, change a model, roll back a commit, or approve a poster or video.

You can also hand a task to a specialist from the terminal:

```bash
python3 engine/agy_ctl.py dispatch --to backend --task-id BE-12 --effort light \
  --instruction "Add input validation to POST /orders and a test for it"
python3 engine/agy_ctl.py status      # waiting and running tasks
python3 engine/agy_ctl.py recover     # take back tasks from crashed workers
```

To fit an agent to your product, put your own prompt in `prompts/local/<role>.md`. It replaces the default one and is
not tracked by Git.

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
  worker is recovered, up to three attempts, and then closed as an error with a report instead of looping.
- **Knowledge graph** (`engine/graphify_mem.py`). A deterministic map of files, endpoints and tables plus a ledger of
  finished tasks, so agents do not redo work or carry the whole repository in their context.
- **Git safety net** (`engine/git_ops.py`). Checkpoints before risky work, Conventional Commits with a short technical
  summary, and one-click rollback from the dashboard.
- **Heavy-job lock** (`engine/heavy_lock.py`). Simulators, Flutter builds, Firebase emulators and video renders run one
  at a time, so ten agents can share one laptop.

## Under the hood

The engine is plain Python and the dashboard is one Node.js server. There is no database, message broker or agent
framework: state lives in JSON files, written to a temporary file first and then moved into place, so a crash cannot
leave half a file behind.

### Life of a task

```mermaid
sequenceDiagram
    participant L as Leo
    participant Q as Queue (JSON files)
    participant W as Specialist
    participant P as Account pool
    participant G as Git
    L->>Q: dispatch (role, task, effort)
    W->>Q: claim under a file lock
    W->>G: checkpoint
    W->>P: which account and model?
    P-->>W: ordered candidates
    W->>W: run the model, edit files, test
    alt success
        W->>Q: report DONE
    else no quota
        W->>Q: requeue with a "not before" time
    else failure
        W->>G: restore only this task's files
        W->>Q: report ERROR
    end
    Q-->>L: unread report
```

### Processes and queue

- `tmux` runs one worker process per role, plus a second one for `backend` and `frontend`: twelve in total.
- Each task is a file, `collaboration/commands/<role>/CMD_….json`, with its state, effort, worker process ID and number of
  attempts.
- A claim happens under an `fcntl` file lock, so two workers of one role never take the same task.
- A running task is taken back when its worker process is gone or its lease (one hour by default) has run out. If the
  board already shows it as done, it is closed and not repeated.

### Choosing an account and a model

`engine/account_pool.py` builds an ordered list for every call:

1. Read the role's rules from `config/accounts.json` and expand names such as `plan:paid` into accounts.
2. Drop accounts that are on cooldown, below the rule's quota limit, or whose plan does not offer the model.
3. For `light` and `standard` tasks, let every account offer one candidate. Order them by free capacity, earliest weekly
   reset, running work and remaining 5-hour quota. Quota that is about to reset is used first.
4. For `heavy` tasks, keep the rule order, best model first.
5. If a call fails, sort the error into a type (quota, sign-in, missing model, other), set a matching cooldown and try the
   next candidate.

### What an agent sees

A prompt is built from four parts: the ECC excerpt, the shared working rules (`prompts/autonomous_rules.md`), the role
prompt, and a short memory digest. The digest lists up to 22 files from the knowledge graph with their endpoints, tables
and symbols, the last eight finished tasks and the latest checkpoint.

The graph is built without a model. Python files are read through their syntax tree; JavaScript, TypeScript, Dart, SQL,
Prisma and OpenAPI files through patterns.

### Undoing work

Before a task, the engine notes which files already have changes. If the task fails, only files that were clean before and
are changed now go back to the last commit. Other agents' unfinished edits are left alone, and new files are kept for
review. Commits made through the engine are scanned for common API key patterns and blocked if one is found.

### Heavy jobs

Small wrappers for `flutter`, `xcodebuild`, `xcrun`, `firebase`, `npx` and `npm` come first in the agents' `PATH`. Light
commands pass straight through. Builds, simulators, emulators and video renders wait for one shared lock, which the
operating system frees if the process dies.

### Remote access

Requests from the same computer need no sign-in. All others need a six-digit PIN or a paired device. The server listens
on all network interfaces and opens a temporary Cloudflare tunnel at start if `cloudflared` is installed, so run it only
on a computer and network you trust.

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

`backend` and `frontend` can run two workers each on a shared queue. Each role is bound to
[ECC personas and rules](#built-on-ecc).

## Accounts and routing

Accounts and routing live in `config/accounts.json` and are read by `engine/account_pool.py` on every turn.

- **Accounts.** Each Antigravity account runs in its own profile directory, so several Google accounts can be signed
  in at once. Supported plans: Gemini free, Google AI Pro, Google AI Plus, the Claude CLI, and gateway accounts such
  as FreeLLMAPI.
- **Routing.** Every role has an ordered list of rules such as `plan:paid` with `gemini-4-neon-high`, or `freellm`
  with the `opus` slot. Rules that name a plan cover every account on that plan, so a newly added account joins all
  roles without editing the rules.
- **Parallel spread.** For `standard` and `light` tasks, each account offers its own best rule. Accounts whose weekly
  quota resets soonest go first. `heavy` tasks keep strict rule order, best model first.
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

Both also run in GitHub Actions on every push to `main`, together with a syntax check of the dashboard server.

## Repository layout

```text
engine/         orchestration, workers, account pool, git operations, marketing pipeline
dashboard/      Node server and the single-page dashboard
prompts/        role prompts
config/         accounts.json (accounts and routing), marketing.json
collaboration/  shared studio state: board, requests, reviews, memory
tests/          engine unit tests and QA gate
.agents/        ECC personas, skills, rules and commands (MIT, see .agents/LICENSE)
docs/           provider guides (several are written in Turkish)
```

Provider guides: [Antigravity](docs/README_AGY.md), [Claude](docs/README_CLAUDE.md), [Gemini](docs/README_GEMINI.md),
[OpenAI](docs/README_OPENAI.md), [OpenRouter](docs/README_OPENROUTER.md),
[DeepSeek, Grok, Groq](docs/README_DEEPSEEK_GROK_GROQ.md), [Ollama](docs/README_OLLAMA_LOCAL.md),
[Cursor and Windsurf](docs/README_CURSOR_WINDSURF.md).

## License

[MIT](LICENSE). The files in `.agents/` come from [ECC](https://github.com/affaan-m/ECC), © 2026 Affaan Mustafa, also
[MIT](.agents/LICENSE). A few skills carry their own license file.
