"""隔离自检，供源代码和成品 EXE 共用。只监听回环地址，所有输入写入内存。"""
import http.client
import os
import time
import tkinter as tk
import sys
import traceback

from websockets.sync.client import connect

from receiver import Receiver
from tray import acquire


def run_check(window_class):
    name = "QingHua.Check." + str(os.getpid())
    app = None
    stage = 10
    try:
        guard = acquire(name)
        root = tk.Tk()
        root.withdraw()
        actions = []
        app = window_class(root, {"自检": "127.0.0.1"}, lambda ip: Receiver(
            ip, actions.append, emit=lambda *values: actions.append(values)))
        stage = 11
        assert app.receiver and app.image.width() >= 160, app.status.cget("text")
        app.attach_tray(name)
        root.update()
        assert app.tray.active
        s = app.receiver
        stage = 12
        conn = http.client.HTTPConnection(s.host, timeout=3)
        conn.request("GET", "/")
        response = conn.getresponse()
        page = response.read().decode("utf-8")
        conn.close()
        assert response.status == 200 and "function chooseMode" in page and 'id="glide"' in page
        stage = 13
        with connect("ws://" + s.host + "/pad", origin=s.url, proxy=None,
                     open_timeout=3, close_timeout=2) as ws:
            ws.send(s.session.token)
            assert ws.recv(timeout=3) == "ready"
            import win32gui, win32con
            app.show()
            root.update()
            hwnd = win32gui.GetAncestor(root.winfo_id(), 2)
            # “－”必须保留原生任务栏窗口，不能与托盘的 withdrawn 状态混用。
            win32gui.PostMessage(hwnd, win32con.WM_SYSCOMMAND, win32con.SC_MINIMIZE, 0)
            for _ in range(10):
                root.update()
                time.sleep(.015)
            assert root.state() == "iconic" and win32gui.IsIconic(hwnd)
            assert win32gui.IsWindowVisible(hwnd) and app.receiver is s
            ws.send("ping")
            assert ws.recv(timeout=3) == "pong:1:0"
            win32gui.PostMessage(hwnd, win32con.WM_SYSCOMMAND, win32con.SC_RESTORE, 0)
            for _ in range(10):
                root.update()
                time.sleep(.015)
            assert root.state() == "normal" and app.receiver is s
            ws.send("ping")
            assert ws.recv(timeout=3) == "pong:0:0"
            win32gui.PostMessage(hwnd, win32con.WM_SYSCOMMAND, win32con.SC_CLOSE, 0)
            root.update()
            assert app.prompt and root.state() == "normal" and app.receiver is s
            ws.send("ping")
            assert ws.recv(timeout=3) == "pong:0:0"
            app.keep_btn.invoke()
            root.update()
            assert app.prompt is None and root.state() == "withdrawn" and app.receiver is s
            ws.send("pad")
            ws.send("move 2 4")
            ws.send("scroll")
            ws.send("-7")
            time.sleep(.25)
            assert actions[0] == ("move", 2, 4) and sum(actions[1:]) == -7
            ws.send("ping")
            assert ws.recv(timeout=3) == "pong:1:7"
            stage = 14
            assert acquire(name) is None
            for _ in range(20):
                root.update()
                if root.state() == "normal":
                    break
                time.sleep(.025)
            assert root.state() == "normal" and app.receiver is s
            ws.send("ping")
            assert ws.recv(timeout=3) == "pong:0:7"
            app.hide_btn.invoke()
            root.update()
            from tray import NOTIFY
            win32gui.PostMessage(app.tray.hwnd, NOTIFY, 1, win32con.WM_LBUTTONUP)
            for _ in range(20):
                root.update()
                if root.state() == "normal":
                    break
                time.sleep(.025)
            assert root.state() == "normal"
        stage = 15
        app.tray.select(2)
        assert app.receiver is None and not s.worker.is_alive()
        app.tray.select(2)
        assert app.receiver and app.receiver.session.token != s.session.token
        s = app.receiver
        stage = 16
        app.request_close()
        root.update()
        assert app.prompt
        app.quit_btn.invoke()
        assert not s.worker.is_alive() and not app.tray.active
        return 0
    except Exception:
        if sys.stderr:
            traceback.print_exc()
        return stage
    finally:
        if app and not app.closing:
            app.close()
