'use strict';
// /api/media action -> engine command mapping, kept separate from server.js so tests can load it.
const path = require('path');

const VIDEO_RENDER_MODELS = ['sonnet', 'opus'];
const PROJECT_DIR = path.join(__dirname, '..');

// Shell-safe pieces for the /api/media actions (exported for tests).
function sanitizeMediaArgs(p) {
  const model = String(p.model || '').toLowerCase();
  return {
    id: String(p.id || '').replace(/[^A-Za-z0-9_-]/g, ''),
    reason: String(p.reason || '').replace(/["`$\\]/g, '').slice(0, 100),
    brief: String(p.brief || '').replace(/["`$\\]/g, '').replace(/\s+/g, ' ').trim().slice(0, 600),
    model: VIDEO_RENDER_MODELS.includes(model) ? model : 'sonnet'
  };
}

// Build the engine command for one /api/media action; null when the action is unknown or retired.
function mediaActionCommand(p) {
  const a = sanitizeMediaArgs(p || {});
  const vs = path.join(PROJECT_DIR, 'engine', 'video_script.py');
  const mf = path.join(PROJECT_DIR, 'engine', 'media_factory.py');
  // 'create' is the retired Firefly reel path: it now becomes a Claude script request like 'brief'.
  if ((p.action === 'brief' || p.action === 'create') && a.brief) return `python3 "${vs}" brief "${a.brief}" "${a.model}"`;
  if (p.action === 'approve_script' && a.id) return `python3 "${vs}" approve "${a.id}" "${a.model}"`;
  if (p.action === 'reject_script' && a.id) return `python3 "${vs}" reject "${a.id}" "${a.reason}"`;
  if (['approve', 'reject', 'publish'].includes(p.action) && a.id) return `python3 "${mf}" ${p.action} "${a.id}" "${a.reason}"`;
  return null;
}

module.exports = { VIDEO_RENDER_MODELS, sanitizeMediaArgs, mediaActionCommand };
