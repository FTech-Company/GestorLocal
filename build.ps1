param(
    [switch]$SkipTests,
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) {
    throw "No se encontró el entorno virtual en: $Py"
}

if (-not (Test-Path (Join-Path $Root "icono.ico"))) {
    throw "Falta icono.ico en la raíz del proyecto."
}

Write-Host "==> Verificando dependencias en .venv..." -ForegroundColor Cyan
$Requeridos = @("customtkinter", "reportlab", "openpyxl", "PIL", "PyInstaller")
foreach ($mod in $Requeridos) {
    & $Py -c "import $mod" 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "Falta el módulo '$mod' en .venv. Instalalo antes de compilar."
    }
}

$Version = (& $Py -c "from utils import APP_VERSION; print(APP_VERSION)").Trim()
if (-not $Version) {
    throw "No se pudo leer APP_VERSION desde utils.py"
}
Write-Host "==> Versión detectada: v$Version" -ForegroundColor Green

Write-Host "==> Chequeando sintaxis (compileall)..." -ForegroundColor Cyan
& $Py -m compileall -q .
if ($LASTEXITCODE -ne 0) {
    throw "Hay errores de sintaxis en el código."
}

if (-not $SkipTests -and (Test-Path (Join-Path $Root "tests_basicos.py"))) {
    Write-Host "==> Ejecutando tests automáticos..." -ForegroundColor Cyan
    & $Py -m unittest tests_basicos.py -v
    if ($LASTEXITCODE -ne 0) {
        throw "Fallaron los tests automáticos. Se canceló la compilación."
    }
}

Write-Host "==> Limpiando compilaciones anteriores..." -ForegroundColor Cyan
if (Test-Path (Join-Path $Root "build")) {
    Remove-Item (Join-Path $Root "build") -Recurse -Force
}
if (Test-Path (Join-Path $Root "dist\GestorLocal.exe")) {
    Remove-Item (Join-Path $Root "dist\GestorLocal.exe") -Force
}
if (Test-Path (Join-Path $Root "dist\GestorLocal_Setup.exe")) {
    Remove-Item (Join-Path $Root "dist\GestorLocal_Setup.exe") -Force
}

Write-Host "==> Compilando GestorLocal.exe con PyInstaller..." -ForegroundColor Cyan
& $Py -m PyInstaller --clean --noconfirm (Join-Path $Root "GestorLocal.spec")
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller terminó con error."
}

$ExePath = Join-Path $Root "dist\GestorLocal.exe"
if (-not (Test-Path $ExePath)) {
    throw "No se generó $ExePath"
}

$ExeInfo = Get-Item $ExePath
$SizeMB = [Math]::Round($ExeInfo.Length / 1MB, 2)
$Hash = (Get-FileHash $ExePath -Algorithm SHA256).Hash.ToLower()

Write-Host ""
Write-Host "OK: $ExePath ($SizeMB MB)" -ForegroundColor Green
Write-Host "SHA-256: $Hash" -ForegroundColor Yellow

if (-not $SkipInstaller) {
    $Iscc = $null
    $Candidatos = @(
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    )
    foreach ($c in $Candidatos) {
        if (Test-Path $c) { $Iscc = $c; break }
    }
    if (-not $Iscc) {
        $Cmd = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
        if ($Cmd) { $Iscc = $Cmd.Source }
    }

    if ($Iscc) {
        Write-Host ""
        Write-Host "==> Generando instalador Inno Setup..." -ForegroundColor Cyan
        & $Iscc "/DMyAppVersion=$Version" (Join-Path $Root "installer.iss")
        if ($LASTEXITCODE -ne 0) {
            throw "Inno Setup terminó con error."
        }
        $SetupPath = Join-Path $Root "dist\GestorLocal_Setup.exe"
        if (Test-Path $SetupPath) {
            $SetupHash = (Get-FileHash $SetupPath -Algorithm SHA256).Hash.ToLower()
            $SetupMB = [Math]::Round((Get-Item $SetupPath).Length / 1MB, 2)
            Write-Host "OK: $SetupPath ($SetupMB MB)" -ForegroundColor Green
            Write-Host "Setup SHA-256: $SetupHash" -ForegroundColor Yellow
        }
    } else {
        Write-Host ""
        Write-Host "Aviso: Inno Setup 6 (ISCC.exe) no está instalado. Se omitió GestorLocal_Setup.exe." -ForegroundColor DarkYellow
        Write-Host "Descargalo gratis desde: https://jrsoftware.org/isinfo.php" -ForegroundColor DarkYellow
    }
}