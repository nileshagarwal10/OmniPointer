<#
.SYNOPSIS
  Publishes website\ on Cloudflare Pages at https://omnipointer.mlife.ai, with the downloads in website\downloads.
.DESCRIPTION
  The site serves the downloads itself, as the NAS copy does (the GitHub repository is private, so the release's
  files aren't public): the install scripts are baked for this site, and downloads\manifest.json lists every file
  with its size and SHA-256. The files are the ones scripts\build.ps1 left in website\downloads (the last release).
  Needs Node.js; the first time, wrangler asks you to log in to Cloudflare (the account with the mlife.ai domain).
.PARAMETER BuildOnly
  Only build the site (in %TEMP%\omnipointer-site), don't upload it.
.EXAMPLE
  .\scripts\deploy-cloudflare.ps1
#>
param(
    [string]$SiteUrl = "https://omnipointer.mlife.ai",
    [string]$Project = "omnipointer",
    [string]$AccountId = "67d1df19f49b22bbb238e399eed22b09",   # the Mlife account
    [switch]$BuildOnly
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$src = Join-Path $root "website"
$files = Join-Path $src "downloads"
if (-not (Test-Path "$files\manifest.json")) { throw "Run scripts\build.ps1 first." }
$version = (Get-Content "$files\manifest.json" -Raw | ConvertFrom-Json).version
$built = (Select-String -Path "$files\manifest.json" -Pattern '"built":\s*"([^"]+)"').Matches[0].Groups[1].Value
$site = Join-Path ([IO.Path]::GetTempPath()) "omnipointer-site"   # outside OneDrive to avoid sync locks
if (Test-Path $site) { Remove-Item -Recurse -Force $site }

robocopy $src $site /E /XD $files /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed with code $LASTEXITCODE" }
$out = Join-Path $site "downloads"
New-Item -ItemType Directory -Force $out | Out-Null
$scripts = "install-windows.ps1", "setup-android.ps1", "install-macos.sh", "install-linux.sh"
Get-ChildItem $files -File | Where-Object { $_.Name -notin $scripts -and $_.Name -ne "manifest.json" } |
    Copy-Item -Destination $out
$wheel = (Get-ChildItem $out -Filter *.whl | Select-Object -First 1).Name

# The install scripts download from this site (scripts\build.ps1 bakes the NAS copy's the same way)
$bake = { param($text) $text.Replace("__BASE_URL__", $SiteUrl).Replace("__FILES_URL__", "$SiteUrl/downloads").Replace("__WHEEL__", $wheel) }
foreach ($s in $scripts) {
    $text = & $bake (Get-Content (Join-Path $root "installers\$s") -Raw -Encoding utf8)
    if ($s.EndsWith(".sh")) { $text = $text -replace "`r`n", "`n" }
    [IO.File]::WriteAllText((Join-Path $out $s), $text, (New-Object Text.UTF8Encoding $false))
}
& "$PSScriptRoot\write-manifest.ps1" -Folder $out -Version $version -Built $built

# Cache-bust CSS/JS, and serve the install scripts as text, so a browser shows them instead of saving them
$stamp = ((Get-FileHash "$site\style.css").Hash + (Get-FileHash "$site\site.js").Hash).Substring(0, 12).ToLower()
foreach ($p in "index.html", "404.html", "privacy.html") {
    $page = (Get-Content "$site\$p" -Raw -Encoding utf8).Replace("__ASSET_VERSION__", $stamp)
    [IO.File]::WriteAllText("$site\$p", $page, (New-Object Text.UTF8Encoding $false))
}
# Same security headers as mlife.ai; connect-src also allows api.github.com, which site.js asks for download counts.
# With 404.html in the site, Pages answers unknown paths (scanners probing /.env, /dump.sql...) with 404, not the home page.
$security = @(
    "/*",
    "  X-Content-Type-Options: nosniff",
    "  X-Frame-Options: DENY",
    "  Referrer-Policy: strict-origin-when-cross-origin",
    "  Permissions-Policy: camera=(), microphone=(), geolocation=()",
    "  Content-Security-Policy: default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self' https://static.cloudflareinsights.com; connect-src 'self' https://api.github.com https://cloudflareinsights.com; font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'; upgrade-insecure-requests"
) -join "`n"
$headers = ($scripts | ForEach-Object { "/downloads/$_`n  Content-Type: text/plain; charset=utf-8" }) -join "`n"
[IO.File]::WriteAllText("$site\_headers", "$security`n$headers`n", (New-Object Text.UTF8Encoding $false))
Write-Host "Built $site for OmniPointer $version"
if ($BuildOnly) { return }

if (-not $env:CLOUDFLARE_ACCOUNT_ID) { $env:CLOUDFLARE_ACCOUNT_ID = $AccountId }
Push-Location $root
try {
    npx --yes wrangler@4 pages deploy $site --project-name $Project --branch main
    if ($LASTEXITCODE) { throw "wrangler pages deploy failed" }
} finally { Pop-Location }
Write-Host "Deployed to $SiteUrl/"
