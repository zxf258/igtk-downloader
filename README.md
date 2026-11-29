# IG / TK 原画质下载器

一个本地运行的工具集：从 Instagram / TikTok 作品链接下载**最高画质原片**，支持三个入口——

| 入口 | 用途 | 是否需要公网 |
|---|---|---|
| 🖥️ Windows 网页下载器 | 电脑上批量粘贴链接下载 | 否 |
| 🧩 Chrome 浏览器插件 | 刷 IG/TK 时右下角悬浮按钮一键下载 | 否 |
| 📱 iOS 快捷指令 | 手机上分享链接直接存相册 | **是**（需自己配 Cloudflare 隧道） |

> 原画质采集基于真实 Chrome + Playwright，视频走 TikVid 源片直链 / IG DASH 最高码率档并合并音轨，实测可拿到 1080×1920 原片。

---

## 目录结构

```
IGTK-Downloader/
├── 启动下载器.bat          ← Windows 网页下载器（双击即用）
├── 启动守护.bat            ← 守护进程（服务掉了自动拉起，可选）
├── config.example.json     ← 配置模板（复制成 config.json 再改）
├── config.py               ← 配置读取 + 路径自动探测
├── core.py                 ← 采集核心（IG/TK 原画质解析）
├── gui.py                  ← 网页下载器后端
├── phone_server.py         ← 手机服务后端（快捷指令用）
├── guardian.py             ← 守护进程
├── settings.py             ← 保存目录设置
├── vpn.conf                ← VPN 分流配置模板（可选）
├── 生成图标.py             ← 首次启动自动生成统一图标（马卡龙紫）
├── chrome插件/             ← Chrome 扩展（加载已解压即可）
│   ├── manifest.json
│   ├── background.js
│   ├── content.js
│   └── detect.js
│   （icon.png 由启动脚本自动生成，无需手动处理）
├── 快捷指令/
│   ├── 生成快捷指令.py     ← 生成你自己的快捷指令
│   ├── 重新签名.py         ← 签名成 iPhone 可安装版
│   └── README.md           ← 快捷指令制作说明
└── docs/
    ├── 安装配置.md         ← 详细安装步骤
    └── 手机端配置.md       ← Cloudflare 隧道 + 快捷指令完整流程
```

---

## 快速开始（只要 Windows 下载器 + Chrome 插件，5 分钟）

### 1. 环境准备
- **Python 3.10+**（[官网下载](https://www.python.org/downloads/)，安装时务必勾选 **Add Python to PATH**）
- **Google Chrome**（正常安装即可）
- **ffmpeg**（可选，但建议装：`winget install Gyan.FFmpeg`，或下载后放进 PATH；不装的话 IG 视频的音轨无法合并、也无法显示分辨率信息）
- 安装 Python 依赖：
  ```bat
  pip install playwright
  ```
  > Playwright 会用你系统已安装的 Chrome，不需要 `playwright install` 下载浏览器。

### 2. 网络前提
IG / TK 需要能访问外网。本项目**不会**帮你翻墙，请自行确保网络可访问这两个网站：
- 如果你的代理软件在本地端口（如 Clash `7890`、v2rayN `10809`），在 `config.json` 里填 `"proxy": "http://127.0.0.1:端口"`。
- 如果你主机本身就是全局代理环境，留空即可直连。

### 3. 启动网页下载器
双击 **`启动下载器.bat`** → 浏览器自动打开 `http://127.0.0.1:8765` → 粘贴链接即可下载。
- 多个链接一行一个，批量下载。
- 可改保存位置（页面上有设置）。
- 缩略图、预览、删除都有。

### 4. 安装 Chrome 插件
1. 打开 `chrome://extensions`，右上角开「开发者模式」。
2. 点「加载已解压的扩展程序」，选本项目的 **`chrome插件`** 文件夹。
3. 之后浏览 IG/TK 作品页，右下角会出现紫色悬浮按钮，点一下即下载（下载器要先启动）。

### 5.（可选）守护进程
双击 **`启动守护.bat`**，它会每 20 秒巡检，服务掉了自动拉起。建议把它放进 Windows 启动文件夹实现开机自启（见 docs/安装配置.md）。

---

## 手机端（iOS 快捷指令）—— 需要自己配公网

> ⚠️ 这一部分**必须**你拥有：一个域名 + Cloudflare 账号。快捷指令在手机上要通过一个公网地址访问你电脑上的下载服务。
> 项目作者不提供公共服务器，**每个人的服务自己搭、密钥自己保管**，互不干扰。

完整步骤见 **[docs/手机端配置.md](docs/手机端配置.md)**，概要：

1. 电脑装 cloudflared，登录 Cloudflare，创建隧道并绑定到你自己的子域名（如 `dl.yourdomain.com`）。
2. 复制 `config.example.json` 为 `config.json`，填入 `public_host`、`tunnel_config`、代理等。
3. 启动手机服务 + 隧道，确认 `https://你的域名/ping` 返回 `{"ok": true}`。
4. 在 `快捷指令/` 目录运行 `生成快捷指令.py` + `重新签名.py`，生成绑定你域名和密钥的快捷指令。
5. iPhone 导入该快捷指令，即可在 IG/TK 分享页一键存原图到相册。

`key.txt` 是首次运行自动生成的访问密钥，**不要泄露、不要提交到 Git**（已在 .gitignore 中排除）。

---

## 常见问题

**Q: 下载的视频没有声音 / 分辨率显示 0？**
A: 没装 ffmpeg。装好后重启下载器。

**Q: 提示"找不到 Chrome"？**
A: 在 `config.json` 里填 `"chrome": "你的Chrome完整路径"`。

**Q: 页面打不开 / 一直转圈？**
A: 确认网络能访问 IG/TK；如果走代理，检查 `config.json` 的 `proxy` 是否正确。

**Q: 手机上快捷指令下载失败？**
A: 先看 `https://你的域名/ping` 是否通；再确认 `key.txt` 的密钥和快捷指令里的是同一个（改过密钥要重新生成快捷指令）。

**Q: 会被平台封号吗？**
A: 本项目只下载公开作品，解析走浏览器会话，不登录、不批量爬取。请自行合理使用，遵守平台条款。

---

## 免责声明

本项目仅供个人学习和技术研究使用。请尊重 Instagram / TikTok 上创作者的版权，下载内容仅作个人保存，不得商用或二次分发。使用者需自行遵守所在地区法律及平台服务条款。项目作者不对使用后果承担责任。
