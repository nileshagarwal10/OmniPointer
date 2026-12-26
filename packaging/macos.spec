# PyInstaller spec for the macOS app, OmniPointer.app (built on a Mac by .github/workflows/macos.yml).
# Environment: OMP_VERSION (e.g. 0.3.0), OMP_APK (the Android app to ship inside), OMP_SIGN_IDENTITY (a code
# signing identity in the keychain; without it the app is signed ad hoc, and macOS asks for its permissions again
# after every update).
import os
import subprocess

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
VERSION = os.environ.get("OMP_VERSION", "0.0.0")
APK = os.environ.get("OMP_APK")
SIGN = os.environ.get("OMP_SIGN_IDENTITY") or None

datas = [(os.path.join(ROOT, "omnipointer", "web"), "omnipointer/web"),
         (os.path.join(ROOT, "omnipointer", "assets"), "omnipointer/assets")]
if APK:
    datas.append((APK, "omnipointer/android"))

a = Analysis([os.path.join(ROOT, "scripts", "entry.py")], pathex=[ROOT], datas=datas,
             hiddenimports=collect_submodules("omnipointer"),
             excludes=["omnipointer.platforms.windows", "omnipointer.platforms.winclip"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="OmniPointer", console=False, argv_emulation=False,
          target_arch="arm64")
coll = COLLECT(exe, a.binaries, a.datas, name="OmniPointer")
app = BUNDLE(
    coll, name="OmniPointer.app", icon=os.path.join(ROOT, "packaging", "icons", "OmniPointer.icns"),
    bundle_identifier="com.omnipointer.desktop", version=VERSION,
    info_plist={
        "CFBundleName": "OmniPointer",
        "CFBundleDisplayName": "OmniPointer",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": "11.0",
        "LSApplicationCategoryType": "public.app-category.utilities",
        "NSHighResolutionCapable": True,
        "NSRequiresAquaSystemAppearance": False,
        "NSLocalNetworkUsageDescription": "OmniPointer connects to your other computers, phones and TVs on this "
                                          "network to share your mouse and keyboard with them.",
        "NSHumanReadableCopyright": "OmniPointer",
    })

# PyInstaller signs the app ad hoc. Given a real identity it would also turn on the hardened runtime, which only Apple's
# notarization needs: a hardened app may load only libraries signed by its own Apple team, and a self-made certificate
# has no team, so macOS wouldn't let the app load its own Python and it would quit as soon as it opened.
if SIGN:
    subprocess.run(["codesign", "--force", "--sign", SIGN, app.name], check=True)
