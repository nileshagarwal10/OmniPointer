<#
.SYNOPSIS
  Writes manifest.json (name, size and SHA-256 of every download) for the website and the installers.
.EXAMPLE
  .\scripts\write-manifest.ps1 -Folder website\downloads -Version 0.3.0
#>
param(
    [Parameter(Mandatory)][string]$Folder,
    [Parameter(Mandatory)][string]$Version,
    [string]$Built = (Get-Date).ToUniversalTime().ToString("o")   # when the files were built
)
$ErrorActionPreference = "Stop"
$files = Get-ChildItem $Folder -File | Where-Object Name -ne "manifest.json" | Sort-Object Name | ForEach-Object {
    [ordered]@{ name = $_.Name; size = $_.Length; sha256 = (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower() }
}
[ordered]@{ version = $Version; built = $Built; files = @($files) } |
    ConvertTo-Json -Depth 4 | Set-Content (Join-Path $Folder "manifest.json") -Encoding utf8
