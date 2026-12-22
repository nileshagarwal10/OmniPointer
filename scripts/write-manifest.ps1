<#
.SYNOPSIS
  Writes manifest.json (name, size and SHA-256 of every download) for the website and the installers.
.EXAMPLE
  .\scripts\write-manifest.ps1 -Folder website\downloads -Version 0.3.0
#>
param(
    [Parameter(Mandatory)][string]$Folder,
    [Parameter(Mandatory)][string]$Version
)
$ErrorActionPreference = "Stop"
$files = Get-ChildItem $Folder -File | Where-Object Name -ne "manifest.json" | Sort-Object Name | ForEach-Object {
    [ordered]@{ name = $_.Name; size = $_.Length; sha256 = (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower() }
}
[ordered]@{ version = $Version; built = (Get-Date).ToUniversalTime().ToString("o"); files = @($files) } |
    ConvertTo-Json -Depth 4 | Set-Content (Join-Path $Folder "manifest.json") -Encoding utf8
