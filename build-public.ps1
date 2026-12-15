param([string]$Python = 'python', [string]$QR92Reader)
$ErrorActionPreference = 'Stop'
$previousCache = $env:PYINSTALLER_CONFIG_DIR
$previousBackend = $env:MPLBACKEND
$env:MPLBACKEND = 'Agg'
if ($QR92Reader) { $QR92Reader = (Resolve-Path -LiteralPath $QR92Reader).Path }
Push-Location -LiteralPath $PSScriptRoot
try {
    $stage = Join-Path $PSScriptRoot '.build/public-windows'
    New-Item -ItemType Directory -Path $stage -Force | Out-Null
    $dist = Join-Path $stage 'distribution'
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $stage 'cache'
    $desktop = '硬件工程师智能平台'
    $recipeRoot = Join-Path $PSScriptRoot 'recipes'
    $workflow = Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $recipeRoot 'power-supply/workflow.json') | ConvertFrom-Json
    $pcbResources = @($workflow.pcb_review.PSObject.Properties | ForEach-Object { 'power-supply/' + $_.Value })
    $recipeData = foreach ($file in Get-ChildItem -File -Recurse -LiteralPath $recipeRoot) {
        $relative = [IO.Path]::GetRelativePath($recipeRoot, $file.FullName).Replace('\','/')
        if ($file.Name.StartsWith('~$') -or $relative -match '(^|/)__pycache__/|\.py[co]$') { continue }
        if ($relative.StartsWith('power-supply/pcb-review/') -and $relative -notin $pcbResources) { continue }
        '--add-data'
        "$($file.FullName);$([IO.Path]::GetDirectoryName("recipes/$relative"))"
    }
    $packageFlags = @('--noconfirm', '--distpath', $dist, '--workpath', "$stage/work",
                      '--specpath', $stage,
                      '--add-data', "$PSScriptRoot/examples/buck-r04-requirements.json;examples",
                      '--exclude-module', 'tkinter') + $recipeData

    & $Python -B -c "import os; os.environ['QT_QPA_PLATFORM']='offscreen'; from PySide6.QtWidgets import QApplication; from appearance import glyph; app=QApplication([]); assert glyph('brand','#dbfae9',96,'#146964').save('.build/public-windows/platform.ico','ICO')"
    if ($LASTEXITCODE -ne 0) { throw '程序图标生成失败。' }
    & $Python -m PyInstaller @packageFlags --onedir --windowed --contents-directory '_runtime' --name $desktop --icon "$stage/platform.ico" workbench.py
    if ($LASTEXITCODE -ne 0) { throw 'Windows 桌面程序打包失败。' }

    # The application uses Qt Widgets. Refuse an unexpected Virtual Keyboard dependency.
    $runtime = Join-Path $dist "$desktop/_runtime"
    if (Get-ChildItem -LiteralPath $runtime -Recurse -File -Filter '*virtualkeyboard*') {
        throw '请在仅安装 PySide6-Essentials 的构建虚拟环境中重跑。'
    }
    & $Python -m PyInstaller @packageFlags --onefile --console --name 'hwflow' --exclude-module PySide6 hwflow.py
    if ($LASTEXITCODE -ne 0) { throw '工程流程命令行打包失败。' }
    $kitFlags = @('--public-windows')
    if ($QR92Reader) { $kitFlags += @('--qr92-reader', $QR92Reader) }
    & $Python -B portable_kit.py $dist @kitFlags
    if ($LASTEXITCODE -ne 0) { throw '公开发行包打包失败。' }
}
finally {
    $env:PYINSTALLER_CONFIG_DIR = $previousCache
    $env:MPLBACKEND = $previousBackend
    Pop-Location
}
