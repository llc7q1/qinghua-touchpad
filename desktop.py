"""轻滑的 Windows 配对窗口。关闭配对窗口可收至托盘，完全退出才释放服务。"""
import ipaddress
import socket
import tkinter as tk
from tkinter import ttk

import sys
from tkinter import messagebox
import psutil

from receiver import Receiver


def networks():
    options = []
    private = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
    for name, addresses in psutil.net_if_addrs().items():
        for address in addresses:
            if address.family != socket.AF_INET:
                continue
            ip = ipaddress.ip_address(address.address)
            if not any(ip in net for net in private):
                continue
            # 代理和 WSL 也可能提供私网地址，不能把默认路由直接当作 Wi-Fi。
            lower = name.lower()
            if any(tag in lower for tag in ("tun", "tap", "vmware", "wsl", "virtualbox", "vpn")):
                continue
            rank = 0 if any(tag in lower for tag in ("wlan", "wifi", "wi-fi", "无线")) else 1
            # 校园网和移动热点同时存在时，只优先选 Wi-Fi Direct 的常用共享地址。
            if str(ip) == "192.168.137.1" and lower.startswith(("本地连接*", "local area connection*", "local area connection *")):
                rank, name = -1, "移动热点 · " + name
            options.append((rank, name, str(ip)))
    return {f"{name}   ·   {ip}": ip for _, name, ip in sorted(options)}


def qr_pixels(link):
    # 全程本地生成，保留白色静区，按整数倍放大以免二维码模糊。
    import cv2
    import numpy as np
    pixels = cv2.QRCodeEncoder_create().encode(link)
    bordered = np.pad(pixels, 3, constant_values=255)
    scale = max(1, 265 // len(bordered))
    return bordered.repeat(scale, 0).repeat(scale, 1)


def qr_ppm(link):
    # 打包版使用纯 Python 编码，源码版仍可复用原有的 OpenCV 环境。
    try:
        import qrcode
    except ImportError:
        pixels = qr_pixels(link)
        size = len(pixels)
        data = pixels.repeat(3, axis=1).tobytes()
    else:
        qr = qrcode.QRCode(border=4)
        qr.add_data(link)
        qr.make(fit=True)
        grid = qr.get_matrix()
        scale = max(1, 265 // len(grid))
        size = len(grid) * scale
        data = b"".join(b"".join((b"\x00" if dot else b"\xff") * (scale * 3)
                                for dot in row) * scale for row in grid)
    return f"P6\n{size} {size}\n255\n".encode() + data


BG, FG, MINT = "#111818", "#eff6f2", "#a7edbe"


class Window:
    def __init__(self, root, choices=None, factory=Receiver):
        self.root, self.factory, self.receiver = root, factory, None
        self.tray = None
        self.closing = False
        self.prompt = None
        root.title("轻滑 4.2  ·  手机触控板")
        root.configure(bg=BG, padx=22, pady=12)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.request_close)
        root.bind("<Map>", self.on_map, add="+")
        root.bind("<Unmap>", self.on_minimize, add="+")
        self.label("轻滑 4.2   /   手机触控板", 15, FG, "bold")
        self.status = self.label("", 11, MINT)
        self.detect = networks if choices is None else lambda: choices
        self.choices = self.detect()
        self.net = ttk.Combobox(root, width=36, state="readonly", values=list(self.choices))
        self.net.pack(fill="x", pady=(6, 12))
        if self.choices:
            self.net.current(0)
        self.qr = tk.Label(root, bg=BG, fg=FG, font=("Microsoft YaHei UI", 11))
        self.qr.pack()
        self.url = self.label("", 11, FG)
        self.pin = self.label("", 12, MINT, "bold")
        self.help = self.label("手机连接同一可信网络，用系统相机扫码。\n也可在浏览器输入上方地址，再填配对码。", 10, "#c4d4cc")
        self.toggle = tk.Button(root, text="停止连接", command=self.toggle_service,
                                bg=MINT, fg=BG, relief="flat", font=("Microsoft YaHei UI", 11, "bold"))
        self.toggle.pack(fill="x", ipady=5, pady=(10, 0))
        tk.Button(root, text="切换网络后，重新识别并配对", command=self.refresh,
                  bg=BG, fg=MINT, relief="flat", font=("Microsoft YaHei UI", 10)).pack()
        self.hide_btn = tk.Button(root, text="收至托盘", command=self.hide, bg="#294139",
                                  fg=FG, relief="flat", font=("Microsoft YaHei UI", 10))
        self.hide_btn.pack(fill="x", pady=(4, 0), ipady=3)
        self.tray_note = self.label("－ 最小化到任务栏    × 选择收至托盘或退出", 9, "#b4c8bf")
        self.start()
        self.poll()

    def refresh(self):
        self.stop()
        self.choices = self.detect()
        self.net.config(values=list(self.choices))
        self.net.set(next(iter(self.choices), ""))
        self.start()

    def label(self, text, size, color, weight="normal"):
        widget = tk.Label(self.root, text=text, bg=BG, fg=color, wraplength=395,
                          font=("Microsoft YaHei UI", size, weight))
        widget.pack(pady=2)
        return widget

    def start(self):
        if not self.net.get():
            self.status.config(text="未找到私网地址，请连接 Wi-Fi 后重新打开")
            self.toggle.config(text="重新检测", command=self.refresh)
            self.help.config(text="也可以让电脑连接手机的个人热点。")
            return
        try:
            self.receiver = self.factory(self.choices[self.net.get()])
            self.image = tk.PhotoImage(data=qr_ppm(self.receiver.link), format="PPM")
            self.qr.config(image=self.image, text="")
            self.url.config(text=self.receiver.url)
            self.pin.config(text="手动配对码   " + self.receiver.session.pin)
            self.net.config(state="disabled")
            self.toggle.config(text="停止连接", command=self.toggle_service)
            if self.net.get().startswith("移动热点"):
                self.help.config(text="手机连上电脑的移动热点后，再扫上方二维码。\n也可用手机浏览器打开上方地址，输入配对码。")
            else:
                self.help.config(text="手机连接同一可信网络，用系统相机扫码。\n校园网超时可改连电脑热点，再点下方重新识别。")
        except Exception as exc:
            self.stop()
            self.status.config(text=f"启动失败 · {exc}")

    def poll(self):
        if self.receiver:
            session = self.receiver.session
            if session.stopped.is_set():
                self.stop()
                self.status.config(text="服务已退出，请重新启动")
            elif session.active is not None:
                mode = "触控板" if session.trackpad else "专用滚动"
                self.status.config(text=f"已连接 · {mode} · {session.count / 120:.2f} 格")
            else:
                self.status.config(text=session.error or "等待手机扫码")
        if self.tray:
            state = "已停止"
            if self.receiver:
                s = self.receiver.session
                state = ("触控板" if s.trackpad else "专用滚动") if s.active else "等待扫码"
            self.tray.update("轻滑 · " + state)
        if not self.closing:
            self.root.after(250, self.poll)

    def stop(self):
        if self.receiver:
            self.receiver.stop()
            self.receiver = None
        self.net.config(state="readonly")
        self.qr.config(image="", text="可选择其他网卡后重新启动")
        self.url.config(text="")
        self.pin.config(text="")
        self.status.config(text="已停止，原配对码已失效")
        self.toggle.config(text="重新启动")

    def toggle_service(self):
        self.stop() if self.receiver else self.start()

    def attach_tray(self, name=None):
        from tray import ICON, NAME, Tray
        self.root.iconbitmap(ICON)
        self.tray = Tray(self, name or NAME)


    def request_close(self):
        # 等窗口管理器处理完系统关闭消息，再显示选择框。取消不会重置当前配对。
        if not self.closing:
            self.root.after_idle(self.ask_close)

    def ask_close(self):
        if self.closing:
            return
        if self.prompt:
            self.prompt.lift()
            self.prompt.focus_force()
            return
        if self.root.state() != "normal":
            self.show()
        dlg = self.prompt = tk.Toplevel(self.root)
        dlg.withdraw()
        dlg.transient(self.root)
        dlg.title("关闭轻滑")
        dlg.configure(bg=BG, padx=22, pady=18)
        dlg.resizable(False, False)
        dlg.protocol("WM_DELETE_WINDOW", self.cancel_close)
        dlg.bind("<Escape>", lambda event: self.cancel_close())
        to_tray = bool(self.tray and self.tray.active)
        target = "收至托盘" if to_tray else "最小化到任务栏"
        tk.Label(dlg, text="要继续在后台运行吗？", font=("Microsoft YaHei UI", 13, "bold"),
                 bg=BG, fg=FG).pack(anchor="w")
        tk.Label(dlg, text=f"{target}可保留手机连接。\\n退出后将断开连接，下次启动需重新扫码。",
                 justify="left", font=("Microsoft YaHei UI", 10), bg=BG, fg="#c4d4cc").pack(
                     anchor="w", pady=(8, 16))
        self.keep_btn = tk.Button(dlg, text=target, command=self.hide, bg=MINT,
                                  fg=BG, relief="flat", font=("Microsoft YaHei UI", 11, "bold"))
        self.keep_btn.pack(fill="x", ipady=4)
        self.quit_btn = tk.Button(dlg, text="退出轻滑", command=self.close, bg="#293534",
                                  fg="#ffd0bb", relief="flat", font=("Microsoft YaHei UI", 10))
        self.quit_btn.pack(fill="x", pady=(8,0), ipady=4)
        self.keep_btn.bind("<Return>", lambda event: self.keep_btn.invoke())
        self.quit_btn.bind("<Return>", lambda event: self.quit_btn.invoke())
        dlg.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width()-dlg.winfo_reqwidth())//2
        y = self.root.winfo_rooty() + (self.root.winfo_height()-dlg.winfo_reqheight())//2
        dlg.geometry(f"+{x}+{y}")
        dlg.deiconify()
        dlg.grab_set()
        self.keep_btn.focus_set()

    def cancel_close(self):
        if self.prompt is not None:
            dlg, self.prompt = self.prompt, None
            dlg.grab_release()
            dlg.destroy()

    def on_map(self, event):
        if event.widget == self.root and self.receiver and self.root.state() == "normal":
            self.receiver.session.background = False

    def on_minimize(self, event):
        # 原生最小化保持任务栏窗口，不能再调用 withdraw。
        if event.widget == self.root and self.receiver and self.root.state() == "iconic":
            self.receiver.session.background = True

    def hide(self):
        if self.closing:
            return
        self.cancel_close()
        if self.receiver:
            self.receiver.session.background = True
        if self.tray and self.tray.active:
            self.root.withdraw()
        elif self.root.state() != "iconic":
            self.tray_note.config(text="托盘不可用，× 可选择最小化或退出")
            self.root.iconify()

    def show(self):
        if self.closing:
            return
        if self.receiver:
            self.receiver.session.background = False
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.focus_force()
        if self.prompt:
            self.prompt.lift()
            self.keep_btn.focus_set()

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.cancel_close()
        try:
            self.stop()
        finally:
            try:
                if self.tray:
                    self.tray.close()
            finally:
                self.root.destroy()


def main():
    from tray import acquire
    lock = acquire()
    if lock is None:
        return
    root = tk.Tk()
    app = Window(root)
    try:
        app.attach_tray()
    except Exception:
        # 托盘不可用时，始终保留显式的退出途径。
        app.hide_btn.config(text="最小化")
        app.tray_note.config(text="托盘不可用，× 可选择最小化或退出")
    try:
        root.mainloop()
    finally:
        if not app.closing:
            app.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        from check_desktop import run_check
        sys.exit(run_check(Window))
    try:
        main()
    except Exception as exc:
        messagebox.showerror("轻滑 · 启动失败", str(exc))
        sys.exit(1)
