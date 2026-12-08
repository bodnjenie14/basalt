# BoDsAiPaNeL for Basalt

A local web control panel + multi-agent MCP bridge built on top of
[Basalt](https://github.com/jesdga95/basalt) for Windows on Blackwell (RTX 50 series).

## What is here

| Path | What it is |
|---|---|
| `panel/server.py` | BoDsAiPaNeL: stdlib HTTP panel on `127.0.0.1:8099` (Models, Chat, Monitor, Agents, MCP, Get more, Settings, GLM Cloud) |
| `agent/` | Local MCP bridge: `agentd.js` (persistent OpenCode worker, queue, per-repo locks, token accounting, on-demand model lifecycle), `server.js` (MCP stdio, 12 tools), `mcpctl.py` (small boot/status CLI), hooks, self-tests |
| `basalt/` | Example Basalt config and start/stop scripts |
| `assets/` | Panel icon (SVG/ICO) |

The panel drives Basalt as the default inference backend and keeps Strata as a
fallback backend. Chat, OpenCode and the MCP agents all talk to Basalt through
`http://127.0.0.1:8080/v1`.

## Requirements

- Windows 10/11 x64, NVIDIA Blackwell (`sm_120`), CUDA 13 driver
- [Basalt](https://github.com/jesdga95/basalt/releases) extracted (e.g. `G:\qwen\basalt\app\basalt-v0.7.1-windows-x64`)
- A `.basalt` pack (e.g. `Qwen4-35B-A3B-Uncensored-NVFP4.basalt`) in `G:\qwen\basalt\models`
- Python 3.12+ with Basalt's `requirements.txt`
- Node 20+ for the agent bridge

## Run

```bat
:: panel (no console: pythonw)
start "" /b "C:\Users\%USERNAME%\AppData\Local\Strata\terminal\current\python\pythonw.exe" G:\qwen\panel\server.py
:: open http://127.0.0.1:8099/
```

Start/stop the model from the panel's **Models** page (`Start model`,
`Stop model`, `Restart with pack`), or use `basalt/start-basalt.bat`. The
desktop shortcut (`BoDsAiPaNeL.lnk`) is the single entry point: it starts the
hidden helper if needed and opens the panel.

The agent bridge starts at login with the panel: `panel/start-helper.bat` runs
`agent/mcpctl.py boot`, which waits for the panel and starts `agentd.js` if it
is not already up (log: `G:\qwen\logs\mcp-boot.log`). It can also be started
from the **MCP** or **Agents** page. It listens on `127.0.0.1:8097` and launches
a persistent `opencode serve` worker; register it in Claude Code / Codex /
Antigravity from the Agents page.

## On-demand model lifecycle

With `autoModelLifecycle` on (Agents -> Config, default on), the daemon starts
the configured engine (Basalt or Strata) when the first delegated job arrives,
waits until it is ready, and stops it once the job queue has been empty for
`modelIdleStopMs` (default 30 s). The panel's Models page shows the engine
state, and the MCP tab shows the lease and the countdown. This keeps VRAM/RAM
free between coding sessions.

## MCP tab

The panel's **MCP** tab is the protocol-level view:

- active/idle stdio clients (caller, pid, calls, errors, last tool)
- recent tool calls with duration, status, truncated args/result
- daemon/OpenCode/model lifecycle and queue
- live daemon + OpenCode output

Events are kept in memory and appended to `G:\qwen\logs\mcp-events.jsonl`
(rotated at 5 MB). Every MCP stdio server posts connect/call/heartbeat events;
the daemon is shared by all clients. Antigravity caches one JSON per tool under
`~/.gemini/antigravity/mcp/local-qwen-agents`; after adding tools run
`node agent\refresh-antigravity-tools.js` to refresh it.

## Small CLI

`agent/mcpctl.py` is the terminal-side helper (stdlib only, safe under pythonw):

```bat
python G:\qwen\mcp\mcpctl.py boot          :: login: panel + daemon, no model
python G:\qwen\mcp\mcpctl.py status        :: panel, engine, model, lifecycle, queue
python G:\qwen\mcp\mcpctl.py events 20     :: connections + recent tool calls
python G:\qwen\mcp\mcpctl.py logs 80       :: daemon + OpenCode tail
python G:\qwen\mcp\mcpctl.py open          :: launch BoDsAiPaNeL.lnk
```

The MCP protocol adapter itself stays a stdio server launched by each client
(Claude/Codex/Antigravity); `mcpctl.py` boots and observes the always-on stack.

## MCP tools

Delegation: `delegate_research`, `delegate_coding`, `delegate_debugging`,
`delegate_review`, `delegate_parallel`, `agent_status`, `agent_cancel`.

Model lifecycle: `model_status`, `start_model`, `stop_model`, `restart_model`
(Basalt or Strata, `backend=auto|basalt|strata`), `open_basalt` (launches the
BoDsAiPaNeL shortcut).

Local inference only (Basalt, or Strata in fallback); there is no paid fallback.
Token usage is attributed to the calling platform and the panel shows the
tokens and estimated cost saved.

## Notes

- Paths in the scripts assume `G:\qwen\...`; adjust for your install.
- Basalt is MIT. The packs carry their models' licenses (Qwen4: Apache-2.0).
