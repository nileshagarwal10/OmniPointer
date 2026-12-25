<#
.SYNOPSIS
  Publishes what build.ps1 made: has GitHub Actions build the macOS app, publishes the GitHub release with every
  download, and updates both websites (the NAS copy, and https://omnipointer.mlife.ai, built from the release).
.DESCRIPTION
  GitHub counts every download of a release file and the public website shows those counts, so nothing here
  downloads a published file: the Mac build takes the Android app from a temporary draft release, the .dmg comes
  back as a workflow artifact, and the release is published once, with all its files.
  gh acts as the repository's owner when gh is signed in to that account (gh auth login), whichever account is
  the active one.
.EXAMPLE
  .\scripts\build.ps1; .\scripts\release.ps1 -NotesFile notes.md
.PARAMETER SkipMac
  Publish without the macOS app: the websites then show its download as not available.
.PARAMETER SkipNas
  Don't update the NAS copy of the website.
.PARAMETER SkipWebsite
  Don't update the public website (scripts\deploy-cloudflare.ps1).
#>
param(
    [string]$NotesFile,
    [string]$Repo = "nileshagarwal10/OmniPointer",
    [string]$SiteUrl = "https://omnipointer.mlife.ai",
    [string]$NasUrl = "http://10.0.0.18/omnipointer",
    [switch]$SkipMac,
    [switch]$SkipNas,
    [switch]$SkipWebsite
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

$savedToken = $env:GH_TOKEN
$ownerToken = & gh auth token --user $Repo.Split("/")[0] 2>$null
if ($LASTEXITCODE -eq 0 -and $ownerToken) { $env:GH_TOKEN = "$ownerToken".Trim() }
try {
    # The release is made from main, at the commit website\downloads was built from.
    if (-not (Test-Path "$out\manifest.json")) { throw "Run scripts\build.ps1 first." }
    $version = (Get-Content "$out\manifest.json" -Raw | ConvertFrom-Json).version
    $tag = "v$version"
    if (git status --porcelain --untracked-files=no) { throw "Commit your changes first: the release is made from HEAD." }
    $head = (git rev-parse HEAD).Trim()
    git fetch -q origin
    if ((git rev-parse origin/main).Trim() -ne $head) { throw "Push $head to origin/main first: the Mac app is built from main." }
    $zip = [IO.File]::ReadAllBytes("$out\OmniPointer-source.zip")
    $builtFrom = [Text.Encoding]::ASCII.GetString($zip, $zip.Length - 40, 40)   # git archive puts the commit in the zip comment
    if ($builtFrom -ne $head) { throw "website\downloads was built from $builtFrom, not HEAD ($head). Run scripts\build.ps1 again." }

    & gh release view $tag --repo $Repo *> $null
    $exists = $LASTEXITCODE -eq 0
    $published = if ($exists) { @((Invoke-Gh release view $tag --repo $Repo --json assets | ConvertFrom-Json).assets.name) } else { @() }

    # 1. The Mac app, built from a temporary draft that holds the Android app it ships
    if (-not $SkipMac -and $published -notcontains $dmg) {
        Remove-Item "$out\$dmg" -ErrorAction SilentlyContinue
        $draft = "build-$tag"
        Write-Host "Building the macOS app on GitHub Actions (about 5 minutes)..."
        & gh release delete $draft --repo $Repo --yes *> $null   # left over from an interrupted run
        Invoke-Gh release create $draft "$out\OmniPointer-Android.apk" --repo $Repo --draft --target $head `
            --title "Build input for $tag (temporary)" --notes "Deleted when the macOS app is built." | Out-Null
        try {
            $before = @((Invoke-Gh run list --repo $Repo --workflow macos.yml --limit 20 --json databaseId | ConvertFrom-Json).databaseId)
            Invoke-Gh workflow run macos.yml --repo $Repo --ref main -f tag=$draft -f upload=false | Out-Null
            $run = $null
            foreach ($i in 1..60) {
                Start-Sleep 3
                $runs = Invoke-Gh run list --repo $Repo --workflow macos.yml --limit 20 --json "databaseId,headSha" | ConvertFrom-Json
                $run = ($runs | Where-Object { $_.databaseId -notin $before -and $_.headSha -eq $head } | Select-Object -First 1).databaseId
                if ($run) { break }
            }
            if (-not $run) { throw "The macOS build didn't start: see Actions → macOS app." }
            & gh run watch $run --repo $Repo --exit-status --interval 15 | Out-Null
            if ($LASTEXITCODE) { throw "The macOS build failed: gh run view $run --repo $Repo --log-failed" }
            Invoke-Gh run download $run --repo $Repo --name OmniPointer-macOS --dir $out | Out-Null
            if (-not (Test-Path "$out\$dmg")) { throw "The macOS build finished without $dmg." }
            Write-Host "Built $dmg"
        } finally {
            & gh release delete $draft --repo $Repo --yes *> $null
        }
    }

    # 2. The release: the apps and the source. The install scripts aren't in it: each website bakes its own.
    $assets = (Get-ChildItem $out -File | Where-Object { $_.Name -ne "manifest.json" -and $_.Extension -notin ".ps1", ".sh" }).FullName
    if ($exists) {
        Write-Host "Release $tag exists: replacing its files"
        Invoke-Gh release upload $tag @assets --repo $Repo --clobber | Out-Null
    } else {
        $notes = if ($NotesFile) { @("--notes-file", $NotesFile) } else { @("--generate-notes") }
        Invoke-Gh release create $tag @assets --repo $Repo --target $head --title "OmniPointer $version" @notes | Out-Null
        Write-Host "Published https://github.com/$Repo/releases/tag/$tag"
    }

    # 3. The websites: the NAS copy serves the files itself; the public website is built from the release.
    & "$PSScriptRoot\write-manifest.ps1" -Folder $out -Version $version
    if (-not $SkipNas) {
        & "$PSScriptRoot\deploy-nas.ps1"
        $local = Get-Content "$out\manifest.json" -Raw | ConvertFrom-Json
        $live = Invoke-RestMethod "$NasUrl/downloads/manifest.json" -Headers @{ "Cache-Control" = "no-cache" }
        if ($live.built -ne $local.built) { throw "The NAS website still serves an older manifest.json ($($live.built))." }
        Write-Host "NAS website updated: $NasUrl/"
    }
    if (-not $SkipWebsite) {
        & "$PSScriptRoot\deploy-cloudflare.ps1" -Repo $Repo -SiteUrl $SiteUrl
        $deadline = (Get-Date).AddMinutes(2)
        do {
            try { $pub = Invoke-RestMethod "$SiteUrl/downloads/manifest.json?t=$(Get-Random)" -Headers @{ "Cache-Control" = "no-cache" } } catch { $pub = $null }
            if ($pub -and $pub.version -eq $version) { break }
            Start-Sleep 10
        } until ((Get-Date) -gt $deadline)
        if (-not $pub -or $pub.version -ne $version) { throw "The public website doesn't show $version yet: run scripts\deploy-cloudflare.ps1 again." }
        $missing = @($assets | Split-Path -Leaf | Where-Object { $_ -notin $pub.files.name })
        if ($missing) { throw "The public website is missing: $($missing -join ', ')" }
        Write-Host "Public website updated: $SiteUrl/ ($($pub.files.Count) downloads)"
    }
} finally {
    $env:GH_TOKEN = $savedToken
}
