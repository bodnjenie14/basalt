import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { z } from 'zod';

const BASE = path.dirname(fileURLToPath(import.meta.url));
const AGENTD_JS = path.join(BASE, 'agentd.js');
const DAEMON = process.env.LOCAL_AGENTS_DAEMON || 'http://127.0.0.1:8097';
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

const roleHint = 'Runs on local Strata inference only (strata/qwen4-35b-a3b-q8_0) with OpenCode. No paid or cloud fallback. Async by default; poll agent_status. Summaries are kept concise and token savings are tracked per caller platform.';

const server = new McpServer(
  { name: 'local-qwen-agents', version: '1.0.0' },
  { instructions: 'Delegate repo work to local Qwen (Strata) agents. Local inference only, no paid fallback. Jobs are async by default; use agent_status to poll and agent_cancel to stop. Summaries are concise and token savings are reported per caller platform.' }
);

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
  description: 'Read job status and concise summaries. Pass job_id for one job, or omit it for the latest jobs. Local Strata inference only; no paid fallback. Token savings are tracked per caller platform.',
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

const transport = new StdioServerTransport();
await server.connect(transport);
stderr(`[local-qwen-agents] MCP stdio server ready caller=${CALLER} daemon=${DAEMON}`);
