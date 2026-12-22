# Builds dist\DearMoments-Setup-<version>.exe
#   1. icon + version info   2. DearMoments.exe with PyInstaller   3. installer with Inno Setup
# Run from any folder:  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$py = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
$version = (& $py -c "import stallsync; print(stallsync.__version__)").Trim()
Write-Host "Building Dear Moments $version"

New-Item -ItemType Directory -Force build | Out-Null
& $py -c "from stallsync.icon import save_ico; save_ico('build/stallsync.ico')"
$v = ($version.Split('.') + @('0','0','0'))[0..3] -join ', '
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($v), prodvers=($v)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'Dear Moments'),
    StringStruct('FileDescription', 'Dear Moments - live photo magnets'),
    StringStruct('FileVersion', '$version'),
    StringStruct('ProductName', 'Dear Moments'),
    StringStruct('ProductVersion', '$version')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
"@ | Set-Content -Encoding UTF8 build\version_info.txt

& $py -m pip install --quiet pyinstaller
& $py -m PyInstaller --noconfirm --clean --distpath dist --workpath build\pyi packaging\stallsync.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
  Write-Host "Inno Setup 6 not found - install it from https://jrsoftware.org/isdl.php (or: choco install innosetup)"
  Write-Host "The program itself is ready in dist\DearMoments\DearMoments.exe"
  exit 2
}
& $iscc "/DAppVer=$version" packaging\installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Write-Host "Done: dist\DearMoments-Setup-$version.exe"
