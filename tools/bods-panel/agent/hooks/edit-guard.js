'use strict';

const fs = require('fs');
const path = require('path');

const CONFIG_PATH = path.resolve(__dirname, '..', 'config.json');
const MESSAGE = 'Delegation enforced: use mcp__local-qwen-agents__delegate_coding / delegate_debugging for file edits (disable in BoDsAiPaNeL Agents page).';

function isEnforced() {
  try {
    if (!fs.existsSync(CONFIG_PATH)) return false;
    const config = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf8'));
    return Boolean(config && config.enforceEdits === true);
  } catch (e) {
    return false;
  }
}

function main() {
  let input = '';
  process.stdin.setEncoding('utf8');
  process.stdin.on('data', (chunk) => { input += chunk; });
  process.stdin.on('error', () => {});
  process.stdin.on('end', () => {
    try {
      JSON.parse(input || '{}');
    } catch (e) {
      // malformed hook input is not a reason to block
    }
    if (isEnforced()) {
      process.stderr.write(MESSAGE + '\n');
      process.exitCode = 2;
      return;
    }
    process.exitCode = 0;
  });
}

main();
