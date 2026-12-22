<#
.SYNOPSIS
  Publishes what build.ps1 made as a GitHub release, adds the macOS app (GitHub Actions builds it on a Mac when
  the release is published), then deploys the website with every download to the NAS.
.EXAMPLE
  .\scripts\build.ps1; .\scripts\release.ps1 -NotesFile notes.md
.PARAMETER SkipMac
  Don't wait for the macOS app: the website then shows its download as not available.
#>
param(
    [string]$NotesFile,
    [string]$Repo = "nileshagarwal10/OmniPointer",
    [string]$BaseUrl = "http://10.0.0.18/omnipointer",
    [switch]$SkipMac,
    [switch]$SkipDeploy
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$out = Join-Path $root "website\downloads"
$dmg = "OmniPointer-macOS.dmg"
Set-Location $root

function Invoke-Gh {
    $err = New-TemporaryFile
    try {
        $text = & gh @args 2> $err.FullName
        if ($LASTEXITCODE) { throw "gh $($args -join ' ') failed: $(Get-Content $err.FullName -Raw)" }
        $text
    } finally { Remove-Item $err.FullName -ErrorAction SilentlyContinue }
}

# The release is made from the pushed commit that website\downloads was built from.
if (-not (Test-Path "$out\manifest.json")) { throw "Run scripts\build.ps1 first." }
$version = (Get-Content "$out\manifest.json" -Raw | ConvertFrom-Json).version
$tag = "v$version"
if (git status --porcelain --untracked-files=no) { throw "Commit your changes first: the release is made from HEAD." }
$head = (git rev-parse HEAD).Trim()
git fetch -q origin
if (-not (git branch -r --contains $head)) { throw "Push $head to GitHub first." }
$zip = [IO.File]::ReadAllBytes("$out\OmniPointer-source.zip")
$builtFrom = [Text.Encoding]::ASCII.GetString($zip, $zip.Length - 40, 40)   # git archive puts the commit in the zip comment
if ($builtFrom -ne $head) { throw "website\downloads was built from $builtFrom, not HEAD ($head). Run scripts\build.ps1 again." }

# 1. The release, with everything built here (the Mac app is added by the workflow)
$assets = (Get-ChildItem $out -File | Where-Object { $_.Name -notin "manifest.json", $dmg }).FullName
& gh release view $tag --repo $Repo *> $null
if ($LASTEXITCODE -eq 0) {
    Write-Host "Release $tag exists: replacing its files"
    Invoke-Gh release upload $tag @assets --repo $Repo --clobber | Out-Null
} else {
    $notes = if ($NotesFile) { @("--notes-file", $NotesFile) } else { @("--generate-notes") }
    Invoke-Gh release create $tag @assets --repo $Repo --target $head --title "OmniPointer $version" @notes | Out-Null
    Write-Host "Published https://github.com/$Repo/releases/tag/$tag"
}

# 2. The Mac app
if (-not $SkipMac) {
    $attached = (Invoke-Gh release view $tag --repo $Repo --json assets | ConvertFrom-Json).assets.name -contains $dmg
    if (-not $attached) {
        Write-Host "Waiting for the macOS app (GitHub Actions builds it on a Mac, about 5 minutes)..."
        $run = $null
        foreach ($i in 1..36) {
            $runs = Invoke-Gh run list --repo $Repo --workflow macos.yml --event release --limit 20 --json "databaseId,headSha"
            $run = ($runs | ConvertFrom-Json | Where-Object headSha -eq $head | Select-Object -First 1).databaseId
            if ($run) { break }
            Start-Sleep 5
        }
        if (-not $run) { throw "The macOS build didn't start. Run 'macOS app' from the repository's Actions tab with tag $tag and upload ticked, then run this again." }
        & gh run watch $run --repo $Repo --exit-status --interval 15 | Out-Null
        if ($LASTEXITCODE) { throw "The macOS build failed: gh run view $run --repo $Repo --log-failed" }
    }
    Invoke-Gh release download $tag --repo $Repo --pattern $dmg --dir $out --clobber | Out-Null
    Write-Host "Added $dmg"
}

# 3. The website
& "$PSScriptRoot\write-manifest.ps1" -Folder $out -Version $version
if (-not $SkipDeploy) {
    & "$PSScriptRoot\deploy-nas.ps1"
    $local = Get-Content "$out\manifest.json" -Raw | ConvertFrom-Json
    $live = Invoke-RestMethod "$BaseUrl/downloads/manifest.json" -Headers @{ "Cache-Control" = "no-cache" }
    if ($live.built -ne $local.built) { throw "The website still serves an older manifest.json ($($live.built))." }
    Write-Host "Website updated: $BaseUrl/ ($($local.files.Count) downloads)"
}
