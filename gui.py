# -*- coding: utf-8 -*-
"""本地网页版界面：双击 bat -> 开浏览器 -> 批量粘贴链接下载 + 缩略图列表 + 预览。

v2 (2026-11-29)：
  - 多链接批量（每行一个），后端串行队列，避免多个 Chrome 会话互相打架
  - 列表卡片：首帧缩略图 + 阶段进度条 + 状态 + 元信息
  - 点缩略图弹窗预览播放（Range 流式，可拖动进度）
"""
import os, sys, re, threading, webbrowser, json, time, uuid, subprocess
sys.dont_write_bytecode = True  # 铁律：不生成 __pycache__
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import core
import settings

PORT = 8765
JOBS = {}            # jobid -> {state, log, percent, result, url, dir}
QUEUE = []           # 待处理 jobid，串行消费
QUEUE_LOCK = threading.Lock()
# 缩略图走内存，绝不落盘：jid -> jpeg bytes
THUMBS = {}
NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def stage_percent(msg, cur):
    """把 core 的阶段日志映射成百分比（core 无字节级进度，只能按阶段推进）"""
    if msg.startswith("完成"):
        return 100
    if "开始处理" in msg:
        return max(cur, 5)
    if "正在打开" in msg:
        return max(cur, 15)
    if "找到" in msg and "下载" in msg:
        return max(cur, 30)
    if "档位" in msg:
        return max(cur, 45)
    if "下载完成" in msg or "校验画质" in msg:
        return max(cur, 65)
    if "处理音轨" in msg or "最高档" in msg:
        return max(cur, 78)
    if "音轨已合并" in msg:
        return max(cur, 90)
    return cur


def worker():
    """单线程串行消费队列：一次只开一个 Chrome 会话，稳"""
    while True:
        with QUEUE_LOCK:
            if not QUEUE:
                time.sleep(0.3)
                continue
            jid = QUEUE.pop(0)
        job = JOBS.get(jid)
        if not job:
            continue
        job["state"] = "running"
        job["log"] = "开始处理..."

        def cb(m):
            job["log"] = m
            job["percent"] = stage_percent(m, job.get("percent", 0))

        try:
            r = core.download(job["url"], cb=cb, save_dir=job.get("dir") or None,
                              images=job.get("images"))
        except Exception as e:
            r = {"ok": False, "err": str(e)[:300]}
        job["result"] = r
        job["state"] = "done"
        if r.get("ok"):
            job["percent"] = 100


threading.Thread(target=worker, daemon=True).start()


HTML = r"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="/icon">
<title>原画质下载器</title>
<style>
*{box-sizing:border-box;font-family:"Microsoft YaHei UI","PingFang SC",sans-serif}
body{margin:0;background:#faf8f6;color:#3a3230;padding:0}
.wrap{max-width:720px;margin:0 auto;padding:32px 26px 60px}
h1{font-size:26px;margin:0 0 6px;letter-spacing:.5px;font-family:Georgia,"Songti SC",serif}
.sub{color:#9a8f8a;font-size:13px;margin-bottom:24px}
.card{background:#fff;border-radius:16px;padding:22px;box-shadow:0 4px 24px rgba(90,70,60,.07);margin-bottom:18px}
.row{display:flex;gap:10px}
.linkbox{flex:1;display:flex;align-items:stretch;border:1px solid #c9b8e6;border-radius:10px;background:#fff;overflow:hidden;transition:border .2s}
.linkbox:focus-within{border-color:#7b6ba8;box-shadow:0 0 0 3px rgba(123,107,168,.12)}
.linkbox textarea{flex:1;border:none;outline:none;padding:12px 4px 12px 15px;font-size:13px;line-height:1.6;min-width:0;resize:vertical;min-height:76px;max-height:220px;font-family:inherit;color:#4a403c}
.linkbox textarea::placeholder{color:#b9aea8}
.paste{background:none;border:none;border-left:1px solid #efe9f4;color:#7b6ba8;font-size:13px;cursor:pointer;padding:0 14px;white-space:nowrap}
.paste:hover{background:#f0ebf6}
button{background:#7b6ba8;color:#fff;border:none;border-radius:10px;padding:0 22px;font-size:14px;cursor:pointer;font-weight:600;min-height:44px}
button:hover{background:#6a5a97}
button:disabled{background:#c9c2d6;cursor:not-allowed}
button.ghost{background:#f0ebf6;color:#6a5a97;min-height:auto;padding:8px 12px;font-size:12px;border-radius:8px}
button.ghost.danger{background:#fbecec;color:#b05a5a}
button.ghost.danger:hover{background:#f7dede}
button.sm{min-height:32px;padding:0 12px;font-size:12px}
.savebox{display:flex;align-items:center;gap:8px;margin-top:16px;padding-top:16px;border-top:1px dashed #ebe4df}
.savebox .lbl{font-size:12px;color:#9a8f8a;white-space:nowrap}
.savebox input{flex:1;border:1px solid #e5ddd8;border-radius:8px;padding:8px 10px;font-size:12px;color:#6a605c;outline:none;min-width:0}
.list-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:6px}
.list-head h2{font-size:16px;margin:0;font-family:Georgia,"Songti SC",serif;font-weight:600}
.count{display:inline-block;background:#f0ebf6;color:#6a5a97;border-radius:20px;padding:2px 9px;font-size:12px;margin-left:6px;font-family:inherit}
.empty{color:#b9aea8;font-size:13px;text-align:center;padding:34px 10px}
.item{display:flex;gap:14px;padding:15px 0;border-bottom:1px solid #f2ece8}
.item:first-child{padding-top:4px}
.item:last-child{border-bottom:none;padding-bottom:0}
.thumb{width:92px;height:130px;border-radius:10px;overflow:hidden;background:linear-gradient(150deg,#f2e9f7,#f7eaef);flex-shrink:0;position:relative;cursor:pointer}
.thumb img{width:100%;height:100%;object-fit:cover;display:block}
.thumb-ph{width:100%;height:100%;display:flex;align-items:center;justify-content:center;color:#a998c4;font-size:12px;font-weight:700;letter-spacing:.5px}
.thumb .play{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;opacity:0;transition:opacity .2s;background:rgba(58,50,48,.18)}
.thumb:hover .play{opacity:1}
.play span{width:34px;height:34px;border-radius:50%;background:rgba(255,255,255,.92);color:#6a5a97;display:flex;align-items:center;justify-content:center;font-size:14px;padding-left:2px}
.meta{flex:1;min-width:0;display:flex;flex-direction:column;gap:5px}
.name{font-size:13px;font-weight:600;color:#4a403c;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.info{font-size:11px;color:#9a8f8a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.logline{font-size:11px;color:#a08f86;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.prog{height:5px;background:#f0ebf6;border-radius:5px;overflow:hidden;margin-top:2px}
.prog i{display:block;height:100%;background:linear-gradient(90deg,#b9a4cf,#7b6ba8);border-radius:5px;transition:width .4s}
.badge{font-size:10px;padding:2px 7px;border-radius:20px;align-self:flex-start}
.badge.queued{background:#f4f0ea;color:#a08f86}
.badge.running{background:#efe9f7;color:#6a5a97}
.badge.done{background:#eaf4ee;color:#4a8a63}
.badge.error{background:#fbeaea;color:#b05a5a}
.acts{margin-top:auto}
.foot{text-align:center;color:#bcb2ad;font-size:12px;margin-top:24px}
.toast{position:fixed;bottom:30px;left:50%;transform:translateX(-50%);background:#3a3230;color:#fff;padding:10px 20px;border-radius:8px;font-size:13px;opacity:0;pointer-events:none;transition:opacity .25s;z-index:30}
.toast.on{opacity:1}
.modal{position:fixed;inset:0;background:rgba(42,34,38,.88);display:none;align-items:center;justify-content:center;z-index:20;padding:24px}
.modal.on{display:flex}
.modal video{max-width:100%;max-height:86vh;border-radius:12px;box-shadow:0 12px 60px rgba(0,0,0,.5);background:#000}
.modal .close{position:absolute;top:18px;right:22px;background:rgba(255,255,255,.15);color:#fff;border:none;border-radius:50%;width:38px;height:38px;font-size:20px;cursor:pointer;min-height:auto}
</style></head><body><div class="wrap">
<h1>原画质下载器</h1>
<div class="sub">批量粘贴 Instagram / TikTok 作品链接（每行一个），自动下载最高画质原片</div>
<div class="card">
  <div class="row">
    <div class="linkbox">
      <textarea id="urls" placeholder="在这里粘贴作品链接，支持一次粘贴多行（每行一个）"></textarea>
      <button class="paste" id="paste" title="从剪贴板粘贴">📋 粘贴</button>
    </div>
    <button id="go">下载全部</button>
  </div>
  <div class="savebox">
    <span class="lbl">保存到</span>
    <input type="text" id="savedir" readonly>
    <button class="ghost" id="change">更改</button>
    <button class="ghost" id="open">打开</button>
  </div>
</div>
<div class="card">
  <div class="list-head">
    <h2>下载列表<span class="count" id="count">0</span></h2>
    <button class="ghost sm" id="clearDone">清空已完成</button>
  </div>
  <div id="list"><div class="empty">还没有任务，粘贴链接开始下载吧</div></div>
</div>
<div class="foot">本地运行 · 数据不出本机</div>
</div>
<div class="toast" id="toast"></div>
<div class="modal" id="modal">
  <button class="close" id="closeModal">✕</button>
  <video id="pv" controls playsinline></video>
</div>
<script>
const $=id=>document.getElementById(id);
function toast(msg){const t=$('toast');t.textContent=msg;t.classList.add('on');setTimeout(()=>t.classList.remove('on'),2200)}
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}

$('paste').onclick=async()=>{
  try{
    const txt=await navigator.clipboard.readText();
    const cur=$('urls').value.trim();
    $('urls').value=cur?cur+'\n'+txt.trim():txt.trim();
    toast('已粘贴');$('urls').focus();
  }catch(e){toast('读取剪贴板失败，请手动 Ctrl+V')}
};
$('go').onclick=async()=>{
  const raw=$('urls').value.trim();
  if(!raw){toast('请先粘贴作品链接');return}
  $('go').disabled=true;
  try{
    const r=await fetch('/startbatch',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({urls:raw,dir:$('savedir').value})});
    const j=await r.json();
    if(!j.ok)throw new Error(j.err||'提交失败');
    toast('已加入 '+j.ids.length+' 个任务，开始下载');
    $('urls').value='';
  }catch(e){toast('出错：'+e.message)}
  $('go').disabled=false;
  refresh();
};

function renderList(jobs){
  const list=$('list');
  $('count').textContent=jobs.length;
  if(!jobs.length){list.innerHTML='<div class="empty">还没有任务，粘贴链接开始下载吧</div>';return}
  list.innerHTML=jobs.map(j=>{
    const r=j.result||{};
    const done=j.state==='done';
    const ok=done&&r.ok;
    const err=done&&!r.ok;
    const label=ok?'完成':err?'失败':(j.state==='queued'?'排队中':'下载中');
    const cls=ok?'done':err?'error':(j.state==='queued'?'queued':'running');
    let info='';
    if(ok) info=r.is_image ? (r.platform||'')+' · '+(r.count||1)+'张原图 · '+(r.size_mb||'?')+' MB · '+(r.kind||'')
                           : (r.platform||'')+' · '+(r.width||'?')+'×'+(r.height||'?')+' · '+(r.size_mb||'?')+' MB · '+(r.kind||'');
    else if(err) info=r.err||'下载失败';
    else info=j.url||'';
    const logline=(!done&&j.log)?j.log:(ok?(r.name||''):'');
    const pc=j.percent||0;
    const thumb=ok
      ? '<div class="thumb" onclick="preview(\''+j.id+'\')"><img src="/thumb?id='+encodeURIComponent(j.id)+'" alt=""><div class="play"><span>▶</span></div></div>'
      : '<div class="thumb"><div class="thumb-ph">'+(j.url&&j.url.indexOf('tiktok')>=0?'TK':'IG')+'</div></div>';
    const acts=ok?'<div class="acts"><button class="ghost sm" onclick="openfile(\''+j.id+'\')">文件位置</button> <button class="ghost sm danger" onclick="delFile(\''+j.id+'\')">🗑 删除文件</button></div>':'';
    return '<div class="item">'+thumb+
      '<div class="meta"><div class="name">'+esc(ok?(r.name||j.url):(j.url||'任务'))+'</div>'+
      '<div class="info">'+esc(info)+'</div>'+
      '<div class="logline">'+esc(logline)+'</div>'+
      '<div class="prog"><i style="width:'+pc+'%"></i></div>'+
      '<span class="badge '+cls+'">'+label+' '+pc+'%</span>'+acts+'</div></div>';
  }).join('');
}
async function refresh(){
  try{
    const r=await fetch('/list');const j=await r.json();
    renderList(j.jobs||[]);
  }catch(e){}
}
function preview(id){
  const v=$('pv');v.src='/preview?id='+encodeURIComponent(id);
  $('modal').classList.add('on');
  v.play().catch(()=>{});
}
function closeModal(){const v=$('pv');v.pause();v.src='';$('modal').classList.remove('on')}
function openfile(id){fetch('/openfile?id='+encodeURIComponent(id))}
async function delFile(id){
  if(!confirm('确定要删除这个本地下载文件吗？\n删除后无法恢复。'))return;
  try{
    const r=await fetch('/delete?id='+encodeURIComponent(id));const j=await r.json();
    toast(j.ok?(j.deleted?'文件已删除':'记录已移除（文件已不存在）'):'删除失败');
    if($('modal').classList.contains('on'))closeModal();
  }catch(e){toast('删除出错：'+e.message)}
  refresh();
}
$('closeModal').onclick=closeModal;
$('modal').onclick=e=>{if(e.target===$('modal'))closeModal()};
document.addEventListener('keydown',e=>{if(e.key==='Escape')$('modal').classList.contains('on')&&closeModal()});

$('clearDone').onclick=async()=>{await fetch('/clear');toast('已清空已完成');refresh()};
$('change').onclick=async()=>{const r=await fetch('/choose');const j=await r.json();if(j.path){$('savedir').value=j.path;toast('已更改保存位置')}};
$('open').onclick=()=>fetch('/openfolder?dir='+encodeURIComponent($('savedir').value));

fetch('/getdir').then(r=>r.json()).then(j=>{$('savedir').value=j.dir});
setInterval(refresh,700);refresh();
</script></body></html>"""


def make_job(url, d, source="web", images=None):
    jid = str(int(time.time() * 1000)) + "_" + uuid.uuid4().hex[:6]
    JOBS[jid] = {"state": "queued", "log": "排队中...", "percent": 0,
                 "result": None, "url": url, "dir": d,
                 "source": source, "images": images}
    with QUEUE_LOCK:
        QUEUE.append(jid)
    return jid


def send_file(self, path, content_type, range_ok=False):
    """输出本地文件，range_ok 时支持 Range（给 <video> 拖动进度）"""
    size = os.path.getsize(path)
    start, end, status = 0, size - 1, 200
    if range_ok:
        m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if m:
            start = int(m.group(1))
            if m.group(2):
                end = min(int(m.group(2)), size - 1)
            status = 206
    length = end - start + 1
    self.send_response(status)
    self.send_header("Content-Type", content_type)
    self.send_header("Accept-Ranges", "bytes")
    self.send_header("Content-Length", str(length))
    if status == 206:
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
    self.end_headers()
    try:
        with open(path, "rb") as f:
            f.seek(start)
            remain = length
            while remain > 0:
                chunk = f.read(min(1024 * 256, remain))
                if not chunk:
                    break
                remain -= len(chunk)
                self.wfile.write(chunk)
    except Exception:
        pass


def choose_folder():
    try:
        import tkinter as tk
        from tkinter import filedialog
        r = tk.Tk()
        r.withdraw()
        path = filedialog.askdirectory(title="选择下载保存位置")
        r.destroy()
        return path or None
    except Exception:
        try:
            ps = ('Add-Type -AssemblyName System.Windows.Forms;'
                  '$f=New-Object System.Windows.Forms.FolderBrowserDialog;'
                  '$f.Description="选择下载保存位置";'
                  'if($f.ShowDialog() -eq "OK"){$f.SelectedPath}')
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                               capture_output=True, text=True, timeout=120)
            out = r.stdout.strip()
            return out if out else None
        except Exception:
            return None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def job_path(self, jid):
        job = JOBS.get(jid)
        if not job or not job.get("result") or not job["result"].get("ok"):
            return None
        path = job["result"].get("path")
        return path if path and os.path.exists(path) else None

    def do_POST(self):
        p = urlparse(self.path)
        if p.path == "/startbatch":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(length).decode("utf-8", "ignore"))
            except Exception:
                data = {}
            raw = data.get("urls", "")
            d = data.get("dir", "") or settings.load_save_dir()
            urls = [u.strip() for u in re.split(r"[\n\r]+", raw) if u.strip()]
            valid = [u for u in urls
                     if (u.startswith("http://") or u.startswith("https://"))
                     and core.detect_platform(u) != "UNKNOWN"]
            if not valid:
                self.send_json({"ok": False, "err": "没找到有效的 IG/TikTok 作品链接"})
                return
            ids = [make_job(u, d) for u in valid]
            self.send_json({"ok": True, "ids": ids})
        else:
            self.send_response(404)
            self.end_headers()

    def do_GET(self):
        p = urlparse(self.path)
        qs = parse_qs(p.query)
        if p.path == "/" or p.path == "/index":
            data = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif p.path == "/getdir":
            self.send_json({"dir": settings.load_save_dir()})
        elif p.path == "/choose":
            path = choose_folder()
            if path:
                path = settings.save_save_dir(path)
            self.send_json({"path": path})
        elif p.path == "/start":  # 旧接口兼容（插件已改用 /ext/start）
            url = qs.get("url", [""])[0]
            d = qs.get("dir", [""])[0] or settings.load_save_dir()
            if core.detect_platform(url) == "UNKNOWN":
                self.send_json({"ok": False, "err": "请发 Instagram 或 TikTok 作品链接"})
                return
            self.send_json({"ok": True, "id": make_job(url, d, source="ext")})
        elif p.path == "/ext/start":  # 插件专用：任务不进网页下载列表
            url = qs.get("url", [""])[0]
            d = qs.get("dir", [""])[0] or settings.load_save_dir()
            images_raw = qs.get("images", [""])[0]
            images = None
            if images_raw:
                try:
                    images = json.loads(images_raw)
                    images = [u for u in images if isinstance(u, str) and u.startswith("http")]
                except Exception:
                    images = None
            if core.detect_platform(url) == "UNKNOWN" and not images:
                self.send_json({"ok": False, "err": "请发 Instagram 或 TikTok 作品链接"})
                return
            self.send_json({"ok": True, "id": make_job(url, d, source="ext", images=images)})
        elif p.path in ("/status", "/ext/status"):  # 插件轮询专用/旧接口兼容
            jid = qs.get("id", [""])[0]
            j = JOBS.get(jid, {"state": "done", "result": {"ok": False, "err": "任务不存在"}})
            self.send_json({"state": j["state"], "log": j.get("log", ""),
                            "percent": j.get("percent", 0), "result": j.get("result")})
        elif p.path == "/list":
            # 只显示网页下载器自己提交的任务，插件任务完全隔离
            items = [{"id": k, "state": v["state"], "log": v.get("log", ""),
                      "percent": v.get("percent", 0), "url": v.get("url", ""),
                      "result": v.get("result")}
                     for k, v in JOBS.items() if v.get("source", "web") == "web"]
            self.send_json({"ok": True, "jobs": items})
        elif p.path == "/clear":
            for k in [k for k, v in JOBS.items() if v["state"] == "done"]:
                JOBS.pop(k, None)
                THUMBS.pop(k, None)
            self.send_json({"ok": True})
        elif p.path == "/thumb":
            jid = qs.get("id", [""])[0]
            jpeg = THUMBS.get(jid)
            if not jpeg:
                path = self.job_path(jid)
                if not path:
                    self.send_response(404); self.end_headers(); return
                job_result = (JOBS.get(jid) or {}).get("result") or {}
                if job_result.get("is_image"):
                    # 图片作品：直接读结果文件当缩略图，不调 ffmpeg
                    try:
                        with open(path, "rb") as f:
                            raw = f.read()
                        if raw[:3] == b"\xff\xd8\xff":
                            jpeg = raw
                            THUMBS[jid] = jpeg
                    except Exception:
                        pass
                else:
                    # 视频：直接读结果文件截帧走 stdout 取 JPEG，只存内存，不落盘
                    try:
                        r = subprocess.run(
                            [core.FFMPEG, "-v", "error", "-ss", "1", "-i", path,
                             "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "5",
                             "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"],
                            capture_output=True, timeout=60, creationflags=NO_WIN)
                        if r.stdout[:3] == b"\xff\xd8\xff":
                            jpeg = r.stdout
                            THUMBS[jid] = jpeg  # 结果仅存内存，不落盘
                    except Exception:
                        pass
            if jpeg:
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(jpeg)))
                self.send_header("Cache-Control", "public,max-age=3600")
                self.end_headers()
                try:
                    self.wfile.write(jpeg)
                except Exception:
                    pass
            else:
                self.send_response(404); self.end_headers()
        elif p.path in ("/video", "/preview"):
            jid = qs.get("id", [""])[0]
            path = self.job_path(jid)
            if not path:
                self.send_response(404); self.end_headers(); return
            result = (JOBS.get(jid) or {}).get("result") or {}
            if result.get("is_image") or p.path == "/image":
                with open(path, "rb") as f:
                    raw = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            else:
                send_file(self, path, "video/mp4", range_ok=True)
        elif p.path == "/icon":
            icon = os.path.join(BASE, "icon.png")
            if os.path.exists(icon):
                with open(icon, "rb") as f:
                    raw = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            else:
                self.send_response(404); self.end_headers()
        elif p.path == "/openfile":
            path = self.job_path(qs.get("id", [""])[0])
            if path:
                try:
                    subprocess.run(["explorer", "/select,", path],
                                   creationflags=NO_WIN, timeout=10)
                except Exception:
                    pass
            self.send_json({"ok": True})
        elif p.path == "/delete":
            jid = qs.get("id", [""])[0]
            path = self.job_path(jid)
            deleted = False
            result = (JOBS.get(jid) or {}).get("result") or {}
            paths = [p for p in (result.get("files") or []) if p and os.path.exists(p)]
            if not paths and path:
                paths = [path]
            for p in paths:
                try:
                    os.remove(p)
                    deleted = True
                except Exception:
                    pass
            # 同步清掉该任务的内存记录 + 缩略图，列表不再显示
            JOBS.pop(jid, None)
            THUMBS.pop(jid, None)
            self.send_json({"ok": True, "deleted": deleted})
        elif p.path == "/openfolder":
            d = qs.get("dir", [""])[0] or settings.load_save_dir()
            try:
                os.startfile(d)
            except Exception:
                pass
            self.send_json({"ok": True})
        else:
            self.send_response(404)
            self.end_headers()


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://127.0.0.1:{PORT}/"
    print("下载器已启动：", url, flush=True)
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    srv.serve_forever()
