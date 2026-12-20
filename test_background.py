"""窗口隐藏、托盘失效与手机连接状态回归测试。仅使用回环地址。"""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

import win32con
import win32gui
from desktop import Window
from receiver import Receiver


class BackgroundTests(unittest.TestCase):
    def test_x_without_tray(self):
        root = tk.Tk()
        app = Window(root, {"测试": "127.0.0.1"}, lambda ip: Receiver(ip, lambda value: None))
        self.addCleanup(app.close)
        root.update()
        before = app.receiver
        for tray in (None, SimpleNamespace(active=False, update=lambda tip: None, close=lambda: None)):
            app.tray = tray
            app.show()
            root.update()
            win32gui.PostMessage(win32gui.GetAncestor(root.winfo_id(),2), win32con.WM_SYSCOMMAND,
                                 win32con.SC_CLOSE,0)
            for _ in range(12):
                root.update()
                time.sleep(.015)
            self.assertIsNotNone(app.prompt)
            self.assertEqual(app.keep_btn.cget("text"), "最小化到任务栏")
            app.keep_btn.invoke()
            root.update()
            self.assertEqual(root.state(),"iconic")
            self.assertIs(before,app.receiver)
            self.assertTrue(before.worker.is_alive())
            self.assertTrue(before.session.background)

    def test_close_choices(self):
        root = tk.Tk()
        app = Window(root, {"测试":"127.0.0.1"}, lambda ip: Receiver(ip, lambda value: None))
        self.addCleanup(app.close)
        app.tray = SimpleNamespace(active=True, update=lambda tip: None, close=lambda: None)
        app.show()
        root.update()
        before = app.receiver
        hwnd = win32gui.GetAncestor(root.winfo_id(),2)
        def system(command):
            win32gui.PostMessage(hwnd,win32con.WM_SYSCOMMAND,command,0)
            for _ in range(10):
                root.update()
                time.sleep(.02)
        system(win32con.SC_MINIMIZE)
        self.assertEqual(root.state(),"iconic")
        self.assertTrue(win32gui.IsWindowVisible(hwnd))
        self.assertTrue(before.session.background)
        self.assertIsNone(app.prompt)
        system(win32con.SC_RESTORE)
        self.assertFalse(before.session.background)
        system(win32con.SC_CLOSE)
        first = app.prompt
        self.assertIsNotNone(first)
        app.request_close()
        root.update()
        self.assertIs(app.prompt,first)
        win32gui.PostMessage(win32gui.GetAncestor(first.winfo_id(),2),win32con.WM_CLOSE,0,0)
        root.update()
        self.assertIsNone(app.prompt)
        self.assertEqual(root.state(),"normal")
        system(win32con.SC_CLOSE)
        app.keep_btn.focus_force()
        root.update()
        app.keep_btn.event_generate("<Escape>")
        root.update()
        self.assertIsNone(app.prompt)
        self.assertIs(app.receiver,before)
        system(win32con.SC_CLOSE)
        self.assertEqual(app.keep_btn.cget("text"),"收至托盘")
        app.keep_btn.invoke()
        root.update()
        self.assertEqual(root.state(),"withdrawn")
        self.assertFalse(win32gui.IsWindowVisible(hwnd))
        app.show()
        root.update()
        app.hide_btn.invoke()
        root.update()
        self.assertEqual(root.state(),"withdrawn")
        self.assertIsNone(app.prompt)
        self.assertIs(app.receiver,before)
        app.show()
        root.update()
        system(win32con.SC_CLOSE)
        app.quit_btn.invoke()
        self.assertFalse(before.worker.is_alive())

    def test_stale_connection(self):
        from playwright.sync_api import sync_playwright
        srv = Receiver("127.0.0.1", lambda value: None)
        self.addCleanup(srv.stop)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge",headless=True,timeout=15000)
            try:
                p = browser.new_page(is_mobile=True, has_touch=True, viewport={"width":390,"height":844})
                p.set_default_timeout(9000)
                p.goto(srv.link,wait_until="networkidle")
                p.get_by_text("已连接",exact=True).wait_for()
                old = srv.session.active
                srv.session.background = True
                p.get_by_text("已连接 · 电脑后台",exact=True).wait_for()
                self.assertIs(old,srv.session.active)
                p.locator("#trackMode").tap()
                # 仅阻断测试页面本次连接的心跳，模拟连接未关闭但收不到对端回应。
                p.evaluate("""() => {
                    const socket=ws, original=socket.send.bind(socket);
                    socket.send = data => { if(data !== 'ping') original(data); };
                }""")
                p.get_by_text("正在重连",exact=True).wait_for()
                p.get_by_text("已连接 · 电脑后台",exact=True).wait_for()
                self.assertIsNot(old,srv.session.active)
                self.assertTrue(srv.session.trackpad)
                p.locator("#action").tap()
                p.wait_for_timeout(1500)
                self.assertIsNone(srv.session.active)
                self.assertEqual(p.locator("#status").inner_text(),"已暂停")
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
