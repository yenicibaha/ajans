# 🗂️ AJANS Workspace Directory Structure

```text
ajans/
├── README.md                        # Main overview & quick start (TR/EN)
├── CLAUDE.md                        # Native instructions for Claude Code CLI
├── GEMINI.md                        # Native instructions for Google Gemini CLI
├── AGENTS.md                        # ECC 300+ Skills & 71 Subagents catalog
├── .cursorrules                     # Native rules for Cursor & Windsurf IDEs
├── .env.example                     # Multi-AI environment template (safe to commit)
├── setup_and_run.sh                 # One-command multi-AI launcher
├── start_cli_squad.sh               # CLI subscription launcher (claude, codex, gemini, opencode, agy)
├── run_dashboard.sh                 # Standalone 2D Pixel Office server launcher
├── stop_engine.sh                   # Graceful stop with checkpoint persistence
│
├── docs/                            # Dedicated step-by-step guides per AI ecosystem
│   ├── README_CLAUDE.md             # Anthropic Claude API & Claude Code CLI guide
│   ├── README_GEMINI.md             # Google AI Studio, Gemini CLI & Antigravity guide
│   ├── README_OPENAI.md             # OpenAI (GPT-4.1 / o4-mini) & Codex CLI guide
│   ├── README_OPENROUTER.md         # OpenRouter 300+ models & Hybrid Squad guide
│   ├── README_DEEPSEEK_GROK_GROQ.md # DeepSeek, xAI Grok & Groq LPU guide
│   ├── README_OLLAMA_LOCAL.md       # 100% Free & Offline Ollama / LM Studio guide
│   └── README_CURSOR_WINDSURF.md    # Cursor, Windsurf & OpenCode IDE guide
│
├── engine/                          # Zero-dependency Python Multi-AI Worker Engine
│   ├── worker.py                    # Continuous autonomous agent loop & hot-swap controller
│   ├── agy_ctl.py                   # Leader-to-worker command bus & report collector
│   ├── git_ops.py                   # Git checkpoints, scoped commits & safe rollback
│   ├── graphify_mem.py              # Deterministic Knowledge Graph & checkpoint ledger
│   ├── claude_client.py             # Anthropic API client with Ephemeral Prompt Caching
│   ├── gemini_client.py             # Google Generative AI client with fallback & compaction
│   ├── openai_client.py             # Universal OpenAI/DeepSeek/OpenRouter/Grok/Groq/Ollama client
│   ├── tools.py                     # Workspace-bounded file, shell & inter-agent tools
│   └── start_engine.sh              # 4-pane Tmux orchestrator
│
├── dashboard/                       # Zero-dependency 2D Pixel Office Cockpit (Port 3333)
│   ├── server.js                    # Async SSE state & multi-currency cost server
│   └── public/index.html            # Retro HTML5 Canvas Pixel Office & CRT Terminal UI
│
├── prompts/                         # Agent role definitions & token-conservation protocol
│   ├── autonomous_rules.md
│   ├── lead.md
│   ├── backend.md
│   ├── frontend.md
│   └── qa.md
│
├── specs/                           # Target application specifications
│   ├── PRD.md                       # Product Requirements Document of the active product
│   ├── DESIGN_SYSTEM.md             # UI/UX design system of the active product
│   ├── brand_brain.json             # Brand voice, palette, and style lock
│   ├── openapi.yaml                 # REST API contract between Backend & Frontend
│   ├── schema.sql                   # SQLite database schema & indexing specification
│   └── ui-design-tokens.md          # Semantic UI design tokens
│
├── collaboration/                   # Inter-agent mesh state
│   ├── board.md                     # Live Kanban task board
│   ├── memory/
│   │   ├── shared_memory.json       # Pre-loaded architecture digest
│   │   └── knowledge_graph.json     # Graphify workspace node/edge map
│   ├── checkpoints/                 # Verified Git recovery checkpoints
│   ├── reviews/                     # Security (SEC_*), UX (UX_*), Ops (OPS_*), QA reports
│   ├── requests/                    # Peer-to-peer agent request cards
│   ├── decisions/                   # Architectural Decision Records (ADRs)
│   └── alerts/                      # Human-in-the-loop escalation alerts
│
├── config/                          # accounts.json (AI account pool routing) & marketing.json (Nova autopilot)
├── tools/launcher/                  # AJANS.app desktop launcher (Start / Stop / Dashboard)
│
│   Target app code lives in the ACTIVE WORKSPACE (e.g. ~/my-app: Flutter frontend + Firebase),
│   selected from the dashboard — not inside this studio repo.
└── tests/                           # Engine unit tests & QA security/zero-bloat gatekeeper
    ├── test_multi_ai_engine.py
    └── qa_gate.py
```
