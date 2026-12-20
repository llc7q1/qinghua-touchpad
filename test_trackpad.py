"""第三阶段隔离测试。所有输入只送到列表，不发送给 Windows。"""
import ctypes
import time
import unittest
from websockets.sync.client import connect
from websockets.exceptions import ConnectionClosed
from controls import packets, CHORDS
from receiver import Receiver
from test_pad import wait_for


class TrackTests(unittest.TestCase):
    def setUp(self):
        self.events, self.scroll = [], []
        self.server = Receiver("127.0.0.1", self.scroll.append,
                               emit=lambda *args: self.events.append(args))
        self.addCleanup(self.server.stop)

    def pair(self):
        ws = connect("ws://" + self.server.host + "/pad", origin=self.server.url, proxy=None)
        self.addCleanup(ws.close)
        ws.send(self.server.session.token)
        self.assertEqual(ws.recv(timeout=2), "ready")
        return ws

    def test_mode_and_limits(self):
        for msgs in [("left",), ("pad","move -481 1"), ("pad","anything"), ("pad","scroll","copy")]:
            ws = self.pair()
            for msg in msgs:
                ws.send(msg)
            with self.assertRaises(ConnectionClosed):
                ws.recv(timeout=2)
            self.assertEqual(ws.close_code, 4400)
            wait_for(lambda: self.server.session.active is None)
        self.assertEqual(self.events, [])

    def test_drag_release(self):
        for reason in ("timeout", "stop", "scroll", "disconnect"):
            self.events.clear()
            ws = self.pair()
            ws.send("pad")
            ws.send("down")
            ws.send("keep")
            wait_for(lambda: len(self.events) == 1)
            if reason == "disconnect":
                ws.close()
            elif reason != "timeout":
                ws.send(reason)
            wait_for(lambda: len(self.events) >= 2)
            ws.close()
            wait_for(lambda: self.server.session.active is None)
            self.assertEqual(self.events, [("down",), ("up",)])

    def test_packets(self):
        for command, codes in CHORDS.items():
            events = packets(command)
            self.assertEqual([e.keyboard.vk for e in events], list(codes)+list(reversed(codes)))
            self.assertEqual([bool(e.keyboard.flags & 2) for e in events],
                             [False]*len(codes)+[True]*len(codes))
        for cmd, delta in [("zoom+",120),("zoom-",-120)]:
            a,b,c = packets(cmd)
            self.assertEqual((a.keyboard.vk,b.mouse.flags,c.keyboard.flags),(17,2048,2))
            self.assertEqual(ctypes.c_int32(b.mouse.mouseData).value,delta)
        self.assertEqual([e.mouse.flags for e in packets("left")],[2,4])
        self.assertEqual([e.mouse.flags for e in packets("right")],[8,16])
        m = packets("move", -6, 8)[0].mouse
        self.assertEqual((m.dx,m.dy,m.flags),(-6,8,1))
        self.assertEqual(packets("side",30)[0].mouse.flags,4096)

    def test_real_touch(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="msedge",headless=True,timeout=15000)
            try:
                self.exercise(b)
            finally:
                b.close()

    def exercise(self,b):
        p = b.new_page(viewport={"width":390,"height":844}, is_mobile=True, has_touch=True)
        p.set_default_timeout(4000)
        errors = []
        p.on("pageerror",lambda err: errors.append(str(err)))
        p.goto(self.server.link, wait_until="networkidle")
        p.get_by_text("已连接",exact=True).wait_for()
        self.assertEqual(p.locator('#scrollMode').get_attribute('aria-pressed'),'true')
        p.locator('#trackMode').tap()
        p.locator('#how').tap()
        p.locator('#dismiss').tap()
        wait_for(lambda: self.server.session.trackpad)
        cdp = p.context.new_cdp_session(p)

        def touch(kind,*points):
            data = [dict(x=x,y=y,id=i+1) for i,(x,y) in enumerate(points)]
            cdp.send("Input.dispatchTouchEvent", {"type":"touch"+kind,"touchPoints":data})
            p.wait_for_timeout(45)

        def stroke(start, end=None):
            self.events.clear()
            touch("Start",*start)
            if end:
                touch("Move",*end)
            touch("End")
            return [e[0] for e in self.events]

        a = [(140,320)]
        pair = [(120,300),(220,300)]
        self.assertEqual(stroke(a, [(160,340)]), ["move"])
        self.assertEqual(self.events[0][1:],(36,36))
        self.assertEqual(stroke(a), ["left"])
        self.assertEqual(stroke(a, [(170,320)]), ["down","move","up"])
        self.assertEqual(stroke(pair), ["right"])
        self.assertEqual(stroke(pair,[(100,300),(240,300)]), ["zoom+"])
        self.assertEqual(stroke(pair,[(140,300),(200,300)]), ["zoom-"])
        self.assertEqual(stroke(pair,[(140,300),(240,300)]), ["side"])
        self.assertLess(self.events[0][1],0)
        for dx,name in [(-68,"next"),(68,"prev")]:
            trio = [(100,300),(175,300),(250,300)]
            self.assertEqual(stroke(trio,[(x+dx,y) for x,y in trio]),[name])
        touch("Start",*pair)
        touch("Move",(120,276),(220,276))
        p.wait_for_timeout(110)
        touch("End")
        p.wait_for_timeout(130)
        self.assertEqual(sum(self.scroll),-84)
        self.scroll.clear()
        # 以输入事件的时间戳定义一次快速甩动，避免测试机调度延迟被判为按住再松手。
        then = time.time()
        for step,pos in enumerate((300,270,240,210,None)):
            kind = "touchStart" if step == 0 else ("touchEnd" if pos is None else "touchMove")
            points = [] if pos is None else [dict(x=120,y=pos,id=1), dict(x=220,y=pos,id=2)]
            cdp.send("Input.dispatchTouchEvent", {"type":kind, "touchPoints":points,
                                                  "timestamp":then+step*.020})
            p.wait_for_timeout(20)
        p.locator('#pad.gliding').wait_for()
        p.wait_for_timeout(80)
        self.assertEqual(stroke(a),[])
        p.wait_for_timeout(120)
        n = len(self.scroll)
        self.assertLess(sum(self.scroll),-315)
        p.wait_for_timeout(100)
        self.assertEqual(len(self.scroll),n)
        for name in ("copy","paste","undo","shot","prev","next"):
            p.locator(f'[data-key="{name}"]').tap()
            p.wait_for_timeout(60)
            self.assertEqual(self.events[-1],(name,))
        self.assertEqual(stroke(a),["left"])
        touch("Start",*a)
        p.wait_for_timeout(230)
        self.assertEqual(self.events[-1],("down",))
        touch("Cancel")
        self.assertEqual(self.events[-1],("up",))
        for width,height in [(320,568),(844,390),(390,844)]:
            p.set_viewport_size({"width":width,"height":height})
            self.assertGreater(p.locator("#pad").bounding_box()["height"],150)
            self.assertTrue(p.evaluate("document.body.scrollHeight <= innerHeight + 1 && document.body.scrollWidth <= innerWidth + 1"))
        p.locator('#scrollMode').tap()
        wait_for(lambda: not self.server.session.trackpad)
        self.assertEqual(stroke(a),[])
        self.assertEqual(errors,[])


if __name__ == "__main__":
    unittest.main(verbosity=2)
