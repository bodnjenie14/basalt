import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';

const BASE = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(BASE, 'server.js');
const EXPECTED = [
  'delegate_research',
  'delegate_coding',
  'delegate_debugging',
  'delegate_review',
  'delegate_parallel',
  'agent_status',
  'agent_cancel',
  'model_status',
  'start_model',
  'stop_model',
  'restart_model',
  'open_basalt'
];

const transport = new StdioClientTransport({
  command: process.execPath,
  args: [SERVER],
  env: { ...process.env, LOCAL_AGENTS_CALLER: 'selftest' },
  stderr: 'inherit'
});
const client = new Client({ name: 'local-qwen-selftest', version: '1.0.0' });

let exitCode = 0;
try {
  await client.connect(transport);
  const listed = await client.listTools();
  const names = (listed.tools || []).map((t) => t.name).sort();
  console.log('tools:', names.join(', '));
  const missing = EXPECTED.filter((n) => !names.includes(n));
  if (names.length !== 12 || missing.length) {
    console.error(`selftest FAILED: expected 12 tools, got ${names.length}${missing.length ? ', missing ' + missing.join(',') : ''}`);
    exitCode = 1;
  } else {
    console.log('selftest tools OK (12)');
  }
  const status = await client.callTool({ name: 'agent_status', arguments: { limit: 1 } });
  const text = (status.content || []).filter((c) => c.type === 'text').map((c) => c.text).join('\n');
  console.log('agent_status:', text.slice(0, 800));
  if (status.isError && /offline|could not be started/i.test(text)) {
    console.error('selftest FAILED: daemon unreachable');
    exitCode = 1;
  }
} catch (e) {
  console.error('selftest ERROR:', e && (e.stack || e.message) || e);
  exitCode = 1;
} finally {
  try { await client.close(); } catch {}
}
process.exit(exitCode);
