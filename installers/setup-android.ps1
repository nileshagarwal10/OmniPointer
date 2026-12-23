# OmniPointer: install the app on a Fire TV or Android phone from this Windows PC and switch on its
# accessibility service, over ADB.
#   irm __BASE_URL__/downloads/setup-android.ps1 | iex
#   (non-interactive: set $env:OMP_DEVICE to the device IP, or to "usb", before running it)
# Fire TV has no Settings switch for other apps' accessibility services, and phones may block sideloaded
# installs (Play Protect) or grey the switch out ("Restricted setting"). ADB avoids all three.
& {
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"
    $base = if ($env:OMP_BASE) { $env:OMP_BASE } else { "__BASE_URL__" }
    # Where the downloads are: next to this script on the NAS, or the GitHub release for the public site.
    $files = if ($env:OMP_BASE) { "$env:OMP_BASE/downloads" } else { "__FILES_URL__" }
    $pkg = "com.omnipointer.app"
    $service = "$pkg/$pkg.OmniAccessibilityService"

    # adb: from PATH, the Android SDK, or Google's platform-tools (downloaded once).
    $tools = Join-Path $env:LOCALAPPDATA "OmniPointer-tools"
    $adb = @((Get-Command adb.exe -ErrorAction SilentlyContinue).Source,
             (Join-Path $env:LOCALAPPDATA "Android\Sdk\platform-tools\adb.exe"),
             (Join-Path $tools "platform-tools\adb.exe")) |
        Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
    if (-not $adb) {
        Write-Host "Downloading Android platform-tools (adb) from Google..."
        New-Item -ItemType Directory -Force $tools | Out-Null
        Invoke-WebRequest "https://dl.google.com/android/repository/platform-tools-latest-windows.zip" `
            -OutFile "$tools\platform-tools.zip" -UseBasicParsing
        Expand-Archive "$tools\platform-tools.zip" $tools -Force
        Remove-Item "$tools\platform-tools.zip"
        $adb = Join-Path $tools "platform-tools\adb.exe"
    }

    function Invoke-Adb {
        # adb prints routine messages on stderr; keep them from becoming errors in Windows PowerShell.
        $eap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try { $out = & $adb @args 2>&1 | ForEach-Object { "$_" } } finally { $ErrorActionPreference = $eap }
        return (($out | Where-Object { $_ -notmatch '^\* daemon' }) -join "`n").Trim()
    }

    Write-Host ""
    Write-Host "Fire TV: Settings > My Fire TV > Developer options > ADB debugging = ON" -ForegroundColor Cyan
    Write-Host "         (no Developer options? Settings > My Fire TV > About > select the device name 7 times)"
    Write-Host "Phone:   connect it by USB with USB debugging on, or use its Wireless debugging ip:port."
    $interactive = -not $env:OMP_DEVICE
    $addr = if ($env:OMP_DEVICE) { $env:OMP_DEVICE.Trim() } else {
        (Read-Host "Device IP address (shown in the OmniPointer app; leave empty for a USB phone)").Trim() }

    if ($addr -and $addr -ne "usb") {
        if ($addr -notmatch ':\d+$') { $addr = "${addr}:5555" }
        Write-Host "Connecting to $addr ..."
        $out = Invoke-Adb connect $addr
        if ($out -notmatch 'connected to') {
            Write-Host "Couldn't connect to ${addr}: $out" -ForegroundColor Yellow
            Write-Host "Check that ADB debugging is on and the device is on the same Wi-Fi as this PC."
            if (-not $interactive) { return }
            $pair = (Read-Host "Phone using Wireless debugging? Enter its pairing ip:port to pair (or Enter to stop)").Trim()
            if (-not $pair) { return }
            $code = (Read-Host "Pairing code shown on the phone").Trim()
            Write-Host (Invoke-Adb pair $pair $code)
            $out = Invoke-Adb connect $addr
            if ($out -notmatch 'connected to') { Write-Host "Still can't connect: $out" -ForegroundColor Yellow; return }
        }
        $serial = $addr
    } else {
        $attached = @((Invoke-Adb devices) -split "`n" | Where-Object { $_ -match '\t(device|unauthorized)$' } |
            ForEach-Object { ($_ -split "`t")[0] })
        if ($attached.Count -ne 1) {
            Write-Host "Found $($attached.Count) USB devices; connect exactly one (or enter an IP address)." -ForegroundColor Yellow
            return
        }
        $serial = $attached[0]
    }

    $deadline = (Get-Date).AddSeconds(90)
    $hinted = $false
    while ((Invoke-Adb -s $serial get-state) -ne "device") {
        if (-not $hinted) {
            Write-Host "On the TV/phone, choose Allow on 'Allow USB debugging?' (tick 'Always allow from this computer')." -ForegroundColor Cyan
            $hinted = $true
        }
        if ((Get-Date) -gt $deadline) { Write-Host "Timed out waiting for the device to allow debugging." -ForegroundColor Yellow; return }
        Start-Sleep -Seconds 2
    }

    $apk = Join-Path ([IO.Path]::GetTempPath()) "OmniPointer-Android.apk"
    Write-Host "Downloading the OmniPointer app..."
    Invoke-WebRequest "$files/OmniPointer-Android.apk" -OutFile $apk -UseBasicParsing
    Write-Host "Installing it on the device..."
    $out = Invoke-Adb -s $serial install -r $apk
    if ($out -match 'INSTALL_FAILED_UPDATE_INCOMPATIBLE') {
        Write-Host "An OmniPointer build signed differently is installed; replacing it (enter the Group ID again afterwards)."
        Invoke-Adb -s $serial uninstall $pkg | Out-Null
        $out = Invoke-Adb -s $serial install -r $apk
    }
    Remove-Item $apk -ErrorAction SilentlyContinue
    if ($out -notmatch 'Success') { Write-Host "Install failed: $out" -ForegroundColor Yellow; return }

    # Lets the app switch its own service on again after reboots/updates (needs the manifest entry).
    Invoke-Adb -s $serial shell pm grant $pkg android.permission.WRITE_SECURE_SETTINGS | Out-Null
    # Android 9 and older (Fire OS 7): received files go to Download/OmniPointer. Android 9 only lets the app
    # write there if it may also read. Newer Android ignores both.
    Invoke-Adb -s $serial shell pm grant $pkg android.permission.READ_EXTERNAL_STORAGE | Out-Null
    Invoke-Adb -s $serial shell pm grant $pkg android.permission.WRITE_EXTERNAL_STORAGE | Out-Null
    $current = Invoke-Adb -s $serial shell settings get secure enabled_accessibility_services
    if ($current -notmatch [regex]::Escape($service) -and $current -notmatch [regex]::Escape("$pkg/.OmniAccessibilityService")) {
        $value = if (-not $current -or $current -eq "null") { $service } else { "${current}:$service" }
        Invoke-Adb -s $serial shell settings put secure enabled_accessibility_services $value | Out-Null
    }
    Invoke-Adb -s $serial shell settings put secure accessibility_enabled 1 | Out-Null
    # On a TV the app also asks for the full keyboard now, while the user is in front of it.
    $isTv = (Invoke-Adb -s $serial shell pm list features) -match 'android\.software\.leanback'
    if ($isTv) {
        Invoke-Adb -s $serial shell am start -n "$pkg/.MainActivity" --ez enable_keys true | Out-Null
    } else {
        Invoke-Adb -s $serial shell am start -n "$pkg/.MainActivity" | Out-Null
    }

    $check = Invoke-Adb -s $serial shell settings get secure enabled_accessibility_services
    Write-Host ""
    if ($check -match [regex]::Escape($service)) {
        Write-Host "OmniPointer is installed and its accessibility service is ON." -ForegroundColor Green
        Write-Host "  On the device: enter the Group ID, press Connect, then drag its screen into place in the layout page."
        if ($isTv) {
            Write-Host "  Full keyboard: the TV now asks 'Allow USB debugging?'. Tick 'Always allow from this computer'" -ForegroundColor Cyan
            Write-Host "  and choose OK. Then arrows, Enter (OK), Esc (Back), Menu and typing work in every app."
            Write-Host "  Newer Fire OS doesn't let apps on the TV use its ADB: then connect the TV to your hub first and"
            Write-Host "  select 'Enable all keyboard keys' in the app again. The hub does it over Wi-Fi."
        }
    } else {
        Write-Host "Installed, but the accessibility service couldn't be switched on (got: $check)." -ForegroundColor Yellow
    }
}
