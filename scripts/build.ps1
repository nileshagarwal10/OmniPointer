<#
.SYNOPSIS
  Builds every OmniPointer download into website\downloads and writes manifest.json.
  (The macOS app is built on a Mac by GitHub Actions: see scripts\release.ps1.)
.PARAMETER BaseUrl
  Where this copy of the website is served (the NAS). The install scripts in website\downloads point there.
  The public website bakes its own copies of the scripts (scripts\deploy-cloudflare.ps1, with scripts\make_site.py).
.PARAMETER SiteUrl
  The public website, shown by Windows as the app's support link.
.EXAMPLE
  .\scripts\build.ps1 -BaseUrl http://10.0.0.18/omnipointer
#>
param(
    [string]$BaseUrl = "http://10.0.0.18/omnipointer",
    [string]$SiteUrl = "https://omnipointer.mlife.ai/",
    [switch]$SkipAndroid,
    [switch]$SkipExe,
    [switch]$SkipMsi
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$out = Join-Path $root "website\downloads"
$work = Join-Path ([IO.Path]::GetTempPath()) "omnipointer-build"  # outside OneDrive to avoid sync locks
$tools = Join-Path $env:LOCALAPPDATA "OmniPointer-tools"
Set-Location $root

$version = (Select-String -Path pyproject.toml -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
Write-Host "Building OmniPointer $version -> $out"
foreach ($d in $out, $work) { if (Test-Path $d) { Remove-Item -Recurse -Force $d } }
New-Item -ItemType Directory -Force $out, $work | Out-Null

# 1. Android / Fire TV APK (first: the desktop app ships it for "Add a phone or TV")
$apk = Join-Path $work "OmniPointer-Android.apk"
$built = "android\app\build\outputs\apk\full\debug\app-full-debug.apk"
if (-not $SkipAndroid) {
    Push-Location android
    try {
        # OneDrive sync can lock incremental Kotlin outputs; always build from a clean app\build
        Remove-Item -Recurse -Force app\build -ErrorAction SilentlyContinue
        # The "full" build (TV support, setup over ADB); the Google Play build is scripts\build-play.ps1's
        & .\gradlew.bat assembleFullDebug --no-daemon -q
        if ($LASTEXITCODE) { throw "gradle build failed" }
    } finally { Pop-Location }
}
if (Test-Path $built) {
    Copy-Item $built $apk
    Copy-Item $apk "$out\OmniPointer-Android.apk"
} else {
    Write-Warning "No Android build found: the desktop app won't include the Android app."
    $apk = $null
}

# 2. Python wheel (macOS / Linux / any OS with Python)
python -m pip wheel . --no-deps -w $out -q
if ($LASTEXITCODE) { throw "wheel build failed" }
$wheel = (Get-ChildItem $out -Filter *.whl | Select-Object -First 1).Name

# 3. The Windows app: OmniPointer.exe (window) + OmniPointer.com (command line), as an MSI and a portable zip
if (-not $SkipExe) {
    $env:OMP_VERSION = $version
    $env:OMP_APK = $apk
    python -m PyInstaller --noconfirm --clean --distpath "$work\dist" --workpath "$work\pyi" "$root\packaging\windows.spec" | Out-Null
    if ($LASTEXITCODE) { throw "PyInstaller failed" }
    $app = Join-Path $work "dist\OmniPointer"
    Move-Item (Join-Path $app "omnipointer-cli.exe") (Join-Path $app "OmniPointer.com")
    Compress-Archive -Path $app -DestinationPath "$out\OmniPointer-Windows-x64-portable.zip" -Force

    # Single-file command-line build (needs no install; work PCs may block it: it unpacks DLLs to %TEMP%)
    python -m PyInstaller --noconfirm --clean --onefile --console --name OmniPointer-Windows-x64 `
        --distpath $out --workpath "$work\pyi1" --specpath $work --icon "$root\packaging\icons\OmniPointer.ico" `
        --add-data "$root\omnipointer\web;omnipointer\web" --add-data "$root\omnipointer\assets;omnipointer\assets" `
        --collect-submodules omnipointer --exclude-module omnipointer.platforms.macos `
        "$root\scripts\entry.py" | Out-Null
    if ($LASTEXITCODE) { throw "PyInstaller (single file) failed" }

    if (-not $SkipMsi) {
        $wix = Join-Path $tools "wix314"
        if (-not (Test-Path "$wix\candle.exe")) {
            Write-Host "Getting the WiX Toolset (one time)..."
            New-Item -ItemType Directory -Force $wix | Out-Null
            Invoke-WebRequest "https://github.com/wixtoolset/wix3/releases/download/wix3141rtm/wix314-binaries.zip" `
                -OutFile "$wix.zip" -UseBasicParsing
            Expand-Archive "$wix.zip" $wix -Force
            Remove-Item "$wix.zip"
        }
        python scripts\make_wxs_files.py $app "$work\Files.wxs"
        if ($LASTEXITCODE) { throw "file list for the MSI failed" }
        $icons = "$root\packaging\icons"
        & "$wix\candle.exe" -nologo -arch x64 -ext WixUIExtension -out "$work\wixobj\" `
            "-dVersion=$version" "-dAppDir=$app" "-dIcon=$icons\OmniPointer.ico" "-dBanner=$icons\banner.bmp" `
            "-dDialog=$icons\dialog.bmp" "-dUrl=$SiteUrl" "$root\packaging\windows\OmniPointer.wxs" "$work\Files.wxs"
        if ($LASTEXITCODE) { throw "candle failed" }
        # ICE38/ICE91: files of a per-user app are keyed by the files themselves, which is fine for its own folder.
        & "$wix\light.exe" -nologo -ext WixUIExtension -cultures:en-us -sice:ICE38 -sice:ICE91 -spdb `
            -out "$out\OmniPointer-Windows.msi" (Get-ChildItem "$work\wixobj\*.wixobj").FullName
        if ($LASTEXITCODE) { throw "light failed" }
    }
}

# 4. Install scripts (LF line endings for the shell scripts; site URL, download folder and wheel name baked in)
$bake = { param($text) $text.Replace("__BASE_URL__", $BaseUrl).Replace("__FILES_URL__", "$BaseUrl/downloads").Replace("__WHEEL__", $wheel) }
foreach ($s in "install-macos.sh", "install-macos-app.sh", "install-linux.sh") {
    $text = (& $bake (Get-Content "installers\$s" -Raw)) -replace "`r`n", "`n"
    [IO.File]::WriteAllText("$out\$s", $text, (New-Object Text.UTF8Encoding $false))
}
foreach ($s in "install-windows.ps1", "setup-android.ps1") {
    [IO.File]::WriteAllText("$out\$s", (& $bake (Get-Content "installers\$s" -Raw)), (New-Object Text.UTF8Encoding $false))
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

# 6. Manifest consumed by the website and the installers
& "$PSScriptRoot\write-manifest.ps1" -Folder $out -Version $version
Remove-Item -Recurse -Force $work, (Join-Path $root "omnipointer.egg-info") -ErrorAction SilentlyContinue
Get-ChildItem $out | Format-Table Name, Length -AutoSize | Out-String
