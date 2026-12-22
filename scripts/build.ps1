<#
.SYNOPSIS
  Builds every OmniPointer download into website\downloads and writes manifest.json.
.EXAMPLE
  .\scripts\build.ps1 -BaseUrl http://10.0.0.18/omnipointer
#>
param(
    [string]$BaseUrl = "http://10.0.0.18/omnipointer",
    [switch]$SkipAndroid,
    [switch]$SkipExe
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$out = Join-Path $root "website\downloads"
$work = Join-Path ([IO.Path]::GetTempPath()) "omnipointer-build"  # outside OneDrive to avoid sync locks
Set-Location $root

$version = (Select-String -Path pyproject.toml -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
Write-Host "Building OmniPointer $version -> $out"
if (Test-Path $out) { Remove-Item -Recurse -Force $out }
New-Item -ItemType Directory -Force $out, $work | Out-Null

# 1. Python wheel (macOS / Linux / any OS with Python)
python -m pip wheel . --no-deps -w $out -q
if ($LASTEXITCODE) { throw "wheel build failed" }
$wheel = (Get-ChildItem $out -Filter *.whl | Select-Object -First 1).Name

# 2. Standalone Windows executable
if (-not $SkipExe) {
    python -m PyInstaller --noconfirm --clean --onefile --console --name OmniPointer-Windows-x64 `
        --distpath $out --workpath "$work\pyi" --specpath $work `
        --add-data "$root\omnipointer\web;omnipointer\web" `
        --collect-submodules omnipointer `
        "$root\scripts\entry.py" | Out-Null
    if ($LASTEXITCODE) { throw "PyInstaller failed" }
    # Portable folder build: works where policies block DLLs unpacked to %TEMP% by the one-file exe
    python -m PyInstaller --noconfirm --clean --onedir --console --name OmniPointer `
        --distpath "$work\portable" --workpath "$work\pyi2" --specpath $work `
        --add-data "$root\omnipointer\web;omnipointer\web" `
        --collect-submodules omnipointer `
        "$root\scripts\entry.py" | Out-Null
    if ($LASTEXITCODE) { throw "PyInstaller (portable) failed" }
    Compress-Archive -Path "$work\portable\OmniPointer" -DestinationPath "$out\OmniPointer-Windows-x64-portable.zip" -Force
}

# 3. Android / Fire TV APK
if (-not $SkipAndroid) {
    Push-Location android
    try {
        # OneDrive sync can lock incremental Kotlin outputs; always build from a clean app\build
        Remove-Item -Recurse -Force app\build -ErrorAction SilentlyContinue
        & .\gradlew.bat assembleDebug --no-daemon -q
        if ($LASTEXITCODE) { throw "gradle build failed" }
    } finally { Pop-Location }
    Copy-Item android\app\build\outputs\apk\debug\app-debug.apk "$out\OmniPointer-Android.apk"
}

# 4. Install scripts (LF line endings, base URL + wheel name baked in)
foreach ($s in "install-macos.sh", "install-linux.sh") {
    $text = (Get-Content "installers\$s" -Raw).Replace("__BASE_URL__", $BaseUrl).Replace("__WHEEL__", $wheel) -replace "`r`n", "`n"
    [IO.File]::WriteAllText("$out\$s", $text, (New-Object Text.UTF8Encoding $false))
}
foreach ($s in "install-windows.ps1", "setup-android.ps1") {
    $ps = (Get-Content "installers\$s" -Raw).Replace("__BASE_URL__", $BaseUrl)
    [IO.File]::WriteAllText("$out\$s", $ps, (New-Object Text.UTF8Encoding $false))
}

# 5. Source archive of the committed tree (falls back to the working tree)
$zip = "$out\OmniPointer-source.zip"
git rev-parse --verify HEAD 2>$null | Out-Null
if ($LASTEXITCODE -eq 0) {
    git archive --format zip --prefix OmniPointer/ -o $zip HEAD
} else {
    $files = Get-ChildItem -Recurse -File | Where-Object { $_.FullName -notmatch '\\(build|\.gradle|website\\downloads|dist|__pycache__|\.git)\\' }
    Compress-Archive -Path $files.FullName -DestinationPath $zip -Force
}

# 6. Manifest consumed by the website
$files = Get-ChildItem $out -File | Sort-Object Name | ForEach-Object {
    [ordered]@{ name = $_.Name; size = $_.Length; sha256 = (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower() }
}
[ordered]@{ version = $version; built = (Get-Date).ToUniversalTime().ToString("o"); files = @($files) } |
    ConvertTo-Json -Depth 4 | Set-Content "$out\manifest.json" -Encoding utf8
Remove-Item -Recurse -Force $work, (Join-Path $root "omnipointer.egg-info") -ErrorAction SilentlyContinue
Get-ChildItem $out | Format-Table Name, Length -AutoSize | Out-String
