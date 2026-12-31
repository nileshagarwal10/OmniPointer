# OmniPointer

[![Website](https://img.shields.io/badge/website-download-bd9647)](https://omnipointer.mlife.ai/)
[![Latest release](https://img.shields.io/github/v/release/nileshagarwal/OmniPointer)](https://github.com/nileshagarwal/OmniPointer/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/nileshagarwal/OmniPointer/total)](https://github.com/nileshagarwal/OmniPointer/releases)

Use **one mouse, keyboard and clipboard across all your devices over Wi-Fi**: Windows, macOS, Linux, Android phones/tablets, and Fire TV / Android TV.
It works like Mouse Without Borders, but across platforms. Move the pointer past the edge of one screen and it appears on the next device. The keyboard and the clipboard follow the pointer, so you copy on one device and paste on the next, and you can send files to any device.

**Download** from the website, **https://omnipointer.mlife.ai/**, or from the [latest release](https://github.com/nileshagarwal/OmniPointer/releases/latest), then see [Install](#install) and [Use](#use):

| Download | For | Downloads |
|---|---|---|
| [OmniPointer-Windows.msi](https://github.com/nileshagarwal/OmniPointer/releases/latest/download/OmniPointer-Windows.msi) | Windows 10 / 11 (x64): the installer | ![](https://img.shields.io/github/downloads/nileshagarwal/OmniPointer/OmniPointer-Windows.msi?displayAssetName=false&label=) |
| [OmniPointer-Windows-x64-portable.zip](https://github.com/nileshagarwal/OmniPointer/releases/latest/download/OmniPointer-Windows-x64-portable.zip) | Windows, portable: unzip and run | ![](https://img.shields.io/github/downloads/nileshagarwal/OmniPointer/OmniPointer-Windows-x64-portable.zip?displayAssetName=false&label=) |
| [OmniPointer-Windows-x64.exe](https://github.com/nileshagarwal/OmniPointer/releases/latest/download/OmniPointer-Windows-x64.exe) | Windows, single-file command line | ![](https://img.shields.io/github/downloads/nileshagarwal/OmniPointer/OmniPointer-Windows-x64.exe?displayAssetName=false&label=) |
| [OmniPointer-macOS.dmg](https://github.com/nileshagarwal/OmniPointer/releases/latest/download/OmniPointer-macOS.dmg) | macOS 11+ on Apple Silicon | ![](https://img.shields.io/github/downloads/nileshagarwal/OmniPointer/OmniPointer-macOS.dmg?displayAssetName=false&label=) |
| [OmniPointer-Android.apk](https://github.com/nileshagarwal/OmniPointer/releases/latest/download/OmniPointer-Android.apk) | Android 8+ phones and tablets, Fire TV, Android TV (the desktop apps include it) | ![](https://img.shields.io/github/downloads/nileshagarwal/OmniPointer/OmniPointer-Android.apk?displayAssetName=false&label=) |
| [OmniPointer-source.zip](https://github.com/nileshagarwal/OmniPointer/releases/latest/download/OmniPointer-source.zip) | The source code | ![](https://img.shields.io/github/downloads/nileshagarwal/OmniPointer/OmniPointer-source.zip?displayAssetName=false&label=) |

The Python package (`omnipointer-<version>-py3-none-any.whl`, for Linux and the command line) is on the website and the release page. The counts are GitHub's, for all releases; the website's buttons download from the release, so its downloads are in them.

![The layout page: drag the screens into place, see where the pointer is, and drop files on a screen to send them](website/layout.png)

## Features

**📋 Copy & paste and files** ([details](#copy--paste-and-files))
* **The clipboard follows the pointer.** Copy on one device, move the pointer to another and paste there. Text works on every device. Files and folders copied in Explorer or Finder follow the pointer to the next Windows or Mac computer, up to 100 MB.
* **Send files to any device**, phones and TVs too: drop them on its screen in the layout page, up to 4 GB at a time. They land in its *Downloads › OmniPointer* folder.
* **From a phone**, *Share → OmniPointer* sends photos and files to the computer the pointer was on last.
* What password managers copy is never shared, and **Share clipboard** in the layout page turns it all off.

**🖱️ Pointer & screens**
* The pointer crosses every edge you arranged, above and below too, and a computer with several monitors works as one desk.
* Drag-and-drop layout, like Windows display settings: edges snap together, blue lines show where the pointer crosses, plus **Auto-arrange**, **Identify**, renaming, and live previews of the screens.
* A **Size** slider per screen sets how fast the pointer moves on it.
* The pointer comes home by itself when a device turns its screen off or stops answering. <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>F1</kbd> brings it home, and <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>F2</kbd>…<kbd>F9</kbd> jumps to screen 2…9 ([shortcuts](#use)).

**⌨️ Keyboard**
* Typing goes to the device the pointer is on, and keys held while it crosses are let go.
* **Ctrl ↔ ⌘** swap between PC and Mac: *Auto*, *Always* or *Never* for each device.
* **Every key on Fire TV / Android TV** with *Enable all keys*: arrows, Enter = OK, Esc = Back, Menu, media and volume keys, and typing anywhere.

**📱 Phones & TVs**
* The mouse taps, long-presses, swipes and scrolls; right click is Back and middle click is Home; you can type into any text field ([full list](#on-android--fire-tv-the-shared-mouse-does)).
* A phone can be the trackpad and keyboard for every screen.
* **Add a phone or TV…** in the desktop app installs the Android app on a Fire TV, Android TV or phone over Wi-Fi or USB, switches it on and joins it to your group.

**🧭 Apps & devices**
* A Windows installer (`.msi`) and a Mac app (`.dmg`) with everything inside: Host or Join, the devices in the group, and starting at sign-in. Closing the window keeps sharing in the background.
* Any Windows, Mac or Linux computer can be the hub. The mouse and keyboard of any Windows or Mac computer, or a phone's trackpad, can be the shared one.
* Disconnect a device from the hub's layout page or from the device itself; it stays out until it's reconnected there. Devices find the hub by themselves from the Group ID.

**🔒 Privacy & security** ([details](#security))
* Everything stays on your network: no cloud, no account. Only devices that know the Group ID can join.
* Everything sent between devices, copies and files included, is encrypted with AES-256-GCM.

## Concepts

| Term | Meaning |
|---|---|
| **Hub** (the "server") | Any Windows/Mac/Linux computer running OmniPointer as **Host** (or `omnipointer host`). It creates the **Group ID**, serves the layout page, and routes input. |
| **Group ID** | A code like `K7QX2-MZP9A`. Devices that know it can join, and it is also the encryption secret. |
| **Controller** | The device whose physical mouse and keyboard are shared. By default this is the hub. Click **"Use this mouse & keyboard"** on any device in the layout page to make it the controller, or open the Android app's trackpad to use a phone. |
| **Target** | Any device the pointer is currently on. |

## Install

**Windows 10 / 11**: download **`OmniPointer-Windows.msi`** from the website and open it. It installs OmniPointer for your user only (no administrator needed) into `%LOCALAPPDATA%\Programs\OmniPointer`, with Start menu and desktop shortcuts. If Windows says *"Windows protected your PC"*, choose **More info → Run anyway**: the installer isn't signed with a paid certificate. To install or update from PowerShell instead:

```powershell
irm https://omnipointer.mlife.ai/downloads/install-windows.ps1 | iex
```

It checks the download against the website's checksum, closes OmniPointer if it's running, installs the MSI and opens OmniPointer again, which picks up where it left off (Host or Join). It also replaces installs made by its versions before 0.3.0.
`OmniPointer.exe` is the app; `OmniPointer.com` next to it is the command line, so `omnipointer host` in a terminal works too. Also on the website: `OmniPointer-Windows-x64-portable.zip` (unzip and run `OmniPointer.exe`) and the single-file command-line `OmniPointer-Windows-x64.exe`. Only use the single file on personal PCs: it unpacks DLLs into `%TEMP%`, and Application Control policies on managed PCs block that with *"Bad Image … ucrtbase.dll (0xc0e90002)"*.

**macOS 11+ (Apple Silicon)**: install or update the app from Terminal. It checks the download against the website's checksum, closes a running OmniPointer, puts the new one in Applications and opens it:

```bash
curl -fsSL https://omnipointer.mlife.ai/downloads/install-macos-app.sh | bash
```

Installed this way, it opens straight away. Or download **`OmniPointer-macOS.dmg`**, open it and drag OmniPointer to Applications. Downloaded with a browser, it isn't notarized by Apple, so the first time you open it macOS says *"Apple could not verify OmniPointer is free of malware"*: click **Done**, open *System Settings → Privacy & Security*, scroll down and click **Open Anyway** next to OmniPointer, confirm with your password or Touch ID, and choose **Open Anyway** again. Do this again after each update you download.
* macOS asks to let OmniPointer **find devices on your local network**: click **Allow**, or it can't reach your other devices. If you clicked Don't Allow, the window shows **Local Network** under *macOS needs your OK*: turn OmniPointer on in *System Settings → Privacy & Security → Local Network*.
* When you start sharing, OmniPointer asks for **Accessibility** and **Input Monitoring**. Turn on **OmniPointer** in both lists under *System Settings → Privacy & Security* (newer macOS calls Accessibility **Device Control and Data Access**), then press **Restart sharing** in its window. Updates keep these permissions.
* Copies of the Mac app downloaded before the fix of 26 December 2026 quit as soon as they opened (they were signed with the hardened runtime, see [Website & releases](#website--releases)). Install it again over the old one; settings and permissions are kept.
* OmniPointer 0.3.6 and earlier (**OmniPointer → About OmniPointer** shows the version) could leave the Mac's own cursor on screen while the pointer worked on another device, mostly after crossing at the top edge or the Dock's edge: macOS won't hide a cursor that waits on the menu bar or the Dock. Newer copies move it to the middle of the screen and hide it there. Install it again over the old one.

Intel Macs, and the command line on any Mac (needs Python 3.10+):

```bash
curl -fsSL https://omnipointer.mlife.ai/downloads/install-macos.sh | bash
```

This installs to `~/.omnipointer` and links the `omnipointer` command into `/usr/local/bin`, or into `~/.local/bin`, which it adds to your PATH in `~/.zprofile` (or your bash profile). Open a new Terminal window to use it. Started from Terminal, it's Terminal that needs the two permissions: run `omnipointer permissions` to check, and if Terminal isn't listed, add it with the **+** button. `omnipointer gui` opens the app's window.

You can also install the Python package on Windows, macOS or Linux (Python 3.10+):

```bash
pip install ./OmniPointer            # or: pip install website/downloads/omnipointer-*.whl (after scripts\build.ps1)
```

* **Windows**: allow OmniPointer through the firewall when asked (Private networks).
* **Linux (X11)**: joins as a target only (it can receive input but can't share its own mouse). `pynput` is installed automatically. `curl -fsSL https://omnipointer.mlife.ai/downloads/install-linux.sh | bash` installs it to `~/.omnipointer` with an `omnipointer` command.

**Android phones & tablets, Fire TV, Android TV**: add them from a computer: in the OmniPointer window, choose **Add a phone or TV…** (on the hub, or on any computer that joined it). It installs the Android app that comes with the desktop app, switches on its accessibility service and joins the device to your group, so nothing has to be typed on the device.
* **Fire TV / Android TV**: turn on *Settings → My Fire TV → Developer options → ADB debugging*. If Developer options is missing, go to *My Fire TV → About* and select the device name 7 times. Enter the TV's IP address (*My Fire TV → About → Network*) and choose **Allow** when the TV asks *"Allow USB debugging?"*, with *Always allow* ticked. Done from the hub, that one Allow also gives the TV every keyboard key (below); from another computer, the TV asks once more, for the hub. This uses OmniPointer's own ADB client, so nothing is downloaded.
* **Phone or tablet**: turn on Developer options (*Settings → About phone → Software information → tap Build number 7 times*). Then either turn on *Wireless debugging* (Android 11+, same Wi-Fi), tap *Pair device with pairing code* and enter the pairing address and code it shows, plus the address at the top of the Wireless debugging screen; or turn on *USB debugging* and use a cable. For phones, OmniPointer downloads Google's `adb` tool once, from Google: its license doesn't allow shipping it inside other apps.
* Fire OS can only switch on another app's accessibility service over ADB, which is why the TV needs ADB debugging. With the `WRITE_SECURE_SETTINGS` permission granted during setup, the app turns its service back on after reboots and updates.

Or set up by hand: download `OmniPointer-Android.apk` from the website, open the app, enter the Group ID, tap **Connect**, then **Enable cursor & input**, read what the accessibility service does and tap **Agree**, and turn on the *OmniPointer* accessibility service. From a Windows PC without the desktop app, `irm https://omnipointer.mlife.ai/downloads/setup-android.ps1 | iex` installs the Android app over ADB and switches it on; then enter the Group ID on the device.
* If **Play Protect** says *"App blocked to protect your device"*, it's because Play Protect blocks sideloaded apps that use Accessibility. Use **Add a phone or TV**, or temporarily turn off *Play Store → Play Protect → ⚙ → Scan apps with Play Protect* while you install.
* On **Android 13+**, go to *App info → ⋮ → Allow restricted settings* before enabling the accessibility service. The app has a button for this. Setting up from a computer makes this step unnecessary.
* **Full keyboard on Fire TV / Android TV.** Before Android 13, an accessibility service can't press arrow keys, OK or Back in other apps, so at first the keyboard only types into text boxes. **Add a phone or TV** turns on every key. Otherwise select **Enable all keyboard keys** in the app, or **Enable all keys** on the TV's card in the layout page. The TV asks *"Allow USB debugging?"*. Tick *Always allow* and choose OK. A small helper then runs through the TV's ADB debugging, the way scrcpy does, so every key works like a USB keyboard: arrows, Enter = OK, Esc = Back, Menu, and typing anywhere. The mouse wheel also scrolls for real. ADB debugging must stay on.
  * Fire OS 7.6.6.9 / 8.1.0.3 and later close ADB connections that come from the TV itself. On those, the hub connects to the TV's ADB over Wi-Fi with its own key (`~/.omnipointer/adbkey`), starts the helper and sends it the keys. The TV must be connected to the hub when you enable it.
  * The helper comes back by itself after the TV or the hub restarts.
To rebuild it: `cd android && gradlew assembleFullDebug` (needs JDK 17 and the Android SDK). Unit tests: `gradlew testFullDebugUnitTest testPlayDebugUnitTest`. The app comes in two builds, from the same code: **full** (above: the website's APK and the one the desktop app installs, with TV support and setup over ADB) and **play** for Google Play (see [Google Play](#google-play)).

## Use

1. **Start the hub**: open OmniPointer on the computer you want as the server, choose **Host** and press **Start**. Its window shows the **Group ID** and the devices in the group. (Command line: `omnipointer host`, which prints the Group ID and opens the layout page.)
2. **Join from every other computer** on the same Wi-Fi: open OmniPointer, choose **Join**, enter the Group ID and press **Start**. Enter the hub's IP address too if it isn't found by itself (UDP discovery blocked on your network). Add phones and TVs with **Add a phone or TV…**. On the command line:
   ```bash
   omnipointer join K7QX2-MZP9A          # the Group ID is remembered, so next time just: omnipointer join
   omnipointer join K7QX2-MZP9A --host 192.168.1.20   # if UDP discovery is blocked on your network
   ```
   * Closing the window keeps OmniPointer sharing in the background; open it again from the Start menu or the Dock. **Quit** stops it. Tick **Start OmniPointer when I sign in** to have it start, in the background, every time you sign in: it resumes as Host or Join.
3. **Arrange the screens**: click **Arrange screens…** in the hub's window to open the layout page, and drag each device's screen so it matches where it sits on your desk. Edges snap together, and a **blue line** marks every edge where the pointer crosses to another device. If two screens have no blue line between them, drag one until it snaps against the other. A screen dropped on top of another slides out until they just touch. Each screen shows a live preview, which you can turn off with **Screen previews**. Click **Identify** to flash a device's name on its screen, and watch the green glow and red dot to see where the pointer is.
4. **Test it**: push the mouse into an edge that touches another screen. The pointer and keyboard now control that device, and on Windows and macOS the computer's own cursor is hidden until the pointer comes back. To come back, push a little past the edge. A twitch or a curving hand right after crossing doesn't send the pointer back: for 0.3 s after it arrives, it can't return to the device it just left.
   * **Shortcuts**, which work on the controller's keyboard wherever the pointer is:

     | | Windows / Linux keyboard | Mac keyboard |
     |---|---|---|
     | Bring the pointer back | **Ctrl+Alt+F1** or **Ctrl+Alt+Shift+Q** | **⌃ Control+⌥ Option+F1** or **⌃⌥⇧Q** |
     | Jump to screen #2 … #9 (numbers shown on each screen in the layout page) | **Ctrl+Alt+F2** … **F9** | **⌃⌥F2** … **F9** |
   * The pointer can't get lost. If a device closes the app, turns its screen off, or stops responding for about 6 seconds, the pointer comes back to the controller by itself. While the pointer is on a phone or TV, its screen stays on.
   * Screens that touch anywhere along a side are always reachable, so a tall phone next to a wide monitor has no dead zones. What counts is the device's outline in the layout page, so a monitor that sits lower than its neighbour still reaches the device above the outline.
   * **Ctrl ↔ ⌘** is swapped automatically between Mac and PC, so Ctrl+C on Windows becomes ⌘C on the Mac. You can change this per device.
   * The **Size** slider sets how big a screen is in the layout. A smaller size makes the pointer move faster on that device. Phones start at their dp size, about 0.4×.
5. **Switch the controller**: in the layout page, click **"Use this mouse & keyboard"** on the MacBook, for example, and its trackpad and keyboard drive everything. Or start a device as the controller directly with `omnipointer join --controller`.
6. **Disconnect a device**: click **Disconnect** on its card in the layout page. On the device itself, press **Disconnect** in the Android app, or press **D** in the console window of `omnipointer join`; press **D** again to reconnect, or **Q** to quit. A disconnected device stays out of the group until you reconnect it from that device.

Screen previews: Windows sends a picture of each monitor (black while the PC is locked). Android 11+ and Fire TV with all keyboard keys enabled send theirs. A Mac sends one only if Terminal has the *Screen Recording* permission; OmniPointer never asks for it.

### Copy & paste and files

* **Copy on one device, paste on another.** The clipboard follows the pointer: when it arrives on a device, the hub first hands that device whatever was copied last, on any device. So Ctrl+C on the PC, move to the Mac, ⌘V.
  * **Text** works on every device. On Android 10+ phones, Android doesn't tell apps about copies made elsewhere, so text copied with OmniPointer's keyboard (Ctrl+C / Ctrl+X in a text field) or shared to OmniPointer is sent. Fire TV reports every copy.
  * **Files and folders** copied in Explorer or Finder follow the pointer to the next Windows or Mac computer, up to 100 MB. Paste them there with Ctrl+V / ⌘V. They wait in `~/.omnipointer/clipboard` until then (the last 5 copies are kept). If you copy something else before they've arrived, the newer copy wins.
  * What password managers copy (marked *ExcludeClipboardContentFromMonitorProcessing* on Windows, *concealed* on Mac, *sensitive* on Android) is never shared.
  * Turn it off with **Share clipboard** in the layout page. Nothing copied leaves a device while it's off.
* **Send files to any device**: drop files or folders on its screen (or card) in the layout page. They arrive in that device's **Downloads › OmniPointer** folder, and the device shows a notice. On a Fire TV the hub lets the app write there through ADB; until the app restarts once, files go to the app's own folder instead.
* **From a phone**: in any app, **Share → OmniPointer** sends photos and files to the computer the pointer was on last, and shared text goes to the clipboard.
* Linux receives text (with `xclip`, `xsel` or `wl-clipboard` installed) and files, but copies made on Linux aren't shared yet. Images on the clipboard aren't shared yet.

### On Android / Fire TV the shared mouse does

| Input | Action |
|---|---|
| Left click / hold / drag | tap / long-press / swipe |
| Wheel | scroll (swipe; a real mouse wheel on TVs with all keys enabled) |
| Right click / middle click | Back / Home |
| Typing | text in the focused field (Android 13+ uses a real input connection, older versions edit the field directly) |
| Arrows, Tab, Enter | move focus and select (D-pad style on Fire TV) |
| Esc, media keys, volume keys | Back, play/pause/next/prev, volume |
| Every key, on Fire TV / Android TV with **Enable all keyboard keys** | real key events, like a USB keyboard (arrows, Enter = OK, Esc = Back, Menu, typing anywhere) |

Phones can also be the **controller**: **"Use this phone as trackpad & keyboard"** opens a trackpad (1 finger moves, tap clicks, 2 fingers scroll, 2-finger tap right-clicks) plus the soft keyboard.

## Security

* Joining needs the Group ID. Keys are derived with PBKDF2-SHA256 (200k iterations), each session gets its own keys, and every frame is encrypted with **AES-256-GCM** using per-direction counters (replay protection). LAN discovery only broadcasts a hash of the key.
* The layout page listens on `127.0.0.1` only and needs the random token in the printed URL.
* Copied text and files go through the hub, encrypted like everything else, and only to the device the pointer moves to. Password managers' copies are never shared.
* Use a private Group ID (`omnipointer new-code`). Anyone who knows it can join your group and send input.

## Ports

| Port | Purpose |
|---|---|
| UDP 47810 | discovery (broadcast) |
| TCP 47811 | hub ↔ devices (encrypted) |
| TCP 47812 | layout page (localhost) |

## Website & releases

The website lives in `website/` and is published in two places:

* **https://omnipointer.mlife.ai/**, on Cloudflare Pages (project `omnipointer` in the Mlife account, which has the `mlife.ai` domain). `scripts\deploy-cloudflare.ps1` builds it from `website/` and the latest release with `scripts/make_site.py`, which adds `downloads/manifest.json` (each file's size, SHA-256 and release URL) and install scripts that download from the latest release. Its buttons download from the release too, so GitHub counts every download, and the page shows each file's count, summed over all releases (from the GitHub API, kept for 10 minutes in the browser). The site holds no app files itself: `_redirects` sends old links to `/downloads/<file>` to the release. It also writes the security headers (`_headers`, the same Content-Security-Policy as mlife.ai), and `website\404.html` makes unknown paths (such as scanners probing for `/.env`) return 404 instead of the home page. `release.ps1` runs it at the end of every release.
* A copy on the NAS at home (http://10.0.0.18/omnipointer/), which serves the files itself.

The public Sky/Fauna site is generated in the `mlife-site` checkout with Pillow and
`python3 -B design/home-options/release.py omni ../OmniPointer/website`. Keep `website/site.js`, `help.html`
(the detailed installation and troubleshooting guide), `privacy.html`, and `downloads/` in this repository's
release flow. Only the public site uses the hummingbird; native icons are still built by `scripts/make_icons.py`.

```powershell
.\scripts\build.ps1        # builds into website\downloads: the Windows app (.msi, portable .zip, single-file .exe),
                           # Android .apk, wheel, install scripts, source zip, plus manifest.json (sizes + SHA-256)
.\scripts\release.ps1      # builds the macOS app (below), publishes the GitHub release with every file, updates both websites
.\scripts\deploy-nas.ps1   # mirrors website\ to \\10.0.0.18\web\omnipointer and adds a tile to the NAS homepage
.\scripts\deploy-cloudflare.ps1   # builds the site from the latest release and uploads it to https://omnipointer.mlife.ai
```

Bump the version in `pyproject.toml` and `omnipointer/__init__.py`, commit and push to `main`, then build and release. `release.ps1` acts as the repository's owner when `gh` is signed in to that account (`gh auth login`), and never downloads a published file, so the counts are people's downloads: the macOS build takes the Android app from a temporary draft release, the `.dmg` comes back as a workflow artifact, and the release is published once, with all its files (not the install scripts, which each website bakes for itself).

`build.ps1 -BaseUrl <url>` changes the URL baked into the NAS copy's install scripts. Building the APK needs JDK 17 and the Android SDK, and the app needs `pip install pyinstaller` (`packaging\windows.spec`). The MSI is made with the WiX Toolset v3, which `build.ps1` downloads the first time (`packaging\windows\OmniPointer.wxs`; `scripts\make_wxs_files.py` lists the app's files with stable component IDs). The APK is built first because the desktop app ships it.

The macOS app is built on a Mac by GitHub Actions (`.github/workflows/macos.yml`, `packaging/macos.spec`), which `release.ps1` runs: it smoke-tests the app and makes `OmniPointer-macOS.dmg`. It signs the app with a self-made certificate kept in the repository secrets `MACOS_CERT_P12` / `MACOS_CERT_PASSWORD`, so that macOS keeps the app's permissions across updates (an ad hoc signature changes with every build). It signs without the hardened runtime, which only Apple's notarization needs: with it, a Mac won't let a self-signed app load its own Python, and the app quits as soon as it opens. The workflow fails a build signed that way, because GitHub's Mac doesn't enforce this. Run it by hand from the Actions tab to try a branch, giving it a release (or draft) to take the Android app from. The icons (the desktop apps', the Android app's and its TV banner, the website's and the Google Play listing's) and the installer pictures come from `scripts\make_icons.py`, which draws them all from the crest in `packaging\icons\crest.png`.

## Google Play

The Android app can also be published on Google Play, as its own **play** build: phones and tablets only, with the accessibility service turned on only in Settings, after the in-app disclosure Google requires, and nothing that runs over ADB (no `WRITE_SECURE_SETTINGS`, TV key helper or boot receiver). `.\scripts\build-play.ps1` makes the signed App Bundle to upload, `build\play\OmniPointer-<version>.aab`, with the Play upload key kept outside the repository. [docs/google-play.md](docs/google-play.md) explains Google's rules for apps that use the accessibility service, the upload key, and every Play Console step with the answers to give. The store listing's art is in `packaging\play` (icon, feature graphic, phone screenshots), and `scripts\play_demo_hub.py` stands in for the hub to play a short demo on a phone or emulator, for the declaration video and the screenshots. The privacy policy is `website/privacy.html`, at https://omnipointer.mlife.ai/privacy.html.

## Logs

The app, `host` and `join` write `~/.omnipointer/logs/omnipointer.log` (`%USERPROFILE%\.omnipointer\logs` on Windows; the app's **Logs** button opens the folder). It's rotated at 2 MB and keeps 3 old files. The log records the version, the displays, devices joining and leaving with their layout, every time the pointer moves between devices (with the reason and coordinates), and pushes against an edge where no device is placed, or where the device there is offline or has its screen off (at most one line per edge every 5 seconds). Run with `-v` (for example `omnipointer -v host`) for more detail.

## Development

```bash
python -m unittest discover -s tests        # router, key tables, crypto, ADB, the app window, full hub+client end-to-end
python -m omnipointer host --backend fake   # dry run without touching your real mouse
python -m omnipointer gui                   # the app window, from source
```

Layout of the code:

* `omnipointer/gui.py`, `runtime.py`, `autostart.py`: the desktop app (a Tk window; the hub or client runs on a background thread; start at sign-in)
* `omnipointer/android_setup.py`: "Add a phone or TV": installs and switches on the Android app over ADB (`android/.../SetupActivity.kt` receives the group's details)
* `omnipointer/layout.py`: the screen geometry and routing state machine (pure logic, fully unit-tested)
* `omnipointer/hub.py`, `client.py`, `agent.py`: networking and device roles
* `omnipointer/files.py`: file transfers (chunked, flow-controlled, mirrored in `android/.../Transfers.kt`)
* `omnipointer/adb.py`, `tvinput.py`: OmniPointer's own ADB client (commands and app installs over the network), and the hub's link that gives Fire TVs every key
* `omnipointer/crypto.py`: wire protocol (mirrored in `android/.../Crypto.kt`)
* `omnipointer/platforms/`: Windows (low-level hooks + SendInput via ctypes, clipboard in `winclip.py`), macOS (Quartz event tap, NSPasteboard), Linux (pynput), fake
* `omnipointer/web/`: the drag-and-drop layout page
* `android/`: Android / Fire TV app (Kotlin; accessibility service plus trackpad)
* `packaging/`, `.github/workflows/`: the Windows MSI and the macOS app

## Known limitations

* The clipboard shares text and files, not images. Copied files follow the pointer between Windows and Mac computers only (phones and TVs get files dropped on them in the layout page). There's no dragging files across screens yet.
* The secure desktop (UAC prompts, the Windows lock screen) and the macOS login window can't receive injected input. This is an OS restriction.
* Android has no public API to inject a real mouse, so clicks are tap gestures and typing goes through accessibility. Some apps and games ignore these.
* Android and Fire TV can't be the **hub**. A phone can be the **controller** through the trackpad screen. Fire TV is a target only.
* Discovery assumes broadcast works on your Wi-Fi. If it doesn't (guest networks, client isolation), use `--host <hub-ip>`.
* The apps aren't signed by a certificate authority: Windows SmartScreen and macOS Gatekeeper warn the first time you open a downloaded copy (see Install; the Mac's Terminal install avoids the warning). The Mac app is built for Apple Silicon; Intel Macs use the install script.
* **Add a phone or TV** needs ADB debugging on the device. Phones also need Google's `adb` tool, which is downloaded from Google the first time.
