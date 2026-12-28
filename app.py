"""AULA F87 Pro Studio 桌面端入口（Core/UI 同文件进程分离 + 系统托盘 + 关窗彻底释放 WebView2 内存 + --mock 无硬件预览）。"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import logging
import logging.handlers
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

HOST, DEFAULT_PORT = "127.0.0.1", 18787
PROJECT_ROOT = Path(__file__).resolve().parent
APP_ICON = PROJECT_ROOT / "assets" / "app.ico"
TOKEN_FILE = PROJECT_ROOT / "data" / ".session_token"
WINDOW_TITLE = "AULA F87 Pro Studio"
CREATE_NO_WINDOW = 0x08000000


def _is_mock_enabled(cli_mock: bool) -> bool:
    if cli_mock:
        return True
    return os.environ.get("AULA_MOCK", "").strip().lower() in ("1", "true", "yes", "on")


def _app_url(port: int) -> str:
    return f"http://{HOST}:{port}"


def _acquire_named_mutex(name: str) -> object | None:
    """Windows 命名互斥体，防止同角色多实例并发冲突。"""
    if sys.platform != "win32":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, name)
        if handle and kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return None
        return handle
    except Exception:
        return True


def _focus_existing_window(title: str = WINDOW_TITLE) -> bool:
    """查找并置顶已存在的桌面工作台窗口。"""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            return True
    except Exception:
        pass
    return False


def _read_session_token(token_file: Path | None = None) -> str:
    target = token_file or TOKEN_FILE
    try:
        if target.is_file():
            return target.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return ""


_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _post_local(app_url: str, path: str, body: bytes = b"{}", timeout: float = 1.0, token: str = "") -> bool:
    try:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Studio-Token"] = token
        req = urllib.request.Request(f"{app_url}{path}", data=body, headers=headers, method="POST")
        with _LOCAL_OPENER.open(req, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def setup_logging(mock_mode: bool = False) -> None:
    if mock_mode and sys.stderr is not None:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            handlers=[logging.StreamHandler(sys.stderr)],
        )
        return
    log_dir = PROJECT_ROOT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:
        f = open(log_dir / "studio_stdio.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or f  # type: ignore[assignment]
        sys.stderr = sys.stderr or f  # type: ignore[assignment]
    handler = logging.handlers.RotatingFileHandler(
        log_dir / "studio.log",
        maxBytes=512 * 1024,
        backupCount=2,
        encoding="utf-8",
    )
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[handler],
    )


def _run_ui(port: int, mock_mode: bool = False, token_file: Path | None = None) -> None:
    """UI 子进程入口：按需加载 pywebview/WebView2，关窗后进程直接退出归还全部界面内存。"""
    mutex_name = f"Local\\AULA_F87Pro_Studio_Mock_UI_{port}" if mock_mode else "Local\\AULA_F87Pro_Studio_UI"
    title = f"{WINDOW_TITLE} (Mock)" if mock_mode else WINDOW_TITLE
    app_url = _app_url(port)

    _ui_mutex = _acquire_named_mutex(mutex_name)
    if _ui_mutex is None:
        _focus_existing_window(title)
        return

    token = _read_session_token(token_file)
    threading.Thread(
        target=_post_local,
        args=(app_url, "/api/window/active", b'{"enabled":true}', 1.5, token),
        daemon=True,
    ).start()

    # 严格局部导入 webview，保证纯后台 Core 进程零 WebView2 / .NET CLR 开销
    import webview

    win = webview.create_window(
        title=title,
        url=app_url,
        width=1160,
        height=820,
        min_size=(960, 680),
        background_color="#F5F5F3",
    )

    inactive_notified = [False]

    def _notify_inactive() -> None:
        if not inactive_notified[0]:
            inactive_notified[0] = True
            _post_local(app_url, "/api/window/active", b'{"enabled":false}', timeout=0.6, token=token)

    def on_closing():
        _notify_inactive()
        return True

    win.events.closing += on_closing
    try:
        webview.start(gui="edgechromium", debug=False, icon=str(APP_ICON) if APP_ICON.is_file() else None)
    finally:
        _notify_inactive()


def _run_core(args: argparse.Namespace) -> None:
    """Core 常驻进程入口：负责 FastAPI、HID/Mock 设备、托盘与按需拉起 UI 子进程。"""
    import uvicorn

    from backend.profiles import ProfileStore
    from backend.server import create_app

    mock_mode = _is_mock_enabled(args.mock)
    headless = bool(args.headless or args.server_only)
    port = int(args.port)
    app_url = _app_url(port)
    title = f"{WINDOW_TITLE} (Mock)" if mock_mode else WINDOW_TITLE

    mock_temp_dir: tempfile.TemporaryDirectory[str] | None = None
    if mock_mode:
        mock_temp_dir = tempfile.TemporaryDirectory(prefix="aula-f87pro-mock-")
        runtime_data_dir = Path(mock_temp_dir.name)
    else:
        runtime_data_dir = PROJECT_ROOT / "data"
    token_file = runtime_data_dir / ".session_token"

    def _cleanup_runtime_files() -> None:
        try:
            token_file.unlink(missing_ok=True)
        except Exception:
            pass
        if mock_temp_dir is not None:
            try:
                mock_temp_dir.cleanup()
            except Exception:
                pass

    _single_mutex = None
    if not headless:
        mutex_name = (
            f"Local\\AULA_F87Pro_Studio_Mock_SingleInstance_{port}"
            if mock_mode
            else "Local\\AULA_F87Pro_Studio_SingleInstance"
        )
        _single_mutex = _acquire_named_mutex(mutex_name)
        if _single_mutex is None:
            _cleanup_runtime_files()
            existing_token = _read_session_token(None if mock_mode else token_file)
            for _ in range(8):
                if _post_local(app_url, "/api/window/show", token=existing_token):
                    return
                time.sleep(0.25)
            return

    env_mock_token = os.environ.get("AULA_SESSION_TOKEN", "").strip() if mock_mode else ""
    session_token = env_mock_token or secrets.token_urlsafe(24)
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(session_token, encoding="utf-8")

    if mock_mode:
        from backend.mock_device import MockF87DeviceManager

        device: object = MockF87DeviceManager(mode=args.mock_mode, battery=args.mock_battery)
        logging.info(
            "Starting AULA F87 Pro Studio in MOCK mode (port=%d, conn=%s, battery=%s, headless=%s)",
            port,
            args.mock_mode,
            args.mock_battery,
            headless,
        )
    else:
        from backend.hid_transport import F87DeviceManager

        device = F87DeviceManager()

    profiles = ProfileStore(runtime_data_dir)
    tray_ref: list[object | None] = [None]
    server_ref: list[uvicorn.Server | None] = [None]
    ui_proc_ref: list[subprocess.Popen | None] = [None]
    ui_lock = threading.Lock()
    quit_lock = threading.Lock()
    quitting = [False]
    quit_event = threading.Event()

    def show_window() -> None:
        if headless:
            return
        with ui_lock:
            proc = ui_proc_ref[0]
            if proc is not None and proc.poll() is None:
                _focus_existing_window(title)
                return
            try:
                kwargs: dict[str, object] = {"cwd": str(PROJECT_ROOT)}
                if sys.platform == "win32":
                    kwargs["creationflags"] = CREATE_NO_WINDOW
                cmd = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--ui", "--port", str(port)]
                if mock_mode:
                    cmd.extend(["--mock", "--token-file", str(token_file)])
                ui_proc_ref[0] = subprocess.Popen(cmd, **kwargs)  # type: ignore[arg-type]
            except Exception as exc:
                logging.error("拉起 UI 子进程失败: %s", exc)

    def quit_app() -> None:
        with quit_lock:
            if quitting[0]:
                return
            quitting[0] = True

        # 2.5s 超时兜底强退，防止底层驱动或线程阻塞导致进程残留
        fallback_timer = threading.Timer(2.5, os._exit, args=(0,))
        fallback_timer.daemon = True
        fallback_timer.start()

        with ui_lock:
            if sys.platform == "win32":
                try:
                    hwnd = ctypes.windll.user32.FindWindowW(None, title)
                    if hwnd:
                        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                except Exception:
                    pass
            proc = ui_proc_ref[0]
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            ui_proc_ref[0] = None

        if tray_ref[0] is not None:
            try:
                tray_ref[0].stop()  # type: ignore[union-attr]
            except Exception:
                pass

        if server_ref[0] is not None:
            server_ref[0].should_exit = True

        if hasattr(device, "wait_idle"):
            try:
                device.wait_idle(1.5)  # type: ignore[union-attr]
            except Exception:
                pass

        _cleanup_runtime_files()

        try:
            device.close()  # type: ignore[union-attr]
        except Exception:
            pass

        logging.shutdown()
        quit_event.set()

    allowed_origins = {f"http://{HOST}:{port}", f"http://localhost:{port}"}
    app = create_app(
        project_root=PROJECT_ROOT,
        device=device,
        profiles=profiles,
        on_tray_refresh=lambda: tray_ref[0].refresh() if tray_ref[0] else None,  # type: ignore[union-attr]
        on_show_window=show_window,
        start_minimized=args.minimized or headless,
        enable_power_monitor=(not headless and not mock_mode),
        session_token=session_token,
        on_quit_request=quit_app,
        wired_replug_settle_sec=0.0 if mock_mode else 2.5,
        wired_prime_sec=0.0 if mock_mode else 1.8,
        allowed_origins=allowed_origins,
        is_mock=mock_mode,
    )

    if headless:
        try:
            uvicorn.run(app, host=HOST, port=port, log_level="warning")
        finally:
            _cleanup_runtime_files()
            device.close()  # type: ignore[union-attr]
        return

    from backend.tray import TrayController

    def run_server() -> None:
        # 显式使用 SelectorEventLoop 直接运行 server.serve()，彻底绕开 uvicorn.run 强切 ProactorEventLoop 导致的 WinError 64
        loop = asyncio.SelectorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, log_level="warning", log_config=None))
        server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        server_ref[0] = server
        loop.run_until_complete(server.serve())

    threading.Thread(target=run_server, daemon=True, name="UvicornThread").start()

    ready = False
    t0 = time.monotonic()
    while time.monotonic() - t0 < 8.0:
        try:
            with _LOCAL_OPENER.open(f"{app_url}/api/meta", timeout=0.5) as r:
                if r.status == 200:
                    ready = True
                    break
        except Exception:
            time.sleep(0.08)
    if not ready:
        logging.error("FastAPI 服务启动失败 (%s:%s)", HOST, port)
        _cleanup_runtime_files()
        sys.exit(1)

    tray = TrayController(
        device=device,  # type: ignore[arg-type]
        profiles=profiles,
        on_show_window=show_window,
        on_quit=quit_app,
        api_base=app_url,
        get_snapshot=app.state.get_tray_snapshot,
        session_token=session_token,
    )
    tray_ref[0] = tray
    tray.start()

    if not args.minimized:
        show_window()

    try:
        while not quit_event.wait(timeout=0.5):
            pass
    except KeyboardInterrupt:
        quit_app()


def main() -> None:
    parser = argparse.ArgumentParser(description="AULA F87 Pro Studio")
    parser.add_argument("--minimized", action="store_true", help="启动后仅驻留系统托盘，不自动打开主窗口")
    parser.add_argument("--server-only", action="store_true", help="仅启动本地 FastAPI 服务，不启动桌面窗口与托盘")
    parser.add_argument("--headless", action="store_true", help="无头服务模式（等价于 --server-only，便于预览与 CI 探针）")
    parser.add_argument("--mock", action="store_true", help="无硬件预览模式（内存模拟 87 键设备，不访问真实 HID 句柄）")
    parser.add_argument("--mock-mode", choices=("wireless", "wired"), default="wireless", help="Mock 模式下的模拟连接方式")
    parser.add_argument("--mock-battery", type=int, default=86, help="Mock 无线模式下的模拟初始电量 (0-100)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"本地服务监听端口（默认 {DEFAULT_PORT}）")
    parser.add_argument("--ui", action="store_true", help="内部参数：以 WebView2 UI 子进程启动")
    parser.add_argument("--token-file", default=None, help="内部参数：UI 子进程读取会话令牌的文件路径")
    args = parser.parse_args()

    mock_mode = _is_mock_enabled(args.mock)
    setup_logging(mock_mode=mock_mode)
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AULA.F87Pro.Studio")
        except Exception:
            pass

    if args.ui:
        tf = Path(args.token_file) if args.token_file else None
        _run_ui(port=int(args.port), mock_mode=mock_mode, token_file=tf)
    else:
        _run_core(args)


if __name__ == "__main__":
    main()
