<#
.SYNOPSIS
  Publishes website\ (including built downloads) to the Synology NAS Web Station share
  and adds an OmniPointer tile to the NAS homepage if it is missing.
.EXAMPLE
  .\scripts\build.ps1; .\scripts\deploy-nas.ps1
#>
param(
    [string]$Share = "\\10.0.0.18\web",
    [string]$Folder = "omnipointer"
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$src = Join-Path $root "website"
$dest = Join-Path $Share $Folder
if (-not (Test-Path "$src\downloads\manifest.json")) { throw "Run scripts\build.ps1 first." }

robocopy $src $dest /MIR /NFL /NDL /NJH /NP /R:2 /W:2 | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed with code $LASTEXITCODE" }
# Cache-bust CSS/JS so browsers pick up a redeploy immediately
$stamp = ((Get-FileHash "$src\style.css").Hash.Substring(0, 6) + (Get-FileHash "$src\site.js").Hash.Substring(0, 6)).ToLower()
foreach ($name in "index.html", "privacy.html", "help.html", "404.html") {
    $page = (Get-Content "$src\$name" -Raw -Encoding utf8).Replace("__ASSET_VERSION__", $stamp)
    [IO.File]::WriteAllText((Join-Path $dest $name), $page, (New-Object Text.UTF8Encoding $false))
}
Write-Host "Deployed to $dest"

$home_ = Join-Path $Share "index.html"
if (Test-Path $home_) {
    $html = Get-Content $home_ -Raw -Encoding utf8
    if ($html -notmatch 'href="/omnipointer/"') {
        $anchor = '<a class="tile" href="http://10.0.0.18/downloads/"'
        if ($html.Contains($anchor)) {
            Copy-Item $home_ (Join-Path $Share "index.html.before-omnipointer.bak") -Force
            $tile = @'
<a class="tile" href="/omnipointer/" target="_blank" rel="noopener" data-tags="omnipointer mouse keyboard share kvm borderless synergy">
          <div class="tile-icon"><img src="/omnipointer/favicon.svg" alt=""/></div>
          <div class="tile-text"><div class="tile-title">OmniPointer</div><div class="tile-sub">Share mouse &amp; keyboard</div></div>
          <span class="tile-status"></span>
          <svg class="tile-arrow" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 6l6 6-6 6"/></svg>
        </a>
        
'@
            $i = $html.IndexOf($anchor)
            $html = $html.Insert($i, $tile)
            [IO.File]::WriteAllText($home_, $html, (New-Object Text.UTF8Encoding $false))
            Write-Host "Added OmniPointer tile to the NAS homepage (backup: index.html.before-omnipointer.bak)"
        } else {
            Write-Warning "Homepage layout not recognised; tile not added."
        }
    }
}
