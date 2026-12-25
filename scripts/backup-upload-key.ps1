<#
.SYNOPSIS
  Backs up the Google Play upload key and its password to Vaultwarden, as the item "OmniPointer / Upload Keystore".
.DESCRIPTION
  The upload key (upload.jks) and its DPAPI-encrypted password exist only on this PC, in %USERPROFILE%\OmniPointer.
  Without a backup, losing the PC means an upload key reset through Google Play. This saves the keystore password,
  the alias and the certificate fingerprints in the vault item, and attaches upload.jks to it. Run it once, and again
  if the key changes. It asks for the Vaultwarden master password (and the email the first time) in a hidden prompt,
  signs in to https://10.0.0.18:8443 with the Bitwarden CLI, and never prints the keystore password.
.PARAMETER DryRun
  Check the key, its password and its fingerprints without touching the vault.
.EXAMPLE
  .\scripts\backup-upload-key.ps1
#>
param(
    [string]$KeyDir = (Join-Path $env:USERPROFILE "OmniPointer"),
    [string]$ItemName = "OmniPointer / Upload Keystore",
    [string]$Alias = "omnipointer-upload",
    [string]$ServerUrl = "https://10.0.0.18:8443",
    [string]$CertPath = "$env:USERPROFILE\.certs\vaultwarden-nas.crt",
    [switch]$DryRun
)
$ErrorActionPreference = "Stop"
$keystore = Join-Path $KeyDir "upload.jks"
$passFile = Join-Path $KeyDir "upload.pass.dpapi"
foreach ($f in $keystore, $passFile) { if (-not (Test-Path $f)) { throw "Missing $f" } }
$password = [Net.NetworkCredential]::new("", (Get-Content $passFile | ConvertTo-SecureString)).Password

# The fingerprints go in the item too, to tell this key from others later.
$keytool = if ($env:JAVA_HOME -and (Test-Path "$env:JAVA_HOME\bin\keytool.exe")) { "$env:JAVA_HOME\bin\keytool.exe" }
           else { (Get-Command keytool -ErrorAction SilentlyContinue).Source }
$sha1 = $sha256 = ""
if ($keytool) {
    $env:OMP_STOREPASS = $password
    try {
        $listing = & $keytool -list -v -keystore $keystore -storepass:env OMP_STOREPASS -alias $Alias 2>&1
        if ($LASTEXITCODE) { throw "keytool couldn't open $keystore with the saved password (alias $Alias)." }
    } finally { Remove-Item Env:OMP_STOREPASS -ErrorAction SilentlyContinue }
    $sha1 = (($listing | Select-String "SHA1:\s*(\S+)").Matches | Select-Object -First 1).Groups[1].Value
    $sha256 = (($listing | Select-String "SHA256:\s*(\S+)").Matches | Select-Object -First 1).Groups[1].Value
}
Write-Host "Upload key: $keystore (alias $Alias), password read ($($password.Length) characters)"
if ($sha256) { Write-Host "SHA-256: $sha256" }
if ($DryRun) { Write-Host "Dry run: the vault wasn't touched."; return }

if (-not (Get-Command bw -ErrorAction SilentlyContinue)) { throw "Install the Bitwarden CLI first: winget install Bitwarden.CLI" }
if (Test-Path $CertPath) { $env:NODE_EXTRA_CA_CERTS = $CertPath }   # the NAS's self-signed certificate
if ((bw config server) -notmatch [regex]::Escape($ServerUrl)) { bw config server $ServerUrl | Out-Null }
$status = (bw status | ConvertFrom-Json).status
if ($status -ne "unlocked" -or -not $env:BW_SESSION) {
    $email = if ($status -eq "unauthenticated") { Read-Host "Vaultwarden email" }
    $secure = Read-Host "Vaultwarden master password" -AsSecureString
    $env:OMP_BW_PASSWORD = [Net.NetworkCredential]::new("", $secure).Password
    try {
        $session = if ($email) { bw login $email --passwordenv OMP_BW_PASSWORD --raw }
                   else { bw unlock --passwordenv OMP_BW_PASSWORD --raw }
        if ($LASTEXITCODE -or -not $session) { throw "Vaultwarden sign-in failed: check the email and password, then run this again." }
        $env:BW_SESSION = "$session".Trim()
    } finally { Remove-Item Env:OMP_BW_PASSWORD -ErrorAction SilentlyContinue }
}
bw sync --session $env:BW_SESSION | Out-Null

$found = @(bw list items --search $ItemName --session $env:BW_SESSION | ConvertFrom-Json | Where-Object { $_.name -eq $ItemName })
if ($found) {
    $item = bw get item $found[0].id --session $env:BW_SESSION | ConvertFrom-Json
} else {
    $item = bw get template item | ConvertFrom-Json
    $item.type = 1
    $item.name = $ItemName
    $item.login = bw get template item.login | ConvertFrom-Json
}
$item.login.username = $Alias
$item.login.password = $password
$item.notes = "Google Play upload key for OmniPointer (com.omnipointer.app): PKCS12, alias $Alias. " +
    "The password opens the keystore and the key. Local copy: $keystore. " +
    "If both copies are lost: Play Console > Test and release > App integrity > Request upload key reset."
$fields = @(@($item.fields) | Where-Object { $_ -and $_.name -notin "sha1", "sha256" })
if ($sha1) { $fields += [pscustomobject]@{ name = "sha1"; value = $sha1; type = 0 } }
if ($sha256) { $fields += [pscustomobject]@{ name = "sha256"; value = $sha256; type = 0 } }
$item.fields = $fields
$encoded = ($item | ConvertTo-Json -Depth 10 -Compress) | bw encode
$saved = if ($found) { bw edit item $item.id $encoded --session $env:BW_SESSION } else { bw create item $encoded --session $env:BW_SESSION }
if ($LASTEXITCODE) { throw "Saving the vault item failed." }
$item = $saved | ConvertFrom-Json

foreach ($old in @($item.attachments) | Where-Object { $_ -and $_.fileName -eq "upload.jks" }) {
    bw delete attachment $old.id --itemid $item.id --session $env:BW_SESSION | Out-Null
}
bw create attachment --file $keystore --itemid $item.id --session $env:BW_SESSION | Out-Null
if ($LASTEXITCODE) { throw "Attaching upload.jks failed." }

$check = bw get item $item.id --session $env:BW_SESSION | ConvertFrom-Json
$ok = $check.login.password -eq $password -and @($check.attachments | Where-Object { $_.fileName -eq "upload.jks" }).Count -eq 1
if (-not $ok) { throw "The vault item doesn't hold the password and upload.jks: check '$ItemName' in Vaultwarden." }
Write-Host "Backed up to Vaultwarden: '$ItemName' holds the password, the fingerprints and upload.jks."
