import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';

const BASE = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(BASE, 'server.js');
const TIMEOUT = 10 * 60 * 1000;

const transport = new StdioClientTransport({
  command: process.execPath,
  args: [SERVER],
  env: { ...process.env, LOCAL_AGENTS_CALLER: 'modeltest' },
  stderr: 'inherit'
});
const client = new Client({ name: 'local-qwen-modeltest', version: '1.0.0' });

function textOf(res) {
  return (res.content || []).filter((c) => c.type === 'text').map((c) => c.text).join('\n');
}

async function call(name, args = {}) {
  const t0 = Date.now();
  const res = await client.callTool({ name, arguments: args }, undefined, { timeout: TIMEOUT });
  const ms = Date.now() - t0;
  console.log(`\n--- ${name} (${(ms / 1000).toFixed(1)}s, isError=${!!res.isError}) ---`);
  console.log(textOf(res));
  return res;
}

let exitCode = 0;
try {
  await client.connect(transport);
  await call('model_status');
  await call('stop_model');
  await call('model_status');
  const started = await call('start_model', { wait: true });
  if (started.isError) exitCode = 1;
  await call('model_status');
  await call('open_basalt');
} catch (e) {
  console.error('modeltest ERROR:', e && (e.stack || e.message) || e);
  exitCode = 1;
} finally {
  try { await client.close(); } catch {}
}
process.exit(exitCode);
