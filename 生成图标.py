"""
首次运行自动生成统一图标（马卡龙紫渐变 + 下载箭头）。

纯 Python 标准库实现，不依赖 Pillow。
已存在图标时不会覆盖。Windows 下载器 / Chrome 插件共用同一张。
"""
import os
import struct
import zlib


def _chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def _make_png(size, path):
    r = size * 0.22
    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            px, py = x + 0.5, y + 0.5
            # 圆角矩形
            ax = max(r, min(px, size - r))
            ay = max(r, min(py, size - r))
            if (px - ax) ** 2 + (py - ay) ** 2 > r * r:
                row += bytes((0, 0, 0, 0))
                continue
            t = (px + py) / (2 * size)
            cr = int(150 + 45 * t)
            cg = int(108 + 42 * t)
            cb = int(232 + 20 * t)
            # 白色下载箭头：竖杆 + 三角头
            bar_w = size * 0.10
            bar_top, bar_bot = size * 0.26, size * 0.58
            head_top, head_bot = size * 0.50, size * 0.72
            in_bar = abs(px - size / 2) <= bar_w / 2 and bar_top <= py <= bar_bot
            in_head = False
            if head_top <= py <= head_bot:
                half = (py - head_top) / (head_bot - head_top) * size * 0.20
                in_head = abs(px - size / 2) <= half
            if in_bar or in_head:
                cr = cg = cb = 255
            row += bytes((cr, cg, cb, 255))
        rows.append(bytes(row))
    raw = b"".join(b"\x00" + row for row in rows)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    data = (b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(raw, 9))
            + _chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(data)


def main():
    base = os.path.dirname(os.path.abspath(__file__))
    targets = [
        os.path.join(base, "icon.png"),
        os.path.join(base, "chrome插件", "icon.png"),
    ]
    for path in targets:
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            _make_png(128, path)
            print("生成图标:", path)


if __name__ == "__main__":
    main()
