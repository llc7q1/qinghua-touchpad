# 轻滑 · QingHua Touchpad

用手机浏览器给 Windows 加一块无线触控板。左手在手机上滑动翻页，右手照常用鼠标。需要移动光标、拖选文字时，切到「触控板」就能继续操作。

**[下载 Windows x64 便携版](https://github.com/llc7q1/qinghua-touchpad/releases/latest/download/QingHua-Windows-x64.zip)** · [版本记录与校验值](https://github.com/llc7q1/qinghua-touchpad/releases/latest) · [完整使用说明](使用说明.md) · [English](#english)

<p align="center">
  <img src="docs/scroll.png" alt="专用滚动模式，带灵敏度和惯性滑杆" width="290">
  &nbsp;&nbsp;
  <img src="docs/touchpad.png" alt="触控板模式，带常用快捷键和光标速度滑杆" width="290">
</p>

## 开始使用

1. 将电脑和手机连到允许设备互访的可信网络。如果校园网或访客 Wi-Fi 下打不开页面，可让手机连接电脑的移动热点。
2. 下载并解压上面的 ZIP，双击 **轻滑.exe**。免安装，无需另装 Python。使用源码请看下方开发说明。
3. 用手机相机扫描电脑上的二维码，在浏览器打开。也可以输入窗口显示的完整地址和八位配对码。
4. 在电脑上把鼠标放在长网页的正文区域，手机单指向上滑动，页面就会往下翻。

**只在可信网络使用。** 配对后手机可以移动光标、点击、拖动和触发快捷键。传输使用未加密的 HTTP 和 WebSocket，请勿转发端口到公网或分享配对码。程序不会把屏幕、剪贴板内容上传给手机。离开电脑前选择「停止连接」或「退出轻滑」。

## 两种模式

| 场景 | 操作 |
| --- | --- |
| 浏览长网页、论文 | 专用滚动模式下单指慢拖微调，快速甩动后有惯性，轻触即可刹停 |
| 移动与选择 | 触控板模式下单指移动，轻点左击，双击后按住拖动，双指轻点右击 |
| 看表格或地图 | 双指平移可纵向或横向滚动，张开或捏合可放缩，取决于应用支持 |
| 切换与编辑 | 三指横滑切换应用，也可点快捷栏复制、粘贴、撤销或截图 |

电脑端点 **－** 最小化到任务栏，点 **×** 选择收至托盘或退出。点击「收至托盘」后保持手机连接，重新双击 EXE 可以恢复原窗口。手机锁屏或切后台可能暂停控制。

## 开发与测试

运行环境为 Windows x64，使用带 Tk 的 Python 3.13。以下命令在仓库根目录的 PowerShell 中执行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -X utf8 desktop.py
```

构建便携版前安装锁定的构建依赖。脚本会在本机回环地址验证托盘、配对与后台操作，成品位于 `.build4\dist\轻滑.exe`。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -B -X utf8 build_windows.py
```

自动化测试使用已安装的 Microsoft Edge，鼠标和键盘操作由测试记录器接收。需要 Windows 交互式桌面会话。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -B -X utf8 -m unittest -v test_pad test_trackpad test_background
```

`verify_wheel.py` 是独立手工验证工具，仅在临时测试窗口位于前台且指针在该窗口内时发送真实滚轮输入。

欢迎通过 [Issues](https://github.com/llc7q1/qinghua-touchpad/issues) 反馈问题。请注明操作系统、浏览器、使用模式和复现步骤，截图请遮盖二维码、配对码和网络地址。

## English

QingHua turns a phone browser into a wireless scroll pad or touchpad for Windows. Download the [portable Windows x64 ZIP](https://github.com/llc7q1/qinghua-touchpad/releases/latest/download/QingHua-Windows-x64.zip), extract it, run **轻滑.exe** and scan the QR code. The interface is in Simplified Chinese. No phone app or cloud account is needed.

Use a trusted local network or a Windows mobile hotspot. The connection uses unencrypted HTTP and WebSocket. A paired phone can control the mouse and trigger a fixed set of shortcuts. Keep pairing details private and never expose the service to the internet.

## 许可证

项目代码采用 [MIT](LICENSE) 许可证。第三方组件的许可声明见 [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt)。
