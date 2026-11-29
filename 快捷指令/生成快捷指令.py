# -*- coding: utf-8 -*-
"""
生成「IG/TK下载器」iOS 快捷指令 (.shortcut)
逻辑：分享链接 -> URL编码 -> 拼接下载API -> 下载文件 -> 存相册 -> 通知
服务器: https://<你的域名>/dl?url=<编码链接>&key=<密钥>
域名和密钥自动从上级目录的 config.json / key.txt 读取，也可用命令行参数覆盖。

【2026-11-28 v3 关键修复】
真机报错"未指定 URL"根因：downloadurl 的 WFURL 字段用了 WFTextTokenAttachment 格式，
而真实快捷指令样本 3/3 全部用 WFTextTokenString（带 attachmentsByRange + string=占位符）。
本版严格照 GitHub extratone/shortcuts 真实样本重写：
  - 每个中间值用 setvariable 存成命名变量（真样本模式）
  - url 动作引用命名变量 Type:Variable
  - downloadurl.WFURL 用 WFTextTokenString + ActionOutput（真样本 100% 格式）
  - urlencode 输入直接用 ExtensionInput（真样本里 ExtensionInput 就在 WFTextTokenString 里）
"""
import plistlib, uuid, os, sys

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
sys.path.insert(0, ROOT)
import config

# 域名：命令行参数[1] > config.json > 环境变量
_default_host = config.public_host()
SERVER = sys.argv[1] if len(sys.argv) > 1 else (
    ("https://" + _default_host) if _default_host else os.environ.get("SERVER_URL", "https://YOUR_DOMAIN.example.com")
)
# 名字：命令行参数[2]
WF_NAME = sys.argv[2] if len(sys.argv) > 2 else "IG/TK原图下载器"
OUT_NAME = sys.argv[3] if len(sys.argv) > 3 else "ig-tk-downloader.shortcut"
# 智能入口：默认 /smart（自动识别在家/外出）；设 USE_SMART=0 改固定公网 /dl
_USE_SMART = os.environ.get("USE_SMART", "1") == "1"
API_PATH = "/smart" if _USE_SMART else "/dl"
MODE_PARAM = ""
# 密钥：优先环境变量 > key.txt（和手机服务共用同一个）
_keyfile = os.path.join(ROOT, "key.txt")
if os.environ.get("DL_KEY"):
    KEY = os.environ["DL_KEY"]
elif os.path.exists(_keyfile):
    KEY = open(_keyfile, encoding="utf-8").read().strip()
else:
    import secrets
    KEY = secrets.token_urlsafe(18)
    with open(_keyfile, "w", encoding="utf-8") as f:
        f.write(KEY)
PH = "\ufffc"  # U+FFFC 变量占位符


def uid():
    return str(uuid.uuid4()).upper()


U_ENCODE = uid()  # urlencode 输出
U_URL = uid()     # url 动作输出
U_DL = uid()      # downloadurl 输出
VAR_ENCODED = "encodedurl"


def attachment(output_uuid, output_name):
    """引用上一步动作输出（真样本 setvariable.WFInput 格式：WFTextTokenAttachment）"""
    return {
        "Value": {"OutputName": output_name, "OutputUUID": output_uuid, "Type": "ActionOutput"},
        "WFSerializationType": "WFTextTokenAttachment",
    }


def token_extinput():
    """文本内含分享输入 ExtensionInput（真样本格式：WFTextTokenString + attachmentsByRange）"""
    return {
        "Value": {
            "attachmentsByRange": {"{0, 1}": {"Type": "ExtensionInput"}},
            "string": PH,
        },
        "WFSerializationType": "WFTextTokenString",
    }


def token_variable(name, prefix="", suffix=""):
    """文本内含一个命名变量（真样本 url 动作格式：Type:Variable）"""
    return {
        "Value": {
            "attachmentsByRange": {
                "{%d, 1}" % len(prefix): {"Type": "Variable", "VariableName": name}
            },
            "string": prefix + PH + suffix,
        },
        "WFSerializationType": "WFTextTokenString",
    }


def token_action_output(uuid_, name):
    """文本内含一个动作输出（真样本 downloadurl.WFURL 格式：WFTextTokenString + ActionOutput）"""
    return {
        "Value": {
            "attachmentsByRange": {
                "{0, 1}": {"OutputName": name, "OutputUUID": uuid_, "Type": "ActionOutput"}
            },
            "string": PH,
        },
        "WFSerializationType": "WFTextTokenString",
    }


actions = []

# ---------- 0. 说明 ----------
actions.append({
    "WFWorkflowActionIdentifier": "is.workflow.actions.comment",
    "WFWorkflowActionParameters": {
        "WFCommentActionText": "IG/TK下载器 v4（智能版）\n从 Instagram / TikTok 作品链接下载原画质视频并存入相册。\n自动识别在家/外出：在家走局域网秒下，外出走公网。\n用法：在 IG/TK 作品页点分享 -> 选本快捷指令即可。"
    },
})

# ---------- 1. URL 编码（输入=分享进来的作品链接）----------
# Cherri 权威定义: urlEncode -> WFInput + WFEncodeMode "Encode"
actions.append({
    "WFWorkflowActionIdentifier": "is.workflow.actions.urlencode",
    "WFWorkflowActionParameters": {
        "UUID": U_ENCODE,
        "WFInput": token_extinput(),
        "WFEncodeMode": "Encode",
    },
})

# ---------- 2. 把编码结果存成命名变量（真样本模式，避免 ActionOutput 跨动作引用断裂）----------
actions.append({
    "WFWorkflowActionIdentifier": "is.workflow.actions.setvariable",
    "WFWorkflowActionParameters": {
        "WFInput": attachment(U_ENCODE, "Text"),
        "WFVariableName": VAR_ENCODED,
    },
})

# ---------- 3. 拼接完整下载 URL（引用命名变量，真样本格式）----------
# https://<你的域名>/dl?url=<编码后>&key=<密钥>
prefix = SERVER + API_PATH + "?url="
suffix = "&key=" + KEY + MODE_PARAM
actions.append({
    "WFWorkflowActionIdentifier": "is.workflow.actions.url",
    "WFWorkflowActionParameters": {
        "Show-WFURLActionURL": True,
        "UUID": U_URL,
        "WFURLActionURL": token_variable(VAR_ENCODED, prefix=prefix, suffix=suffix),
    },
})

# ---------- 4. 下载：WFURL 用真样本 100% 的 WFTextTokenString 格式 ----------
actions.append({
    "WFWorkflowActionIdentifier": "is.workflow.actions.downloadurl",
    "WFWorkflowActionParameters": {
        "UUID": U_DL,
        "WFHTTPMethod": "GET",
        "WFURL": token_action_output(U_URL, "URL"),
    },
})

# ---------- 5. 存储到相册 ----------
actions.append({
    "WFWorkflowActionIdentifier": "is.workflow.actions.savetocameraroll",
    "WFWorkflowActionParameters": {
        "WFInput": attachment(U_DL, "Contents of URL"),
        "WFCameraRollSelectedGroup": "Recents",
    },
})

# ---------- 6. 完成通知（仅文字反馈）----------
# 注意：iOS 的本地通知点一下永远只会回到「发出通知的 App」= 快捷指令，
# 这是系统硬限制，plist 里没有任何字段能改通知的点击目标。
#
# 【2026-11-29 最终决定：去掉自动跳转照片 App】
# 真机四连败：openapp(com.apple.Photos) → openapp(com.apple.mobileslideshow)
# → openurl(WFURL) → openurl(WFInput 真样本格式)，全部失败。
# 公共(签名)快捷指令在 iOS 上既不能用 openapp 打开系统 App，
# photos-redirect:// 私有 scheme 在真机也拉不起照片 App。
# 视频本身从第一版起就成功存进相册，跳转纯属附加体验，不值得反复重装。
# 故删除全部跳转动作，只保留：下载 → 存相册 → 通知。干干净净，不再弹错。
actions.append({
    "WFWorkflowActionIdentifier": "is.workflow.actions.notification",
    "WFWorkflowActionParameters": {
        "WFNotificationActionTitle": WF_NAME,
        "WFNotificationActionBody": "视频已保存到相册，去「照片」查看",
    },
})

# ---------- 根结构 ----------
root = {
    "WFWorkflowActions": actions,
    "WFWorkflowClientVersion": "1146.14",
    "WFWorkflowHasOutputFallback": False,
    "WFWorkflowHasShortcutInputVariables": True,
    "WFWorkflowIcon": {
        "WFWorkflowIconGlyphNumber": 61510,
        # iOS 快捷指令只认 15 个官方预设色值，不能写任意 RGB（否则真机回退成白色）。
        # 3679049983 = 官方色板「紫」(#AD75DC)，是最接近马卡龙紫的预设色。
        "WFWorkflowIconStartColor": 3679049983,
    },
    "WFWorkflowImportQuestions": [],
    "WFWorkflowInputContentItemClasses": [
        "WFStringContentItem",
        "WFURLContentItem",
        "WFSafariWebPageContentItem",
    ],
    "WFWorkflowMinimumClientVersion": 1113,
    "WFWorkflowMinimumClientVersionString": "1113",
    "WFWorkflowNoInputBehavior": {"WFNoInputBehaviorType": "AskForInput"},
    "WFWorkflowOutputContentItemClasses": [],
    "WFWorkflowTypes": ["ActionExtension", "WatchKit"],
    "WFWorkflowName": WF_NAME,
    "WFQuickActionSurfaces": ["multitasking", "share"],
}

out = os.path.join(BASE, OUT_NAME)
with open(out, "wb") as f:
    plistlib.dump(root, f, fmt=plistlib.FMT_BINARY, sort_keys=True)

print("已生成:", out)
print("大小:", os.path.getsize(out), "bytes")
print("动作数:", len(actions))
for a in actions:
    print("  -", a["WFWorkflowActionIdentifier"])
