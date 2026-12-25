# link-intake

用一条命令把自己的图片或影音文件复制到独立目录，生成一份可复验的 `manifest.json`。文件交接后，接收方可以用同一工具检查缺件、解码错误和内容变化。也可从分享文案中离线识别链接，再选择联网解析、裁剪或手动导入。

这是 [MoyerZhang-Claude/link-downloader](https://github.com/MoyerZhang-Claude/link-downloader/tree/v2.9.7) 的独立 Windows 命令行衍生项目（当前版本 `0.2.0`）。上游代码 Copyright (C) 2026 MoyerZhang-Claude。本项目基于上游 v2.9.7 修改，依照 GNU GPL 第 3 版（`GPL-3.0-only`）分发，无担保。详见 [许可证](LICENSE)、[来源与修改](UPSTREAM.md) 和 [第三方依赖](THIRD_PARTY.md)。

## 与上游桌面版的互补定位

上游项目提供桌面图形界面、下载队列与交互式助手；`link-intake` 聚焦无头命令行收件与可复验交付，两者互补：

- **无头 CLI**：不依赖 GUI、PySide6、MCP 或二维码组件，适合脚本与管道集成；
- **确定性契约**：单对象 UTF-8 JSON 输出，稳定退出码 `0/1/2/6/10/42/43`；
- **独立验收与清单**：`manifest.json` 配合 `ffprobe` 与全片解码级复验，核对流、时长、附件与 SHA-256；
- **本地导入与精确裁剪**：`import` 复制原件并记录摘要，`--section`/`--precise` 在本地完成裁剪；
- **独立鉴权与风控边界**：独立 DPAPI 鉴权库与按站文件锁，支持视频号元宝独立登录通道；遇验证门或限流立即停止，HTTP 直链校验接收字节与落盘长度（`transfer_truncated`）。

## 安装与离线试用

在 Windows 上安装 CPython 3.13、uv、FFmpeg 和 ffprobe，把命令加入 PATH。请在解压后的项目根目录打开 PowerShell。首次安装需能取得依赖，已有完整缓存时可给 `uv sync` 加 `--offline`。

```powershell
uv sync --locked --python 3.13
$cli = '.\.venv\Scripts\link-intake.exe'
& $cli doctor --json
'https://example.org/media' | & $cli classify --stdin --json
```

下面用 FFmpeg 生成一张蓝色测试图，导入后复验。每次操作都创建新目录，可以重复运行。

```powershell
$demo = Join-Path '.validation' ([guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $demo -Force | Out-Null
ffmpeg -v error -f lavfi -i color=c=blue:s=96x64 -frames:v 1 "$demo/sample.png"
& $cli import "$demo/sample.png" --platform manual --out "$demo/copy" --json
& $cli verify "$demo/copy" --json
```

`import` 保留原件。`--out` 接受空目录或新路径。省略时，每个任务在用户主目录的 `Documents/media-inbox` 下独立保存，`--dest library` 改用 `Documents/media-library`。把整个输出目录一起交接，按清单中的 `assets[].path` 定位文件。以退出码 `0` 且 `complete=true` 判断整份通过，其他情况先查 `reason` 和 `missing`。摘要用于比对已记录的文件，清单中的来源字段仅描述取得方式。请自行确认媒体使用和传播授权。

## 链接处理与数据流向

`classify` 只做本地分类。网盘、Telegram 和磁力链接走手动导入。`inspect` 和 `fetch` 会访问网络，含视频号短链的文案在具备授权时会把对应短链交给腾讯元宝解析，批量任务同样适用。处理前先查看分类中的 `route` 和 `external`。

对于自己有权使用的公开链接，可把分享文案放在变量 `$text` 中，从标准输入传入。以下两步显式使用匿名模式，第二步下载后在本地裁剪前五秒。

```powershell
$text | & $cli inspect --stdin --auth-mode anonymous --json
$text | & $cli fetch --stdin --auth-mode anonymous --section 0:00-0:05 --precise --out .validation/clip --json
```

- 图文按 `results[].items[]` 选件，使用 `--pick 2,4` 时同时传入 `--fingerprint` 和检查返回的整组指纹。顺序改变后需重新选择。
- 合集需 `--pick`，多链接或多集需 `--batch`。`--cover` 和 `--subs` 将封面和字幕列为必需件。部分站点解析还可用 Node.js 或 Deno。
- `inspect` 与 `fetch` 默认以 `auto` 按站查找已有授权，先查独立库，再查上游桌面应用的授权库。`cli`、`desktop` 可指定单一来源，`anonymous` 跳过本地授权读取。独立库默认位于 `%LOCALAPPDATA%\link-intake`，`LINK_INTAKE_HOME` 只改变独立库位置。
- `auth yuanbao` 会打开独立浏览器窗口，由用户完成登录并关闭窗口，记录用 Windows DPAPI 加密保存。`doctor --auth-status` 只显示两处本地授权记录的元数据。请避免公开这些输出、原始分享文案或私人清单。

| 退出码 | 调用方处理 |
| --- | --- |
| 0 | 命令成功，交接前复验完整性 |
| 1 / 2 | 检查工具、文件或参数，必要时重新选件 |
| 6 | 已有部分结果，查看缺件 |
| 10 | 检查所需授权或改用人工导入 |
| 42 / 43 | 遇到站点验证或限流，停止自动请求，保留已有结果 |

## 开发验证

完整测试使用临时目录、合成媒体、回环 HTTP 和模拟授权。控制台测试还需 Windows PowerShell、PowerShell 7 和 CMD，FFmpeg 需支持 libx264、AAC 和 lavfi。上游补丁重放脚本在 Git `core.autocrlf=true` 与 `false` 两种配置下都使用命令级 `core.autocrlf=false` 并通过验证。

```powershell
.\.venv\Scripts\ruff.exe check
.\.venv\Scripts\ruff.exe format --check link_intake tests scripts
.\.venv\Scripts\python.exe -m pytest -q
```

离线运行完整测试时，先设置当前进程的 `$env:UV_OFFLINE = '1'`，使测试中的临时启动脚本也使用缓存。上游代码复现步骤见 [UPSTREAM.md](UPSTREAM.md)。
