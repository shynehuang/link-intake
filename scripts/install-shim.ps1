[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$BinDir = (Join-Path $env:USERPROFILE '.local\bin')
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$target = Join-Path $BinDir 'link-intake.cmd'
if (!$PSCmdlet.ShouldProcess($target, 'Sync locked project and install console shim')) { return }
$uv = Get-Command uv -CommandType Application -ErrorAction Stop
& $uv.Source sync --project $root --locked --python 3.13
if ($LASTEXITCODE -ne 0) { throw 'uv sync failed' }
$exe = Join-Path $root '.venv\Scripts\link-intake.exe'
if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'Missing entry point' }
$lines = @(
    '@echo off'
    'setlocal'
    'chcp 65001 >nul'
    'set "PYTHONUTF8=1"'
    ('"' + $exe.Replace('%', '%%') + '" %*')
    'exit /b %errorlevel%'
)
$body = ($lines -join "`r`n") + "`r`n"
[void][System.IO.Directory]::CreateDirectory($BinDir)
if (!(Test-Path -LiteralPath $target) -or [System.IO.File]::ReadAllText($target) -cne $body) {
    [System.IO.File]::WriteAllText($target, $body, [System.Text.UTF8Encoding]::new($false))
}
