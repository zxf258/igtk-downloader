# -*- coding: utf-8 -*-
"""
守护进程：每 20 秒检查手机服务(8890)和下载器隧道，掉了自动拉起。
开机让它常驻，就不用管服务掉线的问题了。
"""
import os, sys, time, subprocess, socket, urllib.request
sys.dont_write_bytecode = True  # 铁律：不生成 __pycache__

# 单实例锁：防止开机自启 + 手动启动导致多个守护进程
LOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guardian.lock")
if os.path.exists(LOCK):
    try:
        old_pid = int(open(LOCK, encoding="utf-8").read().strip())
        # 检查该 PID 是否还活着
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, old_pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if h:
            ctypes.windll.kernel32.CloseHandle(h)
            sys.exit(0)  # 已有一个守护在跑，直接退出
    except Exception:
        pass
with open(LOCK, "w", encoding="utf-8") as f:
    f.write(str(os.getpid()))

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import config

_cfg = config.load()
# 用当前 Python 解释器（pythonw 版）拉起子进程，自动适配任何机器
PY = sys.executable
_pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
PYW = _pyw if os.path.exists(_pyw) else sys.executable
CF = config.find_cloudflared()
TUNNEL_CFG = _cfg.get("tunnel_config", "")   # 隧道配置文件路径（可选，留空则不自动拉隧道）
TUNNEL_NAME = _cfg.get("tunnel_name", "igtk-downloader")
LOG = os.path.join(BASE, "guardian.log")
CHECK_INTERVAL = 20


def log(msg):
    line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + msg
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def port_open(host, port, timeout=2):
    try:
        s = socket.create_connection((host, port), timeout=timeout)
        s.close()
        return True
    except Exception:
        return False


def tunnel_ok():
    """查隧道是否有活动连接"""
    try:
        out = subprocess.run([CF, "tunnel", "info", TUNNEL_NAME],
                             capture_output=True, text=True, timeout=20,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        text = (out.stdout or "") + (out.stderr or "")
        return "does not have any active connection" not in text and "CONNECTOR ID" in text
    except Exception:
        return False


def start_detached(cmd, cwd=None):
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    subprocess.Popen(cmd, cwd=cwd, creationflags=flags,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL)
    return True


def main():
    log("守护进程启动，每 %d 秒检查一次" % CHECK_INTERVAL)
    while True:
        try:
            # 手机服务
            if not port_open("127.0.0.1", 8890):
                log("手机服务掉线，正在拉起...")
                start_detached([PYW, os.path.join(BASE, "phone_server.py")], cwd=BASE)
                time.sleep(3)
                log("手机服务已拉起: " + ("OK" if port_open("127.0.0.1", 8890) else "失败"))
            # 下载器界面（本地窗口服务，可选）
            if not port_open("127.0.0.1", 8765):
                log("下载器界面掉线，正在拉起...")
                start_detached([PYW, os.path.join(BASE, "gui.py")], cwd=BASE)
                time.sleep(3)
            # 隧道（只有配置了隧道配置文件才管理）
            if TUNNEL_CFG and CF and os.path.exists(TUNNEL_CFG):
                if not tunnel_ok():
                    log("下载器隧道掉线，正在拉起...")
                    start_detached([CF, "tunnel", "--config", TUNNEL_CFG, "run", TUNNEL_NAME])
                    time.sleep(6)
                    log("隧道已拉起: " + ("OK" if tunnel_ok() else "失败(下轮重试)"))
        except Exception as e:
            log("检查异常: " + str(e)[:200])
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
