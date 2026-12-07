'use strict';

const REMINDER = [
  'Delegate routine repo work to local Qwen (Strata) via the local-qwen-agents MCP first:',
  'research -> delegate_research, coding -> delegate_coding, debugging -> delegate_debugging,',
  'review -> delegate_review. For independent tasks use delegate_parallel. Delegation is async:',
  'poll agent_status and read the concise summaries; redo only wrong local results.',
  'Keep architecture, security, ambiguous decisions, and final verification with Claude.',
  'Local inference only; never use a paid fallback. If the local model is offline, tell the user',
  'to start it in BoDsAiPaNeL.'
].join(' ');

function main() {
  let input = '';
  process.stdin.setEncoding('utf8');
  process.stdin.on('data', (chunk) => { input += chunk; });
  process.stdin.on('error', () => {});
  process.stdin.on('end', () => {
    try {
      JSON.parse(input || '{}');
    } catch (e) {
      // never block on malformed input
    }
    process.stdout.write(JSON.stringify({
      hookSpecificOutput: {
        hookEventName: 'UserPromptSubmit',
        additionalContext: REMINDER
      }
    }) + '\n');
    process.exitCode = 0;
  });
}

main();
