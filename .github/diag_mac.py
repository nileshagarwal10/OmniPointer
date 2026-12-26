"""Temporary diagnostics for .github/workflows/mac-launch-test.yml: what a person would see after opening the app."""
import os
import pathlib
import subprocess
import sys

from Quartz import CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListOptionAll

stage = sys.argv[1]
out = pathlib.Path(os.environ["RUNNER_TEMP"]) / "diag"
out.mkdir(exist_ok=True)


def sh(cmd):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return f"(timed out: {cmd})"
    return (r.stdout + r.stderr).strip()


print(f"===== {stage}")
print("processes:\n" + (sh("pgrep -alf OmniPointer") or "none"))
windows = CGWindowListCopyWindowInfo(kCGWindowListOptionAll, kCGNullWindowID)
ours = [w for w in windows if "OmniPointer" in str(w.get("kCGWindowOwnerName", ""))]
for w in ours:
    print(f"window: pid={w.get('kCGWindowOwnerPID')} name={w.get('kCGWindowName')!r} layer={w.get('kCGWindowLayer')} "
          f"onscreen={w.get('kCGWindowIsOnscreen')} alpha={w.get('kCGWindowAlpha')} "
          f"bounds={dict(w.get('kCGWindowBounds', {}))}")
if not ours:
    print("window: none")
for w in windows:
    owner = str(w.get("kCGWindowOwnerName", ""))
    if w.get("kCGWindowIsOnscreen") and owner not in ("Window Server", "Dock", "WindowManager", "Control Center",
                                                       "SystemUIServer", "Finder", "Spotlight", "TextInputMenuAgent",
                                                       "OmniPointer") and w.get("kCGWindowLayer", 0) < 1000:
        print(f"other window on screen: {owner} layer={w.get('kCGWindowLayer')} "
              f"bounds={dict(w.get('kCGWindowBounds', {}))}")
shot = out / f"{stage}.png"
print("screenshot:", sh(f"screencapture -x '{shot}'") or shot.name)
log = pathlib.Path.home() / ".omnipointer" / "logs" / "omnipointer.log"
print("app log:\n" + (log.read_text(errors="replace")[-5000:] if log.exists() else "none"))
reports = (list(pathlib.Path.home().glob("Library/Logs/DiagnosticReports/*OmniPointer*"))
           + list(pathlib.Path("/Library/Logs/DiagnosticReports").glob("*OmniPointer*")))
print(f"crash reports: {[p.name for p in reports] or 'none'}")
for p in reports:
    (out / p.name).write_bytes(p.read_bytes())
    print(p.read_text(errors="replace")[:8000])
syslog = sh("log show --last 2m --style compact --predicate "
            "'process == \"OmniPointer\" OR eventMessage CONTAINS[c] \"OmniPointer\"'")
(out / f"{stage}-system.log").write_text(syslog)
print("system log (last 80 lines):\n" + "\n".join(syslog.splitlines()[-80:]))
