"""处理配对手机的滚动和触控板操作。桌面和测试共用同一个接收器。"""
import asyncio
import ctypes as c
import secrets
import socket
import threading
import time
from collections import deque
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

from controls import Controls, Input, mouse, native

PAGE = Path(__file__).with_name("pad.html")
# 120 单位才是一整格。通过按时间分摊小位移，减少无线包成批抵达时的跳动。
FRAME = 1 / 120
MAX_BATCH = 360
MAX_PER_FRAME = 96


def wheel_event(units):
    # 手指向上时 dy 为负，Windows 的负滚轮值使页面向下阅读。
    return mouse(0x0800, data=units)


_user = c.WinDLL("user32", use_last_error=True)


def windows_wheel(units):
    user = _user
    # 用户按着 Ctrl、Shift 或 Alt 时忽略滚动，避免误缩放或触发快捷操作。
    if any(user.GetAsyncKeyState(key) & 0x8000 for key in (16, 17, 18)):
        return False
    event = wheel_event(units)
    if user.SendInput(1, c.byref(event), c.sizeof(event)) != 1:
        raise OSError("Windows 未接收滚轮事件")


class Motion:
    """一个已配对连接独占一个输出线程。空闲时休眠，停止/换向时清掉余量。"""
    def __init__(self, session, on_error):
        self.on_error = on_error
        self.session = session
        self.condition = threading.Condition()
        self.pending = 0
        self.closed = False
        self.updated = 0.0
        self.worker = threading.Thread(target=self.run, name="scroll-output", daemon=True)
        self.worker.start()

    def push(self, units):
        with self.condition:
            # 0 是立即刹停，方向翻转时也不再回放之前的位移。
            if not units or units * self.pending < 0:
                self.pending = 0
            self.updated = time.monotonic()
            self.pending = max(-MAX_BATCH, min(MAX_BATCH, self.pending + units))
            self.condition.notify()

    def close(self):
        with self.condition:
            self.closed = True
            self.pending = 0
            self.condition.notify()
        self.worker.join(timeout=.5)

    def run(self):
        due = 0.0
        with self.condition:
            while not self.closed and not self.session.stopped.is_set():
                if not self.pending:
                    self.condition.wait()
                    continue
                now = time.monotonic()
                if now < due:
                    # Windows 的普通条件等待可能按粗粒度计时，短帧改用高精度 sleep。
                    self.condition.release()
                    try:
                        time.sleep(due - now)
                    finally:
                        self.condition.acquire()
                    continue
                if now - self.updated > .100:
                    self.pending = 0
                    continue
                # 每轮输出约一半，最少 1 单位，整数尾差留给后续帧。
                amount = min(MAX_PER_FRAME, (abs(self.pending) + 1) // 2)
                delta = amount if self.pending > 0 else -amount
                self.pending -= delta
                due = now + FRAME
                try:
                    if self.session.send(delta) is False:
                        self.pending = 0
                    else:
                        self.session.count += abs(delta)
                except OSError as exc:
                    self.session.error = str(exc)
                    self.on_error()
                    return


class Session:
    def __init__(self, send=windows_wheel, emit=None):
        self.emit = emit if emit is not None else (native if send is windows_wheel else lambda *args: None)
        self.trackpad = False
        self.background = False
        self.send = send
        self.token = secrets.token_urlsafe(24)
        self.pin = f"{secrets.randbelow(10**8):08d}"
        self.active = None
        self.failures = deque()
        self.count = 0
        self.error = ""
        self.stopped = threading.Event()

    def paired(self, value):
        if not value.isascii():
            return False
        if secrets.compare_digest(value, self.token):
            return True
        now = time.monotonic()
        while self.failures and now - self.failures[0] > 60:
            self.failures.popleft()
        if len(self.failures) >= 5:
            return False
        if secrets.compare_digest(value, self.pin):
            return True
        self.failures.append(now)
        return False


def make_app(session, host):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    page = PAGE.read_text(encoding="utf-8").replace("/* TOUCHPAD_JS */", PAGE.with_name("touchpad.js").read_text(encoding="utf-8"))

    @app.get("/")
    async def index():
        return HTMLResponse(page, headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; "
            "style-src 'unsafe-inline'; connect-src 'self' ws://" + host + "; frame-ancestors 'none'",
        })

    @app.websocket("/pad")
    async def receive(ws: WebSocket):
        if ws.headers.get("origin") != "http://" + host or ws.headers.get("host") != host:
            await ws.close()
            return
        await ws.accept()
        motion = control = None
        try:
            first = await asyncio.wait_for(ws.receive_text(), timeout=5)
            if not session.paired(first):
                await ws.close(4403)
                return
            if session.active is not None:
                await ws.close(4409)
                return
            session.active = ws
            session.error = ""
            await ws.send_text("ready")
            loop = asyncio.get_running_loop()

            def fail():
                asyncio.run_coroutine_threadsafe(ws.close(4500), loop)

            motion = Motion(session, fail)
            control = Controls(session.emit, fail)
            while not session.stopped.is_set():
                msg = await ws.receive_text()
                if session.stopped.is_set():
                    break
                if msg == "ping":
                    # 仅在已配对通道响应。计数由输出线程在 Windows 接受滚轮后增加。
                    await ws.send_text(f"pong:{int(session.background)}:{session.count}")
                    continue
                if msg in ("stop", "scroll", "pad"):
                    motion.push(0)
                if control.handle(msg):
                    session.trackpad = control.enabled
                    continue
                # 手机已把灵敏度和惯性折算成有符号滚轮单位，拒绝任意其它命令。
                digits = msg.removeprefix("-")
                if not 1 <= len(digits) <= 3 or not digits.isascii() or not digits.isdigit() or abs(int(msg)) > MAX_BATCH:
                    await ws.close(4400)
                    return
                motion.push(int(msg))
        except OSError as exc:
            session.error = str(exc)
            await ws.close(4500)
        except (WebSocketDisconnect, TimeoutError, KeyError):
            if ws.client_state.name == "CONNECTED":
                await ws.close(4400)
        finally:
            if motion is not None:
                motion.close()
            if control is not None:
                try:
                    control.release()
                except OSError as exc:
                    session.error = str(exc)
            if session.active is ws:
                session.trackpad = False
                session.active = None

    return app


class Receiver:
    """只绑定选择的单个 IPv4 地址。测试时使用回环地址和替身输出。"""
    def __init__(self, ip, send=windows_wheel, port=0, emit=None):
        self.session = Session(send, emit)
        self.sock = socket.socket()
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            self.sock.bind((ip, port))
            self.host = f"{ip}:{self.sock.getsockname()[1]}"
            self.url = "http://" + self.host
            self.link = self.url + "/#" + self.session.token
            config = uvicorn.Config(make_app(self.session, self.host), host=ip,
                                    access_log=False, log_level="error", proxy_headers=False,
                                    log_config=None,  # 无控制台窗口时不能访问 stdout.isatty()
                                    ws="websockets", ws_max_size=128, ws_max_queue=4,
                                    ws_ping_interval=5, ws_ping_timeout=5,
                                    ws_per_message_deflate=False, timeout_graceful_shutdown=1)
            self.server = uvicorn.Server(config)
            self.worker = threading.Thread(target=self._serve, daemon=True)
            self.worker.start()
            for _ in range(250):
                if self.server.started:
                    return
                if not self.worker.is_alive():
                    break
                time.sleep(.02)
            self.stop()
            raise OSError("服务启动失败，请检查网络或更换网卡")
        except Exception:
            self.sock.close()
            raise

    def _serve(self):
        try:
            self.server.run(sockets=[self.sock])
        finally:
            self.sock.close()
            self.session.stopped.set()

    def stop(self):
        self.session.stopped.set()
        self.server.should_exit = True
        self.worker.join(timeout=2)
