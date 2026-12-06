"""MailAgent Hub 桌面端：pywebview 原生窗口 + 本机 FastAPI。

启动流程
  1. 在 127.0.0.1 上自己绑定一个空闲端口（端口 0 由系统分配，不会撞车）。
  2. 同进程的后台线程里用 uvicorn 在这个已监听的 socket 上拉起 FastAPI（含 MCP 子进程）。
  3. 等后端就绪后打开 pywebview 窗口加载 ``http://127.0.0.1:<端口>/``。
  4. 关闭窗口 → 通知 uvicorn 优雅退出（lifespan 关闭会终止全部 MCP 子进程）→ 进程结束。

兜底：Windows 作业对象（KILL_ON_JOB_CLOSE）——即使本进程被强杀或崩溃，系统也会连带结束
所有 MCP 子进程与 WebView2 进程，不留残留。

用法
  python -m desktop.app                 打开桌面窗口
  python -m desktop.app --no-window     只起后端（打印 MAILAGENT_READY <url>），Ctrl+C / Ctrl+Break 退出
  python -m desktop.app --no-window --port 8000 --open-browser   网页模式：固定端口并打开默认浏览器
  python -m desktop.app --smoke-seconds 5   窗口显示 5 秒后自动关闭（自检用）
"""

from __future__ import annotations

import argparse
import atexit
import ctypes
import logging
import logging.handlers
import os
import signal
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HOST = "127.0.0.1"
APP_TITLE = "MailAgent Hub"
READY_MARK = "MAILAGENT_READY"
STARTUP_TIMEOUT = 45.0
STOP_TIMEOUT = 25.0
SAFE_SCHEMES = ("http://", "https://", "mailto:")

logger = logging.getLogger("desktop")


# ---------------------------------------------------------------------------
# 基础设施
# ---------------------------------------------------------------------------


def show_error(message: str) -> None:
    """无控制台（pythonw）时用消息框把错误告诉用户；有控制台时打印到 stderr。"""
    logger.error(message)
    if sys.stderr is not None:
        print(message, file=sys.stderr, flush=True)
    if os.name == "nt":
        try:
            ctypes.windll.user32.MessageBoxW(None, message, APP_TITLE, 0x10)  # MB_ICONERROR
        except Exception:  # noqa: BLE001 - 没有界面会话时放弃
            pass


def setup_logging(debug: bool) -> Optional[Path]:
    """写文件日志（pythonw 下没有 stderr）；有控制台时同时输出到 stderr。"""
    from backend.db import data_dir

    level = logging.DEBUG if debug else logging.INFO
    handlers: list[logging.Handler] = []
    log_file: Optional[Path] = None
    try:
        log_dir = data_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "desktop.log"
        handlers.append(logging.handlers.RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=2, encoding="utf-8"))
    except OSError:
        pass
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers, force=True)
    for noisy in ("httpx", "httpcore"):  # 完整请求 URL 可能带令牌
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return log_file


def attach_kill_on_close_job() -> bool:
    """把当前进程放进 KILL_ON_JOB_CLOSE 作业：本进程一旦消失，系统会结束它派生的全部子进程。"""
    if os.name != "nt":
        return False
    from ctypes import wintypes

    class IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        logger.warning("无法创建作业对象：%s", ctypes.WinError(ctypes.get_last_error()))
        return False
    info = ExtendedLimits()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))  # JobObjectExtendedLimitInformation
    if not ok or not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
        logger.warning("无法启用子进程兜底回收：%s", ctypes.WinError(ctypes.get_last_error()))
        return False
    _KEEP_ALIVE.append(job)  # 句柄必须活到进程结束：关闭它才会触发回收
    return True


_KEEP_ALIVE: list[object] = []


def ensure_frontend() -> Path:
    """返回前端构建目录（默认 frontend/dist）；缺失时给出明确指引。"""
    from backend.main import resolve_frontend_dist

    dist = resolve_frontend_dist()
    if not (dist / "index.html").is_file():
        raise RuntimeError(f"找不到前端构建产物：{dist}\n请先运行项目根目录的 build_frontend.bat（或 setup.bat）。")
    return dist


# ---------------------------------------------------------------------------
# 后端（同进程线程里的 uvicorn）
# ---------------------------------------------------------------------------


def bind_loopback(port: int = 0) -> socket.socket:
    """在 127.0.0.1 绑定并监听；port=0 让系统挑一个空闲端口。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((HOST, port))
        sock.listen(128)
        sock.set_inheritable(False)  # 不让 MCP 子进程继承监听 socket
    except OSError:
        sock.close()
        raise
    return sock


PORT_FILE = "desktop_port.txt"


def open_backend(port: int = 0, remember: bool = False) -> "BackendServer":
    """创建后端。remember=True 时优先复用上次的端口：窗口里页面的 localStorage 按“协议+主机+端口”隔离，
    端口每次都变的话，用户保存的分栏宽度等偏好下次启动就丢了。上次的端口被占用时才换一个新的。"""
    if port or not remember:
        return BackendServer(port)
    from backend.db import data_dir

    path = data_dir() / PORT_FILE
    try:
        saved = int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        saved = 0
    server: Optional[BackendServer] = None
    if 1024 <= saved <= 65535:
        try:
            server = BackendServer(saved)
        except OSError:
            logger.info("上次的端口 %s 已被占用，改用新端口", saved)
    if server is None:
        server = BackendServer(0)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(server.port), encoding="utf-8")
    except OSError:
        pass  # 记不住端口只影响偏好能否跨启动保留
    return server


class BackendServer:
    def __init__(self, port: int = 0) -> None:
        self.sock = bind_loopback(port)
        self.port: int = self.sock.getsockname()[1]
        self.url = f"http://{HOST}:{self.port}/"
        self._server = None  # type: ignore[var-annotated]
        self._thread: Optional[threading.Thread] = None
        self._error: Optional[BaseException] = None
        self._stopped = False

    def start(self, timeout: float = STARTUP_TIMEOUT) -> None:
        # 先定端口再创建应用：Origin 白名单与 CORS 都以实际端口为准
        os.environ["MAILAGENT_API_PORT"] = str(self.port)
        import uvicorn

        from backend.main import create_app

        config = uvicorn.Config(create_app(), host=HOST, port=self.port, log_config=None, log_level="warning", timeout_graceful_shutdown=8, lifespan="on")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._run, name="backend-uvicorn", daemon=True)
        self._thread.start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._error is not None:
                raise RuntimeError(f"后端启动失败：{self._error}") from self._error
            if self._server.started:
                logger.info("后端已就绪：%s", self.url)
                return
            if not self._thread.is_alive():
                raise RuntimeError("后端线程意外退出，详见日志")
            time.sleep(0.05)
        self.stop()
        raise RuntimeError(f"后端在 {timeout:.0f} 秒内没有就绪")

    def _run(self) -> None:
        try:
            assert self._server is not None
            self._server.run(sockets=[self.sock])
        except BaseException as exc:  # noqa: BLE001 - 交给 start() 汇报
            self._error = exc
            logger.exception("后端运行出错")

    def stop(self, timeout: float = STOP_TIMEOUT) -> None:
        """优雅退出：uvicorn lifespan 关闭时会终止全部 MCP 子进程。可重复调用。"""
        if self._stopped:
            return
        self._stopped = True
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout)
            if self._thread.is_alive():
                logger.warning("后端没有在 %.0f 秒内退出，强制结束", timeout)
                self._server.force_exit = True  # type: ignore[union-attr]
                self._thread.join(5)
        try:
            self.sock.close()
        except OSError:
            pass
        logger.info("后端已停止")


# ---------------------------------------------------------------------------
# 窗口
# ---------------------------------------------------------------------------


class JsApi:
    """暴露给页面的原生能力：只有“用系统浏览器/邮件客户端打开链接”。"""

    def open_external(self, url: str) -> bool:
        if not isinstance(url, str) or len(url) > 2048 or not url.lower().startswith(SAFE_SCHEMES) or any(c.isspace() for c in url):
            logger.warning("拒绝打开非 http/https/mailto 链接")
            return False
        return bool(webbrowser.open(url))


def run_window(server: BackendServer, smoke_seconds: Optional[float], debug: bool) -> int:
    from backend.db import data_dir

    # 页面只与本机后端通信：禁用 WebView2 的代理，避免系统/环境代理把回环请求转走（502）
    os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--no-proxy-server")

    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True  # 附件下载
    window = webview.create_window(
        APP_TITLE,
        server.url,
        js_api=JsApi(),
        width=1440,
        height=900,
        min_size=(1180, 720),
        text_select=True,  # 邮件正文要能选中复制
        confirm_close=False,
    )

    def probe_dom() -> None:
        """自检：确认窗口里渲染出来的是应用界面，而不是代理/网络错误页。"""
        time.sleep(2.0)
        try:
            dom = window.evaluate_js(
                "[document.title, document.getElementById('root') ? document.getElementById('root').children.length : -1,"
                " document.body.innerText.includes('演示模式一键重置')].join('|')"
            )
        except Exception as exc:  # noqa: BLE001
            dom = f"probe-failed:{exc}"
        print(f"MAILAGENT_WINDOW_DOM {dom}", flush=True)
        logger.info("窗口 DOM 自检：%s", dom)

    def on_loaded() -> None:
        print("MAILAGENT_WINDOW_LOADED", flush=True)
        logger.info("窗口已加载页面")
        if smoke_seconds is not None:
            threading.Thread(target=probe_dom, name="smoke-probe", daemon=True).start()

    window.events.loaded += on_loaded

    if smoke_seconds is not None:

        def close_later() -> None:
            time.sleep(smoke_seconds)
            try:
                window.destroy()
            except Exception:  # noqa: BLE001
                logger.exception("自动关闭窗口失败")

        threading.Thread(target=close_later, name="smoke-close", daemon=True).start()

    storage = data_dir() / "webview"
    storage.mkdir(parents=True, exist_ok=True)
    kwargs = {"debug": debug, "private_mode": False, "storage_path": str(storage)}
    if os.name == "nt":
        kwargs["gui"] = "edgechromium"  # 不退回 IE 内核：React 界面在 MSHTML 上无法运行
    webview.start(**kwargs)  # 阻塞到窗口关闭
    return 0


def watch_stdin(stop: threading.Event) -> None:
    """父进程关闭管道（或发来 quit）就优雅退出：宿主进程消失时不会留下孤儿后端。"""
    try:
        for line in sys.stdin:
            if line.strip().lower() == "quit":
                break
    except (OSError, ValueError):
        pass
    logger.info("标准输入已关闭，准备退出")
    stop.set()


def run_headless(server: BackendServer, smoke_seconds: Optional[float], open_browser: bool = False, stdin_control: bool = False) -> int:
    stop = threading.Event()

    def handle(_signum: int, _frame: object) -> None:
        stop.set()

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            signal.signal(sig, handle)
    print(f"{READY_MARK} {server.url} pid={os.getpid()} job={int(bool(_KEEP_ALIVE))}", flush=True)
    if stdin_control:
        threading.Thread(target=watch_stdin, args=(stop,), name="stdin-watch", daemon=True).start()
    if open_browser:
        webbrowser.open(server.url)
    # 分段等待：Windows 上无超时的 Event.wait() 不会被 Ctrl+C 打断
    deadline = None if smoke_seconds is None else time.monotonic() + smoke_seconds
    while not stop.is_set() and (deadline is None or time.monotonic() < deadline):
        stop.wait(0.25)
    return 0


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="desktop.app", description="MailAgent Hub 桌面端")
    parser.add_argument("--no-window", action="store_true", help="只启动后端，不打开窗口")
    parser.add_argument("--stdin-control", action="store_true", help="配合 --no-window：标准输入关闭或收到 quit 时退出")
    parser.add_argument("--open-browser", action="store_true", help="配合 --no-window：就绪后用默认浏览器打开界面")
    parser.add_argument("--smoke-seconds", type=float, default=None, metavar="N", help="N 秒后自动退出（自检用）")
    parser.add_argument("--port", type=int, default=0, help="固定端口；默认自动挑选空闲端口")
    parser.add_argument("--debug", action="store_true", help="详细日志，并开启 WebView 开发者工具")
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    log_file = setup_logging(args.debug)
    job = attach_kill_on_close_job()
    logger.info("启动：job=%s，日志=%s", job, log_file)
    server: Optional[BackendServer] = None
    try:
        ensure_frontend()
        server = open_backend(args.port, remember=not args.no_window)
        atexit.register(server.stop)
        server.start()
        if args.no_window:
            return run_headless(server, args.smoke_seconds, args.open_browser, args.stdin_control)
        return run_window(server, args.smoke_seconds, args.debug)
    except KeyboardInterrupt:
        return 0
    except Exception as exc:  # noqa: BLE001 - 顶层统一报告
        logger.exception("启动失败")
        show_error(f"MailAgent Hub 启动失败：\n{exc}\n\n日志：{log_file}")
        return 1
    finally:
        if server is not None:
            server.stop()


if __name__ == "__main__":
    sys.exit(main())
