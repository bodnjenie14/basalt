#!/usr/bin/env python3
"""Small control tool for the BoDsAiPaNeL MCP stack.

The panel owns the engines; agentd owns the queue, OpenCode worker and token
accounting. This script only boots/observes both, so it is safe to run at login
with pythonw (no console, no model is started).

    python mcpctl.py boot          # login: ensure panel is up, start daemon
    python mcpctl.py status        # panel, daemon, model, lifecycle, queue
    python mcpctl.py events [n]    # recent MCP connections/tool calls
    python mcpctl.py logs [n]      # daemon + OpenCode tail
    python mcpctl.py open          # launch the desktop shortcut
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

PANEL = os.environ.get("BODS_PANEL", "http://127.0.0.1:8099").rstrip("/")
DAEMON = os.environ.get("LOCAL_AGENTS_DAEMON", "http://127.0.0.1:8097").rstrip("/")
PANEL_LNK = os.environ.get("BODS_PANEL_LNK", r"C:\Users\bodwo\Desktop\BoDsAiPaNeL.lnk")
START_AGENTD = os.environ.get("BODS_AGENTD_BAT", r"G:\qwen\mcp\start-agentd.bat")
BOOT_LOG = os.environ.get("BODS_MCP_BOOT_LOG", r"G:\qwen\logs\mcp-boot.log")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _json(url, timeout=6, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET")
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        return json.loads(raw.decode("utf-8", "replace")) if raw else {}
    except Exception:
        return None


def panel_up():
    return bool((_json(PANEL + "/api/ping", 2) or {}).get("ok"))


def daemon_health(timeout=3):
    return _json(DAEMON + "/health", timeout)


def _spawn(argv):
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)


def start_daemon():
    if not os.path.isfile(START_AGENTD):
        return None
    _spawn(["cmd", "/c", START_AGENTD])
    for _ in range(50):
        h = daemon_health()
        if h and h.get("ok"):
            return h
        time.sleep(0.5)
    return None


def boot():
    lines = ["%s boot" % time.strftime("%Y-%m-%d %H:%M:%S")]
    for _ in range(40):
        if panel_up():
            break
        time.sleep(0.5)
    lines.append("panel=%s" % ("up" if panel_up() else "down"))
    h = daemon_health()
    if not (h and h.get("ok")):
        h = start_daemon()
    if h and h.get("ok"):
        d = h.get("daemon") or {}
        lines.append("daemon=up pid=%s port=%s" % (d.get("pid"), d.get("port")))
    else:
        lines.append("daemon=down")
    try:
        os.makedirs(os.path.dirname(BOOT_LOG), exist_ok=True)
        with open(BOOT_LOG, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass
    return 0 if (panel_up() and h and h.get("ok")) else 1


def status():
    st = _json(PANEL + "/api/backend/status", 10) or {}
    h = daemon_health() or {}
    health = st.get("health") or {}
    s = h.get("strata") or {}
    oc = h.get("opencode") or {}
    q = h.get("queue") or {}
    lc = h.get("lifecycle") or {}
    d = h.get("daemon") or {}
    state = "down"
    if st.get("up"):
        state = "ready" if health.get("loaded") and not health.get("loading") else (
            "loading" if health.get("loading") else "up")
    print("panel    : %s %s" % ("up" if panel_up() else "down", PANEL))
    print("backend  : %s (%s)" % (st.get("backend", "?"), state))
    print("model    : %s" % (health.get("model") or s.get("model") or "none"))
    print("daemon   : %s%s" % (
        "up pid %s port %s" % (d.get("pid"), d.get("port")) if h.get("ok") else "down",
        "" if not h.get("ok") else " - %sm up" % int((d.get("uptime_s") or 0) // 60)))
    print("opencode : %s" % ("up :%s" % oc.get("port") if oc.get("up") else "down"))
    print("queue    : %s running / %s queued" % (q.get("running", 0), q.get("queued", 0)))
    print("lifecycle: auto=%s backend=%s lease=%s%s" % (
        "on" if lc.get("auto") else "off", lc.get("backend") or "?",
        "yes" if lc.get("leased") else "no",
        "" if lc.get("idle_stop_in_s") is None else " stop in %ss" % lc.get("idle_stop_in_s")))
    print("mcp log  : %s" % (_json(PANEL + "/api/mcp/events?limit=1", 5) or {}).get("event_log", "?"))


def events(n=20):
    d = _json(PANEL + "/api/mcp/events?limit=%d" % n, 8) or {}
    conns = d.get("connections") or []
    calls = [e for e in (d.get("events") or []) if e.get("type") == "call"]
    print("connections: %s (%s active)" % (len(conns), sum(1 for c in conns if c.get("active"))))
    for c in conns[:8]:
        print("  %-12s pid=%-6s %-6s calls=%-4s errors=%-3s last=%s" % (
            c.get("caller"), c.get("pid"), "active" if c.get("active") else "idle",
            c.get("calls", 0), c.get("errors", 0), c.get("last_tool") or "-"))
    print("recent calls:")
    for e in calls[:n]:
        detail = (e.get("error") or e.get("result") or e.get("args") or "").replace("\n", " ")[:150]
        print("  %s %-12s %-18s %6sms %-6s %s" % (
            time.strftime("%H:%M:%S", time.localtime(e.get("ts") or 0)),
            e.get("caller"), e.get("tool"), e.get("ms", 0),
            "ok" if e.get("ok") else "error", detail))


def logs(n=80):
    d = _json(PANEL + "/api/mcp/output?tail=%d" % n, 10) or {}
    print(d.get("logs") or "(no output)")


def open_panel():
    if os.path.isfile(PANEL_LNK):
        os.startfile(PANEL_LNK)
        print("opening %s" % PANEL_LNK)
    else:
        webbrowser.open(PANEL + "/")
        print("opening %s/" % PANEL)


def main():
    cmd = (sys.argv[1] if len(sys.argv) > 1 else "status").lower()
    arg = sys.argv[2] if len(sys.argv) > 2 else ""
    n = int(arg) if arg.isdigit() else 20
    if cmd == "boot":
        return boot()
    if cmd == "status":
        status()
        return 0
    if cmd == "events":
        events(n)
        return 0
    if cmd == "logs":
        logs(n)
        return 0
    if cmd == "open":
        open_panel()
        return 0
    print(__doc__.strip())
    return 2


if __name__ == "__main__":
    sys.exit(main())
