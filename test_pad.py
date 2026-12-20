"""仅使用回环地址。浏览器测试把滚轮送进隔离测试页面，不操作桌面。"""
import ctypes
import socket
import time
import tkinter as tk
import unittest
from queue import Queue

import cv2
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from desktop import Window, qr_pixels, networks
from receiver import Receiver, Input, wheel_event


def wait_for(condition):
    end = time.monotonic() + 3
    while not condition():
        if time.monotonic() > end:
            raise AssertionError("等待状态变化超时")
        time.sleep(.02)


class Tests(unittest.TestCase):
    def setUp(self):
        self.events = Queue()
        self.service = Receiver("127.0.0.1", self.events.put)
        self.addCleanup(self.service.stop)

    def dial(self, origin=None):
        return connect("ws://" + self.service.host + "/pad", origin=origin or self.service.url,
                       proxy=None, open_timeout=3, close_timeout=2)

    def test_qr(self):
        link = self.service.link
        self.assertEqual(cv2.QRCodeDetector().detectAndDecode(qr_pixels(link))[0], link)

    def test_hotspot(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        def addr(ip):
            return [SimpleNamespace(family=socket.AF_INET, address=ip)]
        cards = {"WLAN": addr("10.20.30.40"), "本地连接* 2": addr("192.168.137.1"),
                 "singbox_tun": addr("172.18.0.1")}
        with patch("desktop.psutil.net_if_addrs", return_value=cards):
            self.assertEqual(list(networks().values()), ["192.168.137.1", "10.20.30.40"])
            del cards["本地连接* 2"]
            self.assertEqual(list(networks().values()), ["10.20.30.40"])

    def test_desktop(self):
        root = tk.Tk()
        root.withdraw()
        window = Window(root, {"模拟网卡":"127.0.0.1"}, lambda ip: Receiver(ip, self.events.put))
        self.addCleanup(window.close)
        root.update()
        self.assertGreater(window.image.width(), 150)
        old = window.receiver
        window.toggle.invoke()
        self.assertFalse(old.worker.is_alive())
        window.toggle.invoke()
        self.assertNotEqual(window.receiver.session.token, old.session.token)
        old = window.receiver
        window.detect = lambda: {"新网络": "127.0.0.1"}
        window.refresh()
        self.assertEqual(window.net.get(), "新网络")
        self.assertFalse(old.worker.is_alive())
        self.assertTrue(window.receiver.worker.is_alive())

    def test_access(self):
        with self.assertRaises(InvalidStatus):
            self.dial("http://example.invalid")
        with self.dial() as ws:
            ws.send("wrong")
            with self.assertRaises(ConnectionClosed):
                ws.recv(timeout=2)
            self.assertEqual(ws.close_code, 4403)
        with self.dial() as ws:
            ws.send(self.service.session.pin)
            self.assertEqual(ws.recv(timeout=2), "ready")
            with self.dial() as other:
                other.send(self.service.session.token)
                with self.assertRaises(ConnectionClosed):
                    other.recv(timeout=2)
                self.assertEqual(other.close_code, 4409)
            ws.send("9999")
            with self.assertRaises(ConnectionClosed):
                ws.recv(timeout=2)
            self.assertEqual(ws.close_code, 4400)
        self.assertTrue(self.events.empty())

    def test_scroll(self):
        with self.dial() as ws:
            ws.send(self.service.session.token)
            self.assertEqual(ws.recv(timeout=2), "ready")
            for amount in (-7, 96, -120):
                ws.send(str(amount))
                result = []
                while abs(sum(result)) < abs(amount):
                    result.append(self.events.get(timeout=2))
                self.assertEqual(sum(result), amount)
                self.assertTrue(all(0 < abs(n) < 120 and n*amount > 0 for n in result))
                self.assertGreater(len(result), 1)
        wait_for(lambda: self.service.session.active is None)
        self.assertTrue(self.events.empty())

    def test_brake_and_reverse(self):
        from receiver import Motion, Session
        session = Session(self.events.put)
        motion = Motion(session, self.fail)
        self.addCleanup(motion.close)
        motion.push(360)
        self.assertGreater(self.events.get(timeout=2),0)
        motion.push(0)
        count = session.count
        time.sleep(.12)
        self.assertEqual(count,session.count)
        motion.push(-240)
        self.assertLess(self.events.get(timeout=2),0)
        motion.push(7)
        self.assertEqual(self.events.get(timeout=2),4)
        motion.close()
        self.assertFalse(motion.worker.is_alive())

    def test_disconnect(self):
        with self.dial() as ws:
            ws.send(self.service.session.token)
            self.assertEqual(ws.recv(timeout=2), "ready")
            ws.send("300")
            self.assertGreater(self.events.get(timeout=2), 0)
        wait_for(lambda: self.service.session.active is None)
        count = self.service.session.count
        time.sleep(.12)
        self.assertEqual(count, self.service.session.count)

    def test_native_packet(self):
        self.assertEqual(ctypes.sizeof(Input), 40 if ctypes.sizeof(ctypes.c_void_p)==8 else 28)
        for ticks in (-7, 1, 120):
            msg = wheel_event(ticks)
            self.assertEqual(msg.type, 0)
            self.assertEqual(msg.mouse.flags, 0x800)
            self.assertEqual(ctypes.c_int32(msg.mouse.mouseData).value, ticks)

    def test_stop(self):
        self.service.stop()
        self.assertFalse(self.service.worker.is_alive())
        with socket.socket() as check:
            check.settimeout(.3)
            self.assertNotEqual(check.connect_ex(("127.0.0.1",int(self.service.host.split(":")[1]))),0)

    def test_mobile_browser(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True, timeout=15000)
            try:
                page = browser.new_page(viewport={"width":390, "height":844}, is_mobile=True, has_touch=True)
                page.set_default_timeout(5000)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(self.service.link, wait_until="networkidle")
                page.get_by_text("已连接",exact=True).wait_for()
                self.assertNotIn(self.service.session.token, page.url)
                touch = page.context.new_cdp_session(page)
                def move(kind,y=None):
                    points = [] if y is None else [{"x":180, "y":y}]
                    touch.send("Input.dispatchTouchEvent", {"type":kind, "touchPoints":points})
                def swipe(start, end):
                    move("touchStart", start)
                    move("touchMove", end)
                    move("touchEnd")
                def read_motion():
                    page.wait_for_timeout(150)
                    chunks = []
                    while not self.events.empty():
                        chunks.append(self.events.get_nowait())
                    return chunks

                def set_slider(name, value):
                    page.locator('#'+name).evaluate("""(el, value) => {
                        el.value = value;
                        for (const k of ['input','change']) el.dispatchEvent(new Event(k));
                    }""",value)

                self.assertEqual(page.locator('#gainValue').inner_text(),'1.4×')
                set_slider('glide',0)
                swipe(550, 526)
                small = read_motion()
                self.assertEqual(sum(small), -84)
                self.assertGreater(len(small), 1)
                set_slider('gain',20)
                swipe(550, 526)
                down = sum(read_motion())
                swipe(350, 374)
                up = sum(read_motion())
                self.assertEqual((down,up), (-120,120))
                page.goto(self.service.link, wait_until="networkidle")
                page.get_by_text("已连接",exact=True).wait_for()
                self.assertEqual(page.locator('#gainValue').inner_text(),'2.0×')
                self.assertEqual(page.locator('#glideValue').inner_text(),'关闭')
                page.locator('#defaults').click()
                self.assertEqual(page.locator('#glideValue').inner_text(),'50%')

                def flick(hold=False):
                    move("touchStart",500)
                    for y in (475,450,425,400):
                        page.wait_for_timeout(12)
                        move("touchMove",y)
                    if hold:
                        page.wait_for_timeout(120)
                    move("touchEnd")

                flick(True)
                self.assertEqual(sum(read_motion()), -350)
                flick()
                page.locator('#pad.gliding').wait_for()
                page.wait_for_timeout(90)
                move("touchStart",400)
                move("touchEnd")
                self.assertLess(sum(read_motion()), -350)
                self.assertEqual(read_motion(), [])
                flick()
                page.locator('#pad.gliding').wait_for()
                page.locator('#pad.gliding').wait_for(state="detached", timeout=2500)
                extra = read_motion()
                self.assertLess(sum(extra), -350)
                self.assertTrue(all(a<0 for a in extra))
                self.assertEqual(read_motion(), [])
                flick()
                page.locator('#pad.gliding').wait_for()
                page.get_by_text("暂停",exact=True).click()
                wait_for(lambda: self.service.session.active is None)
                read_motion()
                swipe(550, 350)
                page.wait_for_timeout(100)
                self.assertTrue(self.events.empty())
                page.get_by_text("继续",exact=True).click()
                page.get_by_text("已连接",exact=True).wait_for()
                page.goto(self.service.url, wait_until="networkidle")
                page.locator("#pin").fill(self.service.session.pin)
                page.get_by_role("button", name="连接",exact=True).click()
                page.get_by_text("已连接",exact=True).wait_for()
                for width,height in [(320,568),(844,390),(390,844)]:
                    page.set_viewport_size({"width":width,"height":height})
                    self.assertLessEqual(page.locator("body").evaluate("b => b.scrollHeight"), height+1)
                    self.assertGreater(page.locator("#pad").bounding_box()["height"],150)
                self.assertFalse(errors, errors)
                # 浏览器向下为正，方向与 Windows 的滚轮值相反。
                target = browser.new_page()
                target.set_content("<main style='height:3000px'>scroll test</main>")
                target.mouse.move(200,200)
                target.mouse.wheel(0,-down)
                target.wait_for_function("scrollY > 0", timeout=3000)
                target.mouse.wheel(0,-up)
                target.wait_for_function("scrollY === 0", timeout=3000)
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
