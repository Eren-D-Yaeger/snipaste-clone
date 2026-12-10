# PinFrame 打包产物冒烟测试
#   1) --minimized  : 进程存活 / 无主窗口 / 不崩溃
#   2) --screenshot : 能渲染主窗口并存出 PNG（证明 Qt 打包完整）
#   3) 清理测试进程
param(
    [string]$Dist = "",
    [string]$ShotDir = "",
    [int]$AliveSeconds = 6
)

$ErrorActionPreference = "Stop"
if ([string]::IsNullOrWhiteSpace($Dist)) { $Dist = Join-Path $PSScriptRoot "dist\PinFrame" }
if ([string]::IsNullOrWhiteSpace($ShotDir)) { $ShotDir = Join-Path $PSScriptRoot "tmp" }
$PY = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
if (-not (Test-Path $PY)) { $PY = "python" }
$exe = Join-Path $Dist "PinFrame.exe"
$fail = 0

function Line($t) { Write-Host $t }

Line "== target exe : $exe"
if (-not (Test-Path $exe)) { Line "FAIL: exe not found"; exit 1 }
Line ("== exe size   : {0:N1} MB" -f ((Get-Item $exe).Length / 1MB))

if (-not (Test-Path $ShotDir)) { New-Item -ItemType Directory -Path $ShotDir -Force | Out-Null }

function Start-App($arguments) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $exe
    $psi.Arguments = $arguments
    $psi.UseShellExecute = $false
    $psi.WorkingDirectory = $Dist
    return [System.Diagnostics.Process]::Start($psi)
}

# ---------------------------------------------------------------- 1) minimized
Line ""
Line "---- TEST 1: --minimized ----"
$p = Start-App "--minimized"
Start-Sleep -Seconds $AliveSeconds
$p.Refresh()
$alive = -not $p.HasExited
$exitCode = if ($p.HasExited) { $p.ExitCode } else { $null }
$hwnd = if ($alive) { $p.MainWindowHandle } else { 0 }
$title = if ($alive) { $p.MainWindowTitle } else { "" }

Line ("alive after ${AliveSeconds}s : $alive")
Line ("exit code          : $exitCode")
Line ("MainWindowHandle   : $hwnd")
Line ("MainWindowTitle    : '$title'")
Line ("process count      : " + @(Get-Process -Name PinFrame -ErrorAction SilentlyContinue).Count)

if (-not $alive) { Line "FAIL: process died / crashed"; $fail = 1 }
elseif ($hwnd -ne 0) { Line "FAIL: a main window is visible (should be tray only)"; $fail = 1 }
else { Line "PASS: alive, no visible main window" }

# 关掉这一轮
if ($alive) { $p.Kill(); $p.WaitForExit(5000) | Out-Null }
Start-Sleep -Milliseconds 800
Get-Process -Name PinFrame -ErrorAction SilentlyContinue |
    ForEach-Object { $_.Kill() }
Start-Sleep -Milliseconds 500

# --------------------------------------------------------------- 2) screenshot
# 注意：不要把产物写到 %TEMP%（C 盘）。本机 火绒(usysdiag) 会拦未签名 exe 往 C 盘
# 写文件——源码版 python.exe 能写、打包版不能，属于本机安全软件策略而不是打包问题。
Line ""
Line "---- TEST 2: --screenshot ----"
$out = Join-Path $ShotDir ("smoke_pkg_{0}.png" -f (Get-Date -Format "yyyyMMdd_HHmmss"))
if (Test-Path $out) { Remove-Item $out -Force }
$p2 = Start-App ("--screenshot `"$out`"")
$finished = $p2.WaitForExit(90000)
Line ("finished within 90s : $finished")
if (-not $finished) { $p2.Kill(); Line "FAIL: screenshot run hung"; $fail = 1 }
else { Line ("exit code           : " + $p2.ExitCode) }

if (Test-Path $out) {
    $len = (Get-Item $out).Length
    Line ("png path            : $out")
    Line ("png bytes           : $len")
    $info = & $PY -c "from PIL import Image;im=Image.open(r'$out');print(im.size[0],im.size[1],im.mode)"
    Line ("png size/mode (PIL) : $info")
    if ($len -gt 5000) { Line "PASS: screenshot rendered and saved" }
    else { Line "FAIL: png too small"; $fail = 1 }
} else {
    Line "FAIL: no png produced"
    $fail = 1
}

# ------------------------------------------------------------------- 3) cleanup
Line ""
Line "---- TEST 3: cleanup ----"
Get-Process -Name PinFrame -ErrorAction SilentlyContinue |
    ForEach-Object { $_.Kill() }
Start-Sleep -Milliseconds 800
$left = @(Get-Process -Name PinFrame -ErrorAction SilentlyContinue).Count
Line ("remaining processes : $left")
if ($left -gt 0) { Line "FAIL: leftover processes"; $fail = 1 } else { Line "PASS: no leftover process" }

Line ""
if ($fail -eq 0) { Line "SMOKE RESULT: ALL PASS"; exit 0 }
Line "SMOKE RESULT: FAILED"; exit 1
