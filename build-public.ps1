param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$previousCache = $env:PYINSTALLER_CONFIG_DIR
Push-Location -LiteralPath $PSScriptRoot
try {
    $stage = Join-Path $PSScriptRoot '.build/public-windows'
    New-Item -ItemType Directory -Path $stage -Force | Out-Null
    $dist = Join-Path $stage 'distribution'
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $stage 'cache'
    $desktop = '硬件工程师智能平台'
    $packageFlags = @('--noconfirm', '--distpath', $dist, '--workpath', "$stage/work",
                      '--specpath', $stage, '--add-data', "$PSScriptRoot/recipes;recipes",
                      '--add-data', "$PSScriptRoot/examples/buck-r04-requirements.json;examples",
                      '--exclude-module', 'numpy', '--exclude-module', 'tkinter')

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
    & $Python -B portable_kit.py $dist --public-windows
    if ($LASTEXITCODE -ne 0) { throw '公开发行包打包失败。' }
}
finally {
    $env:PYINSTALLER_CONFIG_DIR = $previousCache
    Pop-Location
}
