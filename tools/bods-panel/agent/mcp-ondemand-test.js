import path from 'node:path';
import process from 'node:process';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';

const BASE = path.dirname(fileURLToPath(import.meta.url));
const transport = new StdioClientTransport({
  command: process.execPath,
  args: [path.join(BASE, 'server.js')],
  env: { ...process.env, LOCAL_AGENTS_CALLER: 'ondemandtest' },
  stderr: 'inherit'
});
const client = new Client({ name: 'local-qwen-ondemand', version: '1.0.0' });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function health() {
  const r = await fetch('http://127.0.0.1:8097/health', { signal: AbortSignal.timeout(5000) });
  return await r.json();
}

async function gpu() {
  try {
    return execFileSync('nvidia-smi', ['--query-gpu=memory.used,memory.total', '--format=csv,noheader'], { encoding: 'utf8' }).trim();
  } catch { return 'nvidia-smi unavailable'; }
}

try {
  await client.connect(transport);
  console.log('before:', JSON.stringify((await health()).lifecycle), 'gpu:', await gpu());
  const res = await client.callTool({
    name: 'delegate_coding',
    arguments: {
      task: 'Reply with exactly OK and nothing else. Do not edit, create, or delete any files.',
      repo: 'G:\\qwen',
      wait: true,
      fresh: true,
      variant: 'low'
    }
  }, undefined, { timeout: 25 * 60 * 1000 });
  console.log('delegate isError:', !!res.isError);
  console.log((res.content || []).filter((c) => c.type === 'text').map((c) => c.text).join('\n'));
  console.log('after job:', JSON.stringify((await health()).lifecycle), 'gpu:', await gpu());
  await sleep(40000);
  const h = await health();
  console.log('after idle:', JSON.stringify(h.lifecycle), 'model ready:', h.strata.ready, 'gpu:', await gpu());
} finally {
  try { await client.close(); } catch {}
}
process.exit(0);
