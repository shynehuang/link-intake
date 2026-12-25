# 第三方依赖与署名

本源码包随附的第三方代码是 MoyerZhang-Claude 的 link-downloader v2.9.7 子集，Copyright (C) 2026 MoyerZhang-Claude，GPL 第 3 版。见 [来源与修改说明](UPSTREAM.md) 和 [许可证全文](LICENSE)。

以下软件由用户另行安装。版本与关系取自 `pyproject.toml` 和 `uv.lock`。锁中除本项目外共 23 项，Windows x64、CPython 3.13 环境适用其中 22 项。许可与署名核对对应发行包的 `*.dist-info/METADATA`、`licenses/` 或同级的 LICENSE、COPYING、NOTICE。署名列摘录版权声明或项目作者信息，完整权利人及条款以各发行包随附文件为准。

## 直接运行依赖

| 包名 | 版本 | 许可 | 署名与证据 |
| --- | --- | --- | --- |
| yt-dlp | 2026.12.12 | Unlicense | yt-dlp contributors、pukkandan，Python wheel 的 LICENSE |
| yt-dlp-ejs | 0.9.0 | Unlicense AND MIT AND ISC | Simon Sawicki、yt-dlp/ejs，见下文的捆绑组件 |
| curl-cffi | 0.17.1 | MIT | Copyright (c) 2018 multippt，Copyright (c) 2022 curl_cffi developers |
| websockets | 17.4 | BSD-3-Clause | Aymeric Augustin and contributors |
| requests | 2.34.2 | Apache-2.0 | NOTICE 原署名为 Requests，Copyright 2019 Kenneth Reitz |
| pillow | 13.0.0 | MIT-CMU | Secret Labs AB、Fredrik Lundh、Jeffrey 'Alex' Clark and contributors，另见该包多组件 LICENSE |

yt-dlp 启用 `default` 和 `curl-cffi` 两组扩展。它还引用上表中的 curl-cffi、requests、websockets 和 yt-dlp-ejs，表中按包去重。yt-dlp-ejs 0.9.0 的预构建 wheel 在 `yt/solver/lib.min.js` 的生成头中登记了两项内嵌组件，版本、版权与许可证如下。包的 `METADATA` 作者为 Simon Sawicki，包随附 `licenses/LICENSE` 为 Unlicense。

| yt-dlp-ejs 内嵌组件 | 版本 | 许可 | 版权与证据 |
| --- | ---: | --- | --- |
| astring | 1.9.0 | MIT | Copyright (c) 2015, David Bonnet <david@bonnet.cc>，生成头同时登记 David Bonnet 为作者 |
| meriyah | 7.4.2 | ISC | Copyright (c) 2019 and later, KFlash and others，生成头登记作者 Kenny F.（KFlash） |

## 传递运行依赖

| 包名 | 版本 | 引入方 | 许可 | 署名与证据 |
| --- | --- | --- | --- | --- |
| brotli | 1.2.1 | yt-dlp default，CPython 且非 iOS | MIT | The Brotli Authors |
| brotlicffi | 1.2.1.0 | yt-dlp default，仅非 CPython | MIT | `LICENSE` 为 Copyright (c) 2015 Cory Benfield；源码包另随 `libbrotli/LICENSE`，署名为 Copyright (c) 2009, 2010, 2013-2016 by the Brotli Authors |
| certifi | 2026.11.20 | requests、curl-cffi、yt-dlp | MPL-2.0 | Kenneth Reitz，证书包源自 Mozilla，详见 LICENSE |
| cffi | 2.1.1 | curl-cffi、条件包 brotlicffi | MIT-0 | Armin Rigo、Maciej Fijalkowski，按 METADATA 与 LICENSE |
| charset-normalizer | 3.5.3 | requests | MIT | TAHRI Ahmed R. |
| idna | 3.22 | requests | BSD-3-Clause | Kim Davies and contributors |
| mutagen | 1.48.1 | yt-dlp default | GPL-2.0-or-later | Michael Urman、Christoph Reiter 及贡献者，见 METADATA、COPYING 与模块声明 |
| pycparser | 3.12 | cffi | BSD-3-Clause | Eli Bendersky |
| pycryptodomex | 3.24.2 | yt-dlp default | 公有领域部分及 BSD-2-Clause | PyCrypto 原作者、Helder Eijs 和 PyCryptodome 各贡献者，按 LICENSE.rst 分段 |
| urllib3 | 2.8.0 | requests、yt-dlp | MIT | Andrey Petrov and contributors |

## 开发依赖

| 包名 | 版本 | 引入方 | 许可 | 署名与证据 |
| --- | --- | --- | --- | --- |
| pytest | 9.2.0 | dev 直接 | MIT | Holger Krekel and others |
| ruff | 0.17.7 | dev 直接 | MIT | Charles Marsh、Astral Software Inc.、OpenAI |
| colorama | 0.4.6 | pytest，Windows | BSD-3-Clause | Jonathan Hartley，按 LICENSE.txt 的三条款判定 |
| iniconfig | 2.3.1 | pytest | MIT | Holger Krekel and others |
| packaging | 26.4 | pytest | Apache-2.0 OR BSD-2-Clause | Donald Stufft and individual contributors，见 LICENSE.APACHE 与 LICENSE.BSD |
| pluggy | 1.7.0 | pytest | MIT | Holger Krekel |
| pygments | 2.21.0 | pytest | BSD-2-Clause | Georg Brandl 和 AUTHORS 列出的各作者 |

## 构建与外部工具

- 构建后端为 setuptools（PyPA，MIT），项目要求 `>=77`，未在项目锁中固定。离线构建缓存使用 84.2.1，已核其 METADATA 和 LICENSE。
- CPython 3.13、uv 用于安装和运行。FFmpeg 及 ffprobe 用于裁剪和验收，本次 Windows 构建启用 GPL 及 version3，其他构建以各自许可输出为准。
- Git 用于复现上游。控制台测试使用 Windows PowerShell、PowerShell 7 与 CMD。可选 JavaScript 运行时为 Node.js 或 Deno。交互授权依赖本机浏览器和 Windows DPAPI。
- 源码包只提供依赖声明和锁文件。外部程序各自的二进制分发条款、Pillow 和 curl-cffi 等 wheel 内所有原生库的逐组件版权及编译选项尚未逐项核实。若另行制作内置依赖的安装包，应按实际捆绑文件补核许可、署名、NOTICE 和相应源码。
