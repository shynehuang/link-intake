# 上游来源与修改说明

本项目是独立维护的命令行衍生作品。原项目为 [MoyerZhang-Claude/link-downloader](https://github.com/MoyerZhang-Claude/link-downloader/tree/v2.8.1)（链接解析下载器），Copyright (C) 2026 MoyerZhang-Claude。上游 [v2.8.1](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.8.1) 的完整提交为 `55027f1f05deae12796dea7dd0111db15f23f673`。原作者在该版 README 的许可证章节声明 GPL-3.0。根目录 [LICENSE](LICENSE) 保留该提交的完整原文。

link-intake 贡献者对下列代码进行了修改。整个衍生项目按 GNU GPL 第 3 版（`GPL-3.0-only`）提供，无担保。再分发时请保留原作者署名、许可、修改说明与日期，提供与所分发版本对应的完整源码。单独安装的依赖见 [第三方说明](THIRD_PARTY.md)。

## 修改记录

- 2026-12-14　将上游 Python 子集适配为 Windows 命令行应用，添加链接分类、JSON 输出、按站授权、选件校验、裁剪、导入、清单生成与独立复验。
- 2026-12-16　将来源基线更新到 v2.8.1。在本项目的 `link_intake/transport.py` 中为 HTTP(S) 直链增加接收字节数与文件长度核对，增加提早断流、静默短写和磁盘写满的模拟测试。长度一致的损坏仍需解码或已知摘要检查。传输使用 yt-dlp，未引入上游多连接引擎。
- 2026-12-16　源码发行版在 `link_intake/assets.py` 中改用用户主目录下的通用收件和归档位置，整理公开文档与依赖声明。`--out` 可指定其他输出路径。
- 2026-12-16　`scripts/replay.py` 对每次补丁应用使用命令级 `-c core.autocrlf=false`，并将固定来源提交保持为 `55027f1f05deae12796dea7dd0111db15f23f673`。该脚本在隔离的 Git 配置 `core.autocrlf=false` 与 `core.autocrlf=true` 下均完成重放校验。

## 引入范围

来源目录为上游 `app/`，目标目录为 `vendor/link_downloader/app/`。以下行号从 1 开始，两端均包含。完整的抽取规则保存在 `scripts/replay.py` 的 `RANGES`。

| 文件 | 补丁前采用的范围 | 用途 |
| --- | --- | --- |
| `__init__.py` | 全文 | 上游名称与版本 |
| `extractors.py` | 全文 | 站点提取器 |
| `bilibili.py` | 10、18–19 | 站点存储路径 |
| `config.py` | 2、4、8–22、92–97 | 应用与数据目录 |
| `login_check.py` | 7、10、18–49、71–111 | 站点与授权标记 |
| `secure_store.py` | 8–9、11、14、28–47、119–159 | DPAPI 和内存序列化 |
| `core.py` | 1、15、636–655、792–861、1428–1547、1717–1727、1739–1756 | 解析回调与图文选件 |

`patches/` 中五份补丁按文件名顺序应用。第一份隔离数据目录，第二份限定单站授权，第三份等待解析完成回调，第四份拒绝空选件，第五份收紧提取器重试并在验证或限流时停止。其他命令行逻辑由 `link_intake/` 提供。图形界面、手机应用、网盘引擎和自动更新组件均在引入范围之外。

## 从原始 Git 对象重放

需要 Git 和 Python 3.13。在源码包根目录执行。已持有该标签的本地 Git 副本时，将 `$source` 指向它并跳过克隆即可离线核验。目标目录每次使用新名称。

```powershell
$source = '.validation/upstream-281'
git clone --depth 1 --single-branch --branch v2.8.1 --no-checkout https://github.com/MoyerZhang-Claude/link-downloader.git $source
$pin = '55027f1f05deae12796dea7dd0111db15f23f673'
$tag = git -C $source rev-parse 'refs/tags/v2.8.1^{commit}'
if ($LASTEXITCODE -ne 0 -or $tag -ne $pin) { throw 'Unexpected upstream commit' }
$target = Join-Path '.validation' ([guid]::NewGuid().ToString('N'))
python scripts/replay.py $source $target
if ($LASTEXITCODE -ne 0) { throw 'Replay failed' }
```

脚本按固定提交抽取源文件，依次以 `git -c core.autocrlf=false apply --no-index` 应用补丁，并对照七份 Python 文件和许可证。成功时输出 `Upstream replay verified`。添加 `--baseline` 可以单独查看补丁应用前的抽取结果。
