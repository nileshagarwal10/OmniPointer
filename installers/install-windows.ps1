# OmniPointer installer for Windows.
#   irm __BASE_URL__/downloads/install-windows.ps1 | iex
# Installs or updates the portable build in %LOCALAPPDATA%\Programs\OmniPointer and adds shortcuts.
# Everything runs in its own scope so nothing leaks into the PowerShell session that ran `iex`.
& {
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"
    $base = if ($env:OMP_BASE) { $env:OMP_BASE } else { "__BASE_URL__" }
    $dest = Join-Path $env:LOCALAPPDATA "Programs\OmniPointer"
    $exe = Join-Path $dest "OmniPointer.exe"
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("omp-" + [guid]::NewGuid().ToString("N"))
    $running = @()

    function Invoke-Retry([scriptblock]$Action, [int]$Seconds = 15) {
        # Windows keeps a closed program's files locked for a moment, and antivirus may scan new files.
        $deadline = (Get-Date).AddSeconds($Seconds)
        while ($true) {
            try { return & $Action } catch {
                if ((Get-Date) -ge $deadline) { throw }
                Start-Sleep -Milliseconds 300
            }
        }
    }

    function Restart-Closed {
        # Bring back what the update closed, with the same options (a running hub keeps its Group ID).
        foreach ($p in $running) {
            $argline = ([regex]::Match([string]$p.CommandLine, '^\s*("[^"]*"|\S+)\s*(.*)$')).Groups[2].Value.Trim()
            if ($argline -match '--omp-overlay') { continue }
            Write-Host "Restarting OmniPointer $argline"
            if ($argline) { Start-Process -FilePath $exe -ArgumentList $argline -WorkingDirectory $dest }
            else { Start-Process -FilePath $exe -WorkingDirectory $dest }
        }
    }

    # Leftovers from an earlier update whose old folder couldn't be deleted straight away.
    Get-ChildItem (Split-Path $dest) -Directory -Filter "OmniPointer.old-*" -ErrorAction SilentlyContinue |
        ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }

    Write-Host "Downloading OmniPointer..."
    New-Item -ItemType Directory -Force $tmp | Out-Null
    try {
        Invoke-WebRequest "$base/downloads/OmniPointer-Windows-x64-portable.zip" -OutFile "$tmp\omp.zip" -UseBasicParsing
        Expand-Archive "$tmp\omp.zip" $tmp -Force

        # Close OmniPointer if it runs from the install folder and wait until it has really exited.
        $running = @(Get-CimInstance Win32_Process -Filter "Name='OmniPointer.exe'" |
            Where-Object { $_.ExecutablePath -like "$dest\*" })
        foreach ($p in $running) {
            Write-Host "Closing the running OmniPointer (PID $($p.ProcessId)) to update it..."
            Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
        }
        foreach ($p in $running) { Wait-Process -Id $p.ProcessId -Timeout 15 -ErrorAction SilentlyContinue }

        # Swap folders rather than deleting in place, so a locked file can't leave a half-removed install.
        $old = $null
        if (Test-Path $dest) {
            $old = "$dest.old-" + (Get-Date -Format "yyyyMMddHHmmss")
            try {
                Invoke-Retry { Rename-Item -LiteralPath $dest -NewName (Split-Path $old -Leaf) }
            } catch {
                Write-Host ""
                Write-Host "Couldn't update: files in $dest are still in use." -ForegroundColor Yellow
                Write-Host "Close OmniPointer and any window that has that folder open, then run the installer again."
                Write-Host "Your current OmniPointer installation was not changed."
                Restart-Closed
                return
            }
        }
        New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
        Invoke-Retry { Move-Item -LiteralPath "$tmp\OmniPointer" -Destination $dest }
        if ($old) { Remove-Item -LiteralPath $old -Recurse -Force -ErrorAction SilentlyContinue }
    } finally {
        Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }

    $shell = New-Object -ComObject WScript.Shell
    foreach ($dir in @([Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("Desktop"))) {
        $lnk = $shell.CreateShortcut((Join-Path $dir "OmniPointer.lnk"))
        $lnk.TargetPath = $exe
        $lnk.WorkingDirectory = $dest
        $lnk.Description = "Share one mouse & keyboard across devices"
        $lnk.Save()
    }

    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if (($userPath -split ";") -notcontains $dest) {
        [Environment]::SetEnvironmentVariable("Path", ($userPath.TrimEnd(";") + ";" + $dest).TrimStart(";"), "User")
    }

    Write-Host ""
    Write-Host "OmniPointer installed to $dest" -ForegroundColor Green
    Write-Host "  Start it from the Start Menu / Desktop shortcut 'OmniPointer' (choose Host or Join),"
    Write-Host "  or in a new terminal:  OmniPointer host   |   OmniPointer join <GROUP-ID>"
    Write-Host "  Allow it through Windows Firewall on Private networks when asked."
    Restart-Closed
}
