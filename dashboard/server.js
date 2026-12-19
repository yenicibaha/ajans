#!/usr/bin/env node
/**
 * AJANS - Universal Multi-AI Software Studio & 2D Office Dashboard Server
 * Features:
 *  - Exact PID-to-Tmux-Pane resolution (zero swapped logs)
 *  - Strict truth-audited agent status (zero false 'working' states or idle animations)
 *  - Exact Rolling 5-Hour Quotas, 1-Week (7-Day) Quotas, and Token Quotas via usage_ledger.jsonl
 *  - Employee of the Day (Günün Çalışanı) real performance scoring
 *  - Produced Products & Visual Preview Scanner (/preview/* static serving)
 *  - Direct General Prompt Channel to Manager Leo (auto-wakes/starts engine if offline)
 */

const http = require('http');
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const { exec, execFile, spawn } = require('child_process');

const PORT = Number(process.env.PORT) || 3333;
const PROJECT_DIR = path.resolve(__dirname, '..');
const PUBLIC_DIR = path.join(__dirname, 'public');
const METRICS_DIR = path.join(PROJECT_DIR, 'collaboration', 'metrics');
const COMMANDS_DIR = path.join(PROJECT_DIR, 'collaboration', 'commands');
const REPORTS_DIR = path.join(COMMANDS_DIR, 'reports');
const LEDGER_FILE = path.join(METRICS_DIR, 'usage_ledger.jsonl');
const QUOTA_LIMITS_FILE = path.join(METRICS_DIR, 'quota_limits.json');
const USD_TRY_RATE = Number(process.env.USD_TRY_RATE) || 38.50;

const FIVE_HOURS_MS = 5 * 3600 * 1000;
const ONE_WEEK_MS = 7 * 24 * 3600 * 1000;

fs.mkdirSync(METRICS_DIR, { recursive: true });

function hasAgyBinary() {
  const candidates = [
    process.env.AGY_BIN,
    path.join(process.env.HOME || '', '.local', 'bin', 'agy'),
    '/opt/homebrew/bin/agy',
    '/usr/local/bin/agy'
  ].filter(Boolean);
  for (const c of candidates) {
    try { if (fs.existsSync(c)) return true; } catch (e) {}
  }
  for (const d of (process.env.PATH || '').split(path.delimiter)) {
    try { if (d && fs.existsSync(path.join(d, 'agy'))) return true; } catch (e) {}
  }
  return false;
}

const DEFAULT_PROV = hasAgyBinary() ? 'agy' : 'auto';
const DEFAULT_LEAD_MODEL = hasAgyBinary() ? 'gemini-pro-orchestrator-neon' : 'gemini-2.5-pro';
const DEFAULT_CARBON_MODEL = hasAgyBinary() ? 'gemini-pro-orchestrator-neon' : 'gemini-2.5-pro';
const DEFAULT_NEON_MODEL = hasAgyBinary() ? 'gemini-4-neon-high' : 'gemini-2.5-flash';
const DEFAULT_FE_MODEL = hasAgyBinary() ? 'gemini-pro-orchestrator-neon' : 'gemini-2.5-flash';
const DEFAULT_FLASH_HIGH = hasAgyBinary() ? 'gemini-helium-high' : 'gemini-2.5-flash';
const DEFAULT_OPS_MODEL = hasAgyBinary() ? 'gemini-helium-medium' : 'gemini-2.5-flash-lite';

// Correct tmux tiled layout order: 0.0=lead, 0.1=backend (left-bottom), 0.2=qa (right-top), 0.3=frontend (right-bottom)
// Plus dynamic PID-to-paneId matching at runtime!
const AGENTS = {
  lead: {
    id: 'lead',
    name: 'Leo',
    fullTitle: 'Leo (Leader Orchestrator)',
    role: 'Principal Architect & Squad Orchestrator',
    provider: DEFAULT_PROV,
    model: DEFAULT_LEAD_MODEL,
    reasoningEffort: 'HIGH',
    account: 'Desk #1 • Orchestrator',
    paneIndex: '0.0',
    paneId: null,
    worktree: 'main',
    color: '#38bdf8',
    status: 'stopped',
    errorMessage: null,
    currentTask: 'Seated in Waiting Lounge — Send a Leader directive or press Start',
    waitingReason: null,
    activeTool: null,
    tokens: { promptTokens: 0, outputTokens: 0, thoughtsTokens: 0, cachedTokens: 0, totalTokens: 0 }
  },
  qa: {
    id: 'qa',
    name: 'Quinn',
    fullTitle: 'Quinn (QA & E2E Engineer)',
    role: 'Automated Testing & Quality Gate',
    provider: DEFAULT_PROV,
    model: DEFAULT_NEON_MODEL,
    reasoningEffort: 'HIGH',
    account: 'Desk #6 • QA',
    paneIndex: '0.2',
    paneId: null,
    worktree: 'main',
    color: '#f87171',
    status: 'stopped',
    errorMessage: null,
    currentTask: 'Seated in Waiting Lounge — Awaiting Leader dispatch',
    waitingReason: null,
    activeTool: null,
    tokens: { promptTokens: 0, outputTokens: 0, thoughtsTokens: 0, cachedTokens: 0, totalTokens: 0 }
  },
  backend: {
    id: 'backend',
    name: 'Brock',
    fullTitle: 'Brock (Backend Engineer)',
    role: 'APIs, Persistence & Services',
    provider: DEFAULT_PROV,
    model: DEFAULT_CARBON_MODEL,
    reasoningEffort: 'HIGH',
    account: 'Desk #4 • Backend',
    paneIndex: '0.1',
    paneId: null,
    worktree: 'backend/',
    color: '#4ade80',
    status: 'stopped',
    errorMessage: null,
    currentTask: 'Seated in Waiting Lounge — Awaiting Leader dispatch',
    waitingReason: null,
    activeTool: null,
    tokens: { promptTokens: 0, outputTokens: 0, thoughtsTokens: 0, cachedTokens: 0, totalTokens: 0 }
  },
  frontend: {
    id: 'frontend',
    name: 'Faye',
    fullTitle: 'Faye (Frontend Engineer)',
    role: 'Interactive Web & Client UI',
    provider: DEFAULT_PROV,
    model: DEFAULT_FE_MODEL,
    reasoningEffort: 'HIGH',
    account: 'Desk #5 • Frontend',
    paneIndex: '0.3',
    paneId: null,
    worktree: 'frontend/',
    color: '#c084fc',
    status: 'stopped',
    errorMessage: null,
    currentTask: 'Seated in Waiting Lounge — Awaiting Leader dispatch',
    waitingReason: null,
    activeTool: null,
    tokens: { promptTokens: 0, outputTokens: 0, thoughtsTokens: 0, cachedTokens: 0, totalTokens: 0 }
  },
  security: {
    id: 'security',
    name: 'Vera',
    fullTitle: 'Vera (Security Officer)',
    role: 'AppSec, OWASP Top 10 & Secret Audit',
    provider: DEFAULT_PROV,
    model: DEFAULT_CARBON_MODEL,
    reasoningEffort: 'HIGH',
    account: 'SecOps • Security',
    paneIndex: '0.4',
    paneId: null,
    worktree: 'main',
    color: '#fb7185',
    status: 'stopped',
    errorMessage: null,
    currentTask: 'Seated in Waiting Lounge — Awaiting AppSec audit dispatch',
    waitingReason: null,
    activeTool: null,
    tokens: { promptTokens: 0, outputTokens: 0, thoughtsTokens: 0, cachedTokens: 0, totalTokens: 0 }
  },
  designer: {
    id: 'designer',
    name: 'Maya',
    fullTitle: 'Maya (UI/UX Designer)',
    role: 'Design System & Accessibility',
    provider: DEFAULT_PROV,
    model: DEFAULT_NEON_MODEL,
    reasoningEffort: 'HIGH',
    account: 'Desk #2 • Design',
    paneIndex: '0.5',
    paneId: null,
    worktree: 'frontend/',
    color: '#f472b6',
    status: 'stopped',
    errorMessage: null,
    currentTask: 'Seated in Waiting Lounge — Awaiting UI/UX dispatch',
    waitingReason: null,
    activeTool: null,
    tokens: { promptTokens: 0, outputTokens: 0, thoughtsTokens: 0, cachedTokens: 0, totalTokens: 0 }
  },
  devops: {
    id: 'devops',
    name: 'Dex',
    fullTitle: 'Dex (DevOps Engineer)',
    role: 'CI/CD, Containers & Release Health',
    provider: DEFAULT_PROV,
    model: DEFAULT_OPS_MODEL,
    reasoningEffort: 'MEDIUM',
    account: 'Desk #3 • DevOps',
    paneIndex: '0.6',
    paneId: null,
    worktree: 'main',
    color: '#fbbf24',
    status: 'stopped',
    errorMessage: null,
    currentTask: 'Seated in Waiting Lounge — Awaiting infra dispatch',
    waitingReason: null,
    activeTool: null,
    tokens: { promptTokens: 0, outputTokens: 0, thoughtsTokens: 0, cachedTokens: 0, totalTokens: 0 }
  },
  media: {
    id: 'media',
    name: 'Nova',
    fullTitle: 'Nova (Marketing Team Lead)',
    role: 'Campaign planning, slogan posters & video scripts',
    provider: DEFAULT_PROV,
    model: DEFAULT_FLASH_HIGH,
    reasoningEffort: 'HIGH',
    account: 'Desk #8 • Marketing',
    paneIndex: '0.7',
    paneId: null,
    worktree: 'collaboration/media/',
    color: '#f97316',
    status: 'stopped',
    errorMessage: null,
    currentTask: 'Seated in Waiting Lounge — Campaign planning ready',
    waitingReason: null,
    activeTool: null,
    tokens: { promptTokens: 0, outputTokens: 0, thoughtsTokens: 0, cachedTokens: 0, totalTokens: 0 }
  },
  scout: {
    id: 'scout',
    name: 'Iris',
    fullTitle: 'Iris (Content Scout)',
    role: 'Real-app screenshots to idea sets & pixel posters',
    provider: DEFAULT_PROV,
    model: DEFAULT_FLASH_HIGH,
    reasoningEffort: 'HIGH',
    account: 'Desk #9 • Content Scout',
    paneIndex: '0.8',
    paneId: null,
    worktree: 'collaboration/media/',
    color: '#2dd4bf',
    status: 'stopped',
    errorMessage: null,
    currentTask: 'Seated in Waiting Lounge — Simulator capture ready',
    waitingReason: null,
    activeTool: null,
    tokens: { promptTokens: 0, outputTokens: 0, thoughtsTokens: 0, cachedTokens: 0, totalTokens: 0 }
  },
  director: {
    id: 'director',
    name: 'Kai',
    fullTitle: 'Kai (Video Director)',
    role: 'Approved scripts to Remotion videos on Claude',
    provider: DEFAULT_PROV,
    model: 'sonnet',
    reasoningEffort: 'HIGH',
    account: 'Desk #10 • Video Director',
    paneIndex: '0.9',
    paneId: null,
    worktree: 'collaboration/media/remotion/',
    color: '#e11d48',
    status: 'stopped',
    errorMessage: null,
    currentTask: 'Seated in Waiting Lounge — Waiting for an approved script',
    waitingReason: null,
    activeTool: null,
    tokens: { promptTokens: 0, outputTokens: 0, thoughtsTokens: 0, cachedTokens: 0, totalTokens: 0 }
  }
};

// Every worker role the engine runs (engine/agy_ctl.py VALID_ROLES); lead orchestrates them.
const WORKER_ROLES = ['backend', 'frontend', 'qa', 'security', 'designer', 'devops', 'media', 'scout', 'director'];

const paneLogsCache = {
  lead: '(Engine idle in Waiting Lounge. Send a Leader directive or press Start.)',
  qa: '(Seated in Waiting Lounge — 0 idle quota.)',
  backend: '(Seated in Waiting Lounge — 0 idle quota.)',
  frontend: '(Seated in Waiting Lounge — 0 idle quota.)',
  security: '(Seated in Waiting Lounge — OWASP & Secret guard ready.)',
  designer: '(Seated in Waiting Lounge — Design System studio ready.)',
  devops: '(Seated in Waiting Lounge — CI/CD & DevOps unit ready.)',
  media: '(Seated in Waiting Lounge — Campaign planning, posters and video scripts.)',
  scout: '(Seated in Waiting Lounge — Real-app capture and idea sets.)',
  director: '(Seated in Waiting Lounge — Renders only operator-approved scripts.)'
};

let lastTmuxActive = false;
let cachedStateJson = null;
const sseClients = new Set();
const lastRecordedTotals = { lead: null, qa: null, backend: null, frontend: null, security: null, designer: null, devops: null, media: null, scout: null, director: null };

function execAsync(cmd, timeout = 1800) {
  return new Promise((resolve) => {
    exec(cmd, { encoding: 'utf8', timeout }, (err, stdout) => {
      resolve(err ? '' : (stdout || ''));
    });
  });
}

function isPidAlive(pid) {
  if (!pid || typeof pid !== 'number' || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (e) {
    return e.code === 'EPERM';
  }
}

// Live model per role from the FreeLLMAPI meter (engine/freellm_meter.py), for workers on a gateway account.
function gatewayRoutedModel(accountId, roleKey) {
  if (!accountId) return null;
  const cfg = readJsonSafe(path.join(PROJECT_DIR, 'config', 'accounts.json'), null);
  const acc = cfg && (cfg.accounts || []).find(a => a.id === accountId);
  if (!acc || !acc.gateway) return null;
  const live = readJsonSafe(path.join(METRICS_DIR, 'freellm_live.json'), null);
  if (!live) return null;
  const base = String(roleKey || '').replace(/[-_]?\d+$/, '');
  const e = (live.byRole || {})[roleKey] || (live.byRole || {})[base];
  if (!e || !e.model) return null;
  const via = String(e.model).split('/')[0];
  return { model: e.model, platform: e.platform === 'kilo' ? 'kilo' : (via || e.platform || 'freellm'), at: e.at };
}

function inferProvider(model, explicitProvider) {
  if (explicitProvider && explicitProvider !== 'auto') return explicitProvider.toLowerCase();
  const m = (model || '').toLowerCase();
  if (m.startsWith('agy/') || m.startsWith('gemini-pro-orchestrator') || m.startsWith('orchestrator') ||
      m.startsWith('gemini-helium-') || m.startsWith('gemini-hellium-') || m === 'helium' || m === 'hellium' ||
      (/(?:-(?:high|medium|low|xhigh))$/.test(m) && (
        m.startsWith('gemini-helium-') || m.startsWith('gemini-3.8-flash-') || m.startsWith('gemini-4-') ||
        m.startsWith('claude-sonnet-5-5-') || m.startsWith('claude-opus-5-5-') || m.startsWith('gpt-oss-')
      ))) return 'agy';
  if (m.startsWith('ollama/') || (m.includes(':') && !m.includes('/'))) return 'ollama';
  if (m.startsWith('openrouter/') || m.includes('/')) return 'openrouter';
  if (m.includes('claude') || m.includes('sonnet') || m.includes('opus') || m.includes('haiku')) return 'claude';
  if (m.startsWith('gpt-') || m.startsWith('o1') || m.startsWith('o3') || m.startsWith('o4') || m.includes('codex')) return 'openai';
  if (m.includes('deepseek')) return 'deepseek';
  if (m.startsWith('grok')) return 'grok';
  if (m.startsWith('llama-') || m.startsWith('qwen-')) return 'groq';
  if (m.includes('gemini')) return 'gemini';
  return hasAgyBinary() ? 'agy' : 'gemini';
}

function getContextWindowForModel(model) {
  const m = (model || '').toLowerCase();
  if (m.includes('orchestrator') || m.includes('helium') || m.includes('neon')) return 512_000;
  if (m.includes('gemini') || m.includes('carbon') || m.includes('hydrogen') || m.includes('flash')) return 1_000_000;
  if (m.includes('claude') || m.includes('sonnet') || m.includes('opus') || m.includes('haiku') || m.startsWith('o3') || m.startsWith('o4')) return 200_000;
  if (m.startsWith('gpt-4.1')) return 1_000_000;
  return 128_000;
}

function calculateAgentCost(tokens, model, provider) {
  const pTk = tokens.promptTokens || 0;
  const oTk = tokens.outputTokens || 0;
  const m = (model || '').toLowerCase();
  const prov = inferProvider(m, provider);

  let pRate = 0.15;
  let oRate = 0.60;

  if (prov === 'agy' || prov === 'ollama') {
    pRate = 0;
    oRate = 0;
  } else if (m.includes('opus')) {
    pRate = 15.00; oRate = 75.00;
  } else if (m.includes('claude') || m.includes('sonnet')) {
    pRate = 3.00; oRate = 15.00;
  } else if (m.includes('haiku')) {
    pRate = 0.80; oRate = 4.00;
  } else if (m.includes('gpt-4.1-mini') || m.includes('gpt-4o-mini')) {
    pRate = 0.40; oRate = 1.60;
  } else if (m.startsWith('o3') || m.startsWith('o4')) {
    pRate = 1.10; oRate = 4.40;
  } else if (m.startsWith('gpt-4')) {
    pRate = 2.00; oRate = 8.00;
  } else if (m.includes('deepseek-reasoner')) {
    pRate = 0.55; oRate = 2.19;
  } else if (m.includes('deepseek')) {
    pRate = 0.27; oRate = 1.10;
  } else if (m.includes('carbon') || m.includes('pro')) {
    pRate = 1.25; oRate = 5.00;
  }

  const costUSD = (pTk / 1_000_000) * pRate + (oTk / 1_000_000) * oRate;
  const costTRY = costUSD * USD_TRY_RATE;
  return {
    isSubscription: prov === 'agy' || prov === 'ollama',
    costUSD: Number(costUSD.toFixed(4)),
    costTRY: Number(costTRY.toFixed(2)),
    formattedUSD: prov === 'agy' ? '$0 (AGY)' : prov === 'ollama' ? '$0 (Local)' : '$' + costUSD.toFixed(3),
    formattedTRY: prov === 'agy' ? '₺0 (AGY)' : prov === 'ollama' ? '₺0 (Yerel)' : '₺' + costTRY.toLocaleString('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  };
}

// ─── QUOTA LIMITS & ROLLING 5-HOUR / 1-WEEK / TOKEN QUOTA ENGINE ────────────
const DEFAULT_QUOTA_LIMITS = {
  fiveHourTurns: 200,
  fiveHourTokens: 250_000_000,
  weeklyTurns: 1500,
  weeklyTokens: 1_500_000_000,
  tokenCeiling: 2_000_000_000
};

function getQuotaLimits() {
  if (fs.existsSync(QUOTA_LIMITS_FILE)) {
    try {
      const saved = JSON.parse(fs.readFileSync(QUOTA_LIMITS_FILE, 'utf8'));
      return { ...DEFAULT_QUOTA_LIMITS, ...saved };
    } catch (e) {}
  }
  return { ...DEFAULT_QUOTA_LIMITS };
}

function saveQuotaLimits(newLimits) {
  const current = getQuotaLimits();
  const merged = {
    fiveHourTurns: Math.max(1, Number(newLimits.fiveHourTurns) || current.fiveHourTurns),
    fiveHourTokens: Math.max(10000, Number(newLimits.fiveHourTokens) || current.fiveHourTokens),
    weeklyTurns: Math.max(1, Number(newLimits.weeklyTurns) || current.weeklyTurns),
    weeklyTokens: Math.max(10000, Number(newLimits.weeklyTokens) || current.weeklyTokens),
    tokenCeiling: Math.max(10000, Number(newLimits.tokenCeiling) || current.tokenCeiling)
  };
  fs.writeFileSync(QUOTA_LIMITS_FILE, JSON.stringify(merged, null, 2));
  return merged;
}

const RESET_STATE_FILE = path.join(METRICS_DIR, 'token_reset.json');

function getResetState() {
  if (fs.existsSync(RESET_STATE_FILE)) {
    try { return JSON.parse(fs.readFileSync(RESET_STATE_FILE, 'utf8')); } catch (e) {}
  }
  return { resetAtTs: 0, roleBaselines: {} };
}

function performCleanTokenReset() {
  const roleBaselines = {};
  for (const role of Object.keys(AGENTS)) {
    const mf = path.join(METRICS_DIR, `${role}.json`);
    if (fs.existsSync(mf)) {
      try {
        const d = JSON.parse(fs.readFileSync(mf, 'utf8'));
        roleBaselines[role] = Number(d.totalTokens || 0);
        // Reset displayed metrics in <role>.json while keeping pid & status intact!
        d.promptTokens = 0;
        d.outputTokens = 0;
        d.thoughtsTokens = 0;
        d.totalTokens = 0;
        d.activeModel = AGENTS[role].model;
        fs.writeFileSync(mf, JSON.stringify(d, null, 2));
      } catch (e) {}
    }
    AGENTS[role].tokens = { promptTokens: 0, outputTokens: 0, thoughtsTokens: 0, cachedTokens: 0, totalTokens: 0 };
    lastRecordedTotals[role] = 0;
  }
  if (fs.existsSync(LEDGER_FILE)) {
    try { fs.unlinkSync(LEDGER_FILE); } catch (e) {}
  }
  const st = { resetAtTs: Date.now(), iso: new Date().toISOString(), roleBaselines };
  fs.writeFileSync(RESET_STATE_FILE, JSON.stringify(st, null, 2));
  return st;
}

function ensureLedgerBootstrapped() {
  // Never bootstrap old historical tokens if a clean token reset epoch exists!
  if (fs.existsSync(RESET_STATE_FILE) || fs.existsSync(LEDGER_FILE)) return;
}

function formatDurationTR(ms) {
  if (ms <= 0) return 'Resetting now';
  const totalMin = Math.ceil(ms / 60000);
  const days = Math.floor(totalMin / (60 * 24));
  const hours = Math.floor((totalMin % (60 * 24)) / 60);
  const mins = totalMin % 60;
  if (days > 0) return `in ${days}d ${hours}h`;
  if (hours > 0) return `in ${hours}h ${mins}m`;
  return `in ${mins}m`;
}

function computeRollingQuotas() {
  ensureLedgerBootstrapped();
  const limits = getQuotaLimits();
  const resetState = getResetState();
  const resetAtTs = Number(resetState.resetAtTs || 0);
  const now = Date.now();

  const ONE_DAY_MS = 24 * 3600 * 1000;
  const THIRTY_DAYS_MS = 30 * ONE_DAY_MS;
  const dailyLimitTokens = Number(limits.dailyTokens) || 500_000_000;
  const monthlyLimitTokens = Number(limits.monthlyTokens) || 5_000_000_000;

  const makeBucket = (limitTk) => ({
    turns: 0,
    totalTokens: 0,
    promptTokens: 0,
    outputTokens: 0,
    thoughtsTokens: 0,
    limitTokens: limitTk,
    usedPercent: 0,
    perAgent: Object.fromEntries(Object.keys(AGENTS).map(k => [k, 0]))
  });

  const windows = {
    '5h':      makeBucket(limits.fiveHourTokens),
    'daily':   makeBucket(dailyLimitTokens),
    'weekly':  makeBucket(limits.weeklyTokens),
    'monthly': makeBucket(monthlyLimitTokens),
    'all':     makeBucket(limits.tokenCeiling)
  };

  const cutoffs = {
    '5h':      Math.max(resetAtTs, now - FIVE_HOURS_MS),
    'daily':   Math.max(resetAtTs, now - ONE_DAY_MS),
    'weekly':  Math.max(resetAtTs, now - ONE_WEEK_MS),
    'monthly': Math.max(resetAtTs, now - THIRTY_DAYS_MS),
    'all':     resetAtTs
  };

  let oldest5h = null, oldest7d = null;

  if (fs.existsSync(LEDGER_FILE)) {
    try {
      const lines = fs.readFileSync(LEDGER_FILE, 'utf8').split('\n');
      for (const ln of lines) {
        if (!ln.trim()) continue;
        const e = JSON.parse(ln);
        const ts = Number(e.ts || 0);
        if (ts < resetAtTs) continue;

        const r = e.role || 'lead';
        const trn = Number(e.turns || 1);
        const tot = Number(e.totalTokens || 0);
        const pTk = Number(e.promptTokens || 0);
        const oTk = Number(e.outputTokens || 0);
        const thTk = Number(e.thoughtsTokens || 0);

        for (const wKey of Object.keys(windows)) {
          if (ts >= cutoffs[wKey]) {
            const b = windows[wKey];
            b.turns += trn;
            b.totalTokens += tot;
            b.promptTokens += pTk;
            b.outputTokens += oTk;
            b.thoughtsTokens += thTk;
            if (b.perAgent[r] !== undefined) b.perAgent[r] += tot;
          }
        }
        if (ts >= cutoffs['5h'] && (oldest5h === null || ts < oldest5h)) oldest5h = ts;
        if (ts >= cutoffs['weekly'] && (oldest7d === null || ts < oldest7d)) oldest7d = ts;
      }
    } catch (e) {}
  }

  for (const wKey of Object.keys(windows)) {
    const b = windows[wKey];
    b.usedPercent = Math.min(100, Math.round((b.totalTokens / Math.max(1, b.limitTokens)) * 100));
  }

  const turns5h = windows['5h'].turns;
  const tokens5h = windows['5h'].totalTokens;
  const turns7d = windows['weekly'].turns;
  const tokens7d = windows['weekly'].totalTokens;

  const turnPct5h = Math.min(100, Math.round((turns5h / limits.fiveHourTurns) * 100));
  const tokPct5h = windows['5h'].usedPercent;
  const turnPct7d = Math.min(100, Math.round((turns7d / limits.weeklyTurns) * 100));
  const tokPct7d = windows['weekly'].usedPercent;

  return {
    resetAtIso: resetState.iso || null,
    limits: { ...limits, dailyTokens: dailyLimitTokens, monthlyTokens: monthlyLimitTokens },
    windows,
    fiveHour: {
      usedTurns: turns5h,
      limitTurns: limits.fiveHourTurns,
      turnPercent: turnPct5h,
      usedTokens: tokens5h,
      limitTokens: limits.fiveHourTokens,
      tokenPercent: tokPct5h,
      primaryPercent: Math.max(turnPct5h, tokPct5h),
      resetIn: oldest5h ? formatDurationTR(oldest5h + FIVE_HOURS_MS - now) : '0% Used (Clean)'
    },
    weekly: {
      usedTurns: turns7d,
      limitTurns: limits.weeklyTurns,
      turnPercent: turnPct7d,
      usedTokens: tokens7d,
      limitTokens: limits.weeklyTokens,
      tokenPercent: tokPct7d,
      primaryPercent: Math.max(turnPct7d, tokPct7d),
      resetIn: oldest7d ? formatDurationTR(oldest7d + ONE_WEEK_MS - now) : '0% Used (Clean)'
    },
    tokenQuota: {
      totalTokens: windows.all.totalTokens,
      promptTokens: windows.all.promptTokens,
      outputTokens: windows.all.outputTokens,
      thoughtsTokens: windows.all.thoughtsTokens,
      limitTokens: limits.tokenCeiling,
      usedPercent: windows.all.usedPercent
    }
  };
}

// ─── EMPLOYEE OF THE DAY (GÜNÜN ÇALIŞANI) REAL PERFORMANCE CALCULATOR ───────
function computeEmployeeOfTheDay(boardText) {
  const scores = {
    lead: { tasksDone: 0, reportsDone: 0, filesBuilt: 0, score: 0 },
    backend: { tasksDone: 0, reportsDone: 0, filesBuilt: 0, score: 0 },
    frontend: { tasksDone: 0, reportsDone: 0, filesBuilt: 0, score: 0 },
    qa: { tasksDone: 0, reportsDone: 0, filesBuilt: 0, score: 0 },
    security: { tasksDone: 0, reportsDone: 0, filesBuilt: 0, score: 0 },
    designer: { tasksDone: 0, reportsDone: 0, filesBuilt: 0, score: 0 },
    devops: { tasksDone: 0, reportsDone: 0, filesBuilt: 0, score: 0 },
    media: { tasksDone: 0, reportsDone: 0, filesBuilt: 0, score: 0 },
    scout: { tasksDone: 0, reportsDone: 0, filesBuilt: 0, score: 0 },
    director: { tasksDone: 0, reportsDone: 0, filesBuilt: 0, score: 0 }
  };

  // 1. Completed board tasks per domain
  const lines = (boardText || '').split('\n');
  for (const ln of lines) {
    const isDone = /^\s*-\s*\[[xX]\]/.test(ln) || /\|\s*(DONE|COMPLETED|PASSED)\s*\|/i.test(ln);
    if (!isDone) continue;
    if (/SPEC-/i.test(ln)) scores.lead.tasksDone++;
    else if (/BE-/i.test(ln)) scores.backend.tasksDone++;
    else if (/FE-/i.test(ln)) scores.frontend.tasksDone++;
    else if (/QA-/i.test(ln)) scores.qa.tasksDone++;
    else if (/SEC-/i.test(ln)) scores.security.tasksDone++;
    else if (/UX-/i.test(ln)) scores.designer.tasksDone++;
    else if (/OPS-/i.test(ln)) scores.devops.tasksDone++;
  }

  // 2. Completed command reports
  if (fs.existsSync(REPORTS_DIR)) {
    try {
      for (const f of fs.readdirSync(REPORTS_DIR)) {
        if (!f.endsWith('.json')) continue;
        const d = JSON.parse(fs.readFileSync(path.join(REPORTS_DIR, f), 'utf8'));
        const r = d.from_role;
        if (scores[r] && d.status === 'DONE') scores[r].reportsDone++;
      }
    } catch (e) {}
  }

  // 3. Real produced deliverables count
  const countFiles = (dir) => {
    if (!fs.existsSync(dir)) return 0;
    let c = 0;
    const walk = (p, depth) => {
      if (depth > 3) return;
      try {
        for (const entry of fs.readdirSync(p, { withFileTypes: true })) {
          if (entry.name.startsWith('.') || entry.name === 'node_modules') continue;
          if (entry.isDirectory()) walk(path.join(p, entry.name), depth + 1);
          else c++;
        }
      } catch (e) {}
    };
    walk(dir, 0);
    return c;
  };

  scores.lead.filesBuilt = (fs.existsSync(path.join(PROJECT_DIR, 'specs', 'openapi.yaml')) ? 1 : 0) +
                           (fs.existsSync(path.join(PROJECT_DIR, 'specs', 'schema.sql')) ? 1 : 0);
  scores.backend.filesBuilt = countFiles(path.join(PROJECT_DIR, 'backend'));
  scores.frontend.filesBuilt = countFiles(path.join(PROJECT_DIR, 'frontend'));
  scores.qa.filesBuilt = countFiles(path.join(PROJECT_DIR, 'collaboration', 'reviews'));

  let bestRole = null;
  let bestScore = 0;
  for (const r of Object.keys(scores)) {
    const s = scores[r];
    s.score = (s.tasksDone * 15) + (s.reportsDone * 12) + (s.filesBuilt * 4) - (AGENTS[r].status === 'error' ? 25 : 0);
    if (s.score > bestScore) {
      bestScore = s.score;
      bestRole = r;
    }
  }

  if (!bestRole || bestScore <= 0) {
    return {
      winnerId: null,
      name: 'Not Crowned Yet',
      role: 'Awarded after first verified deliverable',
      badge: '🏅 Candidates Ready',
      statsText: '0 tasks completed',
      scores
    };
  }

  const w = AGENTS[bestRole];
  const st = scores[bestRole];
  return {
    winnerId: bestRole,
    name: w.fullTitle,
    shortName: w.name,
    role: w.role,
    color: w.color,
    model: w.model,
    badge: '🏆 Employee of the Day',
    statsText: `${st.tasksDone} tasks done • ${st.filesBuilt} deliverables`,
    scores
  };
}

const ACTIVE_WS_FILE = path.join(METRICS_DIR, 'active_workspace.json');

function getActiveWorkspaceSync() {
  let wsPath = PROJECT_DIR;
  if (fs.existsSync(ACTIVE_WS_FILE)) {
    try {
      const saved = JSON.parse(fs.readFileSync(ACTIVE_WS_FILE, 'utf8'));
      if (saved.path && fs.existsSync(saved.path) && fs.statSync(saved.path).isDirectory()) {
        wsPath = path.resolve(saved.path);
      }
    } catch (e) {}
  }
  const wsName = path.basename(wsPath) || 'project';
  const slug = wsName.toLowerCase().replace(/[^a-z0-9_-]+/g, '_') || 'project';
  const feDir = path.join(wsPath, 'frontend');
  const flutterDir = fs.existsSync(path.join(wsPath, 'pubspec.yaml'))
    ? wsPath
    : (fs.existsSync(path.join(feDir, 'pubspec.yaml')) ? feDir : null);
  const hasIos = Boolean(
    fs.existsSync(path.join(wsPath, 'ios')) || fs.existsSync(path.join(feDir, 'ios'))
  );
  const hasBackend = fs.existsSync(path.join(wsPath, 'backend'));
  const hasPrisma = fs.existsSync(path.join(wsPath, 'backend', 'prisma'));
  const parts = [];
  if (flutterDir) parts.push(hasIos ? 'Flutter (Dart / iOS)' : 'Flutter (Dart)');
  if (hasBackend) parts.push(hasPrisma ? 'TypeScript/Prisma Backend' : 'Backend API');
  if (parts.length === 0) parts.push('Web / Software Workspace');

  const isExternal = wsPath !== PROJECT_DIR;
  const extBoard = path.join(wsPath, 'collaboration', 'board.md');
  const boardPath = !isExternal
    ? path.join(PROJECT_DIR, 'collaboration', 'board.md')
    : (fs.existsSync(extBoard) ? extBoard : path.join(PROJECT_DIR, 'collaboration', 'workspaces', slug, 'board.md'));

  return {
    path: wsPath,
    name: wsName,
    slug,
    isExternal,
    isFlutter: Boolean(flutterDir),
    flutterDir,
    hasIos,
    stackLabel: parts.join(' + '),
    boardPath
  };
}

function getWorkspaceCandidatesSync() {
  const home = os.homedir();
  const list = [];
  const seen = new Set();
  const addDir = (p) => {
    const ap = path.resolve(p);
    if (seen.has(ap) || !fs.existsSync(ap)) return;
    seen.add(ap);
    const fe = path.join(ap, 'frontend');
    const isFlutter = fs.existsSync(path.join(ap, 'pubspec.yaml')) || fs.existsSync(path.join(fe, 'pubspec.yaml'));
    const hasBe = fs.existsSync(path.join(ap, 'backend'));
    list.push({
      path: ap,
      name: path.basename(ap),
      isFlutter,
      stackLabel: (isFlutter ? 'Flutter (Dart/iOS)' : 'Web/App') + (hasBe ? ' + Backend' : '')
    });
  };
  try {
    for (const ent of fs.readdirSync(home, { withFileTypes: true })) {
      if (!ent.isDirectory() || ent.name.startsWith('.')) continue;
      if (['Library', 'Pictures', 'Music', 'Movies', 'Public', 'Downloads', 'Desktop', 'Documents', 'Applications'].includes(ent.name)) continue;
      const full = path.join(home, ent.name);
      if (['pubspec.yaml', 'package.json', 'frontend', 'backend', '.git'].some(m => fs.existsSync(path.join(full, m)))) {
        addDir(full);
      }
    }
  } catch (e) {}
  addDir(PROJECT_DIR);
  return list.slice(0, 15);
}

// ─── PRODUCED PRODUCTS & VISUAL PREVIEW SCANNER ─────────────────────────────
function getProducedProducts() {
  const activeWs = getActiveWorkspaceSync();
  const targetDir = activeWs.path;

  if (activeWs.isFlutter && activeWs.flutterDir) {
    let latestDartMtime = 0;
    const dartScreens = [];
    const libDir = path.join(activeWs.flutterDir, 'lib');
    const walkDart = (d, depth) => {
      if (depth > 5 || !fs.existsSync(d)) return;
      try {
        for (const ent of fs.readdirSync(d, { withFileTypes: true })) {
          if (ent.name.startsWith('.')) continue;
          const full = path.join(d, ent.name);
          if (ent.isDirectory()) walkDart(full, depth + 1);
          else if (ent.name.endsWith('.dart')) {
            const mt = Math.floor(fs.statSync(full).mtimeMs);
            if (mt > latestDartMtime) latestDartMtime = mt;
            dartScreens.push({ file: path.relative(activeWs.flutterDir, full), mtime: mt });
          }
        }
      } catch (e) {}
    };
    walkDart(libDir, 0);
    dartScreens.sort((a, b) => b.mtime - a.mtime);

    return {
      projectName: `${activeWs.name} (Flutter Mobile App)`,
      projectGoal: activeWs.stackLabel,
      webPages: [{
        name: `🍎 ${activeWs.name} — Flutter Dart & iOS Target`,
        file: `${activeWs.name}/frontend/lib`,
        previewUrl: `/preview/flutter-overview?v=${latestDartMtime}`,
        updatedAt: latestDartMtime ? new Date(latestDartMtime).toLocaleTimeString('tr-TR', { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : 'Live'
      }],
      images: [],
      dartScreens: dartScreens.slice(0, 10),
      backendFiles: [],
      apiEndpoints: [],
      hasOpenApi: false,
      hasSchema: false
    };
  }

  let projectName = activeWs.name || 'Yeni Yazılım Projesi';
  let projectGoal = activeWs.stackLabel;

  const prdPath = path.join(targetDir, 'specs', 'PRD.md');
  if (fs.existsSync(prdPath)) {
    try {
      const txt = fs.readFileSync(prdPath, 'utf8');
      const nameMatch = txt.match(/\*\*Project Name:\*\*\s*([^\n]+)/i) || txt.match(/^#\s+([^\n]+)/m);
      const goalMatch = txt.match(/\*\*Goal:\*\*\s*([^\n]+)/i);
      if (nameMatch) projectName = nameMatch[1].replace(/Product Requirements Document|\(PRD\)|— Starter Template/gi, '').trim() || projectName;
      if (goalMatch) projectGoal = goalMatch[1].trim();
    } catch (e) {}
  }

  const webPages = [];
  const images = [];
  const frontendDir = path.join(targetDir, 'frontend');
  let latestFeMtime = 0;
  if (fs.existsSync(frontendDir)) {
    const scanMtime = (dir, depth) => {
      if (depth > 4) return;
      try {
        for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
          if (ent.name.startsWith('.') || ent.name === 'node_modules') continue;
          const full = path.join(dir, ent.name);
          if (ent.isDirectory()) scanMtime(full, depth + 1);
          else {
            const mt = Math.floor(fs.statSync(full).mtimeMs);
            if (mt > latestFeMtime) latestFeMtime = mt;
          }
        }
      } catch (e) {}
    };
    scanMtime(frontendDir, 0);

    const scanFe = (dir, relBase, depth) => {
      if (depth > 3) return;
      try {
        for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
          if (ent.name.startsWith('.') || ent.name === 'node_modules') continue;
          const rel = relBase ? `${relBase}/${ent.name}` : ent.name;
          const full = path.join(dir, ent.name);
          if (ent.isDirectory()) {
            scanFe(full, rel, depth + 1);
          } else if (ent.name.endsWith('.html')) {
            let pageTitle = ent.name.replace('.html', '').toUpperCase();
            try {
              const h = fs.readFileSync(full, 'utf8');
              const tm = h.match(/<title>([^<]+)<\/title>/i);
              if (tm) pageTitle = tm[1].trim();
            } catch (e) {}
            webPages.push({
              name: pageTitle,
              file: `frontend/${rel}`,
              previewUrl: `/preview/frontend/${rel}?v=${latestFeMtime}`,
              updatedAt: new Date(latestFeMtime || fs.statSync(full).mtimeMs).toLocaleTimeString('tr-TR', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
            });
          } else if (/\.(png|jpg|jpeg|svg|webp)$/i.test(ent.name)) {
            images.push({
              name: ent.name,
              previewUrl: `/preview/frontend/${rel}?v=${latestFeMtime}`
            });
          }
        }
      } catch (e) {}
    };
    scanFe(frontendDir, '', 0);
  }

  const backendFiles = [];
  const backendDir = path.join(PROJECT_DIR, 'backend');
  if (fs.existsSync(backendDir)) {
    try {
      for (const f of fs.readdirSync(backendDir)) {
        if (!f.startsWith('.') && f !== 'node_modules') backendFiles.push(f);
      }
    } catch (e) {}
  }

  const apiEndpoints = [];
  const openapiPath = path.join(PROJECT_DIR, 'specs', 'openapi.yaml');
  if (fs.existsSync(openapiPath)) {
    try {
      const oa = fs.readFileSync(openapiPath, 'utf8');
      const matches = oa.match(/^\s{2}\/[a-zA-Z0-9_/{}-]+:/gm) || [];
      for (const m of matches.slice(0, 8)) {
        apiEndpoints.push(m.trim().replace(/:$/, ''));
      }
    } catch (e) {}
  }

  return {
    projectName,
    projectGoal,
    webPages,
    images,
    backendFiles,
    apiEndpoints,
    hasOpenApi: fs.existsSync(openapiPath),
    hasSchema: fs.existsSync(path.join(PROJECT_DIR, 'specs', 'schema.sql'))
  };
}

function getConfiguredProviders() {
  const envMap = {};
  const envPath = path.join(PROJECT_DIR, '.env');
  if (fs.existsSync(envPath)) {
    try {
      for (const line of fs.readFileSync(envPath, 'utf8').split('\n')) {
        const t = line.trim();
        if (!t || t.startsWith('#') || !t.includes('=')) continue;
        const idx = t.indexOf('=');
        const k = t.slice(0, idx).trim();
        const v = t.slice(idx + 1).trim().replace(/^['"]|['"]$/g, '');
        if (k && v && !v.endsWith('...')) envMap[k] = true;
      }
    } catch (e) {}
  }
  const has = (p) => Boolean(process.env[p] || envMap[p] || process.env[`${p}_LEAD`] || envMap[`${p}_LEAD`]);
  return {
    agy: hasAgyBinary(),
    claude: has('ANTHROPIC_API_KEY'),
    gemini: has('GEMINI_API_KEY'),
    openai: has('OPENAI_API_KEY'),
    deepseek: has('DEEPSEEK_API_KEY'),
    openrouter: has('OPENROUTER_API_KEY'),
    grok: has('XAI_API_KEY'),
    groq: has('GROQ_API_KEY'),
    ollama: true
  };
}

function getBoardData() {
  const activeWs = getActiveWorkspaceSync();
  const boardPath = activeWs.boardPath;
  if (!fs.existsSync(boardPath)) return { text: '', done: 0, total: 0, percent: 0 };
  try {
    const text = fs.readFileSync(boardPath, 'utf8');
    let total = 0, done = 0;
    for (const line of text.split('\n')) {
      if (/^\s*-\s*\[[ xX~]\]/.test(line)) {
        total++;
        if (/^\s*-\s*\[[xX]\]/.test(line)) done++;
      } else if (/^\s*\|\s*(SPEC|BE|FE|QA)-\d+/i.test(line)) {
        total++;
        if (/\|\s*(DONE|COMPLETED|PASSED)\s*\|/i.test(line)) done++;
      }
    }
    return { text, done, total, percent: total > 0 ? Math.round((done / total) * 100) : 0 };
  } catch (e) {
    return { text: '', done: 0, total: 0, percent: 0 };
  }
}

function getInterAgentRequests() {
  const reqDir = path.join(PROJECT_DIR, 'collaboration', 'requests');
  if (!fs.existsSync(reqDir)) return [];
  try {
    const files = fs.readdirSync(reqDir).filter(f => f.endsWith('.md')).sort().slice(-10);
    const list = [];
    for (const file of files) {
      const content = fs.readFileSync(path.join(reqDir, file), 'utf8');
      const fromMatch = content.match(/[-*]\s*\*\*From:\*\*\s*([^\n]+)/i);
      const toMatch = content.match(/[-*]\s*\*\*To:\*\*\s*([^\n]+)/i);
      const statusMatch = content.match(/[-*]\s*\*\*Status:\*\*\s*([^\n]+)/i);
      const titleMatch = content.match(/^#\s*REQUEST:\s*([^\n]+)/m) || content.match(/^#\s*([^\n]+)/m);
      const fnTime = file.match(/REQ_\d{8}_(\d{2})(\d{2})/);
      if (fromMatch && toMatch) {
        list.push({
          file,
          time: fnTime ? `${fnTime[1]}:${fnTime[2]}` : '',
          from: fromMatch[1].trim().toLowerCase(),
          to: toMatch[1].trim().toLowerCase(),
          status: statusMatch ? statusMatch[1].trim().toUpperCase() : 'PENDING',
          title: titleMatch ? titleMatch[1].trim() : file
        });
      }
    }
    return list.slice(-6);
  } catch (e) {
    return [];
  }
}

function getManagerInboxState() {
  const promptFile = path.join(PROJECT_DIR, 'collaboration', 'inbox', 'lead', 'human_prompt.json');
  const replyFile = path.join(METRICS_DIR, 'lead_human_reply.json');
  let pendingPrompt = null;
  let lastReply = null;
  let activeDispatches = 0;
  if (fs.existsSync(promptFile)) {
    try { pendingPrompt = JSON.parse(fs.readFileSync(promptFile, 'utf8')); } catch (e) {}
  }
  if (fs.existsSync(replyFile)) {
    try { lastReply = JSON.parse(fs.readFileSync(replyFile, 'utf8')); } catch (e) {}
  }
  for (const r of WORKER_ROLES) {
    const rDir = path.join(COMMANDS_DIR, r);
    if (!fs.existsSync(rDir)) continue;
    try {
      for (const f of fs.readdirSync(rDir)) {
        if (!f.endsWith('.json')) continue;
        const d = JSON.parse(fs.readFileSync(path.join(rDir, f), 'utf8'));
        if (d.status === 'PENDING' || d.status === 'RUNNING') activeDispatches++;
      }
    } catch (e) {}
  }
  return {
    isPending: Boolean(pendingPrompt),
    pendingText: pendingPrompt ? pendingPrompt.text : null,
    activeDispatches,
    lastReply
  };
}

function isAgentPaused(role) {
  const squadCtrl = path.join(METRICS_DIR, 'squad_control.json');
  const agentCtrl = path.join(METRICS_DIR, `${role}_control.json`);
  try {
    if (fs.existsSync(squadCtrl) && JSON.parse(fs.readFileSync(squadCtrl, 'utf8')).command === 'PAUSE') return true;
    if (fs.existsSync(agentCtrl) && JSON.parse(fs.readFileSync(agentCtrl, 'utf8')).command === 'PAUSE') return true;
  } catch (e) {}
  return false;
}

// Dynamically match each tmux pane's shell PID to its child worker.py --role <role> PID!
async function refreshTmuxLogsAsync() {
  const panesOut = await execAsync('tmux list-panes -t ajans-engine -F "#{pane_index}|#{pane_id}|#{pane_pid}" 2>/dev/null');
  if (!panesOut.trim()) return false;

  const psOut = await execAsync('ps -axo pid,ppid,command | grep "engine/worker.py" | grep -v grep');
  const shellPidToRole = {};
  for (const ln of psOut.split('\n')) {
    const m = ln.trim().match(/^(\d+)\s+(\d+)\s+.*--role\s+(lead|qa|backend|frontend|security|designer|devops|media|scout|director)\b/);
    if (m) shellPidToRole[m[2]] = m[3];
  }

  for (const ln of panesOut.trim().split('\n')) {
    const [pIdx, pId, shellPid] = ln.trim().split('|');
    const matchedRole = shellPidToRole[shellPid];
    if (matchedRole && AGENTS[matchedRole]) {
      AGENTS[matchedRole].paneId = pId;
      AGENTS[matchedRole].paneIndex = `0.${pIdx}`;
    }
  }

  await Promise.all(Object.keys(AGENTS).map(async (key) => {
    const target = AGENTS[key].paneId || `ajans-engine:${AGENTS[key].paneIndex}`;
    const out = await execAsync(`tmux capture-pane -pt "${target}" -S -65 2>/dev/null`);
    if (out.trim()) paneLogsCache[key] = out;
  }));
  return true;
}

function computeStateSnapshot(tmuxActive) {
  lastTmuxActive = Boolean(tmuxActive);
  const board = getBoardData();
  const requests = getInterAgentRequests();
  const activeProviders = new Set();

  const resetSt = getResetState();
  const baselines = resetSt.roleBaselines || {};

  for (const key of Object.keys(AGENTS)) {
    const agent = AGENTS[key];
    let metricData = {};
    let pidAlive = false;

    const metricFile = path.join(METRICS_DIR, `${key}.json`);
    if (fs.existsSync(metricFile)) {
      try {
        metricData = JSON.parse(fs.readFileSync(metricFile, 'utf8'));
        const rawTot = Number(metricData.totalTokens || 0);
        const baseTot = Number(baselines[key] || 0);
        const tot = rawTot >= baseTot ? (rawTot - baseTot) : rawTot;

        // If an older running worker process updated <role>.json without ledger.py, record delta!
        if (lastRecordedTotals[key] !== null && tot > lastRecordedTotals[key]) {
          const deltaTot = tot - lastRecordedTotals[key];
          const entry = {
            ts: Date.now(),
            iso: new Date().toISOString(),
            role: key,
            provider: metricData.provider || 'agy',
            model: metricData.activeModel || agent.model,
            turns: 1,
            promptTokens: (metricData.lastCallTokens && metricData.lastCallTokens.prompt) || deltaTot,
            cachedTokens: (metricData.lastCallTokens && metricData.lastCallTokens.cachedPrompt) || 0,
            outputTokens: (metricData.lastCallTokens && metricData.lastCallTokens.output) || 0,
            thoughtsTokens: (metricData.lastCallTokens && metricData.lastCallTokens.thoughts) || 0,
            totalTokens: deltaTot
          };
          try { fs.appendFileSync(LEDGER_FILE, JSON.stringify(entry) + '\n'); } catch (e) {}
        }
        lastRecordedTotals[key] = tot;

        agent.tokens = {
          promptTokens: metricData.promptTokens || 0,
          outputTokens: metricData.outputTokens || 0,
          thoughtsTokens: metricData.thoughtsTokens || 0,
          cachedTokens: (metricData.lastCallTokens && metricData.lastCallTokens.cachedPrompt) || 0,
          totalTokens: tot
        };
        if (metricData.activeModel) agent.model = metricData.activeModel;
        // Gateway accounts (FreeLLMAPI): the CLI asks for an alias ("opus"); show the model the gateway really ran.
        const routed = gatewayRoutedModel(metricData.account, key);
        if (routed) {
          agent.requestedModel = agent.model;
          agent.model = routed.model;
          agent.provider = routed.platform || 'freellm';
          agent.routedVia = metricData.account;
        } else {
          agent.requestedModel = null;
          agent.routedVia = null;
        }
        if (metricData.provider && !agent.routedVia) agent.provider = metricData.provider;
        if (metricData.tier) agent.reasoningEffort = metricData.tier;
        if (metricData.currentTask) agent.currentTask = metricData.currentTask;
        agent.waitingReason = metricData.waitingReason || null;
        agent.activeTool = metricData.activeTool || null;
        if (metricData.pid) pidAlive = isPidAlive(Number(metricData.pid));
      } catch (e) {}
    }

    // Apply config model ONLY if worker is not currently alive or hasn't reported an activeModel yet
    const cfgFile = path.join(METRICS_DIR, `${key}_config.json`);
    if (!pidAlive && fs.existsSync(cfgFile)) {
      try {
        const cfg = JSON.parse(fs.readFileSync(cfgFile, 'utf8'));
        if (cfg.model) agent.model = cfg.model;
        if (cfg.provider) agent.provider = cfg.provider;
      } catch (e) {}
    }

    agent.provider = inferProvider(agent.model, agent.provider);
    agent.contextWindow = getContextWindowForModel(agent.model);
    activeProviders.add(agent.provider.toUpperCase());

    const costInfo = calculateAgentCost(agent.tokens, agent.model, agent.provider);
    agent.cost = costInfo;
    agent.costFormatted = costInfo.formattedTRY;
    agent.costFormattedUSD = costInfo.formattedUSD;

    // STRICT TRUTH-AUDITED STATUS DETERMINATION
    const paused = isAgentPaused(key);
    if (!pidAlive) {
      agent.status = 'stopped';
      agent.errorMessage = null;
      agent.activeTool = null;
    } else if (paused) {
      agent.status = 'paused';
      agent.errorMessage = null;
      agent.activeTool = null;
    } else if (metricData.status === 'error') {
      agent.status = 'error';
      agent.errorMessage = metricData.waitingReason ? String(metricData.waitingReason).slice(0, 70) : 'Hata tespit edildi';
    } else if (metricData.status === 'waiting') {
      agent.status = 'waiting';
      agent.errorMessage = null;
      agent.activeTool = null;
    } else if (metricData.status === 'working') {
      agent.status = 'working';
      agent.errorMessage = null;
    } else {
      agent.status = 'waiting';
    }
  }

  // STRICT ACTIVE LINKS: Only animate between two desks when an agent is ACTUALLY working on an active link!
  const activeLinks = [];
  const anyWorking = Object.values(AGENTS).some(a => a.status === 'working');
  if (anyWorking) {
    // Check active RUNNING/PENDING commands in collaboration/commands/
    for (const role of WORKER_ROLES) {
      if (AGENTS[role] && AGENTS[role].status === 'working') {
        activeLinks.push({ from: 'lead', to: role, label: role.toUpperCase() });
      }
    }
    // Or if Lead itself is working and dispatching
    if (AGENTS.lead.status === 'working') {
      for (const req of requests) {
        if (req.status === 'PENDING' && AGENTS[req.from] && AGENTS[req.to]) {
          activeLinks.push({ from: req.from, to: req.to, label: 'CMD' });
        }
      }
    }
  }

  const activeWorkspace = getActiveWorkspaceSync();
  const workspaceCandidates = getWorkspaceCandidatesSync();
  const freeTierOnly = getFreeTierModeSync();
  const accountPool = getAccountPoolStateSync();
  const workProgress = computeWorkProgress(activeWorkspace);
  const quotas = computeRollingQuotas();
  const employeeOfTheDay = computeEmployeeOfTheDay(board.text);
  const producedProducts = getProducedProducts();
  const managerInbox = getManagerInboxState();
  const graphify = getGraphifyAndCheckpointState();
  const eccBase = getEccBaseState();
  const mediaFactory = getMediaFactoryStateSync();
  const mediaInbox = getRoleInboxState('media');
  const mobileBridge = getMobileBridgeStateSync();
  const promptHistory = loadPromptHistorySync().slice(0, 30);

  const totalTokensConsumed = quotas.windows ? quotas.windows.all.totalTokens : Object.values(AGENTS).reduce((acc, a) => acc + (a.tokens.totalTokens || 0), 0);
  const totalCostTRY = Object.values(AGENTS).reduce((acc, a) => acc + (a.cost ? a.cost.costTRY : 0), 0);
  const totalCostUSD = Object.values(AGENTS).reduce((acc, a) => acc + (a.cost ? a.cost.costUSD : 0), 0);
  const workingCount = Object.values(AGENTS).filter(a => a.status === 'working').length;
  const aliveCount = Object.values(AGENTS).filter(a => a.status !== 'stopped').length;

  return {
    agents: AGENTS,
    activeWorkspace,
    workspaceCandidates,
    freeTierOnly,
    accountPool,
    workProgress,
    activeLinks,
    requests,
    board: { done: board.done, total: board.total, percent: board.percent },
    quotas,
    employeeOfTheDay,
    producedProducts,
    managerInbox,
    mediaInbox,
    mobileBridge,
    promptHistory,
    graphify,
    eccBase,
    mediaFactory,
    gitHistory: cachedGitHistory,
    configuredProviders: getConfiguredProviders(),
    system: {
      engineRunning: aliveCount > 0,
      workingCount,
      aliveCount,
      activeProviders: Array.from(activeProviders).join(' + ') || 'AGY',
      totalTokensRaw: totalTokensConsumed,
      totalCostTRY: '₺' + totalCostTRY.toLocaleString('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
      totalCostUSD: '$' + totalCostUSD.toFixed(3),
      isSubscription: Array.from(activeProviders).every(p => p === 'AGY' || p === 'OLLAMA'),
      uptime: Math.round(process.uptime())
    }
  };
}

let cachedGitHistory = { repo: { branch: 'main', remoteUrl: '', headSha: '', dirtyFiles: 0 }, commits: [], rollbacks: [] };
let lastGitRefreshTs = 0;

const { VIDEO_RENDER_MODELS, mediaActionCommand } = require('./media_actions');

// Make sure the engine (and therefore Nova / Kai) is running so briefs and approvals are picked up.
function ensureEngineRunning() {
  exec('tmux has-session -t "ajans-engine" 2>/dev/null', (tErr) => {
    if (tErr) exec(`NO_ATTACH=1 bash "${path.join(PROJECT_DIR, 'engine', 'start_engine.sh')}" >/dev/null 2>&1 &`);
  });
}

function getMediaFactoryStateSync() {
  const pipePath = path.join(PROJECT_DIR, 'collaboration', 'media', 'pipeline.json');
  let items = [], spentTodayUsd = 0, dailyBudgetUsd = 25;
  if (fs.existsSync(pipePath)) {
    try {
      const p = JSON.parse(fs.readFileSync(pipePath, 'utf8'));
      // Everything that waits on the operator first (older scripts must never fall off the card), then recent items.
      const all = p.items || [];
      const waiting = all.filter(i => ['AWAITING_SCRIPT_APPROVAL', 'SCRIPT_REQUESTED', 'SCRIPT_APPROVED', 'RENDERING', 'AWAITING_APPROVAL'].includes(i.status));
      items = waiting.concat(all.filter(i => !waiting.includes(i) && i.status !== 'ARCHIVED').slice(0, 8));
      spentTodayUsd = p.spentTodayUsd || 0;
      dailyBudgetUsd = p.dailyBudgetUsd || 25;
    } catch (e) {}
  }
  const mcfg = readJsonSafe(path.join(PROJECT_DIR, 'config', 'marketing.json'), {});
  const mst = readJsonSafe(path.join(PROJECT_DIR, 'collaboration', 'media', 'autopilot_state.json'), {});
  const today = new Date().toISOString().slice(0, 10);
  const lastRunTs = Number(mst.lastRunTs || 0) * 1000;
  const autopilot = {
    enabled: Boolean(mcfg.enabled),
    intervalMinutes: mcfg.intervalMinutes || 240,
    maxPostsPerDay: mcfg.maxPostsPerDay || 3,
    postsToday: (mst.postsByDay || {})[new Date().toLocaleDateString('sv-SE')] || (mst.postsByDay || {})[today] || 0,
    lastCampaign: mst.lastCampaign || '',
    nextRunInSec: lastRunTs ? Math.max(0, Math.round((lastRunTs + (mcfg.intervalMinutes || 240) * 60000 - Date.now()) / 1000)) : 0
  };
  const scfg = Object.assign({ enabled: true, intervalMinutes: 1440 }, mcfg.scout || {});
  const sst = readJsonSafe(path.join(PROJECT_DIR, 'collaboration', 'media', 'scout_state.json'), {});
  const sLast = Number(sst.lastRunTs || 0) * 1000;
  const vcfg = mcfg.videoAds || {};
  return {
    autopilot,
    scout: {
      enabled: Boolean(scfg.enabled),
      lastRun: sst.lastRun || '',
      nextRunInSec: sLast ? Math.max(0, Math.round((sLast + scfg.intervalMinutes * 60000 - Date.now()) / 1000)) : 0
    },
    video: {
      renderModels: VIDEO_RENDER_MODELS,
      defaultRenderModel: VIDEO_RENDER_MODELS.includes(vcfg.model) ? vcfg.model : 'sonnet',
      renderedBy: 'director'
    },
    legacyFireflyRetired: true,
    cloudflareConfigured: Boolean(process.env.CLOUDFLARE_ACCOUNT_ID && process.env.CLOUDFLARE_API_TOKEN),
    cloudflareR2Bucket: process.env.CLOUDFLARE_R2_BUCKET || '',
    dailyBudgetUsd,
    spentTodayUsd,
    items
  };
}


// ── Multi-account pool (engine/account_pool.py) ─────────────────────────────
const ACCOUNTS_CONFIG_FILE = path.join(PROJECT_DIR, 'config', 'accounts.json');
const ACCOUNT_STATE_FILE = path.join(METRICS_DIR, 'account_pool_state.json');

function readJsonSafe(file, fallback) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch (e) { return fallback; }
}

function isPidAlive(pid) {
  try { process.kill(Number(pid), 0); return true; } catch (e) { return false; }
}

// Every 3 minutes: refresh live quotas and signed-in emails, and enable accounts added from the dashboard once
// their profile has signed in (account_pool.activate_signed_in_accounts). Logged-out profiles are skipped.
let poolRefreshRunning = false;
function refreshAccountPool() {
  if (poolRefreshRunning) return;
  poolRefreshRunning = true;
  execFile('python3', [path.join(PROJECT_DIR, 'engine', 'account_pool.py'), 'quota', '--refresh', '--quiet'],
    { cwd: PROJECT_DIR, timeout: 150000 }, () => { poolRefreshRunning = false; });
}
setTimeout(refreshAccountPool, 15000);
setInterval(refreshAccountPool, 180000);

function getAccountPoolStateSync() {
  const cfg = readJsonSafe(ACCOUNTS_CONFIG_FILE, null);
  if (!cfg || !Array.isArray(cfg.accounts)) return { configured: false, accounts: [], routing: {} };
  const st = readJsonSafe(ACCOUNT_STATE_FILE, {});
  const now = Date.now();
  const nowS = now / 1000;
  const cooldowns = st.cooldowns || {};
  const inflight = st.inflight || {};

  const usage = {};
  const bump = (id, key, tk) => {
    usage[id] = usage[id] || { tokens5h: 0, tokens24h: 0, turns5h: 0, turns24h: 0 };
    usage[id][key] += tk;
  };
  if (fs.existsSync(LEDGER_FILE)) {
    try {
      const lines = fs.readFileSync(LEDGER_FILE, 'utf8').split('\n');
      for (let i = lines.length - 1; i >= 0; i--) {
        const ln = lines[i];
        if (!ln.trim()) continue;
        let e; try { e = JSON.parse(ln); } catch (err) { continue; }
        const ts = Number(e.ts || 0);
        if (ts < now - 24 * 3600 * 1000) break;
        if (!e.account) continue;
        const tk = Number(e.totalTokens || 0);
        const trn = Number(e.turns || 1);
        bump(e.account, 'tokens24h', tk); bump(e.account, 'turns24h', trn);
        if (ts >= now - FIVE_HOURS_MS) { bump(e.account, 'tokens5h', tk); bump(e.account, 'turns5h', trn); }
      }
    } catch (e) {}
  }

  const rolesOn = {};
  for (const [role, a] of Object.entries(AGENTS)) {
    const m = readJsonSafe(path.join(METRICS_DIR, `${role}.json`), {});
    if (m.account && m.status === 'working') (rolesOn[m.account] = rolesOn[m.account] || []).push(role);
  }

  const quota = st.quota || {};
  const emailOf = a => String((a && a.email) || (st.emails || {})[a && a.id] || '').toLowerCase();
  const cfgById = Object.fromEntries(cfg.accounts.map(a => [a.id, a]));
  // Without a known email, duplicate Google logins show up as identical Gemini reset timestamps (to the second;
  // two new accounts first used in the same minute must not match). Two profiles with different known emails are
  // never duplicates.
  const sigOf = q => {
    const g = q && q.groups && q.groups.gemini;
    return g ? Object.keys(g).sort().map(w => `${w}:${String(g[w].resetAt || '')}`).join('|') : '';
  };
  const sigs = {};
  for (const [aid, q] of Object.entries(quota)) {
    const acc = cfgById[aid];
    if (!acc || acc.enabled === false) continue;
    const sg = sigOf(q); if (sg && /\d{2}:\d{2}:\d{2}/.test(sg)) (sigs[sg] = sigs[sg] || []).push(aid);
  }
  const dupOf = {};
  for (const ids of Object.values(sigs)) if (ids.length > 1) ids.forEach(id => {
    const mine = emailOf(cfgById[id]);
    const others = ids.filter(x => x !== id && !(mine && emailOf(cfgById[x]) && emailOf(cfgById[x]) !== mine));
    if (others.length) dupOf[id] = others;
  });
  // Same signed-in Google email on two enabled profiles = one account counted twice.
  const byEmail = {};
  for (const a of cfg.accounts) {
    const em = String(a.email || (st.emails || {})[a.id] || '').toLowerCase();
    if (em && a.enabled !== false) (byEmail[em] = byEmail[em] || []).push(a.id);
  }
  for (const ids of Object.values(byEmail)) if (ids.length > 1) ids.forEach(id => { dupOf[id] = [...new Set([...(dupOf[id] || []), ...ids.filter(x => x !== id)])]; });

  // Which employees route to each account (first rule that can reach it), for the "Used by" line.
  const accById = Object.fromEntries(cfg.accounts.map(a => [a.id, a]));
  const reach = (use, a) => use === a.id || (use.startsWith('plan:') && a.plan === use.slice(5)) || (use.startsWith('kind:') && a.kind === use.slice(5));
  const assigned = {};
  for (const [role, rules] of Object.entries(cfg.routing || {})) {
    if (role === 'default' || !AGENTS[role]) continue;
    (rules || []).forEach((r, prio) => {
      for (const a of cfg.accounts) {
        if (reach(r.use || '', a)) {
          assigned[a.id] = assigned[a.id] || {};
          if (assigned[a.id][role] === undefined || prio < assigned[a.id][role]) assigned[a.id][role] = prio;
        }
      }
    });
  }

  // FreeLLMAPI meter (engine/freellm_meter.py): live routed model, rate limit and monthly usage.
  const gwLive = readJsonSafe(path.join(METRICS_DIR, 'freellm_live.json'), null);
  const gatewayInfo = () => {
    if (!gwLive) return null;
    const last = gwLive.last || null;
    const u = gwLive.usage || null;
    const rl = gwLive.rateLimit || null;
    return {
      last: last ? { model: last.model, platform: last.platform, role: last.role, requested: last.requested,
        agoSec: Math.round(nowS - Number(last.at || 0)), fallbacks: last.fallbacks || 0 } : null,
      byRole: Object.fromEntries(Object.entries(gwLive.byRole || {}).map(([r, e]) => [r, { model: e.model, agoSec: Math.round(nowS - Number(e.at || 0)) }])),
      rateLimit: rl ? { limit: rl.limit, remaining: rl.remaining, resetInSec: Math.max(0, Math.round(Number(rl.resetAt || 0) - nowS)), agoSec: Math.round(nowS - Number(rl.at || 0)) } : null,
      usage: u ? { month: u.month, requests: u.requests, tokens: u.tokens, resetsAt: u.resetsAt,
        byKey: (u.byKey || []).map(k => ({ platform: k.platform, label: k.label || '', enabled: k.enabled !== false,
          requests: k.requests || 0, tokens: k.tokens || 0, requestCap: k.requestCap, tokenCap: k.tokenCap })) } : null
    };
  };

  // Operator's ~/.claude/settings.json "env" outranks AJANS: when it points Claude Code at the gateway,
  // every claude_cli account really runs on FreeLLMAPI.
  const gwAcc = cfg.accounts.find(x => x.gateway && x.gateway.meterPort);
  const userClaudeEnv = (readJsonSafe(path.join(os.homedir(), '.claude', 'settings.json'), {}) || {}).env || {};
  const claudeViaGateway = !!(gwAcc && String(userClaudeEnv.ANTHROPIC_BASE_URL || '').replace(/\/$/, '') === String(gwAcc.gateway.baseUrl || '').replace(/\/$/, ''));

  const accounts = cfg.accounts.map(a => {
    const cds = Object.entries(cooldowns)
      .filter(([k, v]) => k.startsWith(a.id + '|') && Number(v.until || 0) > nowS)
      .map(([k, v]) => ({ model: k.split('|')[1], reason: v.reason, secondsLeft: Math.round(v.until - nowS) }));
    const accountWide = cds.find(c => c.model === '*');
    const busy = Object.keys(inflight[a.id] || {}).filter(isPidAlive).length;
    const stats = (st.stats || {})[a.id] || { ok: 0, fail: 0 };
    const lastUsed = (st.lastUsed || {})[a.id];
    let state = 'ready';
    if (a.enabled === false) state = 'disabled';
    else if (accountWide && accountWide.reason === 'needs_login') state = 'needs_login';
    else if (accountWide) state = 'exhausted';
    else if (cds.length) state = 'partial';
    else if (busy > 0) state = 'working';
    return {
      id: a.id, label: a.label || a.id, kind: a.kind, plan: a.plan,
      tier: a.tier || '', email: a.email || ((st.emails || {})[a.id]) || '', models: a.models || '', modelPrefixes: a.modelPrefixes || null,
      maxConcurrent: a.maxConcurrent || 1, inflight: busy, state,
      cooldowns: cds, ok: stats.ok || 0, fail: stats.fail || 0,
      lastUsedAgoSec: lastUsed ? Math.round(nowS - lastUsed) : null,
      roles: rolesOn[a.id] || [],
      assigned: Object.entries(assigned[a.id] || {}).sort((x, y) => x[1] - y[1]).map(([role, prio]) => ({ role, primary: prio === 0 })),
      quota: quota[a.id] ? { fetchedAgoSec: Math.round(nowS - (quota[a.id].fetchedAt || 0)), groups: quota[a.id].groups } : null,
      duplicateOf: dupOf[a.id] || [],
      pendingLogin: a.pendingLogin || false,
      gateway: a.gateway && a.gateway.meterPort ? gatewayInfo() : null,
      viaGateway: !a.gateway && a.kind === 'claude_cli' && claudeViaGateway ? (gwAcc && gwAcc.id) : null,
      usage: usage[a.id] || { tokens5h: 0, tokens24h: 0, turns5h: 0, turns24h: 0 }
    };
  });
  return { configured: true, accounts, routing: cfg.routing || {} };
}


// ── Work progress per directive / wave (from the active workspace board) ──────
const ROLE_PREFIXES = new Set(['UX', 'BE', 'FE', 'QA', 'SEC', 'OPS', 'MKT', 'OP', 'SPEC', 'DEV', 'DES']);
function computeWorkProgress(activeWorkspace) {
  const boardPath = activeWorkspace && activeWorkspace.boardPath;
  if (!boardPath || !fs.existsSync(boardPath)) return { groups: [], overall: null };
  const lines = fs.readFileSync(boardPath, 'utf8').split('\n');
  const active = new Map();
  try {
    const cmdRoot = path.join(PROJECT_DIR, 'collaboration', 'commands');
    for (const role of fs.readdirSync(cmdRoot)) {
      const dir = path.join(cmdRoot, role);
      if (role === 'reports' || !fs.statSync(dir).isDirectory()) continue;
      for (const f of fs.readdirSync(dir)) {
        if (!f.endsWith('.json')) continue;
        const c = readJsonSafe(path.join(dir, f), null);
        if (c && c.task_id && (c.status === 'RUNNING' || c.status === 'PENDING')) active.set(c.task_id, c.status);
      }
    }
  } catch (e) {}

  const groups = new Map();
  let section = '';
  let total = 0, done = 0;
  for (const ln of lines) {
    const h = /^#{1,4}\s+(.+)$/.exec(ln);
    if (h) { section = h[1].replace(/[`*]/g, '').trim(); continue; }
    const m = /^\s*-\s*\[([ xX])\]\s*\**([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)\**\s*(?:\[([a-z]+)\])?[:\s]*(.*)$/.exec(ln);
    if (!m) continue;
    const isDone = m[1].toLowerCase() === 'x';
    const id = m[2];
    const segs = id.split('-');
    total++; if (isDone) done++;
    // Wave key: drop the leading role prefix and a trailing sequence number (UX-V4-01 -> V4, BE-SEC-OP-03 -> SEC-OP).
    let core = segs.slice(ROLE_PREFIXES.has(segs[0]) ? 1 : 0);
    if (core.length > 1 && /^\d+[A-Z]?$/.test(core[core.length - 1])) core = core.slice(0, -1);
    if (core.length === 1 && /^\d+[A-Z]?$/.test(core[0])) core = [segs[0]];
    const isOperator = m[3] === 'operator';
    // Operator-only items (keys, payments, decisions) share one group instead of one card per task.
    const key = isOperator ? '__operator' : (core.join('-') || id);
    if (/^AUTO/.test(key)) continue; // Nova autopilot tasks are tracked in the marketing card
    // Several waves can live under one board section: prefix the wave key so cards are distinguishable.
    const shortSection = section.split('(')[0].trim();
    const g = groups.get(key) || { key, title: isOperator ? 'Waiting on you (operator actions)' : `${key} · ${shortSection}`, operator: isOperator, total: 0, done: 0, running: 0, tasks: [] };
    g.total++; if (isDone) g.done++;
    const skipped = isDone && /SKIPPED by operator/.test(ln);
    const st = skipped ? 'skipped' : (isDone ? 'done' : (active.get(id) === 'RUNNING' ? 'running' : (active.get(id) === 'PENDING' ? 'queued' : 'todo')));
    if (st === 'running') g.running++;
    const text = (m[4] || '').replace(/\s*\*?\(SKIPPED by operator[^)]*\)\*?/, '').replace(/[`*]/g, '').trim();
    g.tasks.push({ id, role: m[3] || '', status: st, text: text.slice(0, 600) });
    if (!g.title && !isOperator) g.title = `${key} · ${section.split('(')[0].trim()}`;
    groups.set(key, g);
  }
  const list = Array.from(groups.values())
    // Keep finished waves visible when the operator skipped something, so the bar can be seen reaching 100%.
    .filter(g => g.done < g.total || g.tasks.some(t => t.status === 'skipped'))
    .sort((a, b) => ((a.done >= a.total) - (b.done >= b.total)) || (a.operator - b.operator) || (b.running - a.running) || (b.total - a.total))
    .slice(0, 4)
    .map(g => ({ ...g, percent: Math.round((g.done / g.total) * 100) }));
  return { groups: list, overall: { total, done, percent: total ? Math.round((done / total) * 100) : 0 } };
}

const FREE_TIER_FILE = path.join(METRICS_DIR, 'free_tier_mode.json');
const FREE_TIER_ROLE_MODELS = {
  lead: 'gemini-helium-xhigh',
  designer: 'gemini-helium-xhigh',
  security: 'gemini-helium-high',
  backend: 'gemini-helium-high',
  frontend: 'gemini-helium-high',
  qa: 'gemini-helium-medium',
  devops: 'gemini-helium-medium',
  media: 'gemini-helium-high',
  scout: 'gemini-helium-high',
  director: 'sonnet'
};
const STANDARD_ROLE_MODELS = {
  lead: DEFAULT_LEAD_MODEL,
  designer: DEFAULT_NEON_MODEL,
  security: DEFAULT_CARBON_MODEL,
  backend: DEFAULT_CARBON_MODEL,
  frontend: DEFAULT_FE_MODEL,
  qa: DEFAULT_NEON_MODEL,
  devops: DEFAULT_OPS_MODEL,
  media: DEFAULT_FLASH_HIGH,
  scout: DEFAULT_FLASH_HIGH,
  director: 'sonnet'
};

function getFreeTierModeSync() {
  // Retired: the account pool fails over paid Gemini -> free Hydrogen automatically.
  return false;
}

function setFreeTierModeSync(enabled) {
  const on = Boolean(enabled);
  const roleMap = on ? FREE_TIER_ROLE_MODELS : STANDARD_ROLE_MODELS;
  fs.writeFileSync(FREE_TIER_FILE, JSON.stringify({
    enabled: on,
    allowedModels: on ? ['gemini-3.8-flash-high', 'gemini-4-hydrogen-high', 'gemini-3.8-flash-medium', 'gemini-3.8-flash-low'] : [],
    updatedAt: new Date().toISOString()
  }, null, 2));

  for (const role of Object.keys(AGENTS)) {
    const targetModel = roleMap[role] || 'gemini-3.8-flash-high';
    AGENTS[role].model = targetModel;
    AGENTS[role].provider = 'agy';
    fs.writeFileSync(path.join(METRICS_DIR, `${role}_config.json`), JSON.stringify({
      provider: 'agy',
      model: targetModel,
      tier: role === 'devops' ? 'MEDIUM' : 'HIGH',
      updatedAt: Date.now()
    }, null, 2));
    const mf = path.join(METRICS_DIR, `${role}.json`);
    if (fs.existsSync(mf)) {
      try {
        const md = JSON.parse(fs.readFileSync(mf, 'utf8'));
        md.activeModel = targetModel;
        md.primaryModel = targetModel;
        if (on && md.status === 'error') {
          md.status = 'waiting';
          md.waitingReason = null;
        }
        fs.writeFileSync(mf, JSON.stringify(md, null, 2));
      } catch (e) {}
    }
  }
  if (on) {
    fs.writeFileSync(path.join(METRICS_DIR, 'lead_control.json'), JSON.stringify({ command: 'RUN', timestamp: Date.now() }, null, 2));
    fs.writeFileSync(path.join(METRICS_DIR, 'squad_control.json'), JSON.stringify({ command: 'RUN', timestamp: Date.now() }, null, 2));
  }
  return on;
}

const PROMPT_HISTORY_FILE = path.join(METRICS_DIR, 'prompt_history.json');

function loadPromptHistorySync() {
  if (!fs.existsSync(PROMPT_HISTORY_FILE)) return [];
  try {
    const d = JSON.parse(fs.readFileSync(PROMPT_HISTORY_FILE, 'utf8'));
    return Array.isArray(d.prompts) ? d.prompts : [];
  } catch (e) {
    return [];
  }
}

function appendPromptHistorySync(entry) {
  try {
    const existing = loadPromptHistorySync().filter(x => x.id !== entry.id);
    const updated = [entry, ...existing].slice(0, 80);
    const tmp = `${PROMPT_HISTORY_FILE}.${process.pid}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify({ prompts: updated }, null, 2));
    fs.renameSync(tmp, PROMPT_HISTORY_FILE);
  } catch (e) {}
}

function saveUploadedAttachmentsSync(targetRole, rawList) {
  if (!Array.isArray(rawList) || rawList.length === 0) return [];
  const attDir = path.join(PROJECT_DIR, 'collaboration', 'inbox', targetRole, 'attachments');
  fs.mkdirSync(attDir, { recursive: true });
  const saved = [];
  const tsPrefix = Date.now();
  for (const item of rawList.slice(0, 6)) {
    if (!item || !item.name || !item.dataBase64) continue;
    const cleanOrig = path.basename(String(item.name)).replace(/[^a-zA-Z0-9._-]/g, '_') || 'file.bin';
    const savedName = `${tsPrefix}_${saved.length}_${cleanOrig}`;
    const rawB64 = String(item.dataBase64).replace(/^data:[^;]+;base64,/, '');
    const buf = Buffer.from(rawB64, 'base64');
    if (buf.length === 0 || buf.length > 10 * 1024 * 1024) continue;
    const absPath = path.join(attDir, savedName);
    fs.writeFileSync(absPath, buf);
    saved.push({
      name: cleanOrig,
      savedName,
      path: absPath,
      previewUrl: `/api/inbox/attachments/${targetRole}/${encodeURIComponent(savedName)}`,
      mimeType: String(item.mimeType || 'application/octet-stream'),
      sizeKB: Math.max(1, Math.round(buf.length / 1024))
    });
  }
  return saved;
}

function getRoleInboxState(role) {
  const promptFile = path.join(PROJECT_DIR, 'collaboration', 'inbox', role, 'human_prompt.json');
  const replyFile = path.join(METRICS_DIR, `${role}_human_reply.json`);
  let pendingPrompt = null;
  let lastReply = null;
  if (fs.existsSync(promptFile)) {
    try { pendingPrompt = JSON.parse(fs.readFileSync(promptFile, 'utf8')); } catch (e) {}
  }
  if (fs.existsSync(replyFile)) {
    try { lastReply = JSON.parse(fs.readFileSync(replyFile, 'utf8')); } catch (e) {}
  }
  return {
    isPending: Boolean(pendingPrompt),
    pendingText: pendingPrompt ? pendingPrompt.text : null,
    lastReply
  };
}

// ─── MOBILE REMOTE PAIRING AUTH, CLOUDFLARE TUNNEL & OTA BUILDS ────────────
const MOBILE_AUTH_FILE = path.join(METRICS_DIR, 'mobile_auth.json');
let tunnelProc = null;
let activeTunnelUrl = '';

function getOrInitMobileAuth() {
  if (fs.existsSync(MOBILE_AUTH_FILE)) {
    try {
      const d = JSON.parse(fs.readFileSync(MOBILE_AUTH_FILE, 'utf8'));
      if (d.pin && d.pairToken) return d;
    } catch (e) {}
  }
  const envPin = (process.env.MOBILE_ACCESS_PIN || '').trim();
  const pin = /^\d{4,8}$/.test(envPin) ? envPin : String(100000 + crypto.randomInt(900000));
  const pairToken = crypto.randomBytes(18).toString('hex');
  const auth = { pin, pairToken, createdAt: new Date().toISOString() };
  fs.writeFileSync(MOBILE_AUTH_FILE, JSON.stringify(auth, null, 2));
  return auth;
}

function getLanIpAddress() {
  const nets = os.networkInterfaces();
  for (const name of Object.keys(nets)) {
    for (const net of nets[name] || []) {
      if (net.family === 'IPv4' && !net.internal) return net.address;
    }
  }
  return '127.0.0.1';
}

function getMobileBridgeStateSync() {
  const auth = getOrInitMobileAuth();
  const lanIp = getLanIpAddress();
  const lanBase = `http://${lanIp}:${PORT}`;
  const manifestPath = path.join(PROJECT_DIR, 'collaboration', 'builds', 'builds_manifest.json');
  const tgCfgPath = path.join(METRICS_DIR, 'telegram_config.json');
  let builds = [];
  if (fs.existsSync(manifestPath)) {
    try { builds = (JSON.parse(fs.readFileSync(manifestPath, 'utf8')).builds || []).slice(0, 8); } catch (e) {}
  }
  let tgConfigured = false, tgChatId = '';
  if (fs.existsSync(tgCfgPath)) {
    try {
      const tc = JSON.parse(fs.readFileSync(tgCfgPath, 'utf8'));
      tgConfigured = Boolean(tc.botToken);
      tgChatId = tc.chatId || '';
    } catch (e) {}
  }
  if (!tgConfigured) {
    const envPath = path.join(PROJECT_DIR, '.env');
    if (fs.existsSync(envPath)) {
      try {
        const rawEnv = fs.readFileSync(envPath, 'utf8');
        const mTok = rawEnv.match(/^TELEGRAM_BOT_TOKEN=(.+)$/m);
        const mCid = rawEnv.match(/^TELEGRAM_CHAT_ID=(.+)$/m);
        if (mTok && mTok[1].trim()) tgConfigured = true;
        if (mCid && mCid[1].trim()) tgChatId = mCid[1].trim();
      } catch (e) {}
    }
  }
  return {
    pin: auth.pin,
    lanIp,
    lanUrl: `${lanBase}/mobile`,
    lanPairUrl: `${lanBase}/mobile?key=${auth.pairToken}`,
    tunnelRunning: Boolean(tunnelProc && activeTunnelUrl),
    tunnelUrl: activeTunnelUrl ? `${activeTunnelUrl}/mobile` : '',
    tunnelPairUrl: activeTunnelUrl ? `${activeTunnelUrl}/mobile?key=${auth.pairToken}` : '',
    telegramConfigured: tgConfigured,
    telegramChatId: tgChatId,
    builds
  };
}

function startCloudflareQuickTunnel() {
  if (tunnelProc && activeTunnelUrl) return;
  const binCandidates = ['/opt/homebrew/bin/cloudflared', '/usr/local/bin/cloudflared', 'cloudflared'];
  const cfBin = binCandidates.find(b => b === 'cloudflared' || fs.existsSync(b)) || 'cloudflared';
  try {
    if (tunnelProc) { try { tunnelProc.kill(); } catch (e) {} }
    activeTunnelUrl = '';
    tunnelProc = spawn(cfBin, ['tunnel', '--url', `http://127.0.0.1:${PORT}`, '--no-autoupdate'], { stdio: ['ignore', 'pipe', 'pipe'] });
    const scanUrl = (chunk) => {
      const txt = String(chunk || '');
      const m = txt.match(/https:\/\/[a-zA-Z0-9-]+\.trycloudflare\.com/);
      if (m && !activeTunnelUrl) {
        activeTunnelUrl = m[0];
        cachedStateJson = JSON.stringify(computeStateSnapshot(lastTmuxActive));
      }
    };
    tunnelProc.stdout.on('data', scanUrl);
    tunnelProc.stderr.on('data', scanUrl);
    tunnelProc.on('exit', () => { tunnelProc = null; activeTunnelUrl = ''; });
  } catch (e) {
    tunnelProc = null;
  }
}

function stopCloudflareQuickTunnel() {
  if (tunnelProc) {
    try { tunnelProc.kill(); } catch (e) {}
    tunnelProc = null;
  }
  activeTunnelUrl = '';
}

function isDirectLocalhost(req) {
  if (req.headers['cf-connecting-ip'] || req.headers['x-forwarded-for']) return false;
  const addr = req.socket?.remoteAddress || '';
  return addr === '127.0.0.1' || addr === '::1' || addr === '::ffff:127.0.0.1';
}

function parseCookies(req) {
  const out = {};
  const raw = req.headers.cookie || '';
  for (const part of raw.split(';')) {
    const idx = part.indexOf('=');
    if (idx > 0) out[part.slice(0, idx).trim()] = part.slice(idx + 1).trim();
  }
  return out;
}

function isRemoteAuthorized(req) {
  if (isDirectLocalhost(req)) return true;
  const auth = getOrInitMobileAuth();
  const cookies = parseCookies(req);
  if (cookies.ajans_session && cookies.ajans_session === auth.pairToken) return true;
  const hdr = req.headers['x-ajans-pin'] || '';
  if (hdr && hdr === auth.pin) return true;
  return false;
}

function getEccBaseState() {
  const eccDir = path.join(PROJECT_DIR, '.agents');
  const countDir = (sub) => {
    const p = path.join(eccDir, sub);
    if (!fs.existsSync(p)) return 0;
    try { return fs.readdirSync(p).filter(x => !x.startsWith('.')).length; } catch (e) { return 0; }
  };
  return {
    repo: 'github.com/affaan-m/ECC',
    installed: fs.existsSync(eccDir),
    agents: countDir('agents'),
    skills: countDir('skills'),
    rules: countDir('rules'),
    workflows: countDir('workflows')
  };
}

function getGraphifyAndCheckpointState() {
  const graphPath = path.join(PROJECT_DIR, 'collaboration', 'memory', 'knowledge_graph.json');
  const cpPath = path.join(PROJECT_DIR, 'collaboration', 'checkpoints', 'checkpoints.json');
  let nodeCount = 0, edgeCount = 0, updatedAt = null;
  if (fs.existsSync(graphPath)) {
    try {
      const g = JSON.parse(fs.readFileSync(graphPath, 'utf8'));
      nodeCount = g.nodeCount || 0;
      edgeCount = g.edgeCount || 0;
      updatedAt = g.updatedAt || null;
    } catch (e) {}
  }
  let completedTasksCount = 0, checkpointsCount = 0, latestCheckpoint = null;
  if (fs.existsSync(cpPath)) {
    try {
      const c = JSON.parse(fs.readFileSync(cpPath, 'utf8'));
      completedTasksCount = (c.completedTasks || []).length;
      const cps = c.checkpoints || [];
      checkpointsCount = cps.length;
      if (cps.length > 0) latestCheckpoint = cps[cps.length - 1];
    } catch (e) {}
  }
  return { nodeCount, edgeCount, updatedAt, completedTasksCount, checkpointsCount, latestCheckpoint };
}

async function refreshGitAndGraphAsync(force = false) {
  const now = Date.now();
  if (!force && now - lastGitRefreshTs < 5500) return;
  lastGitRefreshTs = now;
  const graphPath = path.join(PROJECT_DIR, 'collaboration', 'memory', 'knowledge_graph.json');
  if (!fs.existsSync(graphPath)) {
    await execAsync(`python3 "${path.join(PROJECT_DIR, 'engine', 'graphify_mem.py')}" build`, 3500);
  }
  const gitOut = await execAsync(`python3 "${path.join(PROJECT_DIR, 'engine', 'git_ops.py')}" history`, 3500);
  if (gitOut.trim()) {
    try { cachedGitHistory = JSON.parse(gitOut); } catch (e) {}
  }
}

let isRefreshing = false;
async function backgroundTick() {
  if (isRefreshing) return;
  isRefreshing = true;
  try {
    const [tmuxActive] = await Promise.all([
      refreshTmuxLogsAsync(),
      refreshGitAndGraphAsync(false)
    ]);
    const state = computeStateSnapshot(tmuxActive);
    cachedStateJson = JSON.stringify(state);
    for (const clientRes of sseClients) {
      try { clientRes.write(`data: ${cachedStateJson}\n\n`); } catch (e) { sseClients.delete(clientRes); }
    }
  } catch (e) {
  } finally {
    isRefreshing = false;
  }
}

cachedStateJson = JSON.stringify(computeStateSnapshot(false));
setInterval(backgroundTick, 1800);
backgroundTick();

const MIME_TYPES = {
  '.mp4': 'video/mp4',
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.svg': 'image/svg+xml'
};

const server = http.createServer((req, res) => {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type');

  if (req.method === 'OPTIONS') { res.writeHead(204); res.end(); return; }

  const urlObj = new URL(req.url, `http://${req.headers.host || 'localhost'}`);
  const parsedUrl = urlObj.pathname;
  const queryKey = urlObj.searchParams.get('key');

  // QR Pairing Token Auto-Login -> sets HttpOnly session cookie & redirects cleanly!
  if (queryKey) {
    const auth = getOrInitMobileAuth();
    if (queryKey === auth.pairToken) {
      res.writeHead(302, {
        'Set-Cookie': `ajans_session=${auth.pairToken}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000`,
        'Location': parsedUrl === '/' ? '/mobile' : parsedUrl
      });
      res.end();
      return;
    }
  }

  // Mobile 6-Digit PIN Login Endpoint
  if (parsedUrl === '/api/mobile/auth' && req.method === 'POST') {
    let body = '';
    req.on('data', c => { if (body.length < 4096) body += c; });
    req.on('end', () => {
      try {
        const p = JSON.parse(body || '{}');
        const auth = getOrInitMobileAuth();
        if (String(p.pin || '').trim() === auth.pin) {
          res.writeHead(200, {
            'Set-Cookie': `ajans_session=${auth.pairToken}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000`,
            'Content-Type': 'application/json'
          });
          res.end(JSON.stringify({ ok: true }));
        } else {
          res.writeHead(401, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ ok: false, error: 'Invalid PIN' }));
        }
      } catch (e) {
        res.writeHead(400, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ ok: false }));
      }
    });
    return;
  }

  // Serve Mobile Command Center PWA shell & manifest (PIN gate inside mobile.html handles unauthenticated UI)
  if (parsedUrl === '/mobile' || parsedUrl === '/mobile/') {
    const mobFile = path.join(PUBLIC_DIR, 'mobile.html');
    if (fs.existsSync(mobFile)) {
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
      fs.createReadStream(mobFile).pipe(res);
      return;
    }
  }
  if (parsedUrl === '/manifest.json') {
    const manFile = path.join(PUBLIC_DIR, 'manifest.json');
    if (fs.existsSync(manFile)) {
      res.writeHead(200, { 'Content-Type': 'application/manifest+json; charset=utf-8' });
      fs.createReadStream(manFile).pipe(res);
      return;
    }
  }
  // Serve 180x180 PNG Apple Touch Icon unauthenticated so iOS Safari SpringBoard can always fetch it!
  if (parsedUrl === '/apple-touch-icon.png' || parsedUrl === '/apple-touch-icon-precomposed.png') {
    const iconFile = path.join(PUBLIC_DIR, 'apple-touch-icon.png');
    if (fs.existsSync(iconFile)) {
      res.writeHead(200, { 'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=86400' });
      fs.createReadStream(iconFile).pipe(res);
      return;
    }
  }

  // Enforce PIN / Pairing Cookie on ALL remote (non-localhost) API & preview requests!
  if (!isRemoteAuthorized(req)) {
    if (parsedUrl === '/') {
      res.writeHead(302, { 'Location': '/mobile' });
      res.end();
      return;
    }
    res.writeHead(401, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ error: 'Remote pairing required. Scan QR or enter 6-digit PIN at /mobile.' }));
    return;
  }

  // Save Telegram Bot Token & Chat ID directly from Dashboard UI (stored locally in collaboration/metrics/telegram_config.json)
  if (parsedUrl === '/api/mobile/telegram-config' && req.method === 'POST') {
    let body = '';
    req.on('data', c => { if (body.length < 8192) body += c; });
    req.on('end', () => {
      try {
        const p = JSON.parse(body || '{}');
        const tgCfgPath = path.join(METRICS_DIR, 'telegram_config.json');
        let existing = {};
        if (fs.existsSync(tgCfgPath)) {
          try { existing = JSON.parse(fs.readFileSync(tgCfgPath, 'utf8')); } catch (e) {}
        }
        const merged = {
          botToken: String(p.botToken !== undefined ? p.botToken : (existing.botToken || '')).trim(),
          chatId: String(p.chatId !== undefined ? p.chatId : (existing.chatId || '')).trim(),
          updatedAt: new Date().toISOString()
        };
        fs.writeFileSync(tgCfgPath, JSON.stringify(merged, null, 2), { mode: 0o600 });
        const st = computeStateSnapshot(lastTmuxActive);
        cachedStateJson = JSON.stringify(st);
        res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
        res.end(JSON.stringify({ ok: true, state: st }));
      } catch (e) {
        res.writeHead(400, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ ok: false, error: e.message }));
      }
    });
    return;
  }

  // Prompt History API (list / clear) & Uploaded Attachment Preview
  if (parsedUrl === '/api/prompts') {
    if (req.method === 'GET') {
      res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
      res.end(JSON.stringify({ prompts: loadPromptHistorySync() }));
      return;
    }
    if (req.method === 'POST') {
      let body = '';
      req.on('data', c => { if (body.length < 4096) body += c; });
      req.on('end', () => {
        try {
          const p = JSON.parse(body || '{}');
          if (p.action === 'clear') {
            fs.writeFileSync(PROMPT_HISTORY_FILE, JSON.stringify({ prompts: [] }, null, 2));
          }
          const st = computeStateSnapshot(lastTmuxActive);
          cachedStateJson = JSON.stringify(st);
          res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
          res.end(JSON.stringify({ ok: true, state: st }));
        } catch (e) {
          res.writeHead(400, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ ok: false, error: e.message }));
        }
      });
      return;
    }
  }

  if (parsedUrl.startsWith('/api/inbox/attachments/')) {
    const parts = parsedUrl.slice('/api/inbox/attachments/'.length).split('/');
    if (parts.length >= 2) {
      const rName = parts[0].replace(/[^a-z0-9_-]/gi, '');
      const fName = path.basename(decodeURIComponent(parts.slice(1).join('/')));
      const rootInbox = path.join(PROJECT_DIR, 'collaboration', 'inbox');
      const targetFile = path.join(rootInbox, rName, 'attachments', fName);
      if (targetFile.startsWith(rootInbox) && fs.existsSync(targetFile) && fs.statSync(targetFile).isFile()) {
        const ext = path.extname(targetFile).toLowerCase();
        res.writeHead(200, { 'Content-Type': MIME_TYPES[ext] || 'application/octet-stream' });
        fs.createReadStream(targetFile).pipe(res);
        return;
      }
    }
    res.writeHead(404, { 'Content-Type': 'text/plain' });
    res.end('Attachment not found');
    return;
  }

  // Dynamic Project / Folder Picker API (Mac Finder Dialog + 1-Click Switch)
  if (parsedUrl === '/api/workspace') {
    const wsScript = path.join(PROJECT_DIR, 'engine', 'workspace_cfg.py');
    const graphScript = path.join(PROJECT_DIR, 'engine', 'graphify_mem.py');
    if (req.method === 'GET') {
      execAsync(`python3 "${wsScript}" status`, 8000).then((rawOut) => {
        res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
        res.end(rawOut || JSON.stringify({ active: getActiveWorkspaceSync(), candidates: getWorkspaceCandidatesSync() }));
      });
      return;
    }
    if (req.method === 'POST') {
      let body = '';
      req.on('data', c => { if (body.length < 8192) body += c; });
      req.on('end', async () => {
        try {
          const p = JSON.parse(body || '{}');
          let rawOut = '{}';
          if (p.action === 'browse') {
            rawOut = await execAsync(`python3 "${wsScript}" browse`, 125000);
          } else if (p.action === 'select' && p.path) {
            const safeP = String(p.path).replace(/["`$\\]/g, '').trim();
            rawOut = await execAsync(`python3 "${wsScript}" set "${safeP}"`, 10000);
          }
          await execAsync(`python3 "${graphScript}" build`, 8000);
          await refreshGitAndGraphAsync(true);
          const st = computeStateSnapshot(lastTmuxActive);
          cachedStateJson = JSON.stringify(st);
          let parsedRes = {};
          try { parsedRes = JSON.parse(rawOut || '{}'); } catch (e) { parsedRes = { output: rawOut }; }
          res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
          res.end(JSON.stringify({ ok: true, result: parsedRes, state: st }));
        } catch (e) {
          res.writeHead(400, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ ok: false, error: e.message }));
        }
      });
      return;
    }
  }

  // Live Flutter Project Overview Card for 2D Office Wall Frame & Mobile Preview
  if (parsedUrl === '/preview/flutter-overview') {
    const ws = getActiveWorkspaceSync();
    const prods = getProducedProducts();
    const rows = (prods.dartScreens || []).map(d =>
      `<div style="display:flex;justify-content:space-between;padding:7px 10px;background:rgba(255,255,255,0.04);border:1px solid rgba(255,255,255,0.08);border-radius:8px;font-family:monospace;font-size:12px;">
        <span style="color:#38bdf8;">${d.file}</span>
        <span style="color:#94a3b8;">${new Date(d.mtime).toLocaleTimeString('tr-TR')}</span>
      </div>`
    ).join('');
    const html = `<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
      <title>${ws.name} — Flutter Workspace</title>
      <style>body{margin:0;background:#0b0e16;color:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,sans-serif;padding:22px;}
      .btn{background:linear-gradient(135deg,#2563eb,#4f46e5);color:#fff;border:none;border-radius:10px;padding:10px 14px;font-weight:700;cursor:pointer;margin-right:8px;}</style></head>
      <body>
        <div style="font-size:11px;color:#34d399;font-weight:700;text-transform:uppercase;">● Active Flutter Target Connected</div>
        <h2 style="margin:6px 0 4px;">🍎 ${ws.name} (${ws.stackLabel})</h2>
        <div style="font-family:monospace;font-size:12px;color:#94a3b8;margin-bottom:16px;">${ws.flutterDir || ws.path}</div>
        <div style="margin-bottom:16px;">
          <button class="btn" onclick="runAct('install')">📱 Install / Launch on iPhone Simulator</button>
          <button class="btn" style="background:linear-gradient(135deg,#059669,#10b981);" onclick="runAct('ipa')">🍎 Build Native iOS .IPA</button>
          <span id="st" style="font-size:12px;color:#fbbf24;margin-left:6px;"></span>
        </div>
        <div style="font-size:11px;color:#94a3b8;font-weight:700;text-transform:uppercase;margin-bottom:8px;">Recently Modified Flutter Dart Files</div>
        <div style="display:flex;flex-direction:column;gap:6px;">${rows || '<div>No .dart files found</div>'}</div>
        <script>
          function runAct(a){
            document.getElementById('st').innerText='⏳ Running Flutter ' + a + '...';
            fetch('/api/builds',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:a})})
              .then(r=>r.json()).then(d=>{document.getElementById('st').innerText=d.result?.note||d.result?.error||'Done!';});
          }
        </script>
      </body></html>`;
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' });
    res.end(html);
    return;
  }

  // Cloudflare 4G/5G Tunnel Control API
  if (parsedUrl === '/api/mobile/tunnel' && req.method === 'POST') {
    let body = '';
    req.on('data', c => { if (body.length < 4096) body += c; });
    req.on('end', () => {
      const p = JSON.parse(body || '{}');
      if (p.action === 'stop') stopCloudflareQuickTunnel();
      else startCloudflareQuickTunnel();
      setTimeout(() => {
        const st = computeStateSnapshot(lastTmuxActive);
        cachedStateJson = JSON.stringify(st);
        res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
        res.end(JSON.stringify({ ok: true, state: st }));
      }, p.action === 'stop' ? 150 : 2800);
    });
    return;
  }

  // OTA App Build & iPhone Delivery API
  if (parsedUrl === '/api/builds' && req.method === 'POST') {
    let body = '';
    req.on('data', c => { if (body.length < 16384) body += c; });
    req.on('end', async () => {
      try {
        const p = JSON.parse(body || '{}');
        const bridgeScript = path.join(PROJECT_DIR, 'engine', 'mobile_bridge.py');
        let rawOut = '{}';
        if (p.action === 'ipa' || p.action === 'ios') {
          rawOut = await execAsync(`python3 "${bridgeScript}" build ipa`, 420000);
        } else if (p.action === 'apk') {
          rawOut = await execAsync(`python3 "${bridgeScript}" build apk`, 300000);
        } else if (p.action === 'pwa' || p.action === 'zip' || p.action === 'ios_pwa') {
          rawOut = await execAsync(`python3 "${bridgeScript}" build ios_pwa`, 30000);
        } else if (p.action === 'install') {
          const mb = getMobileBridgeStateSync();
          const liveAppUrl = (activeTunnelUrl || `http://${mb.lanIp}:${PORT}`) + '/preview/frontend/index.html?ios_install=1';
          rawOut = await execAsync(`python3 "${bridgeScript}" install "" "${liveAppUrl}"`, 180000);
        } else if (p.action === 'telegram') {
          const mb = getMobileBridgeStateSync();
          const ws = getActiveWorkspaceSync();
          const shareUrl = mb.tunnelPairUrl || mb.lanPairUrl;
          // Strictly pick an .ipa build when present (or on Flutter workspaces let Python build .ipa automatically — never .zip!)
          const ipaBuild = mb.builds.find(b => b.fileName && b.fileName.endsWith('.ipa'));
          const chosenFile = ipaBuild ? ipaBuild.fileName : (ws.isFlutter ? '' : (mb.builds[0] ? mb.builds[0].fileName : ''));
          rawOut = await execAsync(`python3 "${bridgeScript}" telegram "${shareUrl}" "${chosenFile}"`, 420000);
        }
        const st = computeStateSnapshot(lastTmuxActive);
        cachedStateJson = JSON.stringify(st);
        let parsedRes = {};
        try { parsedRes = JSON.parse(rawOut || '{}'); } catch (e) { parsedRes = { output: rawOut }; }
        res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
        res.end(JSON.stringify({ ok: true, result: parsedRes, state: st }));
      } catch (e) {
        res.writeHead(400, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ ok: false, error: e.message }));
      }
    });
    return;
  }

  // Serve Compiled .ipa / .zip / .apk Build Artifacts Over-the-Air (OTA) to iPhone
  if (parsedUrl.startsWith('/api/builds/download/')) {
    const fname = path.basename(parsedUrl.slice('/api/builds/download/'.length));
    const buildsRoot = path.join(PROJECT_DIR, 'collaboration', 'builds');
    const targetFile = path.join(buildsRoot, fname);
    if (targetFile.startsWith(buildsRoot) && fs.existsSync(targetFile) && fs.statSync(targetFile).isFile()) {
      const ctype = fname.endsWith('.ipa')
        ? 'application/octet-stream'
        : (fname.endsWith('.apk') ? 'application/vnd.android.package-archive' : 'application/zip');
      res.writeHead(200, {
        'Content-Type': ctype,
        'Content-Disposition': `attachment; filename="${fname}"`
      });
      fs.createReadStream(targetFile).pipe(res);
      return;
    }
    res.writeHead(404, { 'Content-Type': 'text/plain' });
    res.end('Build artifact not found');
    return;
  }

  // Proxy produced App Backend APIs (/api/merchants, /api/users, /api/tasks, /api/compliance, /api/health) to 127.0.0.1:4000!
  if (/^\/api\/(merchants|users|tasks|compliance|health)(\/|$)/.test(parsedUrl)) {
    ensureAppBackendRunning();
    const proxyReq = http.request({
      hostname: '127.0.0.1',
      port: 4000,
      path: req.url,
      method: req.method,
      headers: { ...req.headers, host: '127.0.0.1:4000' }
    }, (proxyRes) => {
      res.writeHead(proxyRes.statusCode || 200, proxyRes.headers);
      proxyRes.pipe(res);
    });
    proxyReq.on('error', () => {
      res.writeHead(503, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: 'App backend starting on :4000' }));
    });
    req.pipe(proxyReq);
    return;
  }

  if (parsedUrl === '/api/stream') {
    res.writeHead(200, {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-cache',
      'Connection': 'keep-alive'
    });
    res.write(`data: ${cachedStateJson}\n\n`);
    sseClients.add(res);
    req.on('close', () => sseClients.delete(res));
    return;
  }

  if (parsedUrl === '/api/state') {
    res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
    res.end(cachedStateJson);
    return;
  }

  // Operator skip / restore of a board task (localhost only). Skipped tasks count as closed and are never executed.
  if (parsedUrl === '/api/board/task' && req.method === 'POST') {
    const ra = req.socket.remoteAddress || '';
    if (!/^(::1|127\.0\.0\.1|::ffff:127\.0\.0\.1)$/.test(ra)) { res.writeHead(403); res.end('{}'); return; }
    let body = '';
    req.on('data', chunk => { if (body.length < 4096) body += chunk; });
    req.on('end', () => {
      try {
        const p = JSON.parse(body || '{}');
        const id = String(p.id || '');
        if (!/^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$/.test(id) || !['skip', 'restore'].includes(p.action)) throw new Error('bad request');
        const ws = getActiveWorkspaceSync();
        const boardPath = ws && ws.boardPath;
        if (!boardPath || !fs.existsSync(boardPath)) throw new Error('board not found');
        const esc = id.replace(/[-]/g, '\\-');
        const lines = fs.readFileSync(boardPath, 'utf8').split('\n');
        const re = new RegExp(`^(\\s*-\\s*\\[)([ xX])(\\]\\s*\\**${esc})(?![\\w-])(.*)$`);
        let changed = false;
        for (let i = 0; i < lines.length; i++) {
          const m = re.exec(lines[i]);
          if (!m) continue;
          if (p.action === 'skip' && m[2] === ' ') {
            const day = new Date().toISOString().slice(0, 10);
            const reason = String(p.reason || '').replace(/[()*`\n]/g, '').slice(0, 80);
            lines[i] = `${m[1]}x${m[3]}${m[4]} *(SKIPPED by operator ${day}${reason ? ': ' + reason : ''})*`;
            changed = true;
          } else if (p.action === 'restore' && /SKIPPED by operator/.test(m[4])) {
            lines[i] = `${m[1]} ${m[3]}${m[4].replace(/\s*\*?\(SKIPPED by operator[^)]*\)\*?/, '')}`;
            changed = true;
          }
          break;
        }
        if (!changed) throw new Error(p.action === 'skip' ? 'task not found or already closed' : 'task was not skipped by the operator');
        fs.writeFileSync(boardPath, lines.join('\n'));
        const st = computeStateSnapshot(lastTmuxActive);
        cachedStateJson = JSON.stringify(st);
        res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
        res.end(JSON.stringify({ success: true, id, action: p.action, state: st }));
      } catch (e) {
        res.writeHead(400, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ success: false, error: e.message }));
      }
    });
    return;
  }

  // Marketing API: video briefs become Claude-written scripts; approved scripts are rendered by Kai (director).
  if (parsedUrl === '/api/media' && req.method === 'POST') {
    let body = '';
    req.on('data', chunk => { if (body.length < 32768) body += chunk; });
    req.on('end', async () => {
      try {
        const p = JSON.parse(body || '{}');
        const cmd = mediaActionCommand(p);
        let rawOut = '{}';
        if (cmd) {
          // Keep stdout on a non-zero exit too: the engine prints {"ok": false, "error": ...} and the panel shows it.
          rawOut = await new Promise(resolve => exec(cmd, { encoding: 'utf8', timeout: 15000 }, (err, stdout) => {
            resolve(stdout || (err ? JSON.stringify({ ok: false, error: err.killed ? 'timed out' : String(err.message || err).slice(0, 200) }) : '{}'));
          }));
          if (['brief', 'create', 'approve_script'].includes(p.action)) ensureEngineRunning();
        } else {
          rawOut = JSON.stringify({ ok: false, error: `unknown or empty media action '${String(p.action || '')}'` });
        }
        const st = computeStateSnapshot(lastTmuxActive);
        cachedStateJson = JSON.stringify(st);
        let parsedRes = {};
        try { parsedRes = JSON.parse(rawOut || '{}'); } catch (e) { parsedRes = { output: rawOut }; }
        res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
        res.end(JSON.stringify({ success: true, result: parsedRes, state: st }));
      } catch (e) {
        res.writeHead(400, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ error: e.message }));
      }
    });
    return;
  }

  // Reels Studio v2 Script Inspector & Inline Scene Editor API (GET / POST /api/reels/script)
  if (parsedUrl === '/api/reels/script') {
    const rsScript = path.join(PROJECT_DIR, 'engine', 'reels_studio.py');
    if (req.method === 'GET') {
      const id = String(urlObj.searchParams.get('id') || '').replace(/[^A-Za-z0-9_-]/g, '');
      if (!id) {
        res.writeHead(400, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ ok: false, error: 'Missing script id' }));
        return;
      }
      execFile('python3', [rsScript, 'get', id], { cwd: PROJECT_DIR, timeout: 10000 }, (err, stdout) => {
        let out = { ok: false, error: (err && err.message) || 'Failed to read script' };
        try { out = JSON.parse(String(stdout || '').trim()); } catch (e) {}
        res.writeHead(out.ok ? 200 : 404, { 'Content-Type': 'application/json; charset=utf-8' });
        res.end(JSON.stringify(out));
      });
      return;
    }
    if (req.method === 'POST') {
      let body = '';
      req.on('data', chunk => { if (body.length < 65536) body += chunk; });
      req.on('end', () => {
        let p = {};
        try { p = JSON.parse(body || '{}'); } catch (e) {
          res.writeHead(400, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ ok: false, error: 'Invalid JSON' }));
          return;
        }
        const id = String(p.id || '').replace(/[^A-Za-z0-9_-]/g, '');
        if (!id || !p.script || typeof p.script !== 'object') {
          res.writeHead(400, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ ok: false, error: 'Missing id or script payload' }));
          return;
        }
        execFile('python3', [rsScript, 'save', id, JSON.stringify(p.script)], { cwd: PROJECT_DIR, timeout: 15000 }, (err, stdout) => {
          let out = { ok: false, error: (err && err.message) || 'Failed to save script' };
          try { out = JSON.parse(String(stdout || '').trim()); } catch (e) {}
          const st = computeStateSnapshot(lastTmuxActive);
          cachedStateJson = JSON.stringify(st);
          res.writeHead(out.ok ? 200 : 400, { 'Content-Type': 'application/json; charset=utf-8' });
          res.end(JSON.stringify({ ok: Boolean(out.ok), result: out, state: st }));
        });
      });
      return;
    }
  }

  // Serve marketing previews: posters, scripts and rendered videos (/preview/media/...)
  if (parsedUrl.startsWith('/preview/media/')) {
    const rel = parsedUrl.slice('/preview/media/'.length);
    const safeRel = path.normalize(rel).replace(/^(\.\.[/\\])+/, '');
    const mediaPrevRoot = path.join(PROJECT_DIR, 'collaboration', 'media', 'previews');
    const targetFile = path.join(mediaPrevRoot, safeRel);
    if (targetFile.startsWith(mediaPrevRoot) && fs.existsSync(targetFile) && fs.statSync(targetFile).isFile()) {
      const ext = path.extname(targetFile).toLowerCase();
      const size = fs.statSync(targetFile).size;
      const range = req.headers.range;
      const m = range && /bytes=(\d*)-(\d*)/.exec(range);
      if (m && ext === '.mp4') {
        // Safari/iOS only play MP4 when the server honours byte ranges.
        const start = m[1] ? parseInt(m[1], 10) : 0;
        const end = m[2] ? Math.min(parseInt(m[2], 10), size - 1) : size - 1;
        res.writeHead(206, { 'Content-Type': 'video/mp4', 'Content-Range': `bytes ${start}-${end}/${size}`, 'Accept-Ranges': 'bytes', 'Content-Length': end - start + 1 });
        fs.createReadStream(targetFile, { start, end }).pipe(res);
        return;
      }
      res.writeHead(200, { 'Content-Type': MIME_TYPES[ext] || 'text/html; charset=utf-8', 'Accept-Ranges': 'bytes', 'Content-Length': size });
      fs.createReadStream(targetFile).pipe(res);
    } else {
      res.writeHead(404, { 'Content-Type': 'text/plain' });
      res.end('Media preview not found');
    }
    return;
  }

  // Active Git / Checkpoint / Rollback / Graphify API
  if (parsedUrl === '/api/git' && req.method === 'POST') {
    let body = '';
    req.on('data', chunk => { if (body.length < 32768) body += chunk; });
    req.on('end', async () => {
      try {
        const p = JSON.parse(body || '{}');
        const gitScript = path.join(PROJECT_DIR, 'engine', 'git_ops.py');
        const graphScript = path.join(PROJECT_DIR, 'engine', 'graphify_mem.py');
        let rawOut = '{}';
        if (p.action === 'checkpoint') {
          const safeLbl = String(p.label || 'Studio Checkpoint').replace(/["`$\\]/g, '').slice(0, 80);
          rawOut = await execAsync(`python3 "${gitScript}" checkpoint "${safeLbl}"`, 8000);
        } else if (p.action === 'rollback') {
          const safeSha = String(p.targetSha || 'HEAD').replace(/[^a-zA-Z0-9._~^-]/g, '');
          const safeRsn = String(p.reason || 'Dashboard operator rollback').replace(/["`$\\]/g, '').slice(0, 90);
          rawOut = await execAsync(`python3 "${gitScript}" rollback "${safeSha}" "${safeRsn}"`, 10000);
        } else if (p.action === 'commit') {
          const safeSum = String(p.summary || 'Verified studio deliverables').replace(/["`$\\]/g, '').slice(0, 120);
          rawOut = await execAsync(`python3 "${gitScript}" commit "MANUAL" "lead" "${safeSum}"`, 10000);
        } else if (p.action === 'push') {
          rawOut = await execAsync(`python3 "${gitScript}" push`, 25000);
        } else if (p.action === 'rebuild_graph') {
          rawOut = await execAsync(`python3 "${graphScript}" build`, 8000);
        }
        await refreshGitAndGraphAsync(true);
        const st = computeStateSnapshot(lastTmuxActive);
        cachedStateJson = JSON.stringify(st);
        let parsedRes = {};
        try { parsedRes = JSON.parse(rawOut || '{}'); } catch (e) { parsedRes = { output: rawOut }; }
        res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
        res.end(JSON.stringify({ success: true, result: parsedRes, state: st }));
      } catch (e) {
        res.writeHead(400, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ error: e.message }));
      }
    });
    return;
  }

  // Update customizable 5-hour / 1-week / token quota limits
  // Open a Terminal window on this Mac with the interactive sign-in for one pooled account.
  if (parsedUrl === '/api/accounts/login' && req.method === 'POST') {
    let body = '';
    req.on('data', chunk => { if (body.length < 4096) body += chunk; });
    req.on('end', () => {
      const send = (code, obj) => { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(obj)); };
      const remote = String(req.socket.remoteAddress || '');
      if (!/^(::1|127\.0\.0\.1|::ffff:127\.0\.0\.1)$/.test(remote)) return send(403, { error: 'Sign-in can only be started from this Mac.' });
      let id = '';
      try { id = String(JSON.parse(body || '{}').id || ''); } catch (e) {}
      const cfg = readJsonSafe(ACCOUNTS_CONFIG_FILE, { accounts: [] });
      if (!/^[A-Za-z0-9_-]{1,40}$/.test(id) || !(cfg.accounts || []).some(a => a.id === id)) return send(400, { error: 'Unknown account' });
      const shellCmd = `cd '${PROJECT_DIR.replace(/'/g, "'\\''")}' && python3 engine/account_pool.py login ${id} --then-refresh`;
      const script = `tell application "Terminal"\n activate\n do script "${shellCmd.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"\nend tell`;
      const child = spawn('osascript', ['-e', script], { stdio: 'ignore' });
      child.on('error', e => send(500, { error: e.message }));
      child.on('exit', code => code === 0 ? send(200, { success: true }) : send(500, { error: `osascript exited ${code}` }));
    });
    return;
  }

  // Edit config/accounts.json from the dashboard: add a Gemini account, enable/disable one, reorder a role's routing.
  // All edits go through engine/account_pool.py (one locked writer); local requests only.
  if (parsedUrl === '/api/accounts/edit' && req.method === 'POST') {
    let body = '';
    req.on('data', chunk => { if (body.length < 4096) body += chunk; });
    req.on('end', () => {
      const send = (code, obj) => { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(obj)); };
      const remote = String(req.socket.remoteAddress || '');
      if (!/^(::1|127\.0\.0\.1|::ffff:127\.0\.0\.1)$/.test(remote)) return send(403, { error: 'Account changes can only be made from this Mac.' });
      let p = {};
      try { p = JSON.parse(body || '{}'); } catch (e) { return send(400, { error: 'Bad JSON' }); }
      const tok = v => /^[A-Za-z0-9._:/-]{1,80}$/.test(String(v));
      let args;
      if (p.op === 'add' && ['free', 'pro', 'plus'].includes(p.kind)) args = ['add', p.kind];
      else if ((p.op === 'enable' || p.op === 'disable' || p.op === 'recheck') && tok(p.id)) args = [p.op, p.id];
      else if (p.op === 'route' && tok(p.role) && ['up', 'down', 'remove'].includes(p.action) && Number.isInteger(p.index)) args = ['route', p.role, p.action, String(p.index)];
      else if (p.op === 'route' && tok(p.role) && p.action === 'add' && tok(p.use) && tok(p.model)) args = ['route', p.role, 'add', p.use, p.model].concat(Number.isInteger(p.index) ? [String(p.index)] : []);
      else return send(400, { error: 'Unsupported change' });
      execFile('python3', [path.join(PROJECT_DIR, 'engine', 'account_pool.py'), ...args], { cwd: PROJECT_DIR, timeout: p.op === 'recheck' ? 90000 : 20000 }, (err, stdout) => {
        let out = {};
        try { out = JSON.parse(String(stdout).trim().split('\n').pop()); } catch (e) { out = { ok: false, error: (err && err.message) || 'No answer' }; }
        if (!out.ok) return send(400, { error: out.error || 'Change failed' });
        const st = computeStateSnapshot(lastTmuxActive);
        cachedStateJson = JSON.stringify(st);
        send(200, Object.assign(out, { accountPool: st.accountPool }));
      });
    });
    return;
  }

  if (parsedUrl === '/api/quotas' && req.method === 'POST') {
    let body = '';
    req.on('data', chunk => { if (body.length < 16384) body += chunk; });
    req.on('end', () => {
      try {
        const limits = saveQuotaLimits(JSON.parse(body || '{}'));
        const st = computeStateSnapshot(lastTmuxActive);
        cachedStateJson = JSON.stringify(st);
        res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
        res.end(JSON.stringify({ success: true, limits, state: st }));
      } catch (e) {
        res.writeHead(400, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ error: e.message }));
      }
    });
    return;
  }

  // Serve live visual previews of produced frontend products (/preview/frontend/...) with automatic iPhone PWA headers!
  if (parsedUrl.startsWith('/preview/frontend/')) {
    const rel = parsedUrl.slice('/preview/frontend/'.length);
    const safeRel = path.normalize(rel).replace(/^(\.\.[/\\])+/, '');
    const frontendRoot = path.join(PROJECT_DIR, 'frontend');
    const targetFile = path.join(frontendRoot, safeRel);
    if (targetFile.startsWith(frontendRoot) && fs.existsSync(targetFile) && fs.statSync(targetFile).isFile()) {
      const ext = path.extname(targetFile).toLowerCase();
      if (ext === '.html') {
        try {
          let html = fs.readFileSync(targetFile, 'utf8');
          const iosMeta = `
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">`;
          if (!html.includes('apple-mobile-web-app-capable')) {
            html = html.includes('</head>') ? html.replace('</head>', `${iosMeta}\n</head>`) : (iosMeta + html);
          }
          if (urlObj.searchParams.get('ios_install') === '1' && !html.includes('ajans-ios-banner')) {
            const banner = `
<div id="ajans-ios-banner" style="position:fixed;left:12px;right:12px;bottom:16px;z-index:99999;background:rgba(15,23,42,0.96);color:#f8fafc;border:1px solid rgba(56,189,248,0.45);border-radius:14px;padding:12px 14px;font-family:-apple-system,BlinkMacSystemFont,sans-serif;font-size:13px;line-height:1.4;box-shadow:0 12px 30px rgba(0,0,0,0.55);display:flex;align-items:center;justify-content:space-between;gap:10px;">
  <div><b>🍎 Install on your iPhone:</b><br>Tap Safari <b>Share [↑]</b> below ➔ <b>Add to Home Screen</b></div>
  <button onclick="this.parentElement.remove()" style="background:rgba(255,255,255,0.1);border:none;color:#fff;border-radius:8px;padding:6px 10px;font-weight:700;">OK</button>
</div>
<script>if(window.navigator.standalone){const b=document.getElementById('ajans-ios-banner');if(b)b.remove();}</script>`;
            html = html.includes('</body>') ? html.replace('</body>', `${banner}\n</body>`) : (html + banner);
          }
          res.writeHead(200, {
            'Content-Type': 'text/html; charset=utf-8',
            'Cache-Control': 'no-store, no-cache, must-revalidate'
          });
          res.end(html);
          return;
        } catch (e) {}
      }
      res.writeHead(200, {
        'Content-Type': MIME_TYPES[ext] || 'text/plain; charset=utf-8',
        'Cache-Control': 'no-store, no-cache, must-revalidate'
      });
      fs.createReadStream(targetFile).pipe(res);
    } else {
      res.writeHead(404, { 'Content-Type': 'text/plain' });
      res.end('Preview asset not found');
    }
    return;
  }

  if (parsedUrl.startsWith('/api/logs/')) {
    const agentId = parsedUrl.split('/')[3];
    const agent = AGENTS[agentId];
    if (!agent) {
      res.writeHead(404, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: 'Agent not found' }));
      return;
    }
    const target = agent.paneId || `ajans-engine:${agent.paneIndex}`;
    execAsync(`tmux capture-pane -pt "${target}" -S -80 2>/dev/null`).then((freshLogs) => {
      if (freshLogs.trim()) paneLogsCache[agentId] = freshLogs;
      const replyFile = path.join(METRICS_DIR, `${agentId}_human_reply.json`);
      let humanReply = null;
      if (fs.existsSync(replyFile)) {
        try { humanReply = JSON.parse(fs.readFileSync(replyFile, 'utf8')); } catch (e) {}
      }
      res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
      res.end(JSON.stringify({
        agentId,
        logs: paneLogsCache[agentId],
        status: agent.status,
        currentTask: agent.currentTask,
        waitingReason: agent.waitingReason,
        errorMessage: agent.errorMessage,
        humanReply
      }));
    });
    return;
  }

  if (parsedUrl.startsWith('/api/action/') && req.method === 'POST') {
    const agentId = parsedUrl.split('/')[3];
    let body = '';
    let aborted = false;
    req.on('data', chunk => {
      if (aborted) return;
      if (body.length + chunk.length > 16 * 1024 * 1024) {
        aborted = true;
        res.writeHead(413, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ error: 'Uploaded attachments exceed 16MB limit' }));
        return;
      }
      body += chunk;
    });
    req.on('end', () => {
      if (aborted) return;
      try {
        const payload = JSON.parse(body || '{}');
        const agent = AGENTS[agentId];

        if (payload.action === 'pause' && agent) {
          fs.writeFileSync(path.join(METRICS_DIR, `${agentId}_control.json`), JSON.stringify({ command: 'PAUSE', timestamp: Date.now() }, null, 2));
        } else if (payload.action === 'stop_lead') {
          fs.writeFileSync(path.join(METRICS_DIR, 'lead_control.json'), JSON.stringify({ command: 'PAUSE', reason: 'Stopped by operator', timestamp: Date.now() }, null, 2));
        } else if (payload.action === 'toggle_free_tier') {
          // Free Tier Mode is retired (automatic paid -> free failover); keep the action as a no-op.
        } else if (payload.action === 'resume' && agent) {
          fs.writeFileSync(path.join(METRICS_DIR, `${agentId}_control.json`), JSON.stringify({ command: 'RUN', timestamp: Date.now() }, null, 2));
        } else if (payload.action === 'restart' && agent) {
          fs.writeFileSync(path.join(METRICS_DIR, `${agentId}_control.json`), JSON.stringify({ command: 'RUN', timestamp: Date.now() }, null, 2));
          const safeModel = String(agent.model || '').replace(/[^a-zA-Z0-9._:/-]/g, '');
          const safeProv = String(agent.provider || 'auto').replace(/[^a-zA-Z0-9_-]/g, '');
          const provFlag = safeProv && safeProv !== 'auto' ? `--provider ${safeProv}` : '';
          const modFlag = safeModel ? `--model ${safeModel}` : '';
          const target = agent.paneId || `ajans-engine:${agent.paneIndex}`;
          exec(`tmux send-keys -t "${target}" C-c "clear && AJANS_TMUX_SESSION=ajans-engine python3 engine/worker.py --role ${agentId} ${provFlag} ${modFlag}" C-m 2>/dev/null`);
        } else if (payload.action === 'start_all' || payload.action === 'start_engine') {
          const prov = String(payload.provider || '').replace(/[^a-zA-Z0-9_-]/g, '');
          const provArg = prov && prov !== 'auto' ? `--provider ${prov}` : '';
          exec(`NO_ATTACH=1 bash "${path.join(PROJECT_DIR, 'engine', 'start_engine.sh')}" ${provArg} >/dev/null 2>&1 &`);
        } else if (payload.action === 'pause_all') {
          fs.writeFileSync(path.join(METRICS_DIR, 'squad_control.json'), JSON.stringify({ command: 'PAUSE', timestamp: Date.now() }, null, 2));
          for (const k of Object.keys(AGENTS)) {
            fs.writeFileSync(path.join(METRICS_DIR, `${k}_control.json`), JSON.stringify({ command: 'PAUSE', timestamp: Date.now() }, null, 2));
          }
        } else if (payload.action === 'resume_all') {
          fs.writeFileSync(path.join(METRICS_DIR, 'squad_control.json'), JSON.stringify({ command: 'RUN', timestamp: Date.now() }, null, 2));
          for (const k of Object.keys(AGENTS)) {
            fs.writeFileSync(path.join(METRICS_DIR, `${k}_control.json`), JSON.stringify({ command: 'RUN', timestamp: Date.now() }, null, 2));
          }
        } else if (payload.action === 'stop_all') {
          exec('tmux kill-session -t "ajans-engine" 2>/dev/null; pkill -f "engine/worker.py" 2>/dev/null || true');
          lastTmuxActive = false;
        } else if (payload.action === 'reset_metrics') {
          performCleanTokenReset();
        } else if (payload.action === 'clear_error' && agent) {
          agent.errorMessage = null;
          const mf = path.join(METRICS_DIR, `${agentId}.json`);
          if (fs.existsSync(mf)) {
            try {
              const md = JSON.parse(fs.readFileSync(mf, 'utf8'));
              md.status = 'waiting';
              md.waitingReason = null;
              fs.writeFileSync(mf, JSON.stringify(md, null, 2));
            } catch (e) {}
          }
        } else if (payload.action === 'change_model' && agent && payload.model) {
          const newProvider = inferProvider(payload.model, payload.provider);
          agent.model = payload.model;
          agent.provider = newProvider;
          fs.writeFileSync(path.join(METRICS_DIR, `${agentId}_config.json`), JSON.stringify({
            provider: newProvider,
            model: payload.model,
            tier: payload.reasoningEffort || agent.reasoningEffort || 'HIGH',
            pinned: payload.model !== 'auto',
            updatedAt: Date.now()
          }, null, 2));
        } else if (
          (payload.action === 'send_command' || payload.action === 'manager_prompt' || payload.action === 'media_prompt') &&
          (String(payload.command || '').trim() || (Array.isArray(payload.attachments) && payload.attachments.length > 0))
        ) {
          const targetRole = payload.action === 'manager_prompt' ? 'lead' : (payload.action === 'media_prompt' ? 'media' : agentId);
          const inboxDir = path.join(PROJECT_DIR, 'collaboration', 'inbox', targetRole);
          fs.mkdirSync(inboxDir, { recursive: true });

          const savedAttachments = saveUploadedAttachmentsSync(targetRole, payload.attachments);
          const promptText = String(payload.command || '').trim() || `Inspect the attached ${savedAttachments.length} file(s) and execute.`;
          const promptId = `PRM_${Date.now()}_${crypto.randomBytes(3).toString('hex')}`;
          const ws = getActiveWorkspaceSync();
          const nowIso = new Date().toISOString();

          appendPromptHistorySync({
            id: promptId,
            role: targetRole,
            workspaceName: ws.name,
            workspacePath: ws.path,
            text: promptText,
            attachments: savedAttachments.map(a => ({ name: a.name, savedName: a.savedName, previewUrl: a.previewUrl, sizeKB: a.sizeKB })),
            status: 'queued',
            dispatchedTasks: [],
            reply: '',
            createdAt: nowIso,
            completedAt: null
          });

          fs.writeFileSync(path.join(inboxDir, 'human_prompt.json'), JSON.stringify({
            promptId,
            from: 'HUMAN_OPERATOR',
            text: promptText,
            attachments: savedAttachments,
            isDirective: payload.action !== 'send_command',
            timestamp: nowIso
          }, null, 2));

          // Unpause target if paused
          fs.writeFileSync(path.join(METRICS_DIR, `${targetRole}_control.json`), JSON.stringify({ command: 'RUN', timestamp: Date.now() }, null, 2));
          fs.writeFileSync(path.join(METRICS_DIR, 'squad_control.json'), JSON.stringify({ command: 'RUN', timestamp: Date.now() }, null, 2));

          // Marketing prompts go to Nova's inbox only; the legacy Firefly reel generator is retired.
          if (payload.action === 'media_prompt') {
            ensureEngineRunning();
          } else {
            const prov = String(payload.provider || '').replace(/[^a-zA-Z0-9_-]/g, '');
            const provArg = prov && prov !== 'auto' ? `--provider ${prov}` : '';
            exec('tmux has-session -t "ajans-engine" 2>/dev/null', (tErr) => {
              if (tErr || !AGENTS[targetRole] || AGENTS[targetRole].status === 'stopped') {
                exec(`NO_ATTACH=1 bash "${path.join(PROJECT_DIR, 'engine', 'start_engine.sh')}" ${provArg} >/dev/null 2>&1 &`);
              }
            });
          }
        }

        const updatedState = computeStateSnapshot(lastTmuxActive);
        cachedStateJson = JSON.stringify(updatedState);
        res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
        res.end(JSON.stringify({ success: true, state: updatedState }));
      } catch (e) {
        res.writeHead(400, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ error: e.message }));
      }
    });
    return;
  }

  let reqPath = parsedUrl === '/' ? '/index.html' : parsedUrl;
  const safePath = path.normalize(reqPath).replace(/^(\.\.[/\\])+/, '');
  const filePath = path.join(PUBLIC_DIR, safePath);

  if (filePath.startsWith(PUBLIC_DIR) && fs.existsSync(filePath) && fs.statSync(filePath).isFile()) {
    const ext = path.extname(filePath);
    res.writeHead(200, { 'Content-Type': MIME_TYPES[ext] || 'text/plain' });
    fs.createReadStream(filePath).pipe(res);
  } else {
    res.writeHead(404, { 'Content-Type': 'text/plain' });
    res.end('404 Not Found');
  }
});

let appBackendProc = null;
function ensureAppBackendRunning() {
  const beScript = path.join(PROJECT_DIR, 'backend', 'server.js');
  if (!fs.existsSync(beScript) || appBackendProc) return;
  try {
    appBackendProc = spawn(process.execPath, [beScript], {
      cwd: path.join(PROJECT_DIR, 'backend'),
      env: { ...process.env, PORT: '4000' },
      stdio: 'ignore'
    });
    appBackendProc.on('exit', () => { appBackendProc = null; });
  } catch (e) {
    appBackendProc = null;
  }
}

// Refresh live account quotas (agy /quota, claude /usage) every 3 minutes without blocking requests.
let quotaRefreshRunning = false;
function refreshAccountQuotas() {
  if (quotaRefreshRunning) return;
  quotaRefreshRunning = true;
  const child = spawn('python3', [path.join(PROJECT_DIR, 'engine', 'account_pool.py'), 'quota', '--refresh', '--quiet'], { cwd: PROJECT_DIR, stdio: 'ignore' });
  const done = () => { quotaRefreshRunning = false; };
  child.on('exit', done);
  child.on('error', done);
}
setTimeout(refreshAccountQuotas, 3000);
setInterval(refreshAccountQuotas, 180 * 1000);

server.listen(PORT, '0.0.0.0', () => {
  console.log(`🏢 AJANS - Software Studio Office Dashboard running on http://localhost:${PORT}`);
  ensureAppBackendRunning();
  startCloudflareQuickTunnel();
});
