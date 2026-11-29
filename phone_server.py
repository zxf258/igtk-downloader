# -*- coding: utf-8 -*-
"""
手机服务：给 iPhone 快捷指令用。
监听 8890 端口，通过 Cloudflare 隧道映射到你在 config.json 里填的公网域名。
接口：
  /dl?url=<作品链接>&key=<密钥>        -> 直接返回 mp4 文件（url 也可放 header X-Video-URL）
  /ig-tk-downloader.shortcut           -> 提供快捷指令文件下载（供一键安装）
  /install                             -> 安装页
  /ping                                -> 健康检查
密钥在 key.txt 里（首次运行自动生成，不会提交到仓库）。
"""
import os, sys, json, time, threading, urllib.parse, re
sys.dont_write_bytecode = True  # 铁律：不生成 __pycache__
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import core
import config

PORT = 8890
SAVE = core.SAVE

# 读取密钥（首次自动生成，纯本地，不入库）
keyfile = os.path.join(BASE, "key.txt")
if not os.path.exists(keyfile):
    import secrets
    with open(keyfile, "w", encoding="utf-8") as f:
        f.write(secrets.token_urlsafe(18))
SECRET = open(keyfile, encoding="utf-8").read().strip()

# 公网域名（使用者自己填）；未填时用占位，页面会提示如何配置
PUBLIC_HOST = config.public_host() or "YOUR_DOMAIN.example.com"
CURL = config.find_curl()

# 快捷指令文件（已签名版本 = anyone 模式，iPhone 可直接从文件/分享导入）
SHORTCUT_FILE = os.path.join(BASE, "快捷指令", "ig-tk-downloader.shortcut")
SIGNED_FILE = os.path.join(BASE, "快捷指令", "ig-tk-downloader-signed.shortcut")
# 局域网快版（家里 WiFi 用，走 192.168.x.x 直传，比隧道快几十倍）
LAN_FILE = os.path.join(BASE, "快捷指令", "ig-tk-downloader-lan-signed.shortcut")
# v4 智能合并版（单一入口 /smart，自动识别在家/外出，主推）
SMART_FILE = os.path.join(BASE, "快捷指令", "ig-tk-downloader-smart-signed.shortcut")
VPN_CONF = os.path.join(BASE, "vpn.conf")
# 本机局域网 IP（用于显示在页面，让用户在同 WiFi 下用快版）
def get_lan_ip():
    """取真正的家里局域网 IP（192.168.x.x），避开 VPN 虚拟网卡 10.x"""
    try:
        import socket
        ips = socket.gethostbyname_ex(socket.gethostname())[2]
        for ip in ips:
            if ip.startswith("192.168.") or ip.startswith("10.0.") or ip.startswith("172."):
                return ip
        for ip in ips:
            if not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except Exception:
        pass
    return "192.168.1.12"
LAN_IP = get_lan_ip()

# 缓存：同一链接 10 分钟内直接返回，避免重复下载、避免快捷指令超时
# 存的是内存里的字节，不落硬盘 —— 手机下载不会在本机产生任何垃圾文件。
# 只缓存很小的文件（<30MB），大文件放内存会撑爆，改为每次重新取、不缓存。
CACHE = {}  # url -> (timestamp, body_bytes, filename)
CACHE_MAX_BYTES = 30 * 1024 * 1024

# ---- 智能入口：自动判断手机在家/外出，选最快通道 ----
# 家里宽带公网 IP 会动态变化且代理软件会干扰，故用「多次查询取出现次数最多的 IP」，
# 并累积成白名单（最近 N 次见过的家里 IP 都算在家），提高动态 IP 下的命中率。
HOME_IPS = []          # 家里公网 IP 历史 [{"ip","ts"}]
HOME_IPS_TS = 0
HOME_SUBNET_PREFIX = 3  # 同 /24 段即认为在家

import re as _re
import subprocess as _sp


def _query_public_ip():
    """单次查询本机公网出口 IP（尝试绕过代理，返回 IP 或空）"""
    cmds = (
        [CURL, "-s", "--noproxy", "*", "https://api.ipify.org", "--max-time", "6"],
        [CURL, "-s", "--noproxy", "*", "https://ifconfig.me", "--max-time", "6"],
    )
    seen = []
    for cmd in cmds:
        try:
            out = _sp.run(cmd, capture_output=True, text=True, timeout=8,
                          creationflags=_sp.CREATE_NO_WINDOW)
            cand = out.stdout.strip().splitlines()[0].strip() if out.stdout.strip() else ""
            if _re.match(r"^\d+\.\d+\.\d+\.\d+$", cand):
                seen.append(cand)
        except Exception:
            pass
    return seen


def refresh_home_ips():
    """采样多次，取出现频次最高的作为家里 IP，并入白名单（60 秒刷新）"""
    global HOME_IPS_TS
    now = time.time()
    if HOME_IPS and now - HOME_IPS_TS < 60:
        return
    HOME_IPS_TS = now
    samples = []
    for _ in range(5):
        samples.extend(_query_public_ip())
    if not samples:
        return
    from collections import Counter
    for ip, _cnt in Counter(samples).most_common(2):
        HOME_IPS[:] = [x for x in HOME_IPS if x["ip"] != ip]
        HOME_IPS.append({"ip": ip, "ts": now})
    print("[HOME_IPS] 家里公网 IP 白名单 =", [x["ip"] for x in HOME_IPS], flush=True)


def is_at_home(visitor_ip):
    """判断访客是否在家：匹配家里 IP 白名单（精确或同 /24 段）"""
    refresh_home_ips()
    if not visitor_ip:
        return False
    if not HOME_IPS:
        return False
    vp = visitor_ip.split(".")
    if len(vp) != 4:
        return False
    for item in HOME_IPS:
        hp = item["ip"].split(".")
        if visitor_ip == item["ip"]:
            return True
        if len(hp) == 4 and vp[:HOME_SUBNET_PREFIX] == hp[:HOME_SUBNET_PREFIX]:
            return True
    return False


def shortcut_target(path):
    """根据 URL 路径返回 (文件路径, 中文显示名)；不是快捷指令路由返回 (None, None)"""
    if path == "/ig-tk-downloader-lan.shortcut":
        return LAN_FILE, "IG-TK下载器-家里快.shortcut"
    if path == "/ig-tk-downloader-smart.shortcut":
        return SMART_FILE, "IG-TK原图下载器.shortcut"
    if path in ("/ig-tk-downloader.shortcut", "/ig-tk-downloader-signed.shortcut"):
        # 默认地址提供智能合并版（单一入口，用户只需装这一个）
        return (SMART_FILE, "IG-TK原图下载器.shortcut") if os.path.exists(SMART_FILE) else (SIGNED_FILE, "IG-TK原图下载器.shortcut")
    return None, None


def install_html():
    """安装页：单一智能版——自动识别在家/外出，装一个就够"""
    smart = "https://" + PUBLIC_HOST + "/ig-tk-downloader-smart.shortcut"
    vpn = "https://" + PUBLIC_HOST + "/vpn.conf"
    return """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>IG/TK下载器 · 安装</title>
<style>
body{font-family:-apple-system,sans-serif;background:#faf7f5;color:#3b2f2f;margin:0;padding:32px 20px;text-align:center}
.card{max-width:460px;margin:0 auto;background:#fff;border-radius:20px;padding:32px 24px;box-shadow:0 8px 30px rgba(0,0,0,.06);margin-bottom:18px}
h1{font-family:Georgia,serif;font-size:26px;font-weight:400;margin:0 0 6px}
.sub{color:#a08e90;font-size:13px;margin:0 0 4px}
.tag{display:inline-block;background:#e7f4ea;color:#3a7d4f;font-size:12px;padding:4px 12px;border-radius:20px;margin-bottom:10px}
p{color:#8a7b7b;font-size:14px;line-height:1.7;margin:6px 0}
a.btn{display:block;background:#c98aa6;color:#fff;text-decoration:none;padding:16px;border-radius:14px;font-size:17px;font-weight:600;margin-top:18px}
a.btn2{display:block;background:#f4ecef;color:#8a5f72;text-decoration:none;padding:13px;border-radius:14px;font-size:14px;font-weight:600;margin-top:12px}
ol{text-align:left;color:#6b5c5c;font-size:13px;line-height:1.9;padding-left:20px;margin:14px 0 0}
.note{text-align:left;background:#fbf5f2;border-radius:14px;padding:14px 16px;color:#8a6d78;font-size:13px;line-height:1.8}
small{display:block;color:#b0a4a4;font-size:12px;margin-top:16px;line-height:1.6}
b{color:#8a5f72}
</style></head><body>
<div class="card">
<h1>IG/TK原图下载器</h1>
<p class="sub">原画质视频一键存入相册</p>
<span class="tag">✨ 智能版 · 只装这一个</span>
<p>自动识别你在家还是外出：<br>在家走<b>局域网直传</b>（几秒），外出走<b>公网隧道</b>。<br>视频原片直接存进相册，简单可靠。</p>
<a class="btn" href="__SMART__">下载「IG/TK原图下载器」</a>
</div>
<div class="card">
<div class="note">
<b>怎么装</b>：<br>
点上面按钮下载 → 打开「文件」App →「下载项」→ 点那个文件 → 跳到「快捷指令」App → 点「添加快捷指令」。<br><br>
<b>怎么用</b>：IG/TK 作品页点「分享」→ 选「IG/TK原图下载器」→ 视频原片直接存进相册。<br><br>
⚠️ <b>名字带「2」怎么办</b>：那是 iOS 检测到你装过同名快捷指令自动加的序号，不是bug。到「快捷指令」App 把旧的（带2的、IG-TK下载器、家里快/外出版）全删掉，再装这一个，名字就干净了。
</div>
</div>
<div class="card">
<div class="note">
<b>⚡ 想在家也秒速？开一下 VPN 分流（可选，强烈建议）</b><br>
如果你手机开着 VPN，默认的<b>全局代理</b>会让"在家判断"和局域网失效。把分流模式改成<b>「规则」</b>，并让局域网直连即可——这样在家自动秒下，其他网站照常走代理。<br>
<a class="btn2" href="__VPN__">查看 VPN 一键优化步骤</a>
</div>
<small>前提：电脑开机 + 守护服务在跑（已设开机自启）。装好请实测一次，有问题截图发我。</small>
</div>
</body></html>""".replace("__SMART__", smart).replace("__VPN__", vpn).replace("__PUBLIC_HOST__", PUBLIC_HOST)


def vpn_guide_html():
    """VPN 分流优化步骤页：让下载域名+局域网直连，保证在家秒下"""
    conf = "https://" + PUBLIC_HOST + "/vpn.conf"
    return """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>VPN 一键优化 · IG/TK下载器</title>
<style>
body{font-family:-apple-system,sans-serif;background:#faf7f5;color:#3b2f2f;margin:0;padding:28px 20px 60px}
.card{max-width:520px;margin:0 auto 18px;background:#fff;border-radius:20px;padding:26px 22px;box-shadow:0 8px 30px rgba(0,0,0,.06)}
h1{font-family:Georgia,serif;font-size:24px;font-weight:400;margin:0 0 8px}
h2{font-size:17px;color:#6b4a58;margin:0 0 10px}
p,li{color:#7d6b6d;font-size:14px;line-height:1.85}
ol{padding-left:22px;margin:10px 0}
.tag{display:inline-block;background:#e7f4ea;color:#3a7d4f;font-size:12px;padding:4px 12px;border-radius:20px;margin-bottom:10px}
.ask{background:#fbf5f2;border-radius:14px;padding:16px;color:#8a6d78;font-size:13px;line-height:1.85}
code{background:#f4ecef;color:#8a5f72;padding:2px 6px;border-radius:6px;font-size:13px;word-break:break-all}
a.btn{display:block;background:#c98aa6;color:#fff;text-decoration:none;padding:14px;border-radius:14px;font-size:16px;font-weight:600;text-align:center;margin:14px 0}
b{color:#8a5f72}
</style></head><body>
<div class="card">
<h1>VPN 分流优化</h1>
<span class="tag">⚡ 强烈建议 · 一次设置</span>
<p>你手机开着 VPN，默认的<b>全局代理</b>会让"在家秒下"失效。改成下面这样，在家自动秒下，其他网站照常翻墙，互不耽误。</p>
</div>
<div class="card">
<h2>方法一：改成「规则」模式（最简单，先试这个）</h2>
<ol>
<li>打开 <b>Shadowrocket</b> → 首页顶部找到「全局路由」</li>
<li>从「全局代理 / 直连 / 配置」里选 <b>「配置」</b>（有的版本叫「规则」）</li>
<li>这样国内网站和局域网自动直连，国外网站照常走代理</li>
</ol>
<div class="ask">✅ 大部分人改这一步就够了。改完回到 IG/TK 分享下载试试，在家应该几秒就好。</div>
</div>
<div class="card">
<h2>方法二：手动加两条直连规则（更彻底）</h2>
<ol>
<li>Shadowrocket → 底部「配置」→ 点你正在用的配置 →「规则」</li>
<li>点右上角 <b>＋</b>，添加这两条（类型选 DOMAIN / IP-CIDR，策略选 DIRECT）：<br>
<code>DOMAIN,__PUBLIC_HOST__,DIRECT</code><br>
<code>IP-CIDR,192.168.0.0/16,DIRECT</code></li>
<li>保存。这样下载域名和家里局域网都直连，判断最准、速度最快。</li>
</ol>
<a class="btn" href="__CONF__">下载现成的配置文件（备用）</a>
<div class="ask">⚠️ 现成配置<b>不含你的节点</b>。直接"使用配置"会导致翻墙失效。只有当你用「扩展配置→包含配置」把它包含进现有配置时才用它；否则请用上面的手动加规则方法。</div>
</div>
<div class="card">
<div class="ask">
<b>你用的是别的 VPN（星驰 / 其他商业 VPN）？</b><br>
找设置里的「分流模式 / 路由模式」，选「智能分流 / 规则模式」即可；把 <code>192.168.1.12</code> 加入「直连 /  bypass」列表。实在找不到就把它截图发我。
</div>
</div>
</body></html>""".replace("__CONF__", conf).replace("__PUBLIC_HOST__", PUBLIC_HOST)


def mobile_html():
    """手机网页下载器：纯 Safari 即可，不依赖快捷指令/iCloud"""
    return """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="IG/TK下载器">
<meta name="theme-color" content="#faf7f5">
<title>IG/TK下载器</title>
<style>
*{box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,sans-serif;background:#faf7f5;color:#3b2f2f;margin:0;padding:30px 20px 60px;-webkit-font-smoothing:antialiased}
.wrap{max-width:480px;margin:0 auto}
.brand{text-align:center;margin-bottom:26px}
.brand h1{font-family:Georgia,"Times New Roman",serif;font-size:30px;font-weight:400;letter-spacing:.5px;margin:0 0 6px}
.brand p{color:#a08e90;font-size:12px;letter-spacing:1.4px;margin:0}
.card{background:#fff;border-radius:20px;padding:24px 20px;box-shadow:0 10px 36px rgba(90,60,70,.07)}
label{display:block;font-size:13px;color:#9a8789;margin-bottom:10px;letter-spacing:.3px}
.row{display:flex;gap:8px}
input[type=url]{flex:1;min-width:0;border:1px solid #e8dedf;background:#fdfaf9;border-radius:12px;padding:14px;font-size:15px;color:#3b2f2f;outline:none;-webkit-appearance:none}
input[type=url]:focus{border-color:#c98aa6}
.paste{background:#f4ecef;color:#8a5f72;border:0;border-radius:12px;padding:0 16px;font-size:14px;font-weight:600;cursor:pointer;-webkit-appearance:none}
.download{display:block;width:100%;margin-top:16px;background:#c98aa6;color:#fff;border:0;border-radius:14px;padding:17px;font-size:17px;font-weight:600;cursor:pointer;-webkit-appearance:none}
.play{display:block;width:100%;margin-top:10px;background:#f4ecef;color:#8a5f72;border:0;border-radius:14px;padding:14px;font-size:15px;font-weight:600;cursor:pointer;-webkit-appearance:none}
.msg{margin-top:14px;text-align:center;font-size:13px;color:#a05a72;min-height:20px}
.tip{margin-top:26px;padding:0 4px}
.tip h2{font-family:Georgia,serif;font-size:17px;font-weight:400;color:#6b5158;margin:0 0 12px}
.tip ol{padding-left:20px;margin:0;color:#7d6b6d;font-size:14px;line-height:2}
.hint{margin-top:18px;background:#f4ecef;border-radius:14px;padding:14px 16px;color:#8a6d78;font-size:13px;line-height:1.75}
</style></head><body><div class="wrap">
<div class="brand"><h1>IG / TK 下载器</h1><p>ORIGINAL QUALITY · SAVE TO PHOTOS</p></div>
<div class="card">
<label for="url">作品链接</label>
<div class="row"><input id="url" type="url" placeholder="粘贴 Instagram / TikTok 作品链接" autocomplete="off" autocapitalize="off"><button class="paste" id="paste">粘贴</button></div>
<button class="download" id="download">下载原画质视频</button>
<button class="play" id="play">直接播放（看完存相册）</button>
<div class="msg" id="msg"></div>
</div>
<div class="tip">
<h2>怎么用</h2>
<ol>
<li>在 IG / TikTok 点「分享」→「复制链接」</li>
<li>回到本页点「粘贴」，再点「下载原画质视频」</li>
<li>下载完成后打开「文件」App →「下载项」</li>
<li>点开视频 → 分享 →「存储视频」→ 进相册</li>
</ol>
</div>
<div class="hint">小技巧：用 Safari 打开本页后点「分享 → 添加到主屏幕」，以后像 App 一样一点即开。</div>
</div>
<script>
const KEY = "__KEY__";
const HOST = "__PUBLIC_HOST__";
const $ = id => document.getElementById(id);
function target(inline){
  const u = $('url').value.trim();
  if(!u.startsWith('http')){ $('msg').textContent='请先粘贴作品链接'; return null; }
  return 'https://' + HOST + '/dl?url=' + encodeURIComponent(u) + '&key=' + KEY + (inline ? '&inline=1' : '');
}
$('paste').onclick = async () => {
  try { $('url').value = (await navigator.clipboard.readText()).trim(); $('msg').textContent='已粘贴，点下方按钮下载'; }
  catch(e){ $('msg').textContent='请长按输入框手动粘贴'; }
};
$('download').onclick = () => {
  const t = target(false); if(!t) return;
  $('msg').textContent='已开始下载，服务器正在取原片…';
  location.href = t;
};
$('play').onclick = () => {
  const t = target(true); if(!t) return;
  $('msg').textContent='正在打开视频…';
  location.href = t;
};
</script></body></html>""".replace("__KEY__", SECRET).replace("__PUBLIC_HOST__", PUBLIC_HOST)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("[HTTP]", fmt % args, flush=True)

    def reply_json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_HEAD(self):
        """HEAD 预检：iOS 快捷指令 App 导入前会先发 HEAD 验证 URL 是否有效"""
        parsed = urllib.parse.urlparse(self.path)
        target, cn_name = shortcut_target(parsed.path)
        if target:
            if os.path.exists(target):
                size = os.path.getsize(target)
                disp = "attachment; filename=\"IG-TK-downloader.shortcut\"; filename*=UTF-8''" + urllib.parse.quote(cn_name)
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", disp)
                self.send_header("Content-Length", str(size))
                self.end_headers()
            else:
                self.send_response(404)
                self.end_headers()
            return
        if parsed.path in ("/ping", "/install", "/m", "/", "/vpn-guide", "/vpn.conf"):
            self.send_response(200)
            if parsed.path == "/vpn.conf" and os.path.exists(VPN_CONF):
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(os.path.getsize(VPN_CONF)))
            self.end_headers()
            return
        self.send_response(404)
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)

        if parsed.path == "/ping":
            self.reply_json({
                "ok": True, "service": "media-downloader", "time": int(time.time()),
                "cf_ip": self.headers.get("CF-Connecting-IP", ""),
                "xff": self.headers.get("X-Forwarded-For", ""),
                "home_ips": [x["ip"] for x in HOME_IPS],
                "lan_ip": LAN_IP,
            })
            return

        # ---- 智能入口：一个地址走天下，服务端自动选最快通道 ----
        if parsed.path == "/smart":
            key = qs.get("key", [""])[0]
            if key != SECRET:
                self.reply_json({"ok": False, "err": "密钥错误"}, 403)
                return
            video_url = qs.get("url", [""])[0]
            if not video_url:
                video_url = self.headers.get("X-Video-URL", "")
            if core.detect_platform(video_url) == "UNKNOWN":
                self.reply_json({"ok": False, "err": "只支持 Instagram / TikTok 链接"}, 400)
                return
            visitor = (self.headers.get("CF-Connecting-IP", "")
                       or self.headers.get("X-Forwarded-For", "")
                       or self.headers.get("X-Real-IP", "")).split(",")[0].strip()
            # 手动强制开关（兜底误判）：mode=lan 强制局域网，mode=wan 强制公网
            mode = qs.get("mode", [""])[0]
            if mode == "lan":
                at_home = True
            elif mode == "wan":
                at_home = False
            else:
                at_home = is_at_home(visitor)
            enc = urllib.parse.quote(video_url, safe="")
            if at_home:
                # 在家：跳局域网，视频从电脑直传（秒下）
                target = f"http://{LAN_IP}:{PORT}/dl?url={enc}&key={SECRET}"
            else:
                # 外出：跳公网域名，走 Cloudflare 隧道
                target = f"https://{PUBLIC_HOST}/dl?url={enc}&key={SECRET}"
            print(f"[SMART] 访客={visitor} 家里白名单={[x['ip'] for x in HOME_IPS]} "
                  f"判定={'在家' if at_home else '外出'}({mode or '自动'}) -> {target.split('/')[2]}", flush=True)
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        # 手机网页下载器（免安装，根路径直接进）
        if parsed.path in ("/", "/m", "/index.html"):
            data = mobile_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        # 安装/说明页
        if parsed.path == "/install":
            data = install_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        # VPN 优化步骤页
        if parsed.path == "/vpn-guide":
            data = vpn_guide_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        # VPN 直连配置文件下载
        if parsed.path == "/vpn.conf":
            if not os.path.exists(VPN_CONF):
                self.reply_json({"ok": False, "err": "配置文件不存在"}, 404)
                return
            with open(VPN_CONF, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Disposition", "attachment; filename=\"vpn.conf\"")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        # 快捷指令文件下载（含智能版 / 家里快版 / 外出版）
        target, cn_name = shortcut_target(parsed.path)
        if target:
            if not os.path.exists(target):
                self.reply_json({"ok": False, "err": "快捷指令文件不存在"}, 404)
                return
            size = os.path.getsize(target)
            # iOS 导入后用「下载时的文件名」当快捷指令名 -> 指定中文名
            disp = "attachment; filename=\"IG-TK-downloader.shortcut\"; filename*=UTF-8''" + urllib.parse.quote(cn_name)
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", disp)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            with open(target, "rb") as f:
                self.wfile.write(f.read())
            return

        if parsed.path != "/dl":
            self.reply_json({"ok": False, "err": "not found"}, 404)
            return

        key = qs.get("key", [""])[0]
        if key != SECRET:
            self.reply_json({"ok": False, "err": "密钥错误"}, 403)
            return

        # 作品链接：优先 query，其次 header（快捷指令用 header 传，避免 URL 编码问题）
        url = qs.get("url", [""])[0]
        if not url:
            url = self.headers.get("X-Video-URL", "")
        if core.detect_platform(url) == "UNKNOWN":
            self.reply_json({"ok": False, "err": "只支持 Instagram / TikTok 链接"}, 400)
            return

        # 命中缓存（内存字节，10 分钟内有效；全程不落硬盘）
        hit = CACHE.get(url)
        if hit and time.time() - hit[0] < 600:
            body, fname = hit[1], hit[2]
            print("[CACHE] 命中(内存)", fname, flush=True)
        else:
            print("[DL] 开始", url, flush=True)
            r = core.download_bytes(url)
            if not r.get("ok"):
                self.reply_json({"ok": False, "err": r.get("err", "下载失败")}, 500)
                return
            body, fname = r["body"], r["name"]
            # 只把不太大的文件放内存缓存，避免撑爆内存
            if len(body) <= CACHE_MAX_BYTES:
                # 简单容量控制：超过 8 个就清掉最老的
                if len(CACHE) >= 8:
                    oldest = min(CACHE, key=lambda k: CACHE[k][0])
                    CACHE.pop(oldest, None)
                CACHE[url] = (time.time(), body, fname)

        # 直接把内存字节输出（支持 Range，Safari 在线播放可拖动进度）
        size = len(body)
        inline = qs.get("inline", [""])[0] == "1"
        if inline:
            disp = "inline"
        else:
            disp = f'attachment; filename="{urllib.parse.quote(fname)}"'
        start, end = 0, size - 1
        rng = self.headers.get("Range", "")
        m = re.match(r"bytes=(\d+)-(\d*)", rng)
        if m:
            start = int(m.group(1))
            if m.group(2):
                end = min(int(m.group(2)), size - 1)
            status = 206
        else:
            status = 200
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Disposition", disp)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        try:
            self.wfile.write(body[start:start + length])
        except Exception:
            pass  # 手机端取消也不影响


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"手机服务已启动 0.0.0.0:{PORT}", flush=True)
    print(f"密钥: {SECRET}", flush=True)
    srv.serve_forever()
