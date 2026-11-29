# -*- coding: utf-8 -*-
"""
采集核心：输入 IG / TikTok 作品链接，下载最高画质原片。
方法来自 2026-11-28 实测验证通过的流程：
  - TK：走 TikVid.io 的 ajaxSearch 接口挖 _original.mp4 源片直链（比网页转码档码率高 5 倍）
  - IG：抓页面里的 video_dash_manifest，取最高码率档，用 ffmpeg 合并音轨
两个平台统一用「真实 Chrome + 代理 8686 + playwright 会话内下载」过签名。
"""
import os, sys, re, json, html as htmlmod, asyncio, subprocess, time, uuid, tempfile, shutil
sys.dont_write_bytecode = True  # 铁律：不生成 __pycache__
from urllib.parse import quote

# ============ 配置（自动探测，可在 config.json 覆盖） ============
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config

BASE = os.path.dirname(os.path.abspath(__file__))
_cfg = config.load()
CHROME = config.find_chrome(_cfg)
FFMPEG = config.find_ffmpeg(_cfg)
PROXY_CFG = config.proxy_config(_cfg)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36")
SAVE = os.path.join(BASE, "save")
# 【铁律：项目零垃圾】不再创建项目内 temp/；IG 分片改用系统临时目录。
# 启动时清理老版本遗留的 temp/ 缓存（缩略图、旧分片），一次性自愈。
TEMP = os.path.join(BASE, "temp")
try:
    if os.path.isdir(TEMP):
        shutil.rmtree(TEMP, ignore_errors=True)
except Exception:
    pass
os.makedirs(SAVE, exist_ok=True)


def log(msg, cb=None):
    text = str(msg)
    if cb:
        try:
            cb(text)
        except Exception:
            pass
    print(text, flush=True)


def detect_platform(url):
    u = url.lower()
    if "instagram.com" in u or "/reel/" in u or "/p/" in u:
        return "IG"
    if "tiktok.com" in u or "vm.tiktok" in u or "vt.tiktok" in u:
        return "TK"
    return "UNKNOWN"


def safe_name(url, platform):
    """从链接里提取一个安全的文件名"""
    if platform == "TK":
        m = re.search(r"/video/(\d+)", url)
        vid = m.group(1) if m else str(int(time.time()))
        return "TK_" + vid
    else:
        m = re.search(r"/(?:reel|p|tv)/([\w-]+)", url)
        code = m.group(1) if m else str(int(time.time()))
        m2 = re.search(r"instagram\.com/([\w.]+)/", url)
        user = m2.group(1) if m2 else "user"
        return "IG_" + user + "_" + code


def probe(path):
    """用 ffmpeg 读文件的真实分辨率/码率/时长，返回 dict"""
    if not FFMPEG or not os.path.exists(FFMPEG):
        return {"ok": False, "err": "找不到 ffmpeg"}
    try:
        r = subprocess.run([FFMPEG, "-i", path], capture_output=True, text=True,
                           encoding="utf-8", errors="ignore", timeout=30,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        txt = r.stderr
        dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", txt)
        total_br = re.search(r"bitrate:\s*(\d+)\s*kb/s", txt)
        vids = re.findall(r"Video:\s*[^,]+(?:[^\[]*),\s*(\d+)x(\d+)[^,]*,\s*(\d+)\s*kb/s", txt)
        if not vids:
            vids = re.findall(r"Video:.*?(\d{3,4})x(\d{3,4})", txt)
            vids = [(w, h, "?") for w, h in vids]
        best = max(vids, key=lambda x: int(x[0]) * int(x[1])) if vids else ("?", "?", "?")
        size = os.path.getsize(path)
        return {
            "ok": True,
            "width": int(best[0]) if best[0] != "?" else 0,
            "height": int(best[1]) if best[1] != "?" else 0,
            "video_kbps": int(best[2]) if best[2] != "?" else 0,
            "total_kbps": int(total_br.group(1)) if total_br else 0,
            "duration": (f"{dur.group(1)}:{dur.group(2)}:{dur.group(3)[:2]}" if dur else "?"),
            "size": size,
            "size_mb": round(size / 1024 / 1024, 2),
        }
    except Exception as e:
        return {"ok": False, "err": str(e)[:200]}


async def _new_browser(pw):
    launch = dict(headless=True,
                  args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
    if CHROME:
        launch["executable_path"] = CHROME
    if PROXY_CFG:
        launch["proxy"] = PROXY_CFG
    browser = await pw.chromium.launch(**launch)
    ctx = await browser.new_context(
        user_agent=UA, viewport={"width": 1280, "height": 800})
    return browser, ctx


# -------------------- TikTok：挖源片 --------------------
def _extract_hd_url(api_html):
    """从 ajaxSearch 返回的 HTML 里解出 HD 源片直链"""
    # 找"下载 MP4 HD"按钮
    links = []
    for m in re.finditer(r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', api_html, re.S):
        label = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        href = htmlmod.unescape(m.group(1))
        links.append((label, href))

    # 优先 HD
    for label, href in links:
        if "HD" in label.upper() and "snapcdn" in href:
            tok = href.split("token=")[1]
            parts = tok.split(".")
            if len(parts) >= 2:
                pad = parts[1] + "=" * (-len(parts[1]) % 4)
                import base64
                payload = json.loads(base64.urlsafe_b64decode(pad))
                return payload.get("url"), payload.get("filename", ""), "HD源片"

    # 退而求其次：找 tokcdn 直链（MP4[2]）
    for label, href in links:
        if "tokcdn" in href and "mp4" in href.lower():
            return href, "", "CDN直链"
    # 再退：解 MP4[1]
    for label, href in links:
        if "snapcdn" in href:
            tok = href.split("token=")[1]
            parts = tok.split(".")
            if len(parts) >= 2:
                import base64
                pad = parts[1] + "=" * (-len(parts[1]) % 4)
                payload = json.loads(base64.urlsafe_b64decode(pad))
                return payload.get("url"), payload.get("filename", ""), "标准档"
    return None, "", ""


async def _fetch_tk(url, cb):
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        browser, ctx = await _new_browser(pw)
        try:
            page = await ctx.new_page()
            captured = []

            async def on_response(resp):
                if "ajaxSearch" in resp.url:
                    try:
                        captured.append(await resp.json())
                    except Exception:
                        pass
            page.on("response", lambda r: asyncio.create_task(on_response(r)))

            site = "https://tikvid.io/zh-cn?q=" + quote(url, safe="")
            log("正在打开解析页面...", cb)
            await page.goto(site, wait_until="domcontentloaded", timeout=90000)
            # 轮询等待解析结果：拿到就立刻走，不再死等 9 秒（提速）
            for _ in range(60):  # 最多 15 秒，每 0.25 秒查一次
                if captured:
                    break
                await page.wait_for_timeout(250)
            if not captured:
                raise RuntimeError("没拿到解析结果，可能网站临时不可用或触发验证")

            api_html = captured[0].get("data", "")
            direct, filename, kind = _extract_hd_url(api_html)
            if not direct:
                raise RuntimeError("解析到了页面，但没找到视频直链")
            log(f"找到视频源（{kind}），开始下载...", cb)

            resp = await ctx.request.get(
                direct, headers={"Referer": "https://www.tiktok.com/", "User-Agent": UA},
                timeout=120000)
            body = await resp.body()
            if resp.status != 200 or len(body) < 100000:
                raise RuntimeError(f"下载失败 HTTP {resp.status}，大小 {len(body)}")
            log(f"下载完成 {len(body)//1024} KB，正在校验画质...", cb)
            return body, kind
        finally:
            await browser.close()


# -------------------- Instagram：DASH 最高档 --------------------
async def _fetch_ig(url, cb):
    from playwright.async_api import async_playwright
    # 【铁律：项目目录零垃圾】分片放系统临时目录（项目外），结束即删。
    # 项目内的 temp/ 不再写入任何文件，避免在工作区留下任何中间产物。
    work = os.path.join(tempfile.gettempdir(), "igdl_" + uuid.uuid4().hex[:10])
    os.makedirs(work, exist_ok=True)
    async with async_playwright() as pw:
        browser, ctx = await _new_browser(pw)
        try:
            page = await ctx.new_page()
            log("正在打开 Instagram 页面...", cb)
            await page.goto(url, wait_until="domcontentloaded", timeout=90000)
            # 轮询等待视频数据出现：一出现就走，不再死等 6 秒（提速）
            content = ""
            for _ in range(40):  # 最多 10 秒，每 0.25 秒查一次
                content = await page.content()
                if "video_dash_manifest" in content:
                    break
                await page.wait_for_timeout(250)
            if "video_dash_manifest" not in content:
                raise RuntimeError("页面里没找到视频数据，可能是私密作品或链接不对")

            # 解析 MPD
            pos = content.find('"video_dash_manifest"')
            raw = content[pos + len('"video_dash_manifest":'):]
            try:
                mpd = json.loads(raw[:raw.find('",') + 1])
            except Exception:
                s = raw.find('"') + 1
                e = raw.find('</MPD>')
                mpd = raw[s:e + 6].replace('\\n', '\n').replace('\\"', '"').replace('\\/', '/')

            urls = re.findall(r'<BaseURL>([^<]+)</BaseURL>', mpd)
            urls = [u.replace("&amp;", "&") for u in urls]
            if not urls:
                raise RuntimeError("找到视频数据但没有画质清单")
            log(f"找到 {len(urls)} 个画质档，逐个下载校验...", cb)

            best_path = None
            best_info = None
            audio_path = None
            for i, u in enumerate(urls):
                try:
                    resp = await ctx.request.get(u, headers={"Referer": url}, timeout=90000)
                    body = await resp.body()
                    if resp.status != 200 or len(body) < 10000:
                        continue
                    tmp = os.path.join(work, f"ig_part_{i}.mp4")
                    with open(tmp, "wb") as f:
                        f.write(body)
                    info = probe(tmp)
                    if not info["ok"]:
                        continue
                    # 音轨：没有分辨率的
                    if info["width"] == 0:
                        audio_path = tmp
                        continue
                    # 视频：按 分辨率×码率 选最优
                    score = info["width"] * info["height"] * max(info["video_kbps"], 1)
                    if best_info is None or score > best_info[0]:
                        best_info = (score, tmp, info)
                    log(f"  档位{i}: {info['width']}x{info['height']} {info['video_kbps']}kb/s", cb)
                except Exception as ex:
                    log(f"  档位{i} 跳过: {str(ex)[:60]}", cb)

            if not best_info:
                raise RuntimeError("所有画质档都下载失败")
            best_path = best_info[1]
            info = best_info[2]
            log(f"最高档 {info['width']}x{info['height']} {info['video_kbps']}kb/s，处理音轨...", cb)

            # 合并音轨
            final = best_path
            if audio_path and os.path.exists(FFMPEG):
                merged = os.path.join(work, "ig_merged.mp4")
                r = subprocess.run(
                    [FFMPEG, "-y", "-i", best_path, "-i", audio_path, "-c", "copy", merged],
                    capture_output=True, text=True, timeout=120,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                if os.path.exists(merged) and os.path.getsize(merged) > 10000:
                    final = merged
                    log("音轨已合并", cb)

            with open(final, "rb") as f:
                body = f.read()
            return body, "DASH最高档"
        finally:
            await browser.close()
            # 分片只是中间产物，用完立刻删，不留垃圾
            try:
                import shutil
                shutil.rmtree(work, ignore_errors=True)
            except Exception:
                pass


def jpeg_size(data):
    """从 JPEG 字节里读宽高（SOF marker），不依赖图像库"""
    try:
        i = 2
        while i < len(data) - 9:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h = int.from_bytes(data[i + 5:i + 7], "big")
                w = int.from_bytes(data[i + 7:i + 9], "big")
                return w, h
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            seg_len = int.from_bytes(data[i + 2:i + 4], "big")
            i += 2 + seg_len
    except Exception:
        pass
    return 0, 0


def _json_container_at(s, start, open_ch, close_ch):
    """从 HTML 里的某个位置取出完整 JSON 数组/对象（带字符串转义处理）"""
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(s)):
        c = s[i]
        if in_str:
            if esc:
                esc = False
            elif c == '\\':
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return s[start:i + 1]
    return None


async def _fetch_image_urls(urls, referer, cb=None):
    """直接下载一组已签名的图片原图链接（插件从当前页面取到的）"""
    from playwright.async_api import async_playwright
    out = []
    async with async_playwright() as pw:
        browser, ctx = await _new_browser(pw)
        try:
            for i, u in enumerate(urls):
                try:
                    resp = await ctx.request.get(
                        u, headers={"Referer": referer, "User-Agent": UA}, timeout=60000)
                    body = await resp.body()
                    if resp.status == 200 and len(body) > 1000 and body[:3] == b"\xff\xd8\xff":
                        w, h = jpeg_size(body)
                        out.append({"body": body, "width": w, "height": h})
                    else:
                        log(f"  第{i+1}张下载失败 HTTP {resp.status}", cb)
                except Exception as e:
                    log(f"  第{i+1}张跳过: {str(e)[:60]}", cb)
        finally:
            await browser.close()
    return out


async def _fetch_ig_images(url, cb):
    """IG 图片/轮播图：从页面 JSON 里取每个 item 的最高分辨率原图"""
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        browser, ctx = await _new_browser(pw)
        try:
            page = await ctx.new_page()
            log("正在打开 Instagram 页面...", cb)
            await page.goto(url, wait_until="domcontentloaded", timeout=90000)
            content = ""
            for _ in range(40):
                content = await page.content()
                if '"carousel_media":[{' in content or '"image_versions2":{' in content:
                    break
                await page.wait_for_timeout(250)

            items = []
            i = content.find('"carousel_media":[{')
            if i >= 0:
                raw = _json_container_at(content, i + len('"carousel_media":'), '[', ']')
                if raw:
                    try:
                        items = json.loads(raw)
                    except Exception:
                        items = []
            if not items:
                i = content.find('"image_versions2":{')
                if i >= 0:
                    raw = _json_container_at(content, i + len('"image_versions2":'), '{', '}')
                    if raw:
                        try:
                            items = [json.loads(raw)]
                        except Exception:
                            items = []
            if not items:
                raise RuntimeError("页面里没找到图片数据，可能是视频作品或链接不对")

            imgs = []
            for it in items:
                cands = (it.get("image_versions2") or {}).get("candidates") or []
                if not cands:
                    continue
                best = max(cands, key=lambda c: int(c.get("width") or 0) * int(c.get("height") or 0))
                imgs.append({"url": best["url"], "width": int(best.get("width") or 0),
                             "height": int(best.get("height") or 0)})
            if not imgs:
                raise RuntimeError("找到图片数据但没有可用原图链接")
            log(f"找到 {len(imgs)} 张原图，开始下载...", cb)

            out = []
            for n, im in enumerate(imgs):
                try:
                    resp = await ctx.request.get(
                        im["url"], headers={"Referer": url, "User-Agent": UA}, timeout=60000)
                    body = await resp.body()
                    if resp.status == 200 and len(body) > 1000 and body[:3] == b"\xff\xd8\xff":
                        w, h = jpeg_size(body)
                        out.append({"body": body, "width": im["width"] or w,
                                    "height": im["height"] or h})
                    else:
                        log(f"  第{n+1}张下载失败 HTTP {resp.status}", cb)
                except Exception as e:
                    log(f"  第{n+1}张跳过: {str(e)[:60]}", cb)
            if not out:
                raise RuntimeError("所有原图都下载失败")
            log(f"下载完成 {len(out)} 张原图", cb)
            return out, "IG原图"
        finally:
            await browser.close()


def download_bytes(url, cb=None):
    """
    手机服务专用：只把原片字节取回内存，全程不写硬盘。
    返回 {ok, body(bytes), name, platform, kind}。
    这样手机下载不会在本机留下任何垃圾文件。
    """
    url = url.strip()
    platform = detect_platform(url)
    if platform == "UNKNOWN":
        return {"ok": False, "err": "不认识的链接，请发 Instagram 或 TikTok 作品链接"}
    name = safe_name(url, platform) + ".mp4"
    try:
        body, kind = asyncio.run(_fetch_tk(url, cb) if platform == "TK" else _fetch_ig(url, cb))
    except Exception as e:
        return {"ok": False, "err": str(e)[:300], "platform": platform}
    return {"ok": True, "body": body, "name": name, "platform": platform, "kind": kind}


def download(url, cb=None, save_dir=None, images=None):
    """
    主入口：同步函数，返回 dict
    {ok, path, name, platform, width, height, video_kbps, size_mb, duration, kind}
    save_dir: 可选，自定义保存目录；不传则用默认 SAVE
    images:   可选，插件从页面直接取到的原图链接列表（TikTok 图文用）
    """
    url = url.strip()
    platform = detect_platform(url)
    if platform == "UNKNOWN":
        return {"ok": False, "err": "不认识的链接，请发 Instagram 或 TikTok 作品链接"}

    out_dir = save_dir or SAVE
    try:
        os.makedirs(out_dir, exist_ok=True)
    except Exception as e:
        return {"ok": False, "err": f"保存位置不可用：{e}", "platform": platform}

    name = safe_name(url, platform)
    log(f"开始处理 {platform} 作品...", cb)

    # 图片作品：插件直传链接 / IG 轮播原图
    image_result = None
    kind = "原图"
    try:
        if images:
            image_result = asyncio.run(_fetch_image_urls(images, url, cb))
            kind = "原图"
        elif platform == "IG":
            try:
                image_result, kind = asyncio.run(_fetch_ig_images(url, cb))
            except RuntimeError as ie:
                # 不是图片作品，回退到视频流程
                if "图片数据" in str(ie) or "原图" in str(ie):
                    image_result = None
                else:
                    raise
    except Exception as e:
        return {"ok": False, "err": str(e)[:300], "platform": platform}

    if image_result:
        files = []
        total = 0
        for n, item in enumerate(image_result):
            p = os.path.join(out_dir, f"{name}_{n+1}.jpg" if len(image_result) > 1 else name + ".jpg")
            q = 1
            while os.path.exists(p):
                p = os.path.join(out_dir, f"{name}_{n+1}_{q}.jpg" if len(image_result) > 1
                                 else f"{name}_{q}.jpg")
                q += 1
            with open(p, "wb") as f:
                f.write(item["body"])
            total += len(item["body"])
            files.append(p)
        info = {
            "ok": True, "path": files[0], "files": files, "name": os.path.basename(files[0]),
            "platform": platform, "kind": kind, "is_image": True, "count": len(files),
            "width": image_result[0].get("width") or 0, "height": image_result[0].get("height") or 0,
            "video_kbps": 0, "total_kbps": 0, "duration": "-",
            "size": total, "size_mb": round(total / 1024 / 1024, 2),
        }
        log(f"完成：{len(files)} 张原图，共 {info['size_mb']}MB", cb)
        return info

    # 视频作品
    try:
        body, kind = asyncio.run(_fetch_tk(url, cb) if platform == "TK" else _fetch_ig(url, cb))
    except Exception as e:
        return {"ok": False, "err": str(e)[:300], "platform": platform}

    ext = ".mp4"
    path = os.path.join(out_dir, name + ext)
    # 避免覆盖：加序号
    n = 1
    while os.path.exists(path):
        path = os.path.join(out_dir, f"{name}_{n}{ext}")
        n += 1
    with open(path, "wb") as f:
        f.write(body)

    info = probe(path)
    info.update({"ok": True, "path": path, "name": os.path.basename(path),
                 "platform": platform, "kind": kind})
    log(f"完成：{info.get('width')}x{info.get('height')}，{info['size_mb']}MB", cb)
    return info


if __name__ == "__main__":
    import sys
    u = sys.argv[1] if len(sys.argv) > 1 else "https://www.tiktok.com/@phuongphuong.95/video/7712909779676548370"
    print(json.dumps(download(u, lambda m: print("[LOG]", m)), ensure_ascii=False, indent=2))
