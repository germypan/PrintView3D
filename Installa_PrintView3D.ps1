$ErrorActionPreference = 'Stop'
$sourceExe = Join-Path $PSScriptRoot 'PrintView3D.exe'
if (-not (Test-Path -LiteralPath $sourceExe)) { throw 'PrintView3D.exe is missing. Extract the complete ZIP first.' }
$installDir = Join-Path $env:LOCALAPPDATA 'Programs\PrintView3D'
$startMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
$shortcutPath = Join-Path $startMenu 'PrintView3D.lnk'
New-Item -ItemType Directory -Path $installDir -Force | Out-Null
Copy-Item -LiteralPath $sourceExe -Destination (Join-Path $installDir 'PrintView3D.exe') -Force
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = Join-Path $installDir 'PrintView3D.exe'
$shortcut.WorkingDirectory = $installDir
$shortcut.Description = 'Quick STL and 3MF preview'
$shortcut.IconLocation = (Join-Path $installDir 'PrintView3D.exe') + ',0'
$shortcut.Save()
Write-Host 'PrintView3D installed. Find it in the Start menu.' -ForegroundColor Green

