import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from link_intake.assets import verify
from link_intake.cli import main
from link_intake.errors import Stop


def cli(*args, stdin=None):
    process = subprocess.run(
        [sys.executable, "-m", "link_intake.cli", *args, "--json"],
        capture_output=True,
        input=stdin,
        encoding="utf-8",
        timeout=25,
    )
    assert not process.stderr
    result = json.loads(process.stdout)
    assert result["exit_code"] == process.returncode
    return result


def test_mixed_private_text():
    text = """复制 https://www.douyin.com/video/123?token=private
    https://v.kuaishou.com/abc https://weixin.qq.com/sph/X123?eid=private
    https://www.xiaohongshu.com/explore/abcdef?xsec_token=private
    https://www.bilibili.com/video/BV1111?p=3&auth_key=private https://space.bilibili.com/123/lists
    https://youtu.be/123456789ab https://x.com/person/status/124 https://www.instagram.com/p/abc
    https://www.tiktok.com/@profile/video/123 https://pan.quark.cn/s/private 提取码 1234
    https://t.me/private magnet:?xt=private https://example.org/private?token=private
    https://mega.nz/file/id#private"""
    result = cli("classify", "--stdin", stdin=text)
    assert result["ok"]
    items = result["items"]
    assert [item["platform"] for item in items] == [
        "douyin",
        "kuaishou",
        "weixin_channels",
        "xiaohongshu",
        "bilibili",
        "bilibili",
        "youtube",
        "x",
        "instagram",
        "tiktok",
        "cloud",
        "telegram",
        "magnet",
        "web",
        "cloud",
    ]
    assert items[5]["collection"] and not items[4]["collection"]
    assert items[2]["external"] == "yuanbao"
    assert items[4]["public_url"].endswith("?p=3")
    assert "private" not in str(result) and "profile" not in str(result)
    for link in ("https://t.me/post", "https://pan.quark.cn/s/post", "magnet:?xt=sample"):
        assert cli("fetch", link)["exit_code"] == 2
    assert cli("fetch", "--unknown=secret")["reason"] == "invalid_arguments"
    assert cli("inspect", "https://example.org/p?auth_key=fixture")["reason"] == "use_stdin"


@pytest.fixture
def manual(tmp_path):
    source = tmp_path / "春天🌺.png"
    Image.new("RGB", (13, 17)).save(source)
    target = tmp_path / "已验收📥"
    return source, target


def test_import_verify_and_issues(manual):
    source, target = manual
    before = source.read_bytes()
    report = cli("import", source, "--out", target, "--title", "标题 https://example.org/?eid=private")
    assert report["ok"] and source.read_bytes() == before
    manifest = target / "manifest.json"
    assert "private" not in manifest.read_text("utf-8")
    data = json.loads(manifest.read_text("utf-8"))
    assert data["assets"][0]["width"] == 13
    assert cli("verify", manifest)["ok"]
    data.update(task={"status": "DONE", "note": "跳过了 1 个分片"}, subs_required=True)
    manifest.write_text(json.dumps(data), encoding="utf-8")
    partial = cli("verify", target)
    assert partial["exit_code"] == 6 and not partial["complete"]
    assert {"reason": "missing_fragments"} in partial["missing"]
    assert {"reason": "missing", "role": "subtitle"} in partial["missing"]
    for note in ("服务器上缺了 2 小段视频，已跳过", "有 1 小段视频一直下不下来，已跳过"):
        data["task"]["note"] = note
        manifest.write_text(json.dumps(data), encoding="utf-8")
        assert {"reason": "missing_fragments"} in verify(manifest)["missing"]
    image = target / data["assets"][0]["path"]
    image.write_bytes(before[:15])
    assert cli("verify", manifest)["state"] == "failed"
    assert cli("import", source, "--out", target)["reason"] == "output_not_empty"
    assert source.read_bytes() == before
    data["expected"][0]["path"] = "../escape.png"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(Stop):
        verify(manifest)


@pytest.mark.skipif(os.name != "nt", reason="Windows console")
@pytest.mark.parametrize("shell", ["powershell.exe", "pwsh.exe", "cmd.exe"])
def test_native_console(shell, manual, tmp_path):
    source, target = manual
    executable = shutil.which(shell)
    assert executable
    shim = tmp_path / "bin"
    install = Path(__file__).resolve().parents[1] / "scripts" / "install-shim.ps1"
    command = ["pwsh.exe", "-NoProfile", "-File", str(install), "-BinDir", str(shim)]
    subprocess.run(command, check=True, capture_output=True, timeout=30)
    launcher = shim / "link-intake.cmd"
    stamp = launcher.stat().st_mtime_ns
    subprocess.run(command, check=True, capture_output=True, timeout=30)
    assert launcher.stat().st_mtime_ns == stamp
    env = dict(os.environ, LAUNCH=str(launcher), SAMPLE=str(source), OUTDIR=str(target))
    for code in (0, 2):
        if shell == "cmd.exe":
            args = [
                executable,
                "/d",
                "/c",
                str(launcher),
                "import",
                str(source),
                "--out",
                str(target),
                "--json",
            ]
        else:
            script = """
            [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
            $result = & $env:LAUNCH import $env:SAMPLE --out $env:OUTDIR --json
            $status = $LASTEXITCODE
            if (!(Test-Path -LiteralPath (Join-Path $env:OUTDIR 'manifest.json'))) { exit 98 }
            [Console]::WriteLine($result)
            exit $status
            """
            args = [executable, "-NoProfile", "-Command", script]
        proc = subprocess.run(args, capture_output=True, encoding="utf-8", env=env, timeout=20)
        assert proc.returncode == code and not proc.stderr
        result = json.loads(proc.stdout)
        assert result["exit_code"] == code
        if not code:
            assert "春天🌺" in result["assets"][0]["path"]


def test_invalid_option_redacted(capsys):
    assert main(["fetch", "--json", "--bad-option=secret"]) == 2
    result = capsys.readouterr()
    assert not result.err and "secret" not in result.out
