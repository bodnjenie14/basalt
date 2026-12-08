'use strict';

const REMINDER = [
  'Delegate routine repo work to local Qwen via the local-qwen-agents MCP first:',
  'research -> delegate_research, coding -> delegate_coding, debugging -> delegate_debugging,',
  'review -> delegate_review. For independent tasks use delegate_parallel. Delegation is async:',
  'poll agent_status and read the concise summaries; redo only wrong local results.',
  'Local inference only (Basalt NVFP4 Qwen4 default, Strata fallback); never use a paid fallback.',
  'Delegated jobs start the model on demand and free it after the queue is idle (30 s), so do not',
  'ask the user to start it: if the model is offline, call start_model (or retry). model_status,',
  'start_model, stop_model, restart_model and open_basalt are MCP tools. For a long coding',
  'sequence, call start_model with wait=true and stop_model when handing back.',
  'Keep architecture, security, ambiguous decisions, and final verification with Claude.'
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
