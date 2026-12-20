"""Tk 主线程的 Windows 通知区图标。隐藏配对窗不会打断当前 WebSocket。"""
import time
from collections import deque
import ctypes as c
from pathlib import Path

import win32api
import win32con as wc
import win32event
import win32gui as gui
import winerror

ICON = str(Path(__file__).with_name("qinghua.ico"))
NAME = "QingHua.Touchpad.Desktop.v4"
NOTIFY = wc.WM_APP + 7
SHOW = wc.WM_APP + 8
CREATED = gui.RegisterWindowMessage("TaskbarCreated")


def acquire(name=NAME):
    """持有句柄直到进程结束。第二次启动只发出显示请求，不另开控制端口。"""
    handle = win32event.CreateMutex(None, False, "Local\\" + name)
    if win32api.GetLastError() != winerror.ERROR_ALREADY_EXISTS:
        return handle
    for _ in range(60):
        hwnd = gui.FindWindow(name, name)
        if hwnd:
            gui.PostMessage(hwnd, SHOW, 0, 0)
            return None
        time.sleep(.05)
    raise RuntimeError("已有轻滑正在启动，请稍后从通知区域打开。")


class Tray:
    def __init__(self, window, name=NAME):
        self.tasks = deque()
        self.timer = None
        self.app = window
        self.name = name
        self.hwnd = self.icon = 0
        self.active = False
        self.tip = "轻滑 · 打开配对窗口"
        self.instance = win32api.GetModuleHandle(None)
        cls = gui.WNDCLASS()
        cls.hInstance = self.instance
        cls.lpszClassName = name
        cls.lpfnWndProc = self.message
        gui.RegisterClass(cls)
        try:
            # 顶层隐藏窗口仍可收到资源管理器重启后的 TaskbarCreated 广播。
            self.hwnd = gui.CreateWindow(name, name, 0, 0, 0, 0, 0, 0, 0, self.instance, None)
            size = win32api.GetSystemMetrics(wc.SM_CXSMICON)
            self.icon = gui.LoadImage(0, ICON, wc.IMAGE_ICON, size, size, wc.LR_LOADFROMFILE)
            self.install()
            self.timer = self.app.root.after(65, self.dispatch)
        except Exception:
            self.close()
            raise

    def data(self):
        flags = gui.NIF_ICON | gui.NIF_MESSAGE | gui.NIF_TIP
        return (self.hwnd, 1, flags, NOTIFY, self.icon, self.tip)

    def install(self):
        gui.Shell_NotifyIcon(gui.NIM_ADD, self.data())
        self.active = True

    def update(self, tip):
        if not self.active or self.tip == tip:
            return
        self.tip = tip
        try:
            gui.Shell_NotifyIcon(gui.NIM_MODIFY, self.data())
        except gui.error:
            self.recover()

    def recover(self):
        if not self.hwnd:
            return
        self.active = False
        try:
            self.install()
        except gui.error:
            # 若 Explorer 无法接管图标，显示主窗，避免程序在后台无法退出。
            self.app.show()

    def menu(self):
        popup = gui.CreatePopupMenu()
        try:
            gui.AppendMenu(popup, wc.MF_STRING, 1, "打开配对窗口")
            gui.AppendMenu(popup, wc.MF_STRING, 2, "停止连接" if self.app.receiver else "重新启动并显示")
            gui.AppendMenu(popup, wc.MF_SEPARATOR, 0, "")
            gui.AppendMenu(popup, wc.MF_STRING, 3, "退出轻滑")
            x, y = gui.GetCursorPos()
            try:
                gui.SetForegroundWindow(self.hwnd)
            except gui.error:
                # Windows 可能拒绝后台窗口取得焦点。仍允许显示菜单，保留后续唤回。
                pass
            choose = c.windll.user32.TrackPopupMenu
            choose.argtypes = [c.c_void_p, c.c_uint, c.c_int, c.c_int, c.c_int, c.c_void_p, c.c_void_p]
            choice = choose(int(popup), wc.TPM_RIGHTBUTTON | wc.TPM_RETURNCMD, x, y, 0, self.hwnd, None)
            gui.PostMessage(self.hwnd, wc.WM_NULL, 0, 0)
        finally:
            gui.DestroyMenu(popup)
        self.select(choice)

    def select(self, choice):
        if choice == 1:
            self.app.show()
        elif choice == 2:
            if self.app.receiver:
                self.app.stop()
            else:
                self.app.refresh()
                self.app.show()
        elif choice == 3:
            self.app.close()

    def dispatch(self):
        # Windows 的窗口过程可能在 Tcl 正在分发消息时重入。只在 Tk 定时器里执行 UI 操作。
        self.timer = None
        try:
            while self.hwnd and self.tasks:
                self.tasks.popleft()()
        except Exception:
            # 托盘切换或菜单失败不能让托盘消息循环永久中止。
            if self.hwnd and not self.app.closing:
                self.app.show()
        finally:
            if self.hwnd:
                self.timer = self.app.root.after(65, self.dispatch)

    def message(self, hwnd, msg, wparam, lparam):
        if msg == SHOW or (msg == NOTIFY and lparam in (wc.WM_LBUTTONUP, wc.WM_LBUTTONDBLCLK)):
            self.tasks.append(self.app.show)
        elif msg == NOTIFY and lparam == wc.WM_RBUTTONUP:
            self.tasks.append(self.menu)
        elif msg == CREATED:
            self.tasks.append(self.recover)
        else:
            return gui.DefWindowProc(hwnd, msg, wparam, lparam)
        return 0

    def close(self):
        if self.timer:
            self.app.root.after_cancel(self.timer)
        self.tasks.clear()
        if self.hwnd:
            try:
                gui.Shell_NotifyIcon(gui.NIM_DELETE, (self.hwnd, 1))
            except gui.error:
                pass
            self.active = False
            gui.DestroyWindow(self.hwnd)
            self.hwnd = 0
        if self.icon:
            gui.DestroyIcon(self.icon)
            self.icon = 0
        gui.UnregisterClass(self.name, self.instance)
