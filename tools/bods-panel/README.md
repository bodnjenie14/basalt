# BoDsAiPaNeL for Basalt

A local web control panel + multi-agent MCP bridge built on top of
[Basalt](https://github.com/jesdga95/basalt) for Windows on Blackwell (RTX 50 series).

## What is here

| Path | What it is |
|---|---|
| `panel/server.py` | BoDsAiPaNeL: stdlib HTTP panel on `127.0.0.1:8099` (Models, Chat, Monitor, Agents, Get more, Settings, GLM Cloud) |
| `agent/` | Local MCP bridge: `agentd.js` (persistent OpenCode worker, queue, per-repo locks, token accounting), `server.js` (MCP stdio, 7 tools), hooks, self-test |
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
`Stop model`, `Restart with pack`), or use `basalt/start-basalt.bat`.

The agent bridge starts on demand from the Agents page, or with
`agent/start-agentd.bat`. It listens on `127.0.0.1:8097` and launches a
persistent `opencode serve` worker; register it in Claude Code / Codex /
Antigravity from the Agents page.

## MCP tools

`delegate_research`, `delegate_coding`, `delegate_debugging`, `delegate_review`,
`delegate_parallel`, `agent_status`, `agent_cancel`.

Local inference only (Basalt, or Strata in fallback); there is no paid fallback.
Token usage is attributed to the calling platform and the panel shows the
tokens and estimated cost saved.

## Notes

- Paths in the scripts assume `G:\qwen\...`; adjust for your install.
- Basalt is MIT. The packs carry their models' licenses (Qwen4: Apache-2.0).
