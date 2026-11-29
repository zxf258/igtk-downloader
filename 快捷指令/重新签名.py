# -*- coding: utf-8 -*-
"""
快捷指令重新签名：未签名文件 -> HubSign(RoutineHub 官方) -> AEA1 已签名文件
签名模式 = anyone（苹果公证，任何 iPhone 可直接安装）

用法：改完 生成快捷指令.py 后，依次运行：
  1. python 生成快捷指令.py        # 生成未签名 ig-tk-downloader.shortcut
  2. python 重新签名.py             # 签名 -> ig-tk-downloader-signed.shortcut

原理：iOS 15+ 只接受签名过的 .shortcut。HubSign 是 Cherri/RoutineHub 官方在线签名服务，
底层调用 macOS `shortcuts sign -m anyone`，免费、无需 Mac/Apple ID。
服务地址：https://hubsign.routinehub.services/sign
"""
import os, sys, urllib.request, ssl, uuid

BASE = os.path.dirname(os.path.abspath(__file__))
import sys
# 命令行参数：[1]=未签名文件名 [2]=已签名文件名 [3]=签名时用的名字
SRC_NAME = sys.argv[1] if len(sys.argv) > 1 else "ig-tk-downloader.shortcut"
DST_NAME = sys.argv[2] if len(sys.argv) > 2 else "ig-tk-downloader-signed.shortcut"
NAME = sys.argv[3] if len(sys.argv) > 3 else "IG-TK下载器"
SRC = os.path.join(BASE, SRC_NAME)       # 未签名
DST = os.path.join(BASE, DST_NAME)       # 已签名
SIGN_URL = "https://hubsign.routinehub.services/sign"

if not os.path.exists(SRC):
    print("找不到未签名文件:", SRC)
    sys.exit(1)

# 构造 multipart/form-data（标准库，无第三方依赖）
boundary = "----ShortcutSign" + uuid.uuid4().hex
name = NAME
with open(SRC, "rb") as f:
    file_bytes = f.read()

def part_field(n, v):
    return (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{n}"\r\n\r\n'
        f"{v}\r\n"
    ).encode("utf-8")

body = b""
body += part_field("shortcutName", name)
body += (
    f"--{boundary}\r\n"
    f'Content-Disposition: form-data; name="shortcut"; filename="{SRC_NAME}"\r\n'
    f"Content-Type: application/octet-stream\r\n\r\n"
).encode("utf-8")
body += file_bytes
body += f"\r\n--{boundary}--\r\n".encode("utf-8")

req = urllib.request.Request(
    SIGN_URL,
    data=body,
    headers={
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "User-Agent": "curl/8.0.1",
        "Accept": "*/*",
    },
    method="POST",
)
ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

print("正在提交签名到 HubSign …")
try:
    with urllib.request.urlopen(req, context=ctx, timeout=120) as resp:
        signed = resp.read()
        status = resp.status
except Exception as e:
    print("签名失败:", e)
    sys.exit(2)

if status != 200 or signed[:4] != b"AEA1":
    print("签名结果异常: status=%s head=%r size=%d" % (status, signed[:8], len(signed)))
    sys.exit(3)

with open(DST, "wb") as f:
    f.write(signed)

print("签名成功:", DST)
print("大小:", len(signed), "bytes | 格式: AEA1 (已签名) | 模式: anyone")
