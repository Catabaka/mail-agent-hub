"""桌面端封装：空闲端口、托管前端、优雅关闭、强杀后无残留子进程（含 MCP stdio 子进程）。

进程相关的用例会真的拉起 ``python -m desktop.app --no-window``（不弹窗口）与默认的 3 个 MCP Server。
"""

from __future__ import annotations

import csv
import io
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
READY = re.compile(r"MAILAGENT_READY (http://127\.0\.0\.1:(\d+)/) pid=(\d+) job=(\d)")

windows_only = pytest.mark.skipif(os.name != "nt", reason="桌面端只支持 Windows")


# ---------------------------------------------------------------------------
# 进程工具
# ---------------------------------------------------------------------------


def process_table() -> dict[int, int]:
    """pid → 父 pid（一次 CIM 查询拿到整棵进程树）。"""
    script = "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId | ConvertTo-Csv -NoTypeInformation"
    out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=90).stdout
    return {int(row["ProcessId"]): int(row["ParentProcessId"]) for row in csv.DictReader(io.StringIO(out))}


def descendants(pid: int, table: dict[int, int]) -> set[int]:
    found: set[int] = set()
    frontier = {pid}
    while frontier:
        children = {child for child, parent in table.items() if parent in frontier and child not in found and child != pid}
        found |= children
        frontier = children
    return found


def wait_gone(pids: set[int], timeout: float = 20.0) -> set[int]:
    """等这些进程全部退出，返回仍然存活的（空集 = 全部已退出）。"""
    deadline = time.monotonic() + timeout
    alive = set(pids)
    while alive and time.monotonic() < deadline:
        alive &= set(process_table())
        if alive:
            time.sleep(0.5)
    return alive


class App:
    def __init__(self, proc: subprocess.Popen, url: str, port: int, pid: int, job: bool, lines: list[str]):
        self.proc, self.url, self.port, self.pid, self.job, self.lines = proc, url, port, pid, job, lines
        self.http = httpx.Client(base_url=url, trust_env=False, timeout=30)

    def wait_mcp_settled(self, timeout: float = 60.0) -> list[dict]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            items = self.http.get("/api/mcp/servers").json()["items"]
            if any(i["state"] == "connected" for i in items) and not any(i["state"] == "connecting" for i in items):
                return items
            time.sleep(0.5)
        raise AssertionError(f"MCP Server 没有在 {timeout:.0f} 秒内稳定：{self.http.get('/api/mcp/servers').text}")


@pytest.fixture
def start_app(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<!doctype html><title>MailAgent Hub</title><div id="root"></div><script src="/assets/app.js"></script>', encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('ok')", encoding="utf-8")
    started: list[App] = []

    def start() -> App:
        env = {k: v for k, v in os.environ.items() if not k.startswith("MAILAGENT_LLM_")}
        env.update(
            MAILAGENT_DATA_DIR=str(tmp_path / "data"),
            MAILAGENT_FRONTEND_DIST=str(dist),
            PYTHONUTF8="1",
            NO_PROXY="127.0.0.1,localhost",
        )
        env.pop("MAILAGENT_API_PORT", None)
        proc = subprocess.Popen(
            [sys.executable, "-m", "desktop.app", "--no-window", "--stdin-control"],
            cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
        )
        lines: list[str] = []
        ready: queue.Queue[re.Match] = queue.Queue()

        def pump() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                lines.append(line.rstrip())
                match = READY.search(line)
                if match:
                    ready.put(match)

        threading.Thread(target=pump, daemon=True).start()
        try:
            match = ready.get(timeout=90)
        except queue.Empty:
            proc.kill()
            raise AssertionError("桌面后端没有就绪：\n" + "\n".join(lines))
        app = App(proc, match.group(1), int(match.group(2)), int(match.group(3)), match.group(4) == "1", lines)
        started.append(app)
        return app

    yield start
    for app in started:
        app.http.close()
        if app.proc.poll() is None:
            app.proc.kill()
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(app.pid)], capture_output=True)  # 兜底：别让失败的用例留下进程


# ---------------------------------------------------------------------------
# 用例
# ---------------------------------------------------------------------------


@windows_only
def test_backend_serves_frontend_and_apis_then_exits_cleanly(start_app, tmp_path):
    app = start_app()
    assert 1024 < app.port < 65536 and app.url == f"http://127.0.0.1:{app.port}/"

    index = app.http.get("/")
    assert index.status_code == 200 and "text/html" in index.headers["content-type"] and "MailAgent Hub" in index.text
    assert app.http.get("/assets/app.js").status_code == 200
    spa = app.http.get("/some/client/route")
    assert spa.status_code == 200 and "text/html" in spa.headers["content-type"]  # 单页应用回落

    health = app.http.get("/api/health")
    assert health.status_code == 200 and health.json()["status"] == "ok"
    missing = app.http.get("/api/definitely-missing")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "NOT_FOUND"  # /api 永远不回落成 HTML
    assert app.http.get("/api/emails").status_code == 200
    assert app.http.get("/api/accounts").status_code == 200
    assert app.http.get("/api/health", headers={"Origin": "http://evil.example"}).status_code == 403
    assert app.http.get("/api/health", headers={"Origin": f"http://127.0.0.1:{app.port}"}).status_code == 200  # 同源页面发起的请求

    servers = app.wait_mcp_settled()
    assert {s["name"] for s in servers if s["state"] == "connected"} >= {"mail_tools", "calendar_ics", "file_archiver"}
    children = descendants(app.pid, process_table())
    assert children, "应能看到 MCP 子进程"

    assert app.proc.stdin is not None
    app.proc.stdin.close()  # 宿主关闭 → 优雅退出
    assert app.proc.wait(timeout=60) == 0
    assert wait_gone({app.pid} | children) == set(), "优雅退出后不应有残留进程（含 MCP 子进程）"
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", app.port), timeout=2)
    log = (tmp_path / "data" / "logs" / "desktop.log").read_text(encoding="utf-8")
    assert "后端已就绪" in log and "后端已停止" in log


@windows_only
def test_hard_kill_leaves_no_mcp_children(start_app):
    app = start_app()
    if not app.job:
        pytest.skip("当前环境不允许创建作业对象")
    app.wait_mcp_settled()
    children = descendants(app.pid, process_table())
    assert children

    subprocess.run(["taskkill", "/F", "/PID", str(app.pid)], capture_output=True, check=True)  # 只杀主进程，模拟崩溃
    survivors = wait_gone(children, timeout=20)
    assert survivors == set(), f"强杀后仍有子进程残留：{survivors}"


@windows_only
def test_two_instances_get_different_ports(start_app):
    a = start_app()
    b = start_app()
    assert a.port != b.port
    assert a.http.get("/api/health").status_code == 200 and b.http.get("/api/health").status_code == 200


def test_bind_loopback_picks_free_loopback_ports():
    from desktop.app import bind_loopback

    a, b = bind_loopback(), bind_loopback()
    try:
        assert a.getsockname()[0] == "127.0.0.1" and b.getsockname()[0] == "127.0.0.1"
        assert a.getsockname()[1] != b.getsockname()[1]
        with pytest.raises(OSError):
            bind_loopback(a.getsockname()[1])  # 已被占用要明确报错，而不是悄悄换端口
    finally:
        a.close()
        b.close()


def test_window_mode_reuses_the_last_port_so_saved_layout_survives(data_root):
    """页面的 localStorage 按端口隔离：窗口模式要尽量复用上次的端口，被占用才换。"""
    from desktop.app import PORT_FILE, open_backend

    first = open_backend(0, remember=True)
    port = first.port
    assert (data_root / PORT_FILE).read_text(encoding="utf-8") == str(port)
    first.sock.close()
    second = open_backend(0, remember=True)
    try:
        assert second.port == port
        third = open_backend(0, remember=True)  # 上次的端口正被 second 占着
        try:
            assert third.port != port and (data_root / PORT_FILE).read_text(encoding="utf-8") == str(third.port)
        finally:
            third.sock.close()
    finally:
        second.sock.close()
    # 不记忆的模式（--no-window 与测试）永远用新端口，也不写文件
    (data_root / PORT_FILE).unlink()
    plain = open_backend(0, remember=False)
    plain.sock.close()
    assert not (data_root / PORT_FILE).exists()
    (data_root / PORT_FILE).write_text("not-a-port", encoding="utf-8")
    fallback = open_backend(0, remember=True)
    fallback.sock.close()
    assert fallback.port > 0


def test_open_external_only_allows_safe_schemes(monkeypatch):
    import desktop.app as desktop

    opened: list[str] = []
    monkeypatch.setattr(desktop.webbrowser, "open", lambda url: opened.append(url) or True)
    api = desktop.JsApi()
    assert api.open_external("https://example.com/a?b=1")
    assert api.open_external("mailto:someone@example.com")
    for bad in ["javascript:alert(1)", "file:///C:/Windows/win.ini", "ftp://example.com", "http://a b", "", "https://" + "a" * 3000, "cmd /c calc", None, 5]:
        assert not api.open_external(bad), bad  # type: ignore[arg-type]
    assert opened == ["https://example.com/a?b=1", "mailto:someone@example.com"]


def test_missing_frontend_build_gives_actionable_message(monkeypatch, tmp_path):
    import desktop.app as desktop

    monkeypatch.setenv("MAILAGENT_FRONTEND_DIST", str(tmp_path / "nope"))
    with pytest.raises(RuntimeError, match="build_frontend.bat"):
        desktop.ensure_frontend()


def test_launch_scripts_exist_and_are_well_formed():
    expectations = {
        "setup.bat": ["requirements.txt", "build_frontend.bat"],
        "build_frontend.bat": ["npm run build"],
        "start_desktop.bat": ["desktop.app", "pythonw.exe"],
        "start_web.bat": ["desktop.app", "--no-window", "--port 8000"],
    }
    for name, needles in expectations.items():
        raw = (ROOT / name).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"{name} 不应带 BOM（cmd 会把它当成命令的一部分）"
        assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b""), f"{name} 应使用 CRLF 换行"
        text = raw.decode("utf-8")
        for needle in needles:
            assert needle in text, f"{name} 缺少 {needle}"
        assert "chcp 65001" in text
