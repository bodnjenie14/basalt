import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import crypto from 'node:crypto';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const BASE = path.dirname(fileURLToPath(import.meta.url));
const LOG_DIR = process.env.LOCAL_QWEN_LOG_DIR || 'G:\\qwen\\logs';
const LOG_FILE = path.join(LOG_DIR, 'opencode-agentd.log');
const OC_LOG_FILE = path.join(LOG_DIR, 'opencode-agentd.log');
const STATE_DIR = path.join(BASE, 'state');
const CONFIG_FILE = path.join(BASE, 'config.json');
const JOBS_FILE = path.join(STATE_DIR, 'jobs.json');
const SESSIONS_FILE = path.join(STATE_DIR, 'sessions.json');
const STATS_FILE = path.join(STATE_DIR, 'stats.json');
const PID_FILE = path.join(STATE_DIR, 'agentd.pid');
const OC_PID_FILE = path.join(STATE_DIR, 'opencode.pid');
const JOB_LOG_LINES = 400;
const JOB_TIMEOUT_MS = 20 * 60 * 1000;
const VARIANT_VALUES = ['high', 'xhigh', 'max', 'low', 'off'];
const PLATFORMS = ['claude', 'codex', 'antigravity', 'unknown'];
const CORS_ORIGINS = new Set(['http://127.0.0.1:8080', 'http://127.0.0.1:8099']);

const DEFAULTS = {
  model: 'strata/qwen4-35b-a3b-q8_0',
  maxConcurrent: 1,
  defaultWait: false,
  enforceEdits: false,
  opencodePort: 4097,
  daemonPort: 8097,
  defaultVariant: 'high',
  strataUrl: 'http://127.0.0.1:8080',
  autoModelLifecycle: true,
  modelIdleStopMs: 30000,
  modelStartTimeoutMs: 300000,
  panelUrl: 'http://127.0.0.1:8099',
  opencodeBin: 'C:\\Users\\bodwo\\AppData\\Roaming\\npm\\node_modules\\opencode-ai\\bin\\opencode.exe',
  rates: {
    claude: { in_per_mtok: 3, out_per_mtok: 15 },
    codex: { in_per_mtok: 1.25, out_per_mtok: 10 },
    antigravity: { in_per_mtok: 1.25, out_per_mtok: 10 },
    default: { in_per_mtok: 3, out_per_mtok: 15 }
  },
  repoRoots: ['D:\\', 'G:\\']
};

for (const dir of [LOG_DIR, STATE_DIR, BASE]) {
  try { fs.mkdirSync(dir, { recursive: true }); } catch {}
}

function truncate(value, max) {
  const s = String(value == null ? '' : value);
  return s.length > max ? s.slice(0, max) : s;
}

function fmtArg(v) {
  if (v instanceof Error) return v.stack || v.message;
  if (typeof v === 'string') return v;
  try { return JSON.stringify(v); } catch { return String(v); }
}

function log(...args) {
  const line = `${new Date().toISOString()} ${args.map(fmtArg).join(' ')}`;
  try { fs.appendFileSync(LOG_FILE, line + '\n'); } catch {}
  try { console.log(line); } catch {}
}

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

function clone(v) { return JSON.parse(JSON.stringify(v)); }

function deepMerge(base, extra) {
  if (Array.isArray(base) || Array.isArray(extra)) return extra === undefined ? base : extra;
  if (base && extra && typeof base === 'object' && typeof extra === 'object') {
    const out = { ...base };
    for (const k of Object.keys(extra)) out[k] = deepMerge(base[k], extra[k]);
    return out;
  }
  return extra === undefined ? base : extra;
}

function atomicWrite(file, text) {
  const tmp = file + '.tmp';
  fs.writeFileSync(tmp, text, 'utf8');
  try { fs.renameSync(tmp, file); }
  catch {
    try { fs.unlinkSync(file); } catch {}
    fs.renameSync(tmp, file);
  }
}

function loadJson(file, fallback) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return fallback; }
}

function loadConfig() {
  const raw = loadJson(CONFIG_FILE, null);
  const cfg = deepMerge(DEFAULTS, raw || {});
  if (!cfg.rates) cfg.rates = clone(DEFAULTS.rates);
  for (const key of ['claude', 'codex', 'antigravity', 'default']) {
    cfg.rates[key] = { ...DEFAULTS.rates[key], ...(cfg.rates[key] || {}) };
  }
  return cfg;
}

let config = loadConfig();
let shuttingDown = false;
let stats = loadJson(STATS_FILE, null) || { totalJobs: 0, totals: emptyTotals(), by_platform: emptyByPlatform(), since: null };
if (!stats.totals) stats.totals = emptyTotals();
if (!stats.by_platform) stats.by_platform = emptyByPlatform();

function saveConfig() { atomicWrite(CONFIG_FILE, JSON.stringify(config, null, 2) + '\n'); }
function saveStats() { atomicWrite(STATS_FILE, JSON.stringify(stats, null, 2) + '\n'); }

function emptyTokens() {
  return { input: 0, output: 0, reasoning: 0, cache_read: 0, cache_write: 0, fresh: 0, total: 0 };
}

function emptyTotals() {
  return { ...emptyTokens(), jobs: 0, tokens_saved: 0, saved_usd: 0 };
}

function emptyByPlatform() {
  const out = {};
  for (const p of PLATFORMS) out[p] = { ...emptyTokens(), jobs: 0, tokens_saved: 0, saved_usd: 0 };
  return out;
}

function ensureByPlatform() {
  if (!stats.by_platform || typeof stats.by_platform !== 'object') stats.by_platform = emptyByPlatform();
  for (const p of PLATFORMS) {
    if (!stats.by_platform[p]) stats.by_platform[p] = { ...emptyTokens(), jobs: 0, tokens_saved: 0, saved_usd: 0 };
  }
}

function modelParts() {
  const raw = String(config.model || DEFAULTS.model);
  const slash = raw.indexOf('/');
  if (slash < 0) return { providerID: 'strata', modelID: raw };
  return { providerID: raw.slice(0, slash), modelID: raw.slice(slash + 1) };
}

function platformOf(raw) {
  const p = String(raw || 'unknown').toLowerCase();
  return PLATFORMS.includes(p) ? p : 'unknown';
}

function ratesFor(platform) {
  return config.rates[platform] || config.rates.default || DEFAULTS.rates.default;
}

function publicConfig() {
  return clone(config);
}

function variantOf(raw) {
  const v = String(raw == null || raw === '' ? config.defaultVariant : raw).toLowerCase();
  if (!VARIANT_VALUES.includes(v)) return null;
  return v;
}

function engineVariant(variant) {
  return variant === 'max' ? 'xhigh' : variant;
}

function jwtDate() { return new Date().toISOString(); }

function computeElapsed(job) {
  const start = job.started_at ? Date.parse(job.started_at) : null;
  if (!start) return 0;
  const end = job.finished_at ? Date.parse(job.finished_at) : Date.now();
  return Math.max(0, (end - start) / 1000);
}

function savedUsdFor(tokens, platform) {
  const r = ratesFor(platform);
  return ((tokens.fresh || 0) * Number(r.in_per_mtok || 0) + (tokens.output || 0) * Number(r.out_per_mtok || 0)) / 1e6;
}

function addTokens(a, b) {
  for (const k of ['input', 'output', 'reasoning', 'cache_read', 'cache_write', 'fresh', 'total']) {
    a[k] = (Number(a[k]) || 0) + (Number(b[k]) || 0);
  }
}

const strataCache = { at: 0, value: null };

async function fetchWithTimeout(url, opts = {}, timeout = 4000) {
  const signal = opts.signal || AbortSignal.timeout(timeout);
  return await fetch(url, { ...opts, signal });
}

async function fetchJson(url, opts = {}, timeout = 4000) {
  const r = await fetchWithTimeout(url, opts, timeout);
  const text = await r.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!r.ok) {
    const err = new Error(`HTTP ${r.status} ${url} ${truncate(typeof data === 'string' ? data : JSON.stringify(data), 400)}`);
    err.status = r.status;
    err.data = data;
    throw err;
  }
  return data;
}

async function strataHealth(force = false) {
  if (!force && strataCache.value && Date.now() - strataCache.at < 1500) return strataCache.value;
  try {
    const data = await fetchJson(String(config.strataUrl).replace(/\/$/, '') + '/health', {}, 2500);
    const up = !!(data && data.status === 'ok');
    const loading = !!(data && data.loading);
    // Strata serves only when ready and may omit `loaded`; Basalt reports it.
    const loaded = data && data.loaded !== undefined ? !!data.loaded : up;
    const value = {
      up,
      model: data && data.model,
      context: data && data.max_context,
      loaded,
      loading,
      ready: !!(up && loaded && !loading),
      service: data && data.service
    };
    strataCache.at = Date.now();
    strataCache.value = value;
    return value;
  } catch (e) {
    const value = { up: false, model: null, context: null, loaded: false, loading: false, ready: false, error: e.message };
    strataCache.at = Date.now();
    strataCache.value = value;
    return value;
  }
}

async function strataPreflight() {
  const health = await strataHealth(true);
  if (!health.up) return { ok: false, error: 'local model offline - start it in BoDsAiPaNeL' };
  const { modelID } = modelParts();
  if (health.model && health.model !== modelID) {
    return { ok: false, error: `local model mismatch (${health.model}) - expected ${modelID}; start it in BoDsAiPaNeL` };
  }
  try {
    const models = await fetchJson(String(config.strataUrl).replace(/\/$/, '') + '/v1/models', {}, 2500);
    if (models && Array.isArray(models.data) && models.data.length) {
      if (!models.data.some((m) => m && m.id === modelID)) {
        return { ok: false, error: `local model ${modelID} not served by Strata - start it in BoDsAiPaNeL` };
      }
    }
  } catch {}
  return { ok: true };
}

async function strataMetrics() {
  try {
    return await fetchJson(String(config.strataUrl).replace(/\/$/, '') + '/metrics', {}, 2500);
  } catch {
    return null;
  }
}

function panelBase() {
  return String(config.panelUrl || DEFAULTS.panelUrl).replace(/\/$/, '');
}

async function panelJson(pathname, opts = {}, timeout = 8000) {
  return await fetchJson(panelBase() + pathname, opts, timeout);
}

async function panelStatus(timeout = 5000) {
  return await panelJson('/api/backend/status', {}, timeout);
}

function activeBackend() {
  return modelParts().providerID === 'strata' ? 'strata' : 'basalt';
}

function engineOf(st) {
  const svc = st && st.health && String(st.health.service || '');
  if (svc === 'basalt' || svc === 'strata') return svc;
  return st && st.backend === 'strata' ? 'strata' : 'basalt';
}

async function panelStrataModel(modelID) {
  const data = await panelJson('/api/models', {}, 8000);
  const list = Array.isArray(data && data.models) ? data.models : [];
  return list.find((m) => m && (m.api === modelID || m.key === modelID))
      || list.find((m) => m && m.ready)
      || null;
}

async function startPanelModel(target) {
  if (target === 'strata') {
    // Resolve and validate the Strata model before touching the panel backend.
    const { modelID } = modelParts();
    const m = await panelStrataModel(modelID);
    if (!m || !m.ready) {
      throw new Error(`no installed Strata model for ${modelID} - install one from the panel's Get more`);
    }
    await panelJson('/api/settings', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ backend: 'strata' })
    }, 10000).catch(() => {});
    const s = await panelJson('/api/settings', {}, 5000).catch(() => null);
    const want = Number(s && s.default_context) || 262144;
    const ctx = Array.isArray(m.contexts) && m.contexts.length
      ? m.contexts.reduce((a, b) => Math.abs(b - want) < Math.abs(a - want) ? b : a)
      : (m.max_context || want);
    await panelJson('/api/start', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ model: m.key, context: ctx })
    }, 60000);
    return { model: m.key, context: ctx };
  }
  await panelJson('/api/settings', {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ backend: 'basalt' })
  }, 10000).catch(() => {});
  await panelJson('/api/backend/start', {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: '{}'
  }, 60000);
  return {};
}

async function stopPanelModel(target) {
  if (target === 'strata') {
    await panelJson('/api/stop', { method: 'POST' }, 180000);
  } else {
    await panelJson('/api/backend/stop', { method: 'POST' }, 120000);
  }
}

// ---- on-demand model lifecycle -------------------------------------------
// A job starts the configured engine (Basalt or Strata) through the panel when
// needed. Only a start this daemon performed becomes a lease; when the queue
// drains the lease is released and the panel stops the engine.
let modelLease = false;
let modelLeaseBackend = 'basalt';
let idleStopTimer = null;
let modelStopAt = 0;

function cancelModelStop() {
  if (idleStopTimer) { clearTimeout(idleStopTimer); idleStopTimer = null; }
  modelStopAt = 0;
}

function queueEmpty() {
  return running.size === 0 && !queue.some((j) => j.status === 'queued');
}

function scheduleModelStop() {
  if (!config.autoModelLifecycle || !modelLease || !queueEmpty()) return;
  cancelModelStop();
  const delay = Math.max(0, Number(config.modelIdleStopMs) || 0);
  modelStopAt = Date.now() + delay;
  log(`model idle: stopping ${modelLeaseBackend} in ${Math.round(delay / 1000)}s unless another job arrives`);
  idleStopTimer = setTimeout(async () => {
    idleStopTimer = null;
    modelStopAt = 0;
    if (!modelLease || !queueEmpty()) return;
    const backend = modelLeaseBackend;
    try {
      await stopPanelModel(backend);
      modelLease = false;
      log(`on-demand ${backend} stopped; GPU/RAM freed`);
    } catch (e) {
      log(`on-demand ${backend} stop failed: ${e.message}`);
      modelStopAt = Date.now() + 60000;
      idleStopTimer = setTimeout(() => { idleStopTimer = null; scheduleModelStop(); }, 60000);
      if (idleStopTimer.unref) idleStopTimer.unref();
    }
  }, delay);
  if (idleStopTimer.unref) idleStopTimer.unref();
}

async function ensureModelForJob(job) {
  let pre = await strataPreflight();
  if (pre.ok) { cancelModelStop(); return pre; }
  if (!config.autoModelLifecycle) return pre;

  let st = null;
  try { st = await panelStatus(); } catch {
    return { ok: false, error: `local model offline - BoDsAiPaNeL is not answering on ${panelBase()}` };
  }

  const target = activeBackend();
  const expected = modelParts().modelID;
  const sameModel = !!(st.up && st.health && st.health.model === expected);
  const loading = !!(st.up && st.health && (st.health.loading || st.health.loaded === false));

  if (st.up && sameModel && loading) {
    addRing(job, `[model] waiting for ${target} to finish loading`);
  } else {
    if (st.up) {
      const current = engineOf(st);
      addRing(job, `[model] stopping ${current} to switch to ${target}`);
      log(`on-demand switch ${current} -> ${target} for ${job.id}`);
      try {
        await stopPanelModel(current);
      } catch (e) {
        return { ok: false, error: `model switch failed: ${e.message}` };
      }
      const downBy = Date.now() + 30000;
      while (Date.now() < downBy) {
        await sleep(1000);
        try { const s = await panelStatus(3000); if (!s.up) break; } catch { break; }
      }
    }
    addRing(job, `[model] starting ${target} on demand`);
    log(`on-demand start ${target} for ${job.id}`);
    try {
      await startPanelModel(target);
      modelLease = true;
      modelLeaseBackend = target;
      cancelModelStop();
    } catch (e) {
      if (e.status !== 409) return { ok: false, error: `model start failed: ${e.message}` };
    }
  }

  const startedAt = Date.now();
  const limit = Math.max(30000, Number(config.modelStartTimeoutMs) || 300000);
  while (Date.now() - startedAt < limit) {
    await sleep(2500);
    const health = await strataHealth(true);
    if (health.ready) {
      addRing(job, `[model] ready: ${health.model || '?'}${health.context ? ' ctx=' + health.context : ''}`);
      return await strataPreflight();
    }
    try {
      const s = await panelStatus(4000);
      if (!s.up && Date.now() - startedAt > 20000) {
        return { ok: false, error: `${target} stopped while loading - see the panel and the engine log` };
      }
    } catch {
      return { ok: false, error: 'BoDsAiPaNeL stopped answering while starting the model' };
    }
  }
  return { ok: false, error: `local model did not become ready in ${Math.round(limit / 60000)} min - see the panel and the engine log` };
}

const oc = {
  child: null,
  pid: null,
  adopted: false,
  healthy: false,
  version: null,
  checkedAt: 0,
  restartDelay: 1000,
  restartTimer: null,
  pidCheckedAt: 0,
  logFd: null
};

function ocBase() { return `http://127.0.0.1:${config.opencodePort}`; }

function pidOnPort(port) {
  try {
    const r = spawnSync('netstat', ['-ano', '-p', 'tcp'], { encoding: 'utf8', windowsHide: true, timeout: 4000 });
    const lines = String(r.stdout || '').split(/\r?\n/);
    for (const line of lines) {
      if (!/LISTENING/i.test(line)) continue;
      const bits = line.trim().split(/\s+/);
      if (bits.length < 5) continue;
      const local = bits[1];
      const pid = Number(bits[bits.length - 1]);
      if (!local.endsWith(':' + port)) continue;
      if (!local.startsWith('127.0.0.1:') && !local.startsWith('0.0.0.0:') && !local.startsWith('[::]:')) continue;
      if (Number.isFinite(pid) && pid > 0) return pid;
    }
  } catch {}
  return null;
}

async function ocHealth(force = false) {
  if (!force && Date.now() - oc.checkedAt < 1200) {
    return { healthy: oc.healthy, version: oc.version, pid: oc.pid };
  }
  try {
    const data = await fetchJson(ocBase() + '/global/health', {}, 2500);
    oc.healthy = !!(data && data.healthy);
    oc.version = data && data.version;
  } catch {
    oc.healthy = false;
    oc.version = null;
  }
  oc.checkedAt = Date.now();
  if (oc.healthy && !oc.pid && Date.now() - oc.pidCheckedAt > 8000) {
    oc.pidCheckedAt = Date.now();
    const pid = pidOnPort(config.opencodePort);
    if (pid) {
      oc.pid = pid;
      if (!oc.child) oc.adopted = true;
    }
  }
  return { healthy: oc.healthy, version: oc.version, pid: oc.pid };
}

function scheduleOcRestart() {
  if (shuttingDown || oc.restartTimer) return;
  const delay = oc.restartDelay;
  oc.restartDelay = Math.min(30000, oc.restartDelay * 2);
  log(`opencode restart scheduled in ${delay}ms`);
  oc.restartTimer = setTimeout(async () => {
    oc.restartTimer = null;
    if (shuttingDown) return;
    const h = await ocHealth(true);
    if (h.healthy) return;
    spawnOpenCode();
  }, delay);
}

function spawnOpenCode() {
  if (shuttingDown) return;
  if (oc.child) return;
  const fd = fs.openSync(OC_LOG_FILE, 'a');
  try {
    const child = spawn(config.opencodeBin, ['serve', '--port', String(config.opencodePort), '--hostname', '127.0.0.1'], {
      cwd: BASE,
      env: { ...process.env },
      windowsHide: true,
      stdio: ['ignore', fd, fd]
    });
    oc.child = child;
    oc.pid = child.pid || null;
    oc.adopted = false;
    oc.logFd = fd;
    try { atomicWrite(OC_PID_FILE, String(child.pid || '') + '\n'); } catch {}
    log(`spawned opencode serve pid=${child.pid} port=${config.opencodePort}`);
    child.on('error', (e) => log('opencode spawn error:', e.message));
    child.on('exit', (code, signal) => {
      log(`opencode exited code=${code} signal=${signal}`);
      if (oc.child === child) {
        oc.child = null;
        oc.pid = null;
        oc.healthy = false;
      }
      try { fs.unlinkSync(OC_PID_FILE); } catch {}
      if (oc.logFd) { try { fs.closeSync(oc.logFd); } catch {} oc.logFd = null; }
      if (!shuttingDown) scheduleOcRestart();
    });
  } catch (e) {
    log('failed to spawn opencode:', e.message);
    try { fs.closeSync(fd); } catch {}
    oc.logFd = null;
    scheduleOcRestart();
  }
}

function killOpenCode() {
  const child = oc.child;
  const pid = oc.pid;
  oc.child = null;
  oc.pid = null;
  oc.healthy = false;
  if (pid) {
    try { spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true, timeout: 6000 }); } catch {}
  }
  if (child) { try { child.kill(); } catch {} }
  try { fs.unlinkSync(OC_PID_FILE); } catch {}
}

async function ensureOpenCodeReady(timeoutMs = 60000) {
  const deadline = Date.now() + timeoutMs;
  let lastSpawn = 0;
  while (Date.now() < deadline) {
    const h = await ocHealth(true);
    if (h.healthy) {
      oc.restartDelay = 1000;
      return true;
    }
    if (!oc.child && Date.now() - lastSpawn > 3000) {
      lastSpawn = Date.now();
      const existingPid = pidOnPort(config.opencodePort);
      if (existingPid) {
        oc.pid = existingPid;
        oc.adopted = true;
        oc.checkedAt = 0;
      } else {
        spawnOpenCode();
      }
    }
    await sleep(700);
  }
  return false;
}

function ocJson(method, subpath, body, timeout = 15000) {
  return fetchJson(ocBase() + subpath, {
    method,
    headers: body === undefined ? {} : { 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body)
  }, timeout);
}

async function superviseOpenCode() {
  if (shuttingDown) return;
  const h = await ocHealth(true);
  if (h.healthy) {
    oc.restartDelay = 1000;
    return;
  }
  if (oc.child) {
    log('opencode health check failed; restarting child');
    killOpenCode();
    scheduleOcRestart();
  } else if (!pidOnPort(config.opencodePort)) {
    spawnOpenCode();
  } else {
    scheduleOcRestart();
  }
}

const sessions = new Map();
let sessionsDirty = false;

function loadSessions() {
  const raw = loadJson(SESSIONS_FILE, null);
  if (raw && typeof raw === 'object') {
    for (const [key, value] of Object.entries(raw)) {
      if (value && value.sessionID) sessions.set(key, value);
    }
  }
}

function saveSessions() {
  const obj = {};
  for (const [key, value] of sessions) obj[key] = value;
  try { atomicWrite(SESSIONS_FILE, JSON.stringify(obj, null, 2) + '\n'); sessionsDirty = false; } catch (e) { log('session persist failed:', e.message); }
}

function poolRoleOf(role) {
  return role === 'debugging' ? 'coding' : role;
}

function sessionKey(repo, role) {
  return `${String(repo).toLowerCase()}|${poolRoleOf(role)}`;
}

function readerPermissions(role) {
  if (role !== 'review' && role !== 'research') return undefined;
  return [
    { permission: 'edit', pattern: '*', action: 'deny' },
    { permission: 'bash', pattern: '*', action: 'deny' },
    { permission: 'external_directory', pattern: '*', action: 'deny' },
    { permission: 'question', pattern: '*', action: 'deny' },
    { permission: 'doom_loop', pattern: '*', action: 'deny' }
  ];
}

async function getSession(job) {
  const key = sessionKey(job.repo, job.role);
  if (job.fresh) sessions.delete(key);
  const existing = sessions.get(key);
  if (existing && existing.sessionID) {
    try {
      const info = await ocJson('GET', `/session/${existing.sessionID}?directory=${encodeURIComponent(job.repo)}`, undefined, 8000);
      if (info && info.id === existing.sessionID) {
        existing.lastUsed = jwtDate();
        return existing;
      }
    } catch {}
    sessions.delete(key);
  }
  const { providerID, modelID } = modelParts();
  const body = {
    title: `local-qwen ${poolRoleOf(job.role)} ${path.basename(job.repo)} ${new Date().toISOString().slice(0, 19)}`,
    agent: 'build',
    model: { id: modelID, providerID, variant: engineVariant(config.defaultVariant) }
  };
  const perm = readerPermissions(job.role);
  if (perm) body.permission = perm;
  const created = await ocJson('POST', `/session?directory=${encodeURIComponent(job.repo)}`, body, 30000);
  const record = {
    sessionID: created.id,
    repo: job.repo,
    role: poolRoleOf(job.role),
    created: jwtDate(),
    lastUsed: jwtDate()
  };
  sessions.set(key, record);
  saveSessions();
  log(`created session ${created.id} for ${key}`);
  return record;
}

const streams = new Map();
const activeSessions = new Map();

function streamKey(dir) { return String(dir).toLowerCase(); }

function ensureStream(dir) {
  const key = streamKey(dir);
  let entry = streams.get(key);
  if (entry) return entry;
  entry = { key, dir, controller: null, jobs: new Set(), active: false, retryDelay: 1000, timer: null, lastEventAt: 0 };
  streams.set(key, entry);
  startStream(entry);
  return entry;
}

async function startStream(entry) {
  if (shuttingDown || entry.active) return;
  entry.controller = new AbortController();
  try {
    const r = await fetch(`${ocBase()}/event?directory=${encodeURIComponent(entry.dir)}`, {
      headers: { accept: 'text/event-stream' },
      signal: entry.controller.signal
    });
    if (!r.ok || !r.body) throw new Error(`event stream HTTP ${r.status}`);
    entry.active = true;
    entry.retryDelay = 1000;
    log(`event stream connected for ${entry.dir}`);
    const reader = r.body.getReader();
    const decoder = new TextDecoder();
    let buf = '';
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf('\n')) >= 0) {
        const raw = buf.slice(0, idx).replace(/\r$/, '');
        buf = buf.slice(idx + 1);
        if (!raw.startsWith('data:')) continue;
        const data = raw.slice(5).trim();
        if (!data) continue;
        let evt;
        try { evt = JSON.parse(data); } catch { continue; }
        entry.lastEventAt = Date.now();
        dispatchEvent(evt);
      }
    }
  } catch (e) {
    if (!entry.controller.signal.aborted) log(`event stream error for ${entry.dir}: ${e.message}`);
  } finally {
    entry.active = false;
    if (!shuttingDown && entry.jobs.size) {
      const delay = entry.retryDelay;
      entry.retryDelay = Math.min(15000, entry.retryDelay * 2);
      entry.timer = setTimeout(() => { entry.timer = null; startStream(entry); }, delay);
    }
  }
}

function registerJobStream(job) {
  const entry = ensureStream(job.repo);
  entry.jobs.add(job.id);
  activeSessions.set(job.session_id, job);
}

function unregisterJobStream(job) {
  const entry = streams.get(streamKey(job.repo));
  if (entry) {
    entry.jobs.delete(job.id);
    if (!entry.jobs.size) {
      try { entry.controller && entry.controller.abort(); } catch {}
      if (entry.timer) clearTimeout(entry.timer);
      streams.delete(entry.key);
    }
  }
  if (job.session_id && activeSessions.get(job.session_id) === job) activeSessions.delete(job.session_id);
}

function addRing(job, line) {
  job.log.push(line);
  if (job.log.length > JOB_LOG_LINES) job.log.splice(0, job.log.length - JOB_LOG_LINES);
}

function addTextRing(job, kind, delta) {
  if (!delta) return;
  const prefix = kind === 'text' ? '[text] ' : '[reasoning] ';
  const last = job.log[job.log.length - 1];
  if (last && last.startsWith(prefix) && last.length < 900) {
    job.log[job.log.length - 1] = last + delta;
  } else {
    addRing(job, prefix + delta);
  }
}

function shortText(value, max = 300) {
  return truncate(String(value == null ? '' : value).replace(/\s+/g, ' ').trim(), max);
}

function toolCommand(part) {
  const st = part && part.state ? part.state : {};
  const input = st.input || {};
  return input.command || input.cmd || st.title || part.title || '';
}

function isTestCommand(cmd, tool) {
  const s = String(cmd || '');
  if (!s) return false;
  return /(^|[\s;&|])(npm\s+(run\s+)?test|yarn\s+test|pnpm\s+test|bun\s+test|pytest|py\.test|go\s+test|cargo\s+test|dotnet\s+test|mvn\s+test|gradle\s+test|node\s+--test|vitest|jest|make\s+test|npm\s+run\s+(build|lint)|yarn\s+(build|lint)|pnpm\s+(build|lint)|tsc|eslint|ruff|flake8)(\s|$)/i.test(s);
}

function handleToolPart(job, part) {
  if (!part || part.type !== 'tool') return;
  const id = part.callID || part.id;
  if (!id) return;
  const st = part.state || {};
  const cmd = toolCommand(part);
  const prev = job.tools.get(id);
  const sig = `${st.status || ''}:${String(st.output || st.error || '').length}`;
  if (prev && prev.sig === sig) return;
  const rec = { sig, tool: part.tool, cmd: shortText(cmd, 500), status: st.status, output: st.output, error: st.error };
  job.tools.set(id, rec);
  if (!prev || prev.status !== st.status) {
    const detail = cmd ? ': ' + shortText(cmd, 240) : '';
    addRing(job, `[tool] ${part.tool || 'tool'} ${st.status || 'pending'}${detail}`);
  }
  if ((st.status === 'completed' || st.status === 'error') && isTestCommand(cmd, part.tool)) {
    job.tests.set(id, {
      cmd: shortText(cmd, 500),
      tool: part.tool,
      ok: st.status === 'completed',
      output: truncate(st.output || st.error || '', 2000)
    });
  }
}

function normalizeError(err) {
  if (!err) return '';
  if (typeof err === 'string') return err;
  const name = err.name || err.type || 'error';
  const msg = err.data && (err.data.message || err.data.error) || err.message || '';
  return msg ? `${name}: ${msg}` : name;
}

async function autoDenyPermission(job, permissionID, v2) {
  if (!permissionID) return;
  addRing(job, `[permission] ${permissionID} ${v2 ? 'v2 ' : ''}asked -> reject`);
  try {
    if (v2) {
      await ocJson('POST', `/api/session/${job.session_id}/permission/${permissionID}/reply`, { reply: 'reject' }, 8000);
    } else {
      await ocJson('POST', `/session/${job.session_id}/permissions/${permissionID}?directory=${encodeURIComponent(job.repo)}`, { response: 'reject' }, 8000);
    }
  } catch {
    try {
      await ocJson('POST', `/permission/${permissionID}/reply?directory=${encodeURIComponent(job.repo)}`, { reply: 'reject' }, 8000);
    } catch {}
  }
}

function dispatchEvent(evt) {
  if (!evt || !evt.type) return;
  const p = evt.properties || {};
  const sid = p.sessionID || (p.part && p.part.sessionID) || (p.info && p.info.sessionID);
  if (evt.type === 'permission.asked') { for (const job of activeSessions.values()) if (job.session_id === sid) autoDenyPermission(job, p.id, false); return; }
  if (evt.type === 'permission.v2.asked') { for (const job of activeSessions.values()) if (job.session_id === sid) autoDenyPermission(job, p.id, true); return; }
  if (!sid) return;
  const job = activeSessions.get(sid);
  if (!job || job.finished) return;
  job.lastSseEventAt = Date.now();
  if (evt.type === 'session.status') {
    const t = p.status && p.status.type;
    if (t) { job.lastStatus = t; }
    if (t === 'busy') { job.busySeen = true; addRing(job, '[status] busy'); }
    else if (t === 'idle') { job.idleSeen = true; job.idleAt = Date.now(); addRing(job, '[status] idle'); scheduleFinishCheck(job); }
    else if (t === 'retry') { addRing(job, `[status] retry ${p.status.message || ''}`); }
    return;
  }
  if (evt.type === 'session.idle') {
    job.idleSeen = true;
    job.lastStatus = 'idle';
    job.idleAt = Date.now();
    addRing(job, '[status] idle');
    scheduleFinishCheck(job);
    return;
  }
  if (evt.type === 'message.part.delta') {
    if (p.field === 'text') addTextRing(job, 'text', p.delta);
    else if (p.field === 'reasoning') addTextRing(job, 'reasoning', p.delta);
    return;
  }
  if (evt.type === 'message.part.updated') {
    const part = p.part;
    if (!part) return;
    if (part.type === 'tool') handleToolPart(job, part);
    return;
  }
  if (evt.type === 'message.updated') {
    const info = p.info;
    if (info && info.role === 'assistant') {
      if (info.error) job.turnError = normalizeError(info.error);
      if (info.time && info.time.completed) job.turnTerminal = true;
      if ((info.time && info.time.completed) || info.error) job.lastAssistantInfo = info;
      if (info.error) scheduleFinishCheck(job);
    }
    return;
  }
  if (evt.type === 'session.error') {
    job.turnError = normalizeError(p.error) || 'session error';
    addRing(job, `[error] ${job.turnError}`);
    scheduleFinishCheck(job);
  }
}

function scheduleFinishCheck(job) {
  if (job._finishCheckTimer) return;
  job._finishCheckTimer = setTimeout(async () => {
    job._finishCheckTimer = null;
    if (job.finished || job.status !== 'running') return;
    await refreshTurn(job, true);
    tryResolveFinish(job, 'signal');
  }, 400);
}

function turnMessagesOf(job, messages) {
  const baseline = job._baselineIds || new Set();
  const out = [];
  for (const m of messages || []) {
    const info = m && m.info;
    if (!info || info.role !== 'assistant') continue;
    if (baseline.has(info.id)) continue;
    if (job.turnStartedAt && info.time && Number(info.time.created || 0) < job.turnStartedAt - 60000) continue;
    out.push(m);
  }
  return out;
}

async function refreshTurn(job, allowFetch = true) {
  if (!allowFetch) return;
  try {
    const messages = await ocJson('GET', `/session/${job.session_id}/message?limit=1000`, undefined, 12000);
    const assistants = turnMessagesOf(job, messages);
    job.turnMessages = assistants;
    if (assistants.length) {
      for (const m of assistants) {
        for (const part of m.parts || []) if (part.type === 'tool') handleToolPart(job, part);
        if (m.info && m.info.error) job.turnError = normalizeError(m.info.error);
        if (m.info && m.info.time && m.info.time.completed) job.turnTerminal = true;
      }
      job.lastAssistant = assistants[assistants.length - 1];
      if (assistants.some((m) => m.info && m.info.error)) job.turnTerminal = true;
    }
  } catch (e) {
    job.lastPollError = e.message;
  }
}

function tryResolveFinish(job, reason) {
  if (job.finished || job._finishResolved) return;
  if (!job.turnTerminal && !job.turnError) return;
  const signalIdle = !!job.idleSeen;
  const waitSettled = !!job.waitSettled;
  if (!signalIdle && !waitSettled && !job.turnError) return;
  job._finishResolved = true;
  job.finishReason = reason;
  if (job._finishResolve) job._finishResolve(reason);
}

function settleFromWait(job) {
  if (job.finished || job._finishResolved) return;
  if (!job.turnTerminal && !job.turnError) return;
  if (job.lastStatus === 'busy') return;
  if (!job.waitReturnedAt) return;
  if (Date.now() - job.waitReturnedAt < 2500) return;
  if (job.lastSseEventAt && Date.now() - job.lastSseEventAt < 4000) return;
  job.waitSettled = true;
  tryResolveFinish(job, 'wait');
}

async function waitLoop(job) {
  await sleep(1200);
  while (!job.finished && job.status === 'running' && Date.now() - job.turnStartedAt < JOB_TIMEOUT_MS) {
    try {
      const r = await fetchWithTimeout(`${ocBase()}/api/session/${job.session_id}/wait`, {}, 8000);
      await r.text();
      if (r.ok) job.waitReturnedAt = Date.now();
    } catch (e) {
      if (job.finished) return;
    }
    if (job.finished) return;
    await refreshTurn(job, true);
    if (job.turnTerminal || job.turnError) {
      tryResolveFinish(job, 'wait-idle');
      settleFromWait(job);
    }
    if (job.finished) return;
    await sleep(900);
  }
}

function buildPrompt(job) {
  const role = job.role;
  const readOnly = role === 'review' || role === 'research';
  const roleText = {
    research: 'Investigate and report. Read files and search the repository; do not modify anything.',
    review: 'Review the code for correctness, risks, and concrete improvements. Do not modify anything.',
    coding: 'Implement the task. Edit files inside the repository and run relevant checks.',
    debugging: 'Diagnose the failure and fix it. Edit files inside the repository and run relevant checks.'
  }[role] || 'Complete the task.';
  const lines = [
    'You are a local Qwen agent running entirely on this machine through Strata and OpenCode. Use local inference only; never use cloud or paid services.',
    `Repository: ${job.repo}`,
    `Role: ${role}`,
    roleText,
    '',
    'TASK:',
    job.task,
    '',
    'Rules:',
    '- Work only inside the repository above.',
    readOnly ? '- Read-only mode: do not modify files, run destructive commands, or install packages.' : '- Keep changes focused and do not touch unrelated files.',
    '- Be concise. Do not paste whole files.',
    job.test_cmd ? `- Run this verification command before finishing and report the result: ${job.test_cmd}` : '',
    '',
    "Finish with a 'SUMMARY:' block: 3-10 bullet lines (outcome, files changed, tests run and results, blockers). Do not paste whole files."
  ];
  return lines.filter((l) => l !== '').join('\n');
}

function extractSummary(job) {
  const messages = job.turnMessages || [];
  const texts = [];
  for (const m of messages) {
    const parts = (m.parts || []).filter((p) => p.type === 'text' && p.text);
    if (parts.length) texts.push(parts.map((p) => p.text).join('\n'));
  }
  let text = texts.length ? texts[texts.length - 1] : '';
  if (!text && job.lastAssistantInfo) text = '';
  if (!text && job.turnError) text = `ERROR: ${job.turnError}`;
  const idx = text.lastIndexOf('SUMMARY:');
  if (idx >= 0) {
    const head = text.slice(0, idx).trim();
    const block = text.slice(idx).trim();
    text = head && !/SUMMARY:/.test(head) ? `${head}\n\n${block}` : block;
  }
  if (!text) text = job.turnError ? `ERROR: ${job.turnError}` : '';
  const cap = 1800;
  if (text.length > cap) {
    const head = text.slice(0, 500);
    const tail = text.slice(text.length - (cap - 505));
    text = `${head}\n...\n${tail}`;
  }
  return text.trim();
}

function summaryHead(text) {
  const lines = String(text || '').split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  let line = lines[0] || '';
  if (lines.length > 1 && /^summary:?$/i.test(line)) line = lines[1];
  return truncate(line.replace(/^[-*]\s*/, ''), 200);
}

function computeTokens(job) {
  const totals = emptyTokens();
  for (const m of job.turnMessages || []) {
    const t = m.info && m.info.tokens;
    if (!t) continue;
    const input = Number(t.input) || 0;
    const output = Number(t.output) || 0;
    const reasoning = Number(t.reasoning) || 0;
    const cacheRead = Number(t.cache && t.cache.read) || 0;
    const cacheWrite = Number(t.cache && t.cache.write) || 0;
    totals.input += input;
    totals.output += output;
    totals.reasoning += reasoning;
    totals.cache_read += cacheRead;
    totals.cache_write += cacheWrite;
    totals.total += input + output + reasoning + cacheRead + cacheWrite;
  }
  totals.fresh = Math.max(0, totals.input - totals.cache_read);
  return totals;
}

function gitOutput(repo, args) {
  try {
    const r = spawnSync('git', ['-C', repo, ...args], { encoding: 'utf8', windowsHide: true, timeout: 8000 });
    return String(r.stdout || '');
  } catch {
    return '';
  }
}

function collectDiff(job) {
  const status = gitOutput(job.repo, ['status', '--porcelain']);
  const files = [];
  for (const line of status.split(/\r?\n/)) {
    if (!line.trim()) continue;
    let p = line.slice(3).trim();
    if (p.includes(' -> ')) p = p.split(' -> ').pop().trim();
    p = p.replace(/^"|"$/g, '');
    if (p && !files.includes(p)) files.push(p);
  }
  const diff1 = gitOutput(job.repo, ['diff', '--stat']);
  const diff2 = gitOutput(job.repo, ['diff', '--cached', '--stat']);
  const diff = [diff1, diff2].filter(Boolean).join('\n').trim();
  return {
    files,
    files_count: files.length,
    diff_stat: truncate(diff, 4000)
  };
}

function publicJob(job) {
  const tokens = job.tokens || emptyTokens();
  const tests = job.tests ? [...job.tests.values()] : [];
  return {
    id: job.id,
    role: job.role,
    task: job.task,
    repo: job.repo,
    platform: job.platform,
    caller: job.platform,
    status: job.status,
    created_at: job.created_at,
    started_at: job.started_at || null,
    finished_at: job.finished_at || null,
    elapsed_s: Math.round(computeElapsed(job) * 10) / 10,
    session_id: job.session_id || null,
    session_key: job.session_key || null,
    fresh_session: !!job.fresh,
    variant: job.variant,
    engine_variant: job.engine_variant,
    model: config.model,
    wait: !!job.wait,
    test_cmd: job.test_cmd || null,
    tokens,
    tokens_saved: Number(job.tokens_saved) || 0,
    tokens_saved_label: 'tokens that would have gone to the caller platform',
    saved_usd: Number(job.saved_usd) || 0,
    rates: ratesFor(job.platform),
    summary: job.summary || '',
    summary_head: job.summary_head || '',
    tests,
    test_output: tests.map((t) => `${t.ok ? 'PASS' : 'FAIL'} ${t.cmd}\n${t.output || ''}`).join('\n\n').slice(0, 4000),
    files: job.files || [],
    files_changed: job.files || [],
    files_count: Number(job.files_count) || 0,
    diff_stat: job.diff_stat || '',
    tok_s_now: job.tok_s_now == null ? null : job.tok_s_now,
    tok_s_peak: job.tok_s_peak == null ? null : job.tok_s_peak,
    context_tokens: job.context_tokens == null ? null : job.context_tokens,
    context_max: job.context_max == null ? config.contextMax || null : job.context_max,
    finish_reason: job.finishReason || null,
    error: job.error || null
  };
}

function serializeJob(job) {
  const p = publicJob(job);
  p.task = truncate(p.task, 4000);
  p.log = job.log.slice(-80);
  return p;
}

const jobs = [];
const jobsById = new Map();
const queue = [];
const running = new Map();
const repoLocks = new Map();
const sessionLocks = new Set();

function loadJobs() {
  const raw = loadJson(JOBS_FILE, null);
  const list = Array.isArray(raw) ? raw : raw && Array.isArray(raw.jobs) ? raw.jobs : [];
  const now = jwtDate();
  for (const j of list.slice(0, 200)) {
    if (!j || !j.id) continue;
    const restored = {
      ...j,
      platform: platformOf(j.platform || j.caller),
      status: (j.status === 'queued' || j.status === 'running') ? 'error' : j.status,
      error: (j.status === 'queued' || j.status === 'running') ? 'daemon restarted before completion' : (j.error || null),
      finished_at: (j.status === 'queued' || j.status === 'running') ? now : (j.finished_at || null),
      log: [],
      tests: new Map(),
      tools: new Map(),
      _persisted: true
    };
    for (const t of j.tests || []) restored.tests.set(t.cmd + '|' + (t.output || '').length, t);
    jobs.push(restored);
    jobsById.set(restored.id, restored);
  }
  if (jobs.length) log(`restored ${jobs.length} persisted jobs`);
}

function persistJobs() {
  const list = jobs.slice(0, 200).map(serializeJob);
  try { atomicWrite(JOBS_FILE, JSON.stringify({ jobs: list }, null, 2) + '\n'); } catch (e) { log('job persist failed:', e.message); }
}

function updateStats(job) {
  if (job._statsApplied) return;
  job._statsApplied = true;
  ensureByPlatform();
  const tokens = job.tokens || emptyTokens();
  const saved = Number(job.tokens_saved) || 0;
  const usd = Number(job.saved_usd) || 0;
  if (!stats.since) stats.since = job.created_at || jwtDate();
  stats.totalJobs = (stats.totalJobs || 0) + 1;
  stats.totals.jobs = (stats.totals.jobs || 0) + 1;
  addTokens(stats.totals, tokens);
  stats.totals.tokens_saved = (stats.totals.tokens_saved || 0) + saved;
  stats.totals.saved_usd = Number(stats.totals.saved_usd || 0) + usd;
  const p = stats.by_platform[job.platform] || (stats.by_platform[job.platform] = { ...emptyTokens(), jobs: 0, tokens_saved: 0, saved_usd: 0 });
  p.jobs = (p.jobs || 0) + 1;
  addTokens(p, tokens);
  p.tokens_saved = (p.tokens_saved || 0) + saved;
  p.saved_usd = Number(p.saved_usd || 0) + usd;
  saveStats();
}

function statsView() {
  ensureByPlatform();
  return {
    ok: true,
    totals: clone(stats.totals),
    by_platform: clone(stats.by_platform),
    since: stats.since || null
  };
}

function canStart(job) {
  const pool = poolRoleOf(job.role);
  if (pool === 'coding') {
    const owner = repoLocks.get(String(job.repo).toLowerCase());
    if (owner && owner !== job.id) return false;
  }
  if (sessionLocks.has(job.session_key || sessionKey(job.repo, job.role))) return false;
  return true;
}

function reserveLocks(job) {
  const pool = poolRoleOf(job.role);
  if (pool === 'coding') repoLocks.set(String(job.repo).toLowerCase(), job.id);
  sessionLocks.add(job.session_key);
}

function releaseLocks(job) {
  const pool = poolRoleOf(job.role);
  if (pool === 'coding') {
    const key = String(job.repo).toLowerCase();
    if (repoLocks.get(key) === job.id) repoLocks.delete(key);
  }
  sessionLocks.delete(job.session_key);
}

function schedule() {
  if (shuttingDown) return;
  while (running.size < Math.max(1, Number(config.maxConcurrent) || 1)) {
    let picked = null;
    for (const job of queue) {
      if (job.status !== 'queued') continue;
      job.session_key = job.session_key || sessionKey(job.repo, job.role);
      if (canStart(job)) { picked = job; break; }
    }
    if (!picked) break;
    const idx = queue.indexOf(picked);
    if (idx >= 0) queue.splice(idx, 1);
    picked.status = 'running';
    picked.started_at = jwtDate();
    picked.session_key = sessionKey(picked.repo, picked.role);
    reserveLocks(picked);
    running.set(picked.id, picked);
    startJob(picked).catch((e) => {
      log(`job ${picked.id} crashed: ${e.stack || e.message}`);
      finalizeJob(picked, { status: 'error', error: e.message || String(e) }).catch(() => {});
    });
  }
}

function createJob(input) {
  const role = String(input.role || '').toLowerCase();
  if (!['coding', 'debugging', 'review', 'research'].includes(role)) {
    const e = new Error('role must be one of coding, debugging, review, research'); e.status = 400; throw e;
  }
  const task = String(input.task || '').trim();
  if (!task) { const e = new Error('task is required'); e.status = 400; throw e; }
  const repo = path.resolve(String(input.repo || '').trim());
  if (!repo || !fs.existsSync(repo) || !fs.statSync(repo).isDirectory()) {
    const e = new Error(`repo not found: ${repo}`); e.status = 400; throw e;
  }
  const roots = (config.repoRoots || []).map((r) => path.resolve(r));
  const lower = repo.toLowerCase();
  if (roots.length && !roots.some((r) => lower === r.toLowerCase() || lower.startsWith(r.toLowerCase().replace(/[\\/]+$/, '') + path.sep))) {
    const e = new Error(`repo outside configured repoRoots: ${repo}`); e.status = 400; throw e;
  }
  const variant = variantOf(input.variant);
  if (!variant) { const e = new Error(`variant must be one of ${VARIANT_VALUES.join('|')}`); e.status = 400; throw e; }
  const platform = platformOf(input.caller || input.platform);
  const id = `job_${Date.now().toString(36)}_${crypto.randomBytes(4).toString('hex')}`;
  const job = {
    id,
    role,
    task: truncate(task, 40000),
    repo,
    platform,
    status: 'queued',
    created_at: jwtDate(),
    started_at: null,
    finished_at: null,
    session_id: null,
    session_key: sessionKey(repo, role),
    fresh: !!input.fresh,
    variant,
    engine_variant: engineVariant(variant),
    wait: !!input.wait,
    test_cmd: input.test_cmd ? truncate(String(input.test_cmd), 2000) : null,
    tokens: emptyTokens(),
    tokens_saved: 0,
    saved_usd: 0,
    summary: '',
    summary_head: '',
    tests: new Map(),
    tools: new Map(),
    files: [],
    files_count: 0,
    diff_stat: '',
    log: [],
    tok_s_now: null,
    tok_s_peak: null,
    context_tokens: null,
    context_max: null,
    error: null,
    turnMessages: [],
    finishReason: null
  };
  job._resolveDone = null;
  job.donePromise = new Promise((resolve) => { job._resolveDone = resolve; });
  jobs.unshift(job);
  jobsById.set(id, job);
  if (jobs.length > 200) {
    const removed = jobs.splice(200);
    for (const r of removed) {
      if (running.has(r.id)) continue;
      jobsById.delete(r.id);
      const qi = queue.indexOf(r);
      if (qi >= 0) queue.splice(qi, 1);
    }
  }
  cancelModelStop();
  queue.push(job);
  persistJobs();
  log(`queued ${id} role=${role} platform=${platform} variant=${variant} repo=${repo}`);
  return job;
}

async function startJob(job) {
  const pre = await ensureModelForJob(job);
  if (!pre.ok) return finalizeJob(job, { status: 'error', error: pre.error });
  const ocReady = await ensureOpenCodeReady(60000);
  if (!ocReady) return finalizeJob(job, { status: 'error', error: 'opencode server unavailable' });
  let session;
  try {
    session = await getSession(job);
  } catch (e) {
    return finalizeJob(job, { status: 'error', error: `session create failed: ${e.message}` });
  }
  job.session_id = session.sessionID;
  session.lastUsed = jwtDate();
  sessionsDirty = true;
  const health = await strataHealth(true);
  job.context_max = health.context || null;
  let baseline = [];
  try { baseline = await ocJson('GET', `/session/${job.session_id}/message?limit=200`, undefined, 12000); } catch {}
  job._baselineIds = new Set((baseline || []).map((m) => m && m.info && m.info.id).filter(Boolean));
  job.turnStartedAt = Date.now();
  job.turnTerminal = false;
  job.turnError = null;
  job.idleSeen = false;
  job.busySeen = false;
  job.lastStatus = null;
  job.waitReturnedAt = 0;
  job.waitSettled = false;
  job.lastSseEventAt = 0;
  job.started_at = jwtDate();
  job.status = 'running';
  job._finishResolved = false;
  job._finishPromise = new Promise((resolve) => { job._finishResolve = resolve; });
  registerJobStream(job);
  addRing(job, `[job] ${job.role} ${job.platform} variant=${job.variant} engine=${job.engine_variant}`);
  addRing(job, `[job] session ${job.session_id}${job.fresh ? ' (fresh)' : ''}`);
  log(`started ${job.id} session=${job.session_id} variant=${job.variant}/${job.engine_variant}`);

  job._pollTimer = setInterval(() => {
    refreshTurn(job, true).then(() => {
      if (job.turnTerminal || job.turnError) tryResolveFinish(job, 'poll');
      settleFromWait(job);
    }).catch(() => {});
  }, 1800);
  job._metricsTimer = setInterval(() => pollMetrics(job), 2000);
  waitLoop(job).catch(() => {});

  const { providerID, modelID } = modelParts();
  const body = {
    model: { providerID, modelID },
    agent: 'build',
    variant: job.engine_variant,
    parts: [{ type: 'text', text: buildPrompt(job) }]
  };
  try {
    await ocJson('POST', `/session/${job.session_id}/prompt_async?directory=${encodeURIComponent(job.repo)}`, body, 30000);
    addRing(job, '[job] prompt accepted');
  } catch (e) {
    if (e.status === 409) {
      await sleep(2000);
      try {
        await ocJson('POST', `/session/${job.session_id}/prompt_async?directory=${encodeURIComponent(job.repo)}`, body, 30000);
        addRing(job, '[job] prompt accepted on retry');
      } catch (e2) {
        return finalizeJob(job, { status: 'error', error: `prompt failed: ${e2.message}` });
      }
    } else {
      return finalizeJob(job, { status: 'error', error: `prompt failed: ${e.message}` });
    }
  }

  const timeout = new Promise((resolve) => {
    job._timeoutTimer = setTimeout(() => resolve('timeout'), JOB_TIMEOUT_MS);
  });
  const reason = await Promise.race([job._finishPromise, timeout]);
  if (job.finished) return;
  if (reason === 'timeout') {
    await interruptJob(job);
    return finalizeJob(job, { status: 'error', error: `job timed out after ${Math.round(JOB_TIMEOUT_MS / 60000)} minutes` });
  }
  return finalizeJob(job, {});
}

async function pollMetrics(job) {
  if (job.finished || job.status !== 'running' || job._metricsBusy) return;
  job._metricsBusy = true;
  try {
    const m = await strataMetrics();
    const live = m && m.live;
    if (live) {
      const rate = Number(live.tok_s);
      if (Number.isFinite(rate) && rate > 0) {
        job.tok_s_now = Math.round(rate * 10) / 10;
        job.tok_s_peak = Math.max(Number(job.tok_s_peak) || 0, job.tok_s_now);
      } else if (live.state === 'idle') {
        job.tok_s_now = 0;
      }
      if (live.prompt_tokens && !job.context_tokens) job.context_tokens = Number(live.prompt_tokens) + (Number(live.generated) || 0);
    }
    if (job.session_id) {
      try {
        const ctx = await ocJson('GET', `/api/session/${job.session_id}/context`, undefined, 5000);
        const assistants = ((ctx && ctx.data) || []).filter((x) => x && x.type === 'assistant');
        const last = assistants[assistants.length - 1];
        if (last && last.tokens) {
          const t = last.tokens;
          job.context_tokens = (Number(t.input) || 0) + (Number(t.output) || 0) + (Number(t.reasoning) || 0) + (Number(t.cache && t.cache.read) || 0) + (Number(t.cache && t.cache.write) || 0);
        }
      } catch {}
    }
  } finally {
    job._metricsBusy = false;
  }
}

async function interruptJob(job) {
  if (!job.session_id) return;
  try { await ocJson('POST', `/api/session/${job.session_id}/interrupt`, {}, 8000); } catch {}
  await sleep(300);
  try { await ocJson('POST', `/session/${job.session_id}/abort?directory=${encodeURIComponent(job.repo)}`, {}, 8000); } catch {}
}

async function finalizeJob(job, outcome) {
  if (job.finished) return;
  job.finished = true;
  job.finished_at = job.finished_at || jwtDate();
  if (job._pollTimer) { clearInterval(job._pollTimer); job._pollTimer = null; }
  if (job._metricsTimer) { clearInterval(job._metricsTimer); job._metricsTimer = null; }
  if (job._timeoutTimer) { clearTimeout(job._timeoutTimer); job._timeoutTimer = null; }
  if (job._finishCheckTimer) { clearTimeout(job._finishCheckTimer); job._finishCheckTimer = null; }
  try { await refreshTurn(job, true); } catch {}
  try { await refreshTurn(job, true); } catch {}
  try { await pollMetrics(job); } catch {}

  const tokens = computeTokens(job);
  job.tokens = tokens;
  job.tokens_saved = tokens.fresh + tokens.output;
  job.saved_usd = savedUsdFor(tokens, job.platform);
  const summary = extractSummary(job);
  job.summary = summary;
  job.summary_head = summaryHead(summary);
  const diff = collectDiff(job);
  job.files = diff.files;
  job.files_count = diff.files_count;
  job.diff_stat = diff.diff_stat;

  const requestedStatus = outcome.status || (job.turnError ? 'error' : 'done');
  if (requestedStatus === 'cancelled') {
    job.status = 'cancelled';
    job.error = null;
  } else if (requestedStatus === 'error' || job.turnError) {
    job.status = 'error';
    job.error = outcome.error || job.turnError || 'agent error';
  } else {
    job.status = 'done';
    job.error = null;
  }
  if (job.finishReason === 'timeout') job.status = 'error';
  if (!job.error && job.status === 'error') job.error = 'job failed';
  addRing(job, `[job] ${job.status}${job.error ? ': ' + job.error : ''}`);
  addRing(job, `[tokens] in=${tokens.input} out=${tokens.output} reasoning=${tokens.reasoning} cache_read=${tokens.cache_read} fresh=${tokens.fresh} saved=${job.tokens_saved} usd=${job.saved_usd.toFixed(6)}`);
  unregisterJobStream(job);
  updateStats(job);
  releaseLocks(job);
  running.delete(job.id);
  if (sessionsDirty) saveSessions();
  persistJobs();
  log(`finished ${job.id} status=${job.status} saved=${job.tokens_saved} usd=${job.saved_usd.toFixed(6)} summary=${shortText(job.summary_head, 120)}`);
  if (job._resolveDone) { try { job._resolveDone(job); } catch {} }
  if (job._finishResolve && !job._finishResolved) { job._finishResolved = true; try { job._finishResolve('finalized'); } catch {} }
  schedule();
  scheduleModelStop();
}

function findJob(id) { return jobsById.get(String(id)) || jobs.find((j) => j.id === id); }

async function cancelJob(job) {
  if (!job || job.finished) return job;
  if (job.status === 'queued') {
    const idx = queue.indexOf(job);
    if (idx >= 0) queue.splice(idx, 1);
    job.finished = true;
    job.finished_at = jwtDate();
    job.status = 'cancelled';
    addRing(job, '[job] cancelled while queued');
    updateStats(job);
    persistJobs();
    if (job._resolveDone) { try { job._resolveDone(job); } catch {} }
    scheduleModelStop();
    return job;
  }
  if (job.status === 'running') {
    addRing(job, '[job] cancel requested');
    await interruptJob(job);
    await finalizeJob(job, { status: 'cancelled' });
  }
  return job;
}

async function cancelAll() {
  const ids = [];
  for (const job of [...queue]) { ids.push(job.id); await cancelJob(job); }
  for (const job of [...running.values()]) { ids.push(job.id); await cancelJob(job); }
  schedule();
  scheduleModelStop();
  return ids;
}

function clientDetection() {
  const home = process.env.USERPROFILE || process.env.HOME || '';
  const claudeBin = spawnSync('where', ['claude'], { encoding: 'utf8', windowsHide: true, timeout: 4000 });
  const codexBin = spawnSync('where', ['codex'], { encoding: 'utf8', windowsHide: true, timeout: 4000 });
  const claudeDetected = claudeBin.status === 0 && String(claudeBin.stdout || '').trim().length > 0;
  const codexDetected = codexBin.status === 0 && String(codexBin.stdout || '').trim().length > 0;
  const antigravityDetected = fs.existsSync(path.join(home, '.gemini', 'config')) || fs.existsSync(path.join(process.env.APPDATA || '', 'Antigravity'));
  let claudeRegistered = false;
  try {
    const j = JSON.parse(fs.readFileSync(path.join(home, '.claude.json'), 'utf8'));
    claudeRegistered = !!(j && j.mcpServers && j.mcpServers['local-qwen-agents']);
  } catch {}
  let codexRegistered = false;
  try {
    const text = fs.readFileSync(path.join(home, '.codex', 'config.toml'), 'utf8');
    codexRegistered = /\[mcp_servers\.local-qwen-agents\]/.test(text);
  } catch {}
  let antigravityRegistered = false;
  let antigravityError = null;
  try {
    const raw = fs.readFileSync(path.join(home, '.gemini', 'config', 'mcp_config.json'), 'utf8').trim();
    if (raw) {
      const j = JSON.parse(raw);
      antigravityRegistered = !!(j && j.mcpServers && j.mcpServers['local-qwen-agents']);
    }
  } catch (e) { antigravityError = e.message; }
  const clients = [
    { id: 'claude', key: 'claude', label: 'Claude Code', detected: claudeDetected, installed: claudeDetected, registered: claudeRegistered, config_path: path.join(home, '.claude.json'), mcp_name: 'local-qwen-agents' },
    { id: 'codex', key: 'codex', label: 'Codex CLI', detected: codexDetected, installed: codexDetected, registered: codexRegistered, config_path: path.join(home, '.codex', 'config.toml'), mcp_name: 'local-qwen-agents' },
    { id: 'antigravity', key: 'antigravity', label: 'Antigravity', detected: antigravityDetected, installed: antigravityDetected, registered: antigravityRegistered, config_path: path.join(home, '.gemini', 'config', 'mcp_config.json'), mcp_name: 'local-qwen-agents', error: antigravityError }
  ];
  return { ok: true, clients };
}

function runShell(command, timeout = 60000) {
  const r = spawnSync('cmd.exe', ['/d', '/s', '/c', command], { encoding: 'utf8', windowsHide: true, timeout });
  return { status: r.status, stdout: String(r.stdout || ''), stderr: String(r.stderr || '') };
}

function antigravityInstall() {
  const home = process.env.USERPROFILE || process.env.HOME || '';
  const file = path.join(home, '.gemini', 'config', 'mcp_config.json');
  fs.mkdirSync(path.dirname(file), { recursive: true });
  let current = {};
  if (fs.existsSync(file)) {
    const raw = fs.readFileSync(file, 'utf8').trim();
    if (raw) current = JSON.parse(raw);
  }
  if (fs.existsSync(file)) {
    const backup = `${file}.bak-${new Date().toISOString().replace(/[:.]/g, '-')}`;
    fs.copyFileSync(file, backup);
  }
  if (!current || typeof current !== 'object') current = {};
  if (!current.mcpServers || typeof current.mcpServers !== 'object') current.mcpServers = {};
  current.mcpServers['local-qwen-agents'] = {
    command: 'node',
    args: [path.join(BASE, 'server.js')],
    env: { LOCAL_AGENTS_CALLER: 'antigravity' }
  };
  atomicWrite(file, JSON.stringify(current, null, 2) + '\n');
  return { ok: true, client: 'antigravity', command: 'merge mcp_config.json', output: `wrote ${file}`, detected: true, registered: true };
}

async function installClient(client) {
  const id = String(client || '').toLowerCase();
  if (id === 'claude') {
    const remove = runShell('claude mcp remove local-qwen-agents -s user');
    const add = runShell(`claude mcp add -s user local-qwen-agents -e LOCAL_AGENTS_CALLER=claude -- node ${path.join(BASE, 'server.js')}`);
    return {
      ok: add.status === 0,
      client: 'claude',
      command: add.status === 0 ? 'claude mcp add' : 'claude mcp add (failed)',
      output: [remove.stdout, remove.stderr, add.stdout, add.stderr].filter(Boolean).join('\n').trim(),
      detected: true,
      registered: add.status === 0
    };
  }
  if (id === 'codex') {
    const remove = runShell('codex mcp remove local-qwen-agents');
    const add = runShell(`codex mcp add local-qwen-agents --env LOCAL_AGENTS_CALLER=codex -- node ${path.join(BASE, 'server.js')}`);
    return {
      ok: add.status === 0,
      client: 'codex',
      command: add.status === 0 ? 'codex mcp add' : 'codex mcp add (failed)',
      output: [remove.stdout, remove.stderr, add.stdout, add.stderr].filter(Boolean).join('\n').trim(),
      detected: true,
      registered: add.status === 0
    };
  }
  if (id === 'antigravity') {
    try { return antigravityInstall(); }
    catch (e) { return { ok: false, client: 'antigravity', error: e.message, detected: true, registered: false }; }
  }
  const e = new Error('client must be claude, codex, or antigravity'); e.status = 400; throw e;
}

function setCors(req, res) {
  const origin = req.headers.origin;
  if (origin && CORS_ORIGINS.has(origin)) {
    res.setHeader('Access-Control-Allow-Origin', origin);
    res.setHeader('Vary', 'Origin');
    res.setHeader('Access-Control-Allow-Methods', 'GET,POST,OPTIONS');
    res.setHeader('Access-Control-Allow-Headers', 'Content-Type,Accept,X-Local-Agents-Caller');
    res.setHeader('Access-Control-Max-Age', '600');
  }
}

function sendJson(res, status, obj) {
  const text = JSON.stringify(obj);
  res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'content-length': Buffer.byteLength(text) });
  res.end(text);
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    req.on('data', (c) => {
      size += c.length;
      if (size > 2 * 1024 * 1024) { reject(Object.assign(new Error('body too large'), { status: 413 })); req.destroy(); return; }
      chunks.push(c);
    });
    req.on('end', () => {
      const text = Buffer.concat(chunks).toString('utf8');
      if (!text.trim()) return resolve({});
      try { resolve(JSON.parse(text)); } catch { reject(Object.assign(new Error('invalid JSON body'), { status: 400 })); }
    });
    req.on('error', reject);
  });
}

function healthPayload() {
  return Promise.all([strataHealth(false), ocHealth(false)]).then(([s, o]) => ({
    ok: true,
    daemon: { up: true, port: Number(config.daemonPort), pid: process.pid, uptime_s: Math.round(process.uptime()) },
    strata: { up: !!s.up, model: s.model || null, context: s.context || null, loaded: !!s.loaded, loading: !!s.loading, ready: !!s.ready },
    opencode: { up: !!o.healthy, port: Number(config.opencodePort), pid: o.pid || null, version: o.version || null, adopted: !!oc.adopted },
    queue: { queued: queue.filter((j) => j.status === 'queued').length, running: running.size, max: Number(config.maxConcurrent) || 1 },
    lifecycle: {
      auto: !!config.autoModelLifecycle,
      backend: modelLease ? modelLeaseBackend : activeBackend(),
      leased: !!modelLease,
      idle_stop_in_s: idleStopTimer && modelStopAt ? Math.max(0, Math.round((modelStopAt - Date.now()) / 1000)) : null
    },
    config: publicConfig()
  }));
}

function jobsList(limit) {
  const n = Math.max(1, Math.min(200, Number(limit) || 50));
  return jobs.slice(0, n).map(publicJob);
}

async function handleJobsPost(req, res) {
  const body = await readBody(req);
  const job = createJob({ ...body, caller: body.caller || body.platform || req.headers['x-local-agents-caller'] });
  // With on-demand lifecycle the job queues first; startJob() starts the model
  // and waits for ready. Otherwise fail fast when the model is offline.
  if (!config.autoModelLifecycle) {
    const pre = await strataPreflight();
    if (!pre.ok) {
      const idx = queue.indexOf(job);
      if (idx >= 0) queue.splice(idx, 1);
      job.status = 'error';
      job.finished = true;
      job.finished_at = jwtDate();
      job.error = pre.error;
      job.summary = `ERROR: ${pre.error}`;
      job.summary_head = job.summary;
      updateStats(job);
      persistJobs();
      if (job._resolveDone) { try { job._resolveDone(job); } catch {} }
      return sendJson(res, 503, { ok: false, error: pre.error, job_id: job.id, job: publicJob(job) });
    }
  }
  schedule();
  if (body.wait === true) {
    await Promise.race([job.donePromise, sleep(JOB_TIMEOUT_MS + 30000)]);
    return sendJson(res, 200, { ok: job.status === 'done', job_id: job.id, job: publicJob(job) });
  }
  return sendJson(res, 200, {
    ok: true,
    job_id: job.id,
    status: job.status,
    job: publicJob(job),
    hint: 'Poll agent_status with this job_id (or GET /jobs/{id}) until status is done, error, or cancelled.'
  });
}

async function route(req, res) {
  setCors(req, res);
  if (req.method === 'OPTIONS') { res.writeHead(204); res.end(); return; }
  const url = new URL(req.url, 'http://127.0.0.1');
  const p = url.pathname;
  if (req.method === 'GET' && p === '/health') return sendJson(res, 200, await healthPayload());
  if (req.method === 'GET' && p === '/jobs') return sendJson(res, 200, { ok: true, jobs: jobsList(url.searchParams.get('limit')) });
  if (req.method === 'POST' && p === '/jobs') return handleJobsPost(req, res);
  if (req.method === 'POST' && p === '/jobs/cancel_all') {
    const ids = await cancelAll();
    return sendJson(res, 200, { ok: true, cancelled: ids });
  }
  if (req.method === 'POST' && p === '/model/lease/clear') {
    cancelModelStop();
    modelLease = false;
    return sendJson(res, 200, { ok: true, leased: false });
  }
  const jobMatch = p.match(/^\/jobs\/([^/]+)(\/peek|\/cancel)?$/);
  if (jobMatch) {
    const id = decodeURIComponent(jobMatch[1]);
    const action = jobMatch[2];
    const job = findJob(id);
    if (!job) return sendJson(res, 404, { ok: false, error: 'job not found' });
    if (req.method === 'GET' && action === '/peek') {
      const tail = Math.max(1, Math.min(2000, Number(url.searchParams.get('tail')) || 200));
      const pj = publicJob(job);
      return sendJson(res, 200, {
        ok: true,
        job: pj,
        log: job.log.slice(-tail).join('\n'),
        tail: job.log.slice(-tail).join('\n'),
        summary: pj.summary,
        tests: pj.tests,
        test_output: pj.test_output,
        files: pj.files,
        files_changed: pj.files_changed,
        tokens: pj.tokens,
        tokens_saved: pj.tokens_saved,
        saved_usd: pj.saved_usd
      });
    }
    if (req.method === 'GET' && !action) return sendJson(res, 200, { ok: true, job: publicJob(job) });
    if (req.method === 'POST' && action === '/cancel') {
      await cancelJob(job);
      return sendJson(res, 200, { ok: true, job_id: job.id, job: publicJob(job) });
    }
  }
  if (req.method === 'GET' && p === '/config') return sendJson(res, 200, { ok: true, config: publicConfig() });
  if (req.method === 'POST' && p === '/config') {
    const body = await readBody(req);
    if (body.maxConcurrent != null) {
      const n = Number(body.maxConcurrent);
      if (!Number.isFinite(n) || n < 1 || n > 8) return sendJson(res, 400, { ok: false, error: 'maxConcurrent must be 1..8' });
      config.maxConcurrent = Math.floor(n);
    }
    if (body.defaultWait != null) config.defaultWait = !!body.defaultWait;
    if (body.enforceEdits != null) config.enforceEdits = !!body.enforceEdits;
    if (body.autoModelLifecycle != null) {
      config.autoModelLifecycle = !!body.autoModelLifecycle;
      if (!config.autoModelLifecycle) cancelModelStop();
      else scheduleModelStop();
    }
    if (body.modelIdleStopMs != null) {
      const ms = Number(body.modelIdleStopMs);
      if (!Number.isFinite(ms) || ms < 0 || ms > 3600000) {
        return sendJson(res, 400, { ok: false, error: 'modelIdleStopMs must be 0..3600000' });
      }
      config.modelIdleStopMs = Math.floor(ms);
      if (config.autoModelLifecycle) scheduleModelStop();
    }
    if (body.modelStartTimeoutMs != null) {
      const ms = Number(body.modelStartTimeoutMs);
      if (!Number.isFinite(ms) || ms < 30000 || ms > 1800000) {
        return sendJson(res, 400, { ok: false, error: 'modelStartTimeoutMs must be 30000..1800000' });
      }
      config.modelStartTimeoutMs = Math.floor(ms);
    }
    if (body.defaultVariant != null) {
      const v = variantOf(body.defaultVariant);
      if (!v) return sendJson(res, 400, { ok: false, error: `defaultVariant must be one of ${VARIANT_VALUES.join('|')}` });
      config.defaultVariant = v;
    }
    if (body.model != null) {
      const m = String(body.model);
      if (!/^(strata|basalt)\/.+/.test(m)) return sendJson(res, 400, { ok: false, error: 'model must be strata/<model> or basalt/<model>' });
      config.model = m;
      sessions.clear();
      saveSessions();
    }
    if (body.rates != null && typeof body.rates === 'object') {
      config.rates = deepMerge(config.rates, body.rates);
    }
    if (body.opencodePort != null) {
      const port = Number(body.opencodePort);
      if (!Number.isInteger(port) || port < 1 || port > 65535) return sendJson(res, 400, { ok: false, error: 'invalid opencodePort' });
      if (port !== config.opencodePort) {
        if (running.size > 0 || queue.some((j) => j.status === 'queued')) return sendJson(res, 409, { ok: false, error: 'cannot change opencodePort while jobs are active' });
        config.opencodePort = port;
        if (oc.child || oc.adopted) killOpenCode();
        oc.adopted = false;
        oc.checkedAt = 0;
        oc.restartDelay = 1000;
        spawnOpenCode();
      }
    }
    saveConfig();
    if (sessionsDirty) saveSessions();
    schedule();
    return sendJson(res, 200, { ok: true, config: publicConfig() });
  }
  if (req.method === 'GET' && p === '/stats') return sendJson(res, 200, statsView());
  if (req.method === 'GET' && p === '/clients/status') return sendJson(res, 200, clientDetection());
  if (req.method === 'POST' && p === '/clients/install') {
    const body = await readBody(req);
    return sendJson(res, 200, await installClient(body.client));
  }
  if (req.method === 'POST' && p === '/shutdown') {
    sendJson(res, 200, { ok: true, message: 'shutting down' });
    setTimeout(() => { gracefulShutdown('http'); }, 150);
    return;
  }
  return sendJson(res, 404, { ok: false, error: 'not found' });
}

const server = http.createServer((req, res) => {
  route(req, res).catch((e) => {
    log('http error:', e.stack || e.message);
    try { sendJson(res, e.status || 500, { ok: false, error: e.message || String(e) }); } catch {}
  });
});
server.requestTimeout = 0;
server.headersTimeout = 65000;
server.keepAliveTimeout = 65000;
server.timeout = 0;

async function gracefulShutdown(source) {
  if (shuttingDown) return;
  shuttingDown = true;
  log(`shutting down (${source})`);
  try { clearInterval(supervisionTimer); } catch {}
  for (const entry of streams.values()) {
    try { entry.controller && entry.controller.abort(); } catch {}
    if (entry.timer) clearTimeout(entry.timer);
  }
  streams.clear();
  for (const job of [...running.values()]) {
    try { await interruptJob(job); } catch {}
  }
  if (oc.child) killOpenCode();
  try { server.close(); } catch {}
  try { fs.unlinkSync(PID_FILE); } catch {}
  if (sessionsDirty) saveSessions();
  try { persistJobs(); saveStats(); } catch {}
  setTimeout(() => process.exit(0), 300);
}

let supervisionTimer = null;

async function main() {
  try { fs.writeFileSync(PID_FILE, String(process.pid) + '\n'); } catch {}
  if (!fs.existsSync(CONFIG_FILE)) saveConfig();
  loadSessions();
  loadJobs();
  ensureByPlatform();
  log(`agentd starting pid=${process.pid} model=${config.model} opencodePort=${config.opencodePort} daemonPort=${config.daemonPort}`);
  const started = await ensureOpenCodeReady(45000);
  log(`opencode ready=${started} pid=${oc.pid || 'none'} healthy=${oc.healthy}`);
  supervisionTimer = setInterval(() => { superviseOpenCode().catch(() => {}); }, 8000);
  server.listen(Number(config.daemonPort), '127.0.0.1', () => {
    log(`agentd listening on 127.0.0.1:${config.daemonPort}`);
  });
  server.on('error', (e) => {
    log('http server error:', e.message);
    if (e.code === 'EADDRINUSE') process.exit(1);
  });
}

process.on('SIGINT', () => gracefulShutdown('SIGINT'));
process.on('SIGTERM', () => gracefulShutdown('SIGTERM'));
process.on('uncaughtException', (e) => log('uncaughtException:', e.stack || e.message));
process.on('unhandledRejection', (e) => log('unhandledRejection:', e && (e.stack || e.message) || e));

main().catch((e) => {
  log('fatal:', e.stack || e.message);
  process.exit(1);
});
