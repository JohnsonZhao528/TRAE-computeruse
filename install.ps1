<#
.SYNOPSIS
TRAE-computeruse 一键安装脚本（Windows PowerShell）
 - 创建 .venv（Python 3.10+）
 - pip 从清华源下载依赖
 - 可选：预下载 PaddleOCR 轻量中文模型（首次 server 启动会自动下载，可跳过）
.EXAMPLE
  PowerShell -ExecutionPolicy Bypass -File .\install.ps1
#>
[CmdletBinding()]
param(
    [string]$PyIndex = "https://pypi.tuna.tsinghua.edu.cn/simple",
    [string]$ExtraTrust = "pypi.tuna.tsinghua.edu.cn",
    [switch]$SkipVenv
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

# ===== 1. Python 检查 =====
$Py = Get-Command py -ErrorAction SilentlyContinue
if (-not $Py) {
    $Py = Get-Command python -ErrorAction SilentlyContinue
    if (-not $Py) { throw "未检测到 Python，请安装 Python 3.10+ 并加入 PATH" }
}
$PyExe = $Py.Source
$Ver = & $PyExe --version 2>&1
Write-Host "[1/4] 检测到 Python: $Ver ($PyExe)" -ForegroundColor Green

# ===== 2. 创建虚拟环境 =====
$VenvDir = Join-Path $Root ".venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
if (-not $SkipVenv -and -not (Test-Path $VenvPy)) {
    Write-Host "[2/4] 创建虚拟环境 $VenvDir ..." -ForegroundColor Cyan
    & $PyExe -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { throw "venv 创建失败" }
}
Write-Host "[2/4] 虚拟环境解释器：$VenvPy" -ForegroundColor Green

# ===== 3. 升级 pip + 装依赖 =====
Write-Host "[3/4] 升级 pip 并安装 requirements.txt（清华源）..." -ForegroundColor Cyan
& $VenvPy -m pip install --upgrade pip setuptools wheel -i $PyIndex --trusted-host $ExtraTrust
if ($LASTEXITCODE -ne 0) { throw "pip 升级失败" }

$Req = Join-Path $Root "requirements.txt"
& $VenvPy -m pip install -r $Req -i $PyIndex --trusted-host $ExtraTrust `
    --retries 5 --timeout 120
if ($LASTEXITCODE -ne 0) {
    Write-Warning "⚠️  部分依赖安装失败，常见原因：pywinauto / paddleocr 某些版本二进制缺。尝试单独重试："
    Write-Warning "  & $VenvPy -m pip install paddleocr paddlepaddle -i $PyIndex --trusted-host $ExtraTrust"
    Write-Warning "  注：即使 pywinauto / paddleocr 装不上，server 也能启动（对应功能返回 503，不影响鼠标键盘基础能力）"
}

# ===== 4. 自检依赖 =====
Write-Host "[4/4] 运行依赖自检（HAS_* 开关）..." -ForegroundColor Cyan
& $VenvPy -c @"
import sys, importlib
mods = ["fastapi","uvicorn","pyautogui","pyperclip","mss","cv2","numpy","PIL","pywinauto","paddleocr","paddle"]
for m in mods:
    try:
        importlib.import_module(m)
        print(f"  [OK]  {m}")
    except Exception as e:
        print(f"  [SKIP] {m}: {type(e).__name__}: {e}")
print("依赖自检完成。装不上的模块对应 API 会自动降级为 503。")
"@

Write-Host ""
Write-Host "✅ 安装完成！启动服务：" -ForegroundColor Green
Write-Host "   & $VenvPy server.py --host 127.0.0.1 --port 18765"
Write-Host "   然后浏览器打开 http://127.0.0.1:18765/docs 查 Swagger 文档"
