#Requires -Version 5.0
<#
.SYNOPSIS
    Builds the Google Play version of the Android app: a signed App Bundle (.aab) to upload in Play Console.

.DESCRIPTION
    The "play" build (android/app/build.gradle.kts): phones and tablets, the accessibility service only after the
    in-app disclosure, nothing over ADB. It's signed with OmniPointer's Play upload key, kept outside the repository:
    %USERPROFILE%\OmniPointer\upload.jks, whose password is next to it in upload.pass.dpapi, encrypted for your
    Windows account (DPAPI). Google Play re-signs the app with its own app signing key; the upload key only proves
    that an upload comes from you, and Play Console can reset it if it's ever lost.

    Output: build\play\OmniPointer-<version>.aab. The script checks that the bundle is signed with the upload key
    ($uploadCert) and isn't debuggable. Raise versionCode in android/app/build.gradle.kts before each upload.

.EXAMPLE
    .\scripts\build-play.ps1
#>
param(
    [string] $KeyDir = (Join-Path $env:USERPROFILE 'OmniPointer')
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
# SHA-256 of the upload key's certificate (CN=Anant Studio, OU=OmniPointer); if the key is ever reset, update it
$uploadCert = '7F:88:1E:E0:A4:C9:E1:06:1D:71:55:A0:BB:D5:F9:C9:5D:01:DF:2E:A3:69:01:D4:4E:A5:F5:5A:47:3F:14:5A'
$keystore = Join-Path $KeyDir 'upload.jks'
$passFile = Join-Path $KeyDir 'upload.pass.dpapi'
foreach ($f in $keystore, $passFile) {
    if (-not (Test-Path $f)) { throw "Missing $f, the Play upload key (see docs\google-play.md)." }
}

$gradleFile = Join-Path $root 'android\app\build.gradle.kts'
$version = [regex]::Match((Get-Content $gradleFile -Raw), 'versionName\s*=\s*"([^"]+)"').Groups[1].Value
$code = [regex]::Match((Get-Content $gradleFile -Raw), 'versionCode\s*=\s*(\d+)').Groups[1].Value
Write-Host "Building OmniPointer $version ($code) for Google Play"

$env:OMP_UPLOAD_KEYSTORE = $keystore
$env:OMP_UPLOAD_KEYSTORE_PASSWORD = [Net.NetworkCredential]::new('', (Get-Content $passFile | ConvertTo-SecureString)).Password
$env:OMP_UPLOAD_KEY_ALIAS = 'omnipointer-upload'
Push-Location (Join-Path $root 'android')
try {
    # OneDrive sync can lock incremental Kotlin outputs; always build from a clean app\build
    Remove-Item -Recurse -Force app\build -ErrorAction SilentlyContinue
    & .\gradlew.bat testPlayDebugUnitTest bundlePlayRelease --no-daemon -q
    if ($LASTEXITCODE) { throw 'gradle build failed' }
} finally {
    Pop-Location
    Remove-Item Env:OMP_UPLOAD_KEYSTORE, Env:OMP_UPLOAD_KEYSTORE_PASSWORD, Env:OMP_UPLOAD_KEY_ALIAS -ErrorAction SilentlyContinue
}

$aab = Join-Path $root 'android\app\build\outputs\bundle\playRelease\app-play-release.aab'
if (-not (Test-Path $aab)) { throw "No bundle at $aab" }
$certs = & keytool -printcert -jarfile $aab 2>&1 | Out-String
$signers = [regex]::Matches($certs, 'SHA256:\s*([0-9A-F:]+)') | ForEach-Object { $_.Groups[1].Value }
if (@($signers).Count -ne 1 -or $signers -ne $uploadCert) {
    throw "The bundle isn't signed with the upload key alone (signers: $($signers -join ', '))."
}
$bundletoolVersion = '1.18.3'
$jar = Join-Path $env:LOCALAPPDATA "OmniPointer-tools\bundletool-all-$bundletoolVersion.jar"
if (-not (Test-Path $jar)) {
    Write-Host "Getting bundletool $bundletoolVersion (one time)..."
    New-Item -ItemType Directory -Force (Split-Path $jar) | Out-Null
    Invoke-WebRequest "https://github.com/google/bundletool/releases/download/$bundletoolVersion/bundletool-all-$bundletoolVersion.jar" `
        -OutFile $jar -UseBasicParsing
}
$manifest = & java -jar $jar dump manifest "--bundle=$aab" 2>&1 | Out-String
if ($LASTEXITCODE -or $manifest -notmatch 'package="com\.omnipointer\.app"') { throw "bundletool couldn't read the bundle:`n$manifest" }
if ($manifest -match 'android:debuggable="true"') { throw 'The bundle is debuggable.' }
if ($manifest -match '<uses-permission[^>]*WRITE_SECURE_SETTINGS|LEANBACK_LAUNCHER') { throw 'The bundle has the full build''s manifest.' }

$out = Join-Path $root 'build\play'
New-Item -ItemType Directory -Force $out | Out-Null
$dest = Join-Path $out "OmniPointer-$version.aab"
Copy-Item $aab $dest -Force
Write-Host ("{0}: {1:N1} MB, signed with the upload key" -f $dest, ((Get-Item $dest).Length / 1MB)) -ForegroundColor Green
