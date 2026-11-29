# -*- coding: utf-8 -*-
"""用户设置：保存位置（持久化到 settings.json）"""
import os, json

BASE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(BASE, "settings.json")
DEFAULT_SAVE = os.path.join(BASE, "save")


def load_save_dir():
    if os.path.exists(SETTINGS_FILE):
        try:
            d = json.load(open(SETTINGS_FILE, encoding="utf-8"))
            p = d.get("save_dir", "")
            if p and os.path.isdir(p):
                return p
        except Exception:
            pass
    return DEFAULT_SAVE


def save_save_dir(path):
    path = path.strip().strip('"')
    os.makedirs(path, exist_ok=True)
    json.dump({"save_dir": path}, open(SETTINGS_FILE, "w", encoding="utf-8"), ensure_ascii=False)
    return path
