import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';

const BASE = path.dirname(fileURLToPath(import.meta.url));
const DIR = process.env.ANTIGRAVITY_MCP_DIR || 'C:\\Users\\bodwo\\.gemini\\antigravity\\mcp\\local-qwen-agents';

const transport = new StdioClientTransport({
  command: process.execPath,
  args: [path.join(BASE, 'server.js')],
  env: { ...process.env, LOCAL_AGENTS_CALLER: 'antigravity' },
  stderr: 'inherit'
});
const client = new Client({ name: 'local-qwen-toolcache', version: '1.0.0' });
try {
  await client.connect(transport);
  const listed = await client.listTools();
  const tools = listed.tools || [];
  fs.mkdirSync(DIR, { recursive: true });
  const keep = new Set();
  for (const t of tools) {
    const file = path.join(DIR, t.name + '.json');
    keep.add(path.basename(file));
    fs.writeFileSync(file, JSON.stringify({
      name: t.name,
      description: t.description || '',
      parameters: t.inputSchema || { type: 'object', properties: {} }
    }) + '\n');
  }
  for (const f of fs.readdirSync(DIR)) {
    if (f.endsWith('.json') && !keep.has(f)) fs.unlinkSync(path.join(DIR, f));
  }
  console.log(`wrote ${tools.length} tool files to ${DIR}`);
  console.log(tools.map((t) => t.name).sort().join(', '));
} finally {
  try { await client.close(); } catch {}
}
