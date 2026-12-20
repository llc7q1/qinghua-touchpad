"""仅处理已配对触控板的固定操作。测试时注入记录函数，绝不操作桌面。"""
import asyncio
import ctypes as c
import re
import time


class MouseInput(c.Structure):
    _fields_ = [("dx", c.c_int32), ("dy", c.c_int32), ("mouseData", c.c_uint32),
                ("flags", c.c_uint32), ("time", c.c_uint32), ("extra", c.c_size_t)]


class KeyboardInput(c.Structure):
    _fields_ = [("vk", c.c_uint16), ("scan", c.c_uint16), ("flags", c.c_uint32),
                ("time", c.c_uint32), ("extra", c.c_size_t)]


class Payload(c.Union):
    _fields_ = [("mouse", MouseInput), ("keyboard", KeyboardInput)]


class Input(c.Structure):
    _anonymous_ = ("payload",)
    _fields_ = [("type", c.c_uint32), ("payload", Payload)]


def mouse(flags, dx=0, dy=0, data=0):
    return Input(0, Payload(mouse=MouseInput(dx, dy, data, flags, 0, 0)))


def key(vk, up=False):
    # 2 是 KEYEVENTF_KEYUP，Win 键还需要扩展键标志。
    flags = (2 if up else 0) | int(vk == 0x5B)
    return Input(1, Payload(keyboard=KeyboardInput(vk, 0, flags, 0, 0)))


CTRL, SHIFT, ALT, WIN, TAB = 17, 16, 18, 91, 9
CHORDS = {
    "copy": (CTRL, 67), "paste": (CTRL, 86), "undo": (CTRL, 90),
    "shot": (WIN, SHIFT, 83), "next": (ALT, TAB), "prev": (ALT, SHIFT, TAB),
}
USER = c.WinDLL("user32", use_last_error=True)


def packets(command, x=0, y=0):
    if command == "move":
        return [mouse(1, x, y)]
    if command == "side":
        return [mouse(0x1000, data=x)]
    if command in ("left", "right", "down", "up"):
        flags = {"left": (2, 4), "right": (8, 16), "down": (2,), "up": (4,)}
        return [mouse(f) for f in flags[command]]
    if command in ("zoom+", "zoom-"):
        return [key(CTRL), mouse(0x800, data=120 if command == "zoom+" else -120), key(CTRL, True)]
    keys = CHORDS[command]
    return [key(k) for k in keys] + [key(k, True) for k in reversed(keys)]


def native(command, x=0, y=0):
    # 避免将手机点击和快捷键意外叠到电脑上按住的修饰键上。
    if command not in ("move", "up") and any(USER.GetAsyncKeyState(k) & 0x8000
                                             for k in (SHIFT, CTRL, ALT, WIN, 92)):
        return False
    events = packets(command, x, y)
    size = c.sizeof(Input)
    sent = USER.SendInput(len(events), (Input * len(events))(*events), size)
    if sent != len(events):
        # 部分写入时仅补发本批次可能未配对的释放事件。
        if sent:
            for event in events[sent:]:
                if (event.type == 1 and event.keyboard.flags & 2) or (event.type == 0 and event.mouse.flags in (4,16)):
                    USER.SendInput(1, c.byref(event), size)
        raise OSError("Windows 未接收操作，请检查目标窗口权限")
    return True


class Controls:
    """每条连接独立管理模式和左键。事件循环上的超时器可收回失联的拖动。"""
    def __init__(self, emit, fail):
        self.emit, self.fail = emit, fail
        self.enabled = False
        self.drag = False
        self.timer = None
        self.last_action = 0.0

    def release(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if self.drag:
            self.emit("up")
            self.drag = False

    def expire(self):
        try:
            self.release()
        except OSError:
            self.fail()

    def renew(self):
        if self.timer:
            self.timer.cancel()
        self.timer = asyncio.get_running_loop().call_later(1.2, self.expire)

    def handle(self, msg):
        if msg in ("pad", "scroll", "stop"):
            self.release()
            if msg != "stop":
                self.enabled = msg == "pad"
            return True
        if not self.enabled:
            return False
        if msg in ("up", "keep", "down"):
            if msg == "up":
                self.release()
            elif msg == "down" and not self.drag:
                self.drag = self.emit("down") is not False
            if self.drag:
                self.renew()
            return True
        move = re.fullmatch(r"move (-?[0-9]{1,3}) (-?[0-9]{1,3})", msg)
        if move:
            x, y = map(int, move.groups())
            if max(abs(x), abs(y)) > 480:
                return False
            if self.drag:
                self.renew()
            self.emit("move", x, y)
            return True
        side = re.fullmatch(r"side (-?[0-9]{1,3})", msg)
        if side and abs(int(side[1])) <= 360:
            self.emit("side", int(side[1]))
            return True
        if msg not in CHORDS and msg not in ("left", "right", "zoom+", "zoom-"):
            return False
        self.release()
        now = time.monotonic()
        if now - self.last_action >= .03:
            self.emit(msg)
            self.last_action = now
        return True
