# OmniPointer for Windows: installs or updates the app for this user (no administrator needed).
#   irm __BASE_URL__/downloads/install-windows.ps1 | iex
# Downloads OmniPointer-Windows.msi, checks it against the website's checksum, closes OmniPointer if it's
# running, installs it with Windows Installer and opens it again (it picks up where it left off: Host or Join).
# Everything runs in its own scope so nothing leaks into the PowerShell session that ran `iex`.
& {
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"
    $base = if ($env:OMP_BASE) { $env:OMP_BASE } else { "__BASE_URL__" }
    # Where the downloads are: next to this script on the NAS, or the GitHub release for the public site.
    $files = if ($env:OMP_BASE) { "$env:OMP_BASE/downloads" } else { "__FILES_URL__" }
    $dest = Join-Path $env:LOCALAPPDATA "Programs\OmniPointer"
    $exe = Join-Path $dest "OmniPointer.exe"
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("omp-" + [guid]::NewGuid().ToString("N"))
    $msi = Join-Path $tmp "OmniPointer-Windows.msi"

    function Test-Download([string]$File) {
        # Compares the download with the checksum the website publishes; $false only on a real mismatch.
        try {
            $text = (Invoke-WebRequest "$base/downloads/manifest.json" -UseBasicParsing).Content
            $entry = (($text.TrimStart([char]0xFEFF) | ConvertFrom-Json).files |
                Where-Object { $_.name -eq "OmniPointer-Windows.msi" })
        } catch {
            return $true   # no manifest to compare with
        }
        return -not $entry -or -not $entry.sha256 -or (Get-FileHash $File -Algorithm SHA256).Hash -eq $entry.sha256
    }

    function Close-Running {
        # Ask the app to quit (it saves where it was), then make sure every copy from this folder is gone.
        $procs = @(Get-CimInstance Win32_Process -Filter "Name='OmniPointer.exe' OR Name='OmniPointer.com'" |
            Where-Object { $_.ExecutablePath -like "$dest\*" })
        if (-not $procs) { return }
        Write-Host "Closing OmniPointer to update it..."
        try {
            $c = New-Object Net.Sockets.TcpClient
            $c.Connect("127.0.0.1", 47813)
            $bytes = [Text.Encoding]::ASCII.GetBytes("quit`n")
            $c.GetStream().Write($bytes, 0, $bytes.Length)
            $c.Close()
        } catch { }
        foreach ($p in $procs) { Wait-Process -Id $p.ProcessId -Timeout 15 -ErrorAction SilentlyContinue }
        foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
        foreach ($p in $procs) { Wait-Process -Id $p.ProcessId -Timeout 10 -ErrorAction SilentlyContinue }
    }

    New-Item -ItemType Directory -Force $tmp | Out-Null
    try {
        Write-Host "Downloading OmniPointer..."
        Invoke-WebRequest "$files/OmniPointer-Windows.msi" -OutFile $msi -UseBasicParsing
        if (-not (Test-Download $msi)) {
            Write-Host ""
            Write-Host "The download is incomplete or damaged, so nothing was changed. Please run the command again." -ForegroundColor Yellow
            return
        }
        Close-Running
        # Versions before 0.3.0 were unpacked here by this script, not by Windows Installer: start clean.
        $owned = Get-ItemProperty "HKCU:\Software\OmniPointer" -Name Installed -ErrorAction SilentlyContinue
        if (-not $owned -and (Test-Path $dest)) {
            for ($i = 0; $i -lt 20 -and (Test-Path $dest); $i++) {
                Remove-Item -LiteralPath $dest -Recurse -Force -ErrorAction SilentlyContinue
                if (Test-Path $dest) { Start-Sleep -Milliseconds 500 }   # files of a closing program stay locked a moment
            }
        }
        Write-Host "Installing..."
        $p = Start-Process msiexec.exe -ArgumentList "/i `"$msi`" /passive /norestart" -Wait -PassThru
        if ($p.ExitCode -notin 0, 3010) {
            Write-Host ""
            Write-Host "Windows Installer stopped with code $($p.ExitCode). Run the downloaded installer instead:" -ForegroundColor Yellow
            Write-Host "  $files/OmniPointer-Windows.msi"
            return
        }
    } finally {
        Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }

    Write-Host ""
    Write-Host "OmniPointer is installed." -ForegroundColor Green
    Write-Host "  Open it from the Start menu or the desktop shortcut 'OmniPointer'."
    Write-Host "  Allow it through Windows Firewall on Private networks when asked."
    # Opened through Explorer, like a double-click: some work PCs don't let scripts start a program they just
    # installed.
    Start-Process explorer.exe -ArgumentList "`"$exe`""
}
