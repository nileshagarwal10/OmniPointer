<#
.SYNOPSIS
  Publishes the website on Cloudflare Pages at https://omnipointer.mlife.ai, built from website\ and the latest
  GitHub release.
.DESCRIPTION
  scripts\make_site.py builds the site: its download buttons and its install scripts fetch the files from the
  GitHub release, so GitHub counts every download and the page shows the counts, and downloads\manifest.json lists
  every file with its size, SHA-256 and release URL. The site holds no app files itself; links to the files it used
  to serve (/downloads/<file>) are redirected to the release. Publish the release first: scripts\release.ps1 runs
  this script at the end.
  Needs Python 3, Node.js and gh; the first time, wrangler asks you to log in to Cloudflare (the account with the
  mlife.ai domain).
.PARAMETER BuildOnly
  Only build the site (in %TEMP%\omnipointer-site), don't upload it.
.EXAMPLE
  .\scripts\deploy-cloudflare.ps1
#>
param(
    [string]$Repo = "nileshagarwal10/OmniPointer",
    [string]$SiteUrl = "https://omnipointer.mlife.ai",
    [string]$Project = "omnipointer",
    [string]$AccountId = "67d1df19f49b22bbb238e399eed22b09",   # the Mlife account
    [switch]$BuildOnly
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$tmp = [IO.Path]::GetTempPath()
$site = Join-Path $tmp "omnipointer-site"   # outside OneDrive to avoid sync locks
$releaseJson = Join-Path $tmp "omnipointer-release.json"
$utf8 = New-Object Text.UTF8Encoding $false

$release = & gh api "repos/$Repo/releases/latest"
if ($LASTEXITCODE) { throw "Couldn't read the latest release of $Repo (gh api)." }
[IO.File]::WriteAllText($releaseJson, ($release -join "`n"), $utf8)
try {
    & python "$PSScriptRoot\make_site.py" --repo $Repo --site-url $SiteUrl --release-json $releaseJson --out $site
    if ($LASTEXITCODE) { throw "make_site.py failed" }
} finally {
    Remove-Item $releaseJson -ErrorAction SilentlyContinue
}
$manifest = Get-Content "$site\downloads\manifest.json" -Raw | ConvertFrom-Json
if (-not $manifest.version) { throw "$Repo has no release yet: publish one first (scripts\release.ps1)." }

# make_site.py writes the same headers and release redirects on every build machine.
$redirects = @($manifest.files | Where-Object { $_.url } | ForEach-Object { "/downloads/$($_.name) $($_.url) 302" })
Write-Host "Built $site for OmniPointer $($manifest.version): $($redirects.Count) files from the release"
if ($BuildOnly) { return }

if (-not $env:CLOUDFLARE_ACCOUNT_ID) { $env:CLOUDFLARE_ACCOUNT_ID = $AccountId }
Push-Location $root
try {
    npx --yes wrangler@4 pages deploy $site --project-name $Project --branch main
    if ($LASTEXITCODE) { throw "wrangler pages deploy failed" }
} finally {
    Pop-Location
}
Write-Host "Deployed to $SiteUrl/"
