"""手动运行。用独立的临时 Windows 窗口接收真实滚轮，只在其前台且鼠标位于窗口内时发出。"""
import os
import time
import tkinter as tk
import win32con as wc
import win32gui as gui
from websockets.sync.client import connect
from desktop import Window
from receiver import Receiver, windows_wheel


def main():
    root = tk.Tk()
    root.withdraw()
    seen = []
    target = tk.Toplevel(root)
    target.overrideredirect(True)
    target.attributes("-topmost", True)
    target.bind("<MouseWheel>", lambda e: seen.append(e.delta))
    tk.Label(target, text="轻滑 · 滚动测试", bg="#21342a",fg="#a7edbe").pack(fill="both",expand=True)
    def guarded(delta):
        # 只在测试窗口确实占据焦点及指针时发送，不对日常应用操作。
        if gui.GetForegroundWindow() != handle or gui.GetAncestor(gui.WindowFromPoint(gui.GetCursorPos()),2) != handle:
            raise OSError("测试窗口不在鼠标下或没有焦点，取消滚动")
        return windows_wheel(delta)

    app = Window(root, {"本机测试": "127.0.0.1"}, lambda ip: Receiver(ip,guarded))
    app.attach_tray("QingHua.NativeTest." + str(os.getpid()))
    def pump(seconds):
        end = time.monotonic()+seconds
        while time.monotonic()<end:
            root.update()
            time.sleep(.008)
    try:
        app.show()
        pump(.15)
        srv = app.receiver
        with connect("ws://"+srv.host+"/pad",origin=srv.url,proxy=None) as ws:
            ws.send(srv.session.token)
            assert ws.recv(timeout=3) == "ready"
            old = srv.session.active
            for operation in ("visible", "minimize", "tray", "system-close", "wm-close"):
                app.show()
                pump(.1)
                hwnd=gui.GetAncestor(root.winfo_id(), 2)
                if operation=="minimize":
                    gui.PostMessage(hwnd,wc.WM_SYSCOMMAND,wc.SC_MINIMIZE,0)
                elif operation=="tray":
                    app.hide_btn.invoke()
                elif operation=="system-close":
                    gui.PostMessage(hwnd, wc.WM_SYSCOMMAND, wc.SC_CLOSE, 0)
                elif operation=="wm-close":
                    gui.PostMessage(hwnd, wc.WM_CLOSE, 0, 0)
                pump(.35)
                if operation in ("system-close", "wm-close"):
                    assert app.prompt and root.state() == "normal"
                    app.keep_btn.invoke()
                    pump(.1)
                assert root.state() == {"visible":"normal","minimize":"iconic"}.get(operation,"withdrawn")
                x,y=gui.GetCursorPos()
                target.geometry(f"240x140+{max(x-120,0)}+{max(y-70,0)}")
                target.deiconify()
                target.lift()
                target.focus_force()
                pump(.18)
                handle=gui.GetAncestor(target.winfo_id(), 2)
                seen.clear()
                before=srv.session.count
                ws.send("-120")
                pump(.4)
                target.withdraw()
                print(operation, "same session",srv.session.active is old,"sent",srv.session.count-before,
                      "received",sum(seen),"error",srv.session.error)
                assert srv.session.active is old and sum(seen)==-120
    finally:
        app.close()


if __name__=="__main__":
    main()
