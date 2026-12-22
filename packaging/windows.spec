# PyInstaller spec for the Windows app (build.ps1 runs it):
#   OmniPointer.exe      the app window (no console)
#   omnipointer-cli.exe  the command line; build.ps1 renames it OmniPointer.com, which Windows prefers to .exe
#                        when "omnipointer" is typed in a terminal (as Visual Studio's devenv.com does)
# Environment: OMP_VERSION (e.g. 0.3.0), OMP_APK (the Android app to ship inside, optional).
import os

from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
VERSION = os.environ.get("OMP_VERSION", "0.0.0")
APK = os.environ.get("OMP_APK")
ICON = os.path.join(ROOT, "packaging", "icons", "OmniPointer.ico")

datas = [(os.path.join(ROOT, "omnipointer", "web"), "omnipointer/web"),
         (os.path.join(ROOT, "omnipointer", "assets"), "omnipointer/assets")]
if APK:
    datas.append((APK, "omnipointer/android"))

nums = tuple(int(n) for n in (VERSION.split(".") + ["0", "0", "0"])[:4])
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=nums, prodvers=nums),
    kids=[StringFileInfo([StringTable("040904B0", [
        StringStruct("CompanyName", "OmniPointer"),
        StringStruct("FileDescription", "OmniPointer: one mouse & keyboard for all your devices"),
        StringStruct("FileVersion", VERSION),
        StringStruct("ProductName", "OmniPointer"),
        StringStruct("ProductVersion", VERSION),
        StringStruct("OriginalFilename", "OmniPointer.exe"),
        StringStruct("LegalCopyright", "OmniPointer")])]),
          VarFileInfo([VarStruct("Translation", [0x0409, 1200])])])

a = Analysis([os.path.join(ROOT, "scripts", "entry.py")], pathex=[ROOT], datas=datas,
             hiddenimports=collect_submodules("omnipointer"), excludes=["omnipointer.platforms.macos"])
pyz = PYZ(a.pure)
gui = EXE(pyz, a.scripts, [], exclude_binaries=True, name="OmniPointer", console=False, icon=ICON,
          version=version_info)
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name="omnipointer-cli", console=True, icon=ICON,
          version=version_info)
coll = COLLECT(gui, cli, a.binaries, a.datas, name="OmniPointer")
