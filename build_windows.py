"""用独立构建环境打包，验证通过后才将成品复制到项目根目录。"""
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / ".build4"
DIST = BUILD / "dist"
NAME = "轻滑"


def build():
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--onefile", "--windowed", "--noupx",
        "--noconfirm", "--log-level", "WARN", "--name", NAME,
        "--distpath", str(DIST), "--workpath", str(BUILD / "work"),
        "--specpath", str(BUILD), "--icon", str(ROOT / "qinghua.ico"),
        "--add-data", str(ROOT / "pad.html") + ":.",
        "--add-data", str(ROOT / "touchpad.js") + ":.",
        "--add-data", str(ROOT / "qinghua.ico") + ":.",
        "--collect-submodules", "uvicorn", "--hidden-import", "websockets.legacy.server",
        "--hidden-import", "websockets.sync.client",
        "--exclude-module", "cv2", "--exclude-module", "numpy",
        str(ROOT / "desktop.py"),
    ], cwd=ROOT, check=True)
    exe = DIST / (NAME + ".exe")
    subprocess.run([str(exe), "--self-test"], cwd=BUILD, check=True, timeout=60)
    out = ROOT / exe.name
    if out.exists():
        print("根目录保留之前的版本。新版本已在构建目录通过自检", exe)
    else:
        shutil.copy2(exe, out)
        print("已通过独立启动和托盘自检", out)


if __name__ == "__main__":
    build()
