# OmniPointer installer for Windows.
#   irm __BASE_URL__/downloads/install-windows.ps1 | iex
# Installs the portable build to %LOCALAPPDATA%\Programs\OmniPointer and adds Start Menu + Desktop shortcuts.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$base = if ($env:OMP_BASE) { $env:OMP_BASE } else { "__BASE_URL__" }
$dest = Join-Path $env:LOCALAPPDATA "Programs\OmniPointer"
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("omp-" + [guid]::NewGuid().ToString("N"))

Write-Host "Downloading OmniPointer..."
New-Item -ItemType Directory -Force $tmp | Out-Null
try {
    Invoke-WebRequest "$base/downloads/OmniPointer-Windows-x64-portable.zip" -OutFile "$tmp\omp.zip" -UseBasicParsing
    Expand-Archive "$tmp\omp.zip" $tmp -Force
    Get-Process OmniPointer -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$dest*" } | ForEach-Object { Stop-Process -Id $_.Id -Force }
    if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
    New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
    Move-Item "$tmp\OmniPointer" $dest
} finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}

$exe = Join-Path $dest "OmniPointer.exe"
$shell = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("Desktop"))) {
    $lnk = $shell.CreateShortcut((Join-Path $dir "OmniPointer.lnk"))
    $lnk.TargetPath = $exe
    $lnk.WorkingDirectory = $dest
    $lnk.Description = "Share one mouse & keyboard across devices"
    $lnk.Save()
}

$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (($userPath -split ";") -notcontains $dest) {
    [Environment]::SetEnvironmentVariable("Path", ($userPath.TrimEnd(";") + ";" + $dest).TrimStart(";"), "User")
}

Write-Host ""
Write-Host "OmniPointer installed to $dest" -ForegroundColor Green
Write-Host "  Start it from the Start Menu / Desktop shortcut 'OmniPointer' (choose Host or Join),"
Write-Host "  or in a new terminal:  OmniPointer host   |   OmniPointer join <GROUP-ID>"
Write-Host "  Allow it through Windows Firewall on Private networks when asked."
