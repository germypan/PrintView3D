$ErrorActionPreference = 'Stop'
$installDir = Join-Path $env:LOCALAPPDATA 'Programs\PrintView3D'
$shortcutPath = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\PrintView3D.lnk'
$classes = 'HKCU:\Software\Classes'
$thumbnailClsid = '{7D1B70A5-8FE9-4A2D-AED7-FD4038A433D1}'
$thumbnailHandler = '{E357FCCD-A995-4576-B01F-234630154E96}'
foreach ($extension in @('.stl', '.3mf')) {
    $openWithPath = Join-Path $classes "$extension\OpenWithProgids"
    $progId = if ($extension -eq '.stl') { 'PrintView3DSTL' } else { 'PrintView3D3MF' }
    if (Test-Path -LiteralPath $openWithPath) {
        Remove-ItemProperty -LiteralPath $openWithPath -Name $progId -ErrorAction SilentlyContinue
    }
    $handlerPath = Join-Path $classes "$extension\ShellEx\$thumbnailHandler"
    if (Test-Path -LiteralPath $handlerPath) { Remove-Item -LiteralPath $handlerPath -Recurse -Force }
}
$keys = @(
    (Join-Path $classes 'Applications\PrintView3D.exe'),
    (Join-Path $classes 'PrintView3DSTL'),
    (Join-Path $classes 'PrintView3D3MF'),
    (Join-Path $classes "CLSID\$thumbnailClsid"),
    'HKCU:\Software\PrintView3D\Capabilities'
)
foreach ($key in $keys) { if (Test-Path -LiteralPath $key) { Remove-Item -LiteralPath $key -Recurse -Force } }
Remove-ItemProperty -LiteralPath 'HKCU:\Software\RegisteredApplications' -Name 'PrintView3D' -ErrorAction SilentlyContinue
if (Test-Path -LiteralPath $shortcutPath) { Remove-Item -LiteralPath $shortcutPath -Force }
if (Test-Path -LiteralPath $installDir) { Remove-Item -LiteralPath $installDir -Recurse -Force }
try {
    Add-Type -Namespace Win32 -Name Shell -MemberDefinition '[DllImport("shell32.dll")] public static extern void SHChangeNotify(uint eventId, uint flags, IntPtr item1, IntPtr item2);'
    [Win32.Shell]::SHChangeNotify(0x08000000, 0, [IntPtr]::Zero, [IntPtr]::Zero)
} catch { }
Write-Host 'PrintView3D removed.' -ForegroundColor Green

