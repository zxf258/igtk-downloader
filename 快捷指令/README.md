# iOS 快捷指令生成

这个目录只有两个脚本，**不包含任何预生成的 .shortcut 文件**——因为快捷指令里写死了域名和密钥，必须是每个人用自己的信息现场生成，不能通用。

## 生成步骤

在项目根目录配置好 `config.json`（填 `public_host`）后，在本目录执行：

```bat
python 生成快捷指令.py
python 重新签名.py ig-tk-downloader.shortcut ig-tk-downloader-signed.shortcut "IG/TK原图下载器"
```

得到 `ig-tk-downloader-signed.shortcut`，这就是可以装到 iPhone 的文件。

## 生成脚本参数

```
python 生成快捷指令.py [服务器地址] [快捷指令名字] [输出文件名]
```
- 服务器地址：默认读 config.json 的 `public_host`；也可直接传 `https://dl.你的域名.com`
- 名字：默认 `IG/TK原图下载器`
- 输出文件名：默认 `ig-tk-downloader.shortcut`

环境变量：
- `USE_SMART=0`：改用固定公网 `/dl` 入口（默认 `/smart` 会自动判断在家/外出）
- `DL_KEY=xxx`：手动指定密钥（默认读上级目录的 key.txt）
- `SERVER_URL=xxx`：没有 config.json 时指定服务器

## 签名脚本参数

```
python 重新签名.py [未签名文件] [已签名文件] [名字]
```

签名走 HubSign（RoutineHub 官方免费服务，底层 `shortcuts sign -m anyone`），需要联网。iOS 15+ 只接受签名过的快捷指令，所以这一步必须做。

## 依赖
- Python 3（标准库即可，无需 pip 安装）
- 联网（签名步骤）

## 常见问题
- **iPhone 导入失败**：确认文件是 AEA1 开头的已签名版（签名脚本会校验）
- **下载报"未指定 URL"**：域名没填对，重新生成
- **下载报密钥错误**：key.txt 和快捷指令里的不一致，重新生成
