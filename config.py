# -*- coding: utf-8 -*-
"""
全局配置：路径自动探测 + 使用者可配置项。

设计原则：
1. 所有因人而异的路径（Python / Chrome / ffmpeg / curl）自动探测，找不到再让用户填。
2. 所有与个人账号绑定的值（公网域名、隧道名）从 config.json 读取，仓库里只放示例。
3. 优先级：config.json > 自动探测 > 内置默认值。
"""
import os
import sys
import json
import shutil

sys.dont_write_bytecode = True

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE, "config.json")

# ---------- 默认配置（仓库安全值，不含任何个人信息） ----------
DEFAULTS = {
    # 你的公网域名（Cloudflare 隧道绑定的域名），例如 "dl.example.com"
    # 留空则手机端网页会用本机局域网 IP，公网功能需填好后才可用
    "public_host": "",
    # Cloudflare 隧道名称（在 cloudflared 后台创建时填的名字）
    "tunnel_name": "igtk-downloader",
    # cloudflared 隧道配置文件路径（config.yml）。留空则不启用自动隧道管理。
    # 只用本地下载（Windows 下载器 + Chrome 插件）的人不需要填。
    "tunnel_config": "",
    # 本地网页下载器端口（一般不用改）
    "port_gui": 8765,
    # 手机服务端口（一般不用改）
    "port_phone": 8890,
    # 采集用的本地代理地址。IG/TK 需要能访问外网；留空则直连。
    # 例如 "http://127.0.0.1:7890"（Clash 默认）或 "http://127.0.0.1:10809"（v2rayN 默认）
    "proxy": "",
    # ffmpeg 路径。留空则自动探测（PATH / 常见安装位置）。
    "ffmpeg": "",
    # Chrome 路径。留空则自动探测。
    "chrome": "",
    # Python 路径（bat 用）。留空则自动探测系统 python。
    "python": "",
}


def load():
    cfg = dict(DEFAULTS)
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                user = json.load(f)
            if isinstance(user, dict):
                cfg.update({k: v for k, v in user.items() if k in DEFAULTS})
        except Exception:
            pass
    return cfg


def save(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


# ---------- 路径自动探测 ----------
def find_chrome(cfg=None):
    """探测 Chrome 可执行文件"""
    cfg = cfg or load()
    p = cfg.get("chrome", "")
    if p and os.path.exists(p):
        return p
    candidates = [
        os.environ.get("CHROME_PATH", ""),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    found = shutil.which("chrome") or shutil.which("google-chrome") or shutil.which("chromium")
    return found or ""


def find_ffmpeg(cfg=None):
    """探测 ffmpeg：PATH → 常见安装位置 → 剪映内置"""
    cfg = cfg or load()
    p = cfg.get("ffmpeg", "")
    if p and os.path.exists(p):
        return p
    found = shutil.which("ffmpeg")
    if found:
        return found
    local = os.path.expandvars(r"%LOCALAPPDATA%")
    candidates = [
        os.path.join(local, "JianyingPro", "Apps"),  # 剪映目录特殊处理
    ]
    # 剪映 ffmpeg 版本目录会变，动态找
    jy = os.path.join(local, "JianyingPro", "Apps")
    if os.path.isdir(jy):
        for d in sorted(os.listdir(jy), reverse=True):
            exe = os.path.join(jy, d, "ffmpeg.exe")
            if os.path.exists(exe):
                return exe
    return ""


def find_python(cfg=None):
    """探测 Python（供 bat/文档提示用，主要靠 PATH）"""
    cfg = cfg or load()
    p = cfg.get("python", "")
    if p and os.path.exists(p):
        return p
    return sys.executable or shutil.which("python") or shutil.which("pythonw") or "python"


def find_curl():
    """探测 curl"""
    c = shutil.which("curl")
    if c:
        return c
    for p in (r"C:\Windows\System32\curl.exe", r"C:\Windows\SysWOW64\curl.exe"):
        if os.path.exists(p):
            return p
    return "curl"


def find_cloudflared():
    """探测 cloudflared 可执行文件"""
    c = shutil.which("cloudflared")
    if c:
        return c
    for p in (
        os.path.expandvars(r"%LOCALAPPDATA%\cloudflared\cloudflared.exe"),
        r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
        r"C:\Program Files\cloudflared\cloudflared.exe",
        "/usr/local/bin/cloudflared",
        "/usr/bin/cloudflared",
    ):
        if os.path.exists(p):
            return p
    return ""


def proxy_config(cfg=None):
    """返回 playwright 用的 proxy dict；未配置返回 None"""
    cfg = cfg or load()
    pv = (cfg.get("proxy") or "").strip()
    if not pv:
        return None
    if "://" not in pv:
        pv = "http://" + pv
    return {"server": pv}


def public_host(cfg=None):
    cfg = cfg or load()
    return (cfg.get("public_host") or "").strip().rstrip("/")


if __name__ == "__main__":
    c = load()
    print("Chrome :", find_chrome(c) or "未找到")
    print("ffmpeg :", find_ffmpeg(c) or "未找到")
    print("Python :", find_python(c))
    print("curl   :", find_curl())
    print("代理   :", c.get("proxy") or "未配置（直连）")
    print("域名   :", public_host(c) or "未配置（仅局域网）")
