"""Exercise the packaged executable in an isolated data directory, without an installed Python on PATH.

Usage: .venv\Scripts\python.exe packaging/smoke.py dist/MailAgentHub/MailAgentWorker.exe
"""
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request


def main():
    executable = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="mailagent-package-") as temp:
        env = {k: v for k, v in os.environ.items() if not k.startswith("MAILAGENT_")}
        env.update(MAILAGENT_DATA_DIR=temp, PATH=os.environ["SystemRoot"] + "\\System32", PYTHONUTF8="1")
        proc = subprocess.Popen([str(executable), "--no-window", "--stdin-control"],
                                cwd=temp, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        lines = []
        ready = queue.Queue()

        def read():
            for line in proc.stdout:
                lines.append(line)
                match = re.search(r"MAILAGENT_READY (http://127\.0\.0\.1:\d+/)", line)
                if match:
                    ready.put(match[1])
        threading.Thread(target=read, daemon=True).start()
        try:
            try:
                url = ready.get(timeout=90)
            except queue.Empty:
                raise AssertionError("Packaged backend failed: " + "".join(lines))
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

            def request(path, body=None):
                req = urllib.request.Request(url + path, data=None if body is None else json.dumps(body).encode(),
                                             headers={"Content-Type": "application/json"})
                with opener.open(req, timeout=60) as response:
                    raw = response.read()
                    return json.loads(raw) if "application/json" in response.headers.get("Content-Type", "") else raw
            assert b'id="root"' in request("")
            request("api/health")
            deadline = time.monotonic() + 60
            while True:
                servers = request("api/mcp/servers")["items"]
                enabled = [s for s in servers if s["enabled"]]
                if len(enabled) == 3 and all(s["state"] == "connected" for s in enabled):
                    break
                if time.monotonic() > deadline:
                    raise AssertionError(servers)
                time.sleep(.5)
            imported = request("api/demo/import", {})
            print("Demo import:", imported)
            mails = request("api/emails")
            assert mails["total"] == 20, mails
            print("PASS: packaged homepage, health, three MCP servers, 20 demo messages; no Python on PATH")
        finally:
            if proc.poll() is None:
                proc.stdin.write("quit\n")
                proc.stdin.flush()
                try:
                    proc.wait(timeout=40)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)
                    raise AssertionError("Packaged backend did not exit cleanly")
            if proc.returncode:
                raise AssertionError("".join(lines))
        print("PASS: graceful shutdown")
        if "--window" in sys.argv:
            window = subprocess.Popen([str(executable.with_name("MailAgentHub.exe")), "--smoke-seconds", "10"], cwd=temp, env=env)
            try:
                assert window.wait(timeout=60) == 0
            finally:
                if window.poll() is None:
                    window.kill()
                    window.wait(timeout=10)
            log = (Path(temp) / "logs/desktop.log").read_text(encoding="utf-8")
            assert "|1|true" in log, log
            print("PASS: native WebView2 window rendered application DOM and closed")


if __name__ == "__main__":
    main()
