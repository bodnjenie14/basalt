import path from 'node:path';
import { existsSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { z } from 'zod';

const BASE = path.dirname(fileURLToPath(import.meta.url));
const AGENTD_JS = path.join(BASE, 'agentd.js');
const DAEMON = process.env.LOCAL_AGENTS_DAEMON || 'http://127.0.0.1:8097';
const PANEL = process.env.BODS_PANEL || 'http://127.0.0.1:8099';
// The desktop shortcut is the single entry point for the panel: it starts the
// hidden helper if needed and opens http://127.0.0.1:8099/ in the browser.
const PANEL_LNK = process.env.BODS_PANEL_LNK || 'C:\\Users\\bodwo\\Desktop\\BoDsAiPaNeL.lnk';
const CALLER = process.env.LOCAL_AGENTS_CALLER || 'unknown';
const DEFAULT_REPO = process.env.CLAUDE_PROJECT_DIR || process.cwd();
const VARIANTS = ['high', 'xhigh', 'max', 'low', 'off'];
const ROLES = ['coding', 'debugging', 'review', 'research'];
const PARALLEL_CAP_MS = 20 * 60 * 1000;

function stderr(...args) {
  try { process.stderr.write(args.map((a) => typeof a === 'string' ? a : JSON.stringify(a)).join(' ') + '\n'); } catch {}
}

let daemonSpawnTried = false;

async function fetchJson(url, opts = {}, timeout = 10000) {
  const r = await fetch(url, { ...opts, signal: AbortSignal.timeout(timeout) });
  const text = await r.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!r.ok) {
    const msg = data && typeof data === 'object' && data.error ? data.error : `HTTP ${r.status}`;
    const e = new Error(msg);
    e.status = r.status;
    e.data = data;
    throw e;
  }
  return data;
}

async function panelJson(pathname, opts = {}, timeout = 30000) {
  return await fetchJson(PANEL + pathname, opts, timeout);
}

async function panelStatus(timeout = 15000) {
  return await panelJson('/api/backend/status', {}, timeout);
}

// /api/backend/status probes the engine and can take seconds when it is down.
// /api/ping answers immediately, so it is the liveness check.
async function panelPing(timeout = 3000) {
  return await panelJson('/api/ping', {}, timeout);
}

async function modelStatus() {
  return await panelStatus();
}

let panelStartTried = false;

// Launch the one supported entry point: the desktop shortcut runs launch-panel.vbs
// -> start-panel.bat, which starts the hidden helper if needed and opens the UI.
function launchPanel() {
  if (process.platform !== 'win32') { openUrl(PANEL + '/'); return true; }
  if (!existsSync(PANEL_LNK)) return false;
  const child = spawn('cmd', ['/c', 'start', '', PANEL_LNK], { detached: true, windowsHide: true, stdio: 'ignore' });
  child.unref();
  return true;
}

// The panel owns the Basalt settings/config/process lifecycle. If it is not up,
// launch the shortcut once and wait for the helper API.
async function ensurePanel() {
  try { await panelPing(3000); return true; } catch {}
  if (!panelStartTried) {
    panelStartTried = true;
    if (launchPanel()) stderr(`[local-qwen-agents] launched ${PANEL_LNK}`);
    else stderr(`[local-qwen-agents] panel shortcut missing: ${PANEL_LNK}`);
  }
  const deadline = Date.now() + 25000;
  while (Date.now() < deadline) {
    try { await panelPing(3000); return true; } catch {}
    await new Promise((r) => setTimeout(r, 1000));
  }
  return false;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// /api/backend/status.up only means the HTTP port answers; the engine can still
// be loading (health.loaded=false, health.loading=true). Wait for the real thing.
function isReady(st) {
  if (!st || !st.up) return false;
  const h = st.health || {};
  if (h.loaded === true) return true;
  if (h.loading === false && (st.model_ids || []).length) return true;
  const models = st.models || [];
  return models.length > 0 && models.every((m) => ['ready', 'loaded'].includes(String(m.status || '').toLowerCase()));
}

function engineOfStatus(st) {
  const svc = st && st.health && String(st.health.service || '');
  if (svc === 'basalt' || svc === 'strata') return svc;
  return st && st.backend === 'strata' ? 'strata' : 'basalt';
}

function stateOf(st) {
  const h = (st && st.health) || {};
  const pct = h.percent != null ? h.percent : (h.load && h.load.percent);
  if (!st || !st.up) return 'down';
  if (isReady(st)) return 'ready';
  if (h.loading) return `loading${pct != null ? ' ' + pct + '%' : ''}`;
  return 'up (not loaded)';
}

function modelLine(st, packs = [], extra = {}) {
  if (!st || typeof st !== 'object') return 'model status unavailable';
  const h = st.health || {};
  const engine = st.up ? engineOfStatus(st) : null;
  const state = stateOf(st);
  const lines = [
    `panel backend=${extra.backend || st.backend || '?'}${engine ? ' engine=' + engine : ''}`,
    `engine: ${state}${h.model ? ' - ' + h.model : ''}`,
    `ready=${isReady(st)}`
  ];
  const ctx = h.max_context || ((st.models || [])[0] && st.models[0].context);
  if (ctx) lines.push(`context=${ctx}${engine === 'basalt' ? ' images=' + (h.images ? 'on' : 'off') : ''}`);
  const strata = extra.strata || [];
  const installed = strata.filter((m) => m && m.ready);
  lines.push('strata models: ' + (installed.length
    ? installed.map((m) => `${m.key} (${m.api})`).join('; ')
    : 'none installed'));
  if (packs.length) lines.push('basalt packs: ' + packs.map((p) => `${p.name} ${p.size_gb}GB${p.configured ? ' (current)' : ''}${p.complete === false ? ' (downloading)' : ''}`).join('; '));
  return lines.join('\n');
}

async function waitModelReady(deadline) {
  let st = null;
  while (Date.now() < deadline) {
    try { st = await panelStatus(5000); } catch { st = null; }
    if (st && isReady(st)) return st;
    await sleep(3000);
  }
  return st;
}

async function waitDown(deadline) {
  let st = null;
  while (Date.now() < deadline) {
    try { st = await panelStatus(10000); } catch { st = null; }
    if (!st || !st.up) return st;
    await sleep(1000);
  }
  return st;
}

function openUrl(url) {
  const cmd = process.platform === 'win32'
    ? ['cmd', ['/c', 'start', '', url]]
    : [process.platform === 'darwin' ? 'open' : 'xdg-open', [url]];
  const child = spawn(cmd[0], cmd[1], { detached: true, windowsHide: true, stdio: 'ignore' });
  child.unref();
}

async function panelSettings(timeout = 8000) {
  return await panelJson('/api/settings', {}, timeout);
}

async function panelModels(timeout = 8000) {
  return await panelJson('/api/models', {}, timeout);
}

async function strataModelFor(ref) {
  const data = await panelModels();
  const list = (data && data.models) || [];
  if (ref) return list.find((m) => m && (m.key === ref || m.api === ref)) || null;
  return list.find((m) => m && m.ready) || null;
}

async function strataCandidate(args) {
  try {
    const m = args.model ? await strataModelFor(args.model) : await strataModelFor(null);
    if (!m) return { error: "no installed Strata model - install one from the panel's Get more, or use backend=basalt." };
    if (!m.ready) return { error: `Strata model ${m.key} is not installed - install it from the panel's Get more, or use backend=basalt.` };
    return { model: m };
  } catch (e) {
    return { error: `could not list Strata models: ${okDetail(e)}` };
  }
}

async function setPanelBackend(name) {
  try {
    const s = await panelSettings();
    if (s && s.backend === name) return;
    await panelJson('/api/settings', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ backend: name })
    }, 10000);
  } catch {}
}

async function stopEngine(engine) {
  if (engine === 'strata') return await panelJson('/api/stop', { method: 'POST' }, 180000);
  return await panelJson('/api/backend/stop', { method: 'POST' }, 120000);
}

async function syncDaemonModel(model) {
  if (!model || /undefined$/.test(model)) return 'daemon model not updated (model id not visible)';
  try {
    const h = await health(2500);
    if (h && h.queue && (h.queue.running > 0 || h.queue.queued > 0)) {
      return 'daemon model unchanged (jobs active)';
    }
    await fetchJson(DAEMON + '/config', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ model })
    }, 10000);
    return `daemon model set to ${model}`;
  } catch {
    return 'daemon model not updated (daemon offline)';
  }
}

async function clearDaemonLease() {
  try {
    await fetchJson(DAEMON + '/model/lease/clear', {
      method: 'POST', headers: { 'content-type': 'application/json' }, body: '{}'
    }, 5000);
  } catch {}
}

function okDetail(e) {
  return `${e.message}${e.data && e.data.detail ? ' (' + e.data.detail + ')' : ''}`;
}

async function resolveBackend(args) {
  if (args.backend === 'basalt' || args.backend === 'strata') return args.backend;
  try {
    const s = await panelSettings();
    return s && s.backend === 'strata' ? 'strata' : 'basalt';
  } catch {
    return 'basalt';
  }
}

async function startModel(args) {
  if (!await ensurePanel()) return `start_model failed: BoDsAiPaNeL panel is offline on ${PANEL} (the desktop shortcut did not bring it up - check ${PANEL_LNK}).`;
  const target = await resolveBackend(args);
  // Validate a Strata target before stopping anything or switching the panel.
  let strataPick = null;
  if (target === 'strata') {
    const pick = await strataCandidate(args);
    if (pick.error) return `start_model failed: ${pick.error}`;
    strataPick = pick.model;
  }
  let st = await panelStatus().catch(() => null);
  if (!st) return 'start_model failed: the panel status endpoint is unavailable';

  const engine = st.up ? engineOfStatus(st) : null;
  const h = st.health || {};
  if (st.up && engine === target) {
    if (target === 'basalt') {
      const matches = isReady(st)
        && (!args.pack || !st.pack || st.pack.file === args.pack || st.pack.name === args.pack)
        && (!args.context || !h.max_context || Number(args.context) === Number(h.max_context))
        && (args.vision === undefined || !!h.images === !!args.vision);
      if (matches) {
        await clearDaemonLease();
        const sync = h.model ? await syncDaemonModel('basalt/' + h.model) : 'daemon model unchanged';
        return `Basalt is already running (${h.model || 'ready'}). ${sync}.`;
      }
    } else {
      const want = strataPick;
      const matches = isReady(st)
        && (!want || !h.model || h.model === want.api)
        && (!args.context || !h.max_context || Number(args.context) === Number(h.max_context));
      if (matches) {
        await clearDaemonLease();
        const sync = h.model ? await syncDaemonModel('strata/' + h.model) : 'daemon model unchanged';
        return `Strata is already running (${h.model || 'ready'}). ${sync}.`;
      }
    }
    if (h.loading) {
      if (args.wait !== true) return `${target} is already loading${h.model ? ' (' + h.model + ')' : ''}. Call model_status until ready=true.`;
      const done = await waitModelReady(Date.now() + 5 * 60 * 1000);
      return `${target} was loading; ` + (done ? modelLine(done) : 'still not ready after 5 min - check model_status.');
    }
    await stopEngine(target);
    await waitDown(Date.now() + 30000);
  } else if (st.up) {
    await stopEngine(engine);
    await waitDown(Date.now() + 30000);
  }

  await setPanelBackend(target);

  if (target === 'basalt') {
    const body = {};
    if (args.pack) body.pack = args.pack;
    if (args.context) body.context = args.context;
    if (args.vision !== undefined) body.basalt_vision = args.vision ? 'dynamic' : 'off';
    let r = null;
    try {
      r = await panelJson('/api/backend/start', {
        method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body)
      }, 60000);
    } catch (e) {
      return `start_model failed: ${okDetail(e)}`;
    }
    const head = `Basalt start accepted (pid ${r.pid ?? '?'}, pack ${r.pack ?? args.pack ?? 'current'}, ctx ${r.context ?? args.context ?? 'current'}).`;
    let done = null;
    if (args.wait === true) {
      done = await waitModelReady(Date.now() + 5 * 60 * 1000);
    } else {
      for (let i = 0; i < 6; i++) {
        await sleep(1000);
        done = await panelStatus().catch(() => null);
        if (done && done.health && done.health.model) break;
      }
    }
    const modelId = done && done.health && done.health.model;
    const sync = await syncDaemonModel('basalt/' + modelId);
    await clearDaemonLease();
    return head + '\n' + (done ? modelLine(done) : 'Loading - call model_status until ready=true.') + '\n' + sync;
  }

  const m = strataPick;
  if (!m) return 'start_model failed: no installed Strata model - install one from the panel\'s Get more, or use backend=basalt.';
  const s = await panelSettings().catch(() => null);
  const want = Number(args.context) || Number(s && s.default_context) || 262144;
  const ctx = Array.isArray(m.contexts) && m.contexts.length
    ? m.contexts.reduce((a, b) => Math.abs(b - want) < Math.abs(a - want) ? b : a)
    : (m.max_context || want);
  try {
    await panelJson('/api/start', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ model: m.key, context: ctx })
    }, 60000);
  } catch (e) {
    return `start_model failed: ${okDetail(e)}`;
  }
  const head = `Strata start accepted (model ${m.key}, ctx ${ctx}).`;
  let done = null;
  if (args.wait === true) done = await waitModelReady(Date.now() + 5 * 60 * 1000);
  else {
    await sleep(2000);
    done = await panelStatus().catch(() => null);
  }
  const sync = await syncDaemonModel('strata/' + m.api);
  await clearDaemonLease();
  return head + '\n' + (done ? modelLine(done, [], { strata: (await panelModels().catch(() => null) || {}).models || [] }) : 'Loading - call model_status until ready=true.') + '\n' + sync;
}

async function stopModel(args) {
  if (!await ensurePanel()) return `stop_model failed: BoDsAiPaNeL panel is offline on ${PANEL} (the desktop shortcut did not bring it up - check ${PANEL_LNK}).`;
  const target = args && (args.backend === 'basalt' || args.backend === 'strata')
    ? args.backend
    : await resolveBackend(args || {});
  try {
    const r = await stopEngine(target);
    const down = await waitDown(Date.now() + 20000);
    await clearDaemonLease();
    const tail = down && down.up
      ? ' WARNING: port 8080 still answers - another engine may be running.'
      : ' Port 8080 is closed; VRAM/RAM freed.';
    const detail = target === 'basalt'
      ? ` (taskkill rc=${r.taskkill_rc ?? '?'}, python killed=${(r.python_killed || []).length})`
      : '';
    return `${target} stopped${detail}.${tail}`;
  } catch (e) {
    return `stop_model failed: ${e.message}`;
  }
}

async function restartModel(args) {
  if (!await ensurePanel()) return `restart_model failed: BoDsAiPaNeL panel is offline on ${PANEL} (the desktop shortcut did not bring it up - check ${PANEL_LNK}).`;
  const target = await resolveBackend(args);
  if (target === 'strata') {
    const pick = await strataCandidate(args);
    if (pick.error) return `restart_model failed: ${pick.error}`;
  }
  const st = await panelStatus().catch(() => null);
  const current = st && st.up ? engineOfStatus(st) : null;
  if (current) {
    try { await stopEngine(current); } catch (e) { return `restart_model failed while stopping ${current}: ${e.message}`; }
    await waitDown(Date.now() + 30000);
  } else {
    // Nothing is serving; this just clears the target's autostart marker.
    try { await stopEngine(target); } catch {}
  }
  await clearDaemonLease();
  const started = await startModel({ ...args, backend: target });
  return `Restarting ${target}.\n${started}`;
}

async function health(timeout = 1500) {
  try { return await fetchJson(DAEMON + '/health', {}, timeout); } catch { return null; }
}

async function ensureDaemon() {
  if (await health()) return true;
  if (!daemonSpawnTried) {
    daemonSpawnTried = true;
    try {
      const child = spawn(process.execPath, [AGENTD_JS], {
        cwd: BASE,
        detached: true,
        windowsHide: true,
        stdio: 'ignore',
        env: { ...process.env }
      });
      child.unref();
      stderr(`[local-qwen-agents] spawned agentd pid=${child.pid}`);
    } catch (e) {
      stderr('[local-qwen-agents] agentd spawn failed:', e.message);
    }
  }
  const deadline = Date.now() + 10000;
  while (Date.now() < deadline) {
    if (await health(1200)) return true;
    await new Promise((r) => setTimeout(r, 400));
  }
  return false;
}

let configCache = { at: 0, value: null };

async function daemonConfig() {
  if (configCache.value && Date.now() - configCache.at < 3000) return configCache.value;
  try {
    const data = await fetchJson(DAEMON + '/config', {}, 8000);
    configCache = { at: Date.now(), value: data.config || data };
    return configCache.value;
  } catch {
    return { defaultWait: false, defaultVariant: 'high' };
  }
}

async function postJob(role, args, forcedWait) {
  if (!await ensureDaemon()) throw new Error('local agent daemon is offline and could not be started');
  const cfg = await daemonConfig();
  const wait = forcedWait === undefined ? (args.wait === undefined ? !!cfg.defaultWait : !!args.wait) : !!forcedWait;
  const body = {
    role,
    task: args.task,
    repo: args.repo || DEFAULT_REPO,
    wait,
    caller: CALLER
  };
  if (args.fresh !== undefined) body.fresh = !!args.fresh;
  if (args.variant !== undefined) body.variant = args.variant;
  if (args.test_cmd !== undefined) body.test_cmd = args.test_cmd;
  const timeout = wait ? PARALLEL_CAP_MS + 60000 : 30000;
  return await fetchJson(DAEMON + '/jobs', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body)
  }, timeout);
}

function jobLine(j) {
  const parts = [
    `job ${j.id} [${j.status}] role=${j.role} platform=${j.platform || j.caller || 'unknown'} elapsed=${j.elapsed_s ?? 0}s`,
    `variant=${j.variant}${j.engine_variant && j.engine_variant !== j.variant ? ` (engine ${j.engine_variant})` : ''} session=${j.session_id || '-'}`,
    `tokens in=${j.tokens?.input ?? 0} out=${j.tokens?.output ?? 0} reasoning=${j.tokens?.reasoning ?? 0} cache_read=${j.tokens?.cache_read ?? 0} fresh=${j.tokens?.fresh ?? 0}`,
    `saved=${j.tokens_saved ?? 0} tokens (tokens that would have gone to the caller platform) ~ $${Number(j.saved_usd || 0).toFixed(6)}`
  ];
  if (j.files && j.files.length) parts.push(`files (${j.files.length}): ${j.files.slice(0, 20).join(', ')}`);
  if (j.tests && j.tests.length) parts.push('tests: ' + j.tests.map((t) => `${t.ok ? 'PASS' : 'FAIL'} ${t.cmd}`).join('; '));
  if (j.error) parts.push(`error: ${j.error}`);
  if (j.summary) parts.push('summary:\n' + j.summary);
  return parts.join('\n');
}

function result(text, isError = false) {
  return { content: [{ type: 'text', text }], isError };
}

// ---- MCP observability -----------------------------------------------------
// Each stdio server posts connection and tool-call events to the panel. This is
// fire-and-forget and never blocks a tool call.
function eventText(value, max = 600) {
  let s;
  try { s = typeof value === 'string' ? value : JSON.stringify(value); } catch { s = String(value); }
  if (!s) return '';
  s = s.replace(/("?(?:api[_-]?key|token|secret|password)"?\s*[:=]\s*)"[^"]*"/gi, '$1"[redacted]"');
  return s.length > max ? s.slice(0, max - 1) + '…' : s;
}

function reportEvent(type, data = {}) {
  try {
    fetch(PANEL + '/api/mcp/event', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ type, caller: CALLER, pid: process.pid, ...data }),
      signal: AbortSignal.timeout(2500)
    }).catch(() => {});
  } catch {}
}

async function statusOf(jobId) {
  await ensureDaemon();
  return await fetchJson(DAEMON + '/jobs/' + encodeURIComponent(jobId), {}, 10000);
}

async function pollUntilDone(jobId, deadline) {
  while (Date.now() < deadline) {
    const data = await statusOf(jobId);
    const job = data.job || data;
    if (!job || ['done', 'error', 'cancelled'].includes(job.status)) return job;
    await new Promise((r) => setTimeout(r, 2500));
  }
  const data = await statusOf(jobId);
  return data.job || data;
}

const roleHint = 'Runs on local Basalt or Strata inference with OpenCode. The daemon starts the configured engine on demand and stops it when the queue drains (panel-configurable), so VRAM is free between jobs. No paid or cloud fallback. Async by default; poll agent_status. Summaries are concise and token savings are tracked per caller platform.';

const server = new McpServer(
  { name: 'local-qwen-agents', version: '1.0.0' },
  { instructions: 'Delegate repo work to local Qwen agents (Basalt or Strata, selected in the panel). Local inference only, no paid fallback. Jobs are async by default; use agent_status to poll and agent_cancel to stop. The daemon starts the configured engine on demand for a job and stops it after the queue drains, freeing VRAM/RAM. model_status reports both engines and ready=true when loaded; start_model/stop_model/restart_model control Basalt or Strata through the BoDsAiPaNeL panel (start returns while loading unless wait=true); open_basalt launches the BoDsAiPaNeL desktop shortcut. Summaries are concise and token savings are reported per caller platform.' }
);

// Report every tool call to the panel's MCP tab. Wrapping registerTool keeps
// the individual tool handlers free of logging code.
const registerToolRaw = server.registerTool.bind(server);
server.registerTool = (name, definition, handler) => registerToolRaw(name, definition, async (...callArgs) => {
  const t0 = Date.now();
  // The SDK omits the args parameter for tools that declare no inputSchema.
  const hasSchema = !!(definition && definition.inputSchema);
  const toolArgs = hasSchema ? callArgs[0] : undefined;
  try {
    const res = await handler(...callArgs);
    const text = ((res && res.content) || [])
      .filter((c) => c && c.type === 'text')
      .map((c) => c.text).join('\n');
    reportEvent('call', {
      tool: name,
      ok: !(res && res.isError),
      ms: Date.now() - t0,
      args: eventText(toolArgs || {}, 500),
      result: eventText(text, 1000)
    });
    return res;
  } catch (e) {
    reportEvent('call', {
      tool: name,
      ok: false,
      ms: Date.now() - t0,
      args: eventText(toolArgs || {}, 500),
      error: eventText(e && (e.message || e), 700)
    });
    throw e;
  }
});

const commonShape = {
  task: z.string().min(1).describe('Task to perform'),
  repo: z.string().optional().describe('Repository path (defaults to CLAUDE_PROJECT_DIR or the current directory)'),
  wait: z.boolean().optional().describe('Wait for completion. Defaults to the daemon default (false = async).'),
  fresh: z.boolean().optional().describe('Create a fresh persistent session instead of reusing the pooled one'),
  variant: z.enum(VARIANTS).optional().describe('Reasoning variant: high, xhigh, max, low, or off (max maps to engine xhigh)'),
  test_cmd: z.string().optional().describe('Verification command to run before finishing')
};

server.registerTool('delegate_research', {
  title: 'Delegate research to local Qwen',
  description: `Read-only research/investigation in a repository. ${roleHint}`,
  inputSchema: commonShape
}, async (args) => {
  try {
    const data = await postJob('research', args);
    const job = data.job || {};
    if (job.status === 'queued' || job.status === 'running') {
      return result(`${jobLine(job)}\n\nJob is async. Poll agent_status with job_id=${job.id}.`);
    }
    return result(jobLine(job), job.status === 'error');
  } catch (e) { return result(`delegate_research failed: ${e.message}`, true); }
});

server.registerTool('delegate_coding', {
  title: 'Delegate coding to local Qwen',
  description: `Implement code changes in a repository (exclusive per-repo lock). ${roleHint}`,
  inputSchema: commonShape
}, async (args) => {
  try {
    const data = await postJob('coding', args);
    const job = data.job || {};
    if (job.status === 'queued' || job.status === 'running') {
      return result(`${jobLine(job)}\n\nJob is async. Poll agent_status with job_id=${job.id}.`);
    }
    return result(jobLine(job), job.status === 'error');
  } catch (e) { return result(`delegate_coding failed: ${e.message}`, true); }
});

server.registerTool('delegate_debugging', {
  title: 'Delegate debugging to local Qwen',
  description: `Diagnose and fix a failure in a repository (shares the coding session pool, exclusive per-repo lock). ${roleHint}`,
  inputSchema: commonShape
}, async (args) => {
  try {
    const data = await postJob('debugging', args);
    const job = data.job || {};
    if (job.status === 'queued' || job.status === 'running') {
      return result(`${jobLine(job)}\n\nJob is async. Poll agent_status with job_id=${job.id}.`);
    }
    return result(jobLine(job), job.status === 'error');
  } catch (e) { return result(`delegate_debugging failed: ${e.message}`, true); }
});

server.registerTool('delegate_review', {
  title: 'Delegate review to local Qwen',
  description: `Read-only code review in a repository. ${roleHint}`,
  inputSchema: commonShape
}, async (args) => {
  try {
    const data = await postJob('review', args);
    const job = data.job || {};
    if (job.status === 'queued' || job.status === 'running') {
      return result(`${jobLine(job)}\n\nJob is async. Poll agent_status with job_id=${job.id}.`);
    }
    return result(jobLine(job), job.status === 'error');
  } catch (e) { return result(`delegate_review failed: ${e.message}`, true); }
});

server.registerTool('delegate_parallel', {
  title: 'Delegate independent tasks in parallel',
  description: `Submit up to 20 independent tasks and wait for all of them (20 minute cap). ${roleHint}`,
  inputSchema: {
    tasks: z.array(z.object({
      role: z.enum(ROLES).describe('coding, debugging, review, or research'),
      task: z.string().min(1),
      repo: z.string().optional(),
      variant: z.enum(VARIANTS).optional(),
      test_cmd: z.string().optional(),
      fresh: z.boolean().optional()
    })).min(1).max(20).describe('Independent tasks to run'),
    repo: z.string().optional().describe('Default repository for tasks that omit one'),
    variant: z.enum(VARIANTS).optional().describe('Default variant for tasks that omit one'),
    fresh: z.boolean().optional().describe('Use fresh sessions for all tasks')
  }
}, async (args) => {
  try {
    const submitted = [];
    for (const t of args.tasks) {
      const sub = {
        ...t,
        repo: t.repo || args.repo,
        variant: t.variant || args.variant,
        fresh: t.fresh !== undefined ? t.fresh : args.fresh
      };
      const data = await postJob(sub.role, sub, false);
      const job = data.job || {};
      submitted.push({ id: job.id, role: sub.role, ok: !!job.id });
    }
    const deadline = Date.now() + PARALLEL_CAP_MS;
    const finished = [];
    for (const s of submitted) {
      if (!s.ok) { finished.push({ id: null, status: 'error', error: 'submit failed' }); continue; }
      try {
        const job = await pollUntilDone(s.id, deadline);
        finished.push(job);
      } catch (e) {
        finished.push({ id: s.id, status: 'error', error: e.message });
      }
    }
    const text = finished.map((j) => jobLine(j)).join('\n\n---\n\n');
    const bad = finished.some((j) => j.status === 'error' || j.status === 'cancelled');
    return result(text, bad);
  } catch (e) { return result(`delegate_parallel failed: ${e.message}`, true); }
});

server.registerTool('agent_status', {
  title: 'Check local agent jobs',
  description: 'Read job status and concise summaries. Pass job_id for one job, or omit it for the latest jobs. Local inference only (Basalt default, Strata fallback); no paid fallback. Token savings are tracked per caller platform.',
  inputSchema: {
    job_id: z.string().optional().describe('Job id to inspect'),
    limit: z.number().int().min(1).max(50).optional().describe('Number of recent jobs when job_id is omitted')
  }
}, async (args) => {
  try {
    if (!await ensureDaemon()) return result('local agent daemon is offline and could not be started', true);
    if (args.job_id) {
      const data = await fetchJson(DAEMON + '/jobs/' + encodeURIComponent(args.job_id), {}, 10000);
      const job = data.job || data;
      return result(jobLine(job), job.status === 'error');
    }
    const limit = args.limit || 10;
    const data = await fetchJson(DAEMON + '/jobs?limit=' + limit, {}, 10000);
    const list = data.jobs || [];
    if (!list.length) return result('No local agent jobs yet. Use delegate_research, delegate_coding, delegate_debugging, or delegate_review.');
    const text = list.map((j) => {
      const head = `job ${j.id} [${j.status}] ${j.role} ${j.platform || 'unknown'} ${j.elapsed_s ?? 0}s saved=${j.tokens_saved ?? 0} ~ $${Number(j.saved_usd || 0).toFixed(6)}`;
      return j.error ? `${head}\nerror: ${j.error}` : (j.summary_head ? `${head}\n${j.summary_head}` : head);
    }).join('\n\n');
    return result(text);
  } catch (e) { return result(`agent_status failed: ${e.message}`, true); }
});

server.registerTool('agent_cancel', {
  title: 'Cancel local agent jobs',
  description: 'Cancel one job by id, or all queued/running jobs. Local inference only; cancellation releases queue and per-repo locks.',
  inputSchema: {
    job_id: z.string().optional().describe('Job id to cancel'),
    all: z.boolean().optional().describe('Cancel all queued and running jobs')
  }
}, async (args) => {
  try {
    if (!await ensureDaemon()) return result('local agent daemon is offline and could not be started', true);
    if (args.all) {
      const data = await fetchJson(DAEMON + '/jobs/cancel_all', { method: 'POST', headers: { 'content-type': 'application/json' }, body: '{}' }, 30000);
      return result(`Cancelled ${Array.isArray(data.cancelled) ? data.cancelled.length : 0} job(s).`);
    }
    if (!args.job_id) return result('Provide job_id or set all=true.', true);
    const data = await fetchJson(DAEMON + '/jobs/' + encodeURIComponent(args.job_id) + '/cancel', { method: 'POST', headers: { 'content-type': 'application/json' }, body: '{}' }, 30000);
    const job = data.job || data;
    return result(`Cancellation requested.\n${jobLine(job)}`, job.status === 'error');
  } catch (e) { return result(`agent_cancel failed: ${e.message}`, true); }
});

const backendShape = {
  backend: z.enum(['auto', 'basalt', 'strata']).optional()
    .describe('Engine to control: basalt, strata, or auto for the panel current backend')
};

const modelShape = {
  ...backendShape,
  pack: z.string().optional().describe('Basalt pack file name in G:\\qwen\\basalt\\models (defaults to the current pack)'),
  model: z.string().optional().describe('Strata model key or API id (default: the first installed Strata model)'),
  context: z.number().int().min(4096).max(1048576).optional().describe('Context window in tokens, e.g. 131072 or 262144'),
  vision: z.boolean().optional().describe('Load Basalt vision so the model can read images (Basalt only)'),
  wait: z.boolean().optional().describe('Wait for the engine to finish loading before returning (default false; up to 5 minutes)')
};

server.registerTool('model_status', {
  title: 'Local model status (Basalt and Strata)',
  description: 'Report both local engines through BoDsAiPaNeL: the panel backend, which engine is serving, down/loading/ready, model, context, vision (Basalt), installed Strata models, and Basalt packs. ready=true means the model finished loading. Read-only apart from waking the panel helper.'
}, async () => {
  try {
    if (!await ensurePanel()) return result(`model_status failed: BoDsAiPaNeL panel is offline on ${PANEL}`, true);
    const [st, packsData, modelsData, settings] = await Promise.all([
      panelStatus(),
      panelJson('/api/backend/packs', {}, 15000).catch(() => ({ packs: [] })),
      panelModels(15000).catch(() => ({ models: [] })),
      panelSettings(15000).catch(() => ({}))
    ]);
    return result(modelLine(st, packsData.packs || [], {
      backend: settings.backend,
      strata: modelsData.models || []
    }));
  } catch (e) { return result(`model_status failed: ${e.message}`, true); }
});

server.registerTool('start_model', {
  title: 'Start a local model (Basalt or Strata)',
  description: 'Start the selected local engine through the BoDsAiPaNeL panel. auto uses the panel backend; basalt takes pack/context/vision; strata takes model/context. Returns while loading by default; pass wait=true to block until ready (up to 5 minutes). Also points the local agent daemon at the started model. Switches engines automatically if the other one is running.',
  inputSchema: modelShape
}, async (args) => {
  const text = await startModel(args);
  return result(text, /failed/i.test(text));
});

server.registerTool('stop_model', {
  title: 'Stop a local model (Basalt or Strata)',
  description: 'Stop the selected local engine through the BoDsAiPaNeL panel, freeing VRAM and RAM. auto stops whichever engine is serving. Also clears any on-demand lease in the agent daemon so it will not be restarted.',
  inputSchema: backendShape
}, async (args) => {
  const text = await stopModel(args);
  return result(text, /failed/i.test(text));
});

server.registerTool('restart_model', {
  title: 'Restart a local model (Basalt or Strata)',
  description: 'Stop the serving engine and start the selected one (auto = panel backend) with the requested pack/model/context/vision through the BoDsAiPaNeL panel. Local only.',
  inputSchema: modelShape
}, async (args) => {
  const text = await restartModel(args);
  return result(text, /failed/i.test(text));
});

server.registerTool('open_basalt', {
  title: 'Open BoDsAiPaNeL (Basalt + Strata control)',
  description: 'Open the BoDsAiPaNeL panel by launching C:\\Users\\bodwo\\Desktop\\BoDsAiPaNeL.lnk. The shortcut starts the hidden panel helper if needed and opens http://127.0.0.1:8099/ (model controls for Basalt and Strata, Monitor, Chat). It does not start a model itself.'
}, async () => {
  try {
    if (!launchPanel()) return result(`open_basalt failed: shortcut not found at ${PANEL_LNK}`, true);
    return result(`Opening BoDsAiPaNeL via ${PANEL_LNK} (http://127.0.0.1:8099/). Use start_model to load Basalt or Strata.`);
  } catch (e) { return result(`open_basalt failed: ${e.message}`, true); }
});

const transport = new StdioServerTransport();
await server.connect(transport);
reportEvent('connect', { version: '1.0.0', transport: 'stdio' });
const heartbeat = setInterval(() => reportEvent('heartbeat', { uptime_s: Math.round(process.uptime()) }), 30000);
if (heartbeat.unref) heartbeat.unref();
stderr(`[local-qwen-agents] MCP stdio server ready caller=${CALLER} daemon=${DAEMON}`);
