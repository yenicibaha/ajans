'use strict';
// /api/media action -> engine command mapping, kept separate from server.js so tests can load it.
const path = require('path');

const VIDEO_RENDER_MODELS = [
  'sonnet',
  'opus',
  'auto',
  'gemini-pro-orchestrator-neon',
  'gemini-pro-orchestrator',
  'gemini-4-neon-high',
  'gemini-helium-high',
  'claude-opus-5-5-high',
  'claude-sonnet-5-5-high'
];
const VALID_REEL_STYLES = ['pixel', 'editorial', 'spotlight'];
const PROJECT_DIR = path.join(__dirname, '..');

// Shell-safe pieces for the /api/media actions (exported for tests).
function sanitizeMediaArgs(p) {
  const model = String(p.model || '').toLowerCase();
  const style = String(p.style || '').toLowerCase();
  const dur = Math.max(10, Math.min(36, parseInt(p.duration, 10) || 16));
  return {
    id: String(p.id || '').replace(/[^A-Za-z0-9_-]/g, ''),
    reason: String(p.reason || '').replace(/["`$\\]/g, '').slice(0, 100),
    brief: String(p.brief || '').replace(/["`$\\]/g, '').replace(/\s+/g, ' ').trim().slice(0, 600),
    model: VIDEO_RENDER_MODELS.includes(model) ? model : 'sonnet',
    style: VALID_REEL_STYLES.includes(style) ? style : 'pixel',
    duration: dur
  };
}

// Build the engine command for one /api/media action; null when the action is unknown or empty.
function mediaActionCommand(p) {
  const a = sanitizeMediaArgs(p || {});
  const vs = path.join(PROJECT_DIR, 'engine', 'video_script.py');
  const rs = path.join(PROJECT_DIR, 'engine', 'reels_studio.py');
  const mf = path.join(PROJECT_DIR, 'engine', 'media_factory.py');
  // 'create' is the retired Firefly reel path: it now becomes an AI script request like 'brief'.
  if ((p.action === 'brief' || p.action === 'create') && a.brief) return `python3 "${vs}" brief "${a.brief}" "${a.model}"`;
  if (p.action === 'instant_draft' && a.brief) return `python3 "${rs}" draft "${a.brief}" "${a.style}" "${a.duration}"`;
  if (p.action === 'fast_render' && a.id) return `python3 "${rs}" fast-render "${a.id}"`;
  if (p.action === 'instant_render' && a.id) return `python3 "${rs}" fast-render "${a.id}" --skip-assets`;
  if (p.action === 'approve_script' && a.id) return `python3 "${vs}" approve "${a.id}" "${a.model}"`;
  if (p.action === 'reject_script' && a.id) return `python3 "${vs}" reject "${a.id}" "${a.reason}"`;
  if (['approve', 'reject', 'publish', 'delete'].includes(p.action) && a.id) return `python3 "${mf}" ${p.action} "${a.id}" "${a.reason}"`;
  return null;
}

module.exports = { VIDEO_RENDER_MODELS, VALID_REEL_STYLES, sanitizeMediaArgs, mediaActionCommand };
