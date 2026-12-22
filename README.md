# OmniPointer

Use **one mouse and keyboard across all your devices over Wi-Fi**: Windows, macOS, Linux, Android phones/tablets, and Fire TV / Android TV.
It works like Mouse Without Borders, but across platforms. Move the pointer past the edge of one screen and it appears on the next device. The keyboard follows the pointer.

```
 ┌──────────┐┌──────────────┐┌────────┐
 │ MacBook  ││  Windows PC  ││ Phone  │   ← drag-and-drop layout (like Windows display settings)
 └──────────┘└──────────────┘└────────┘
                 ┌───────────┐
                 │  Fire TV  │
                 └───────────┘
```

## Concepts

| Term | Meaning |
|---|---|
| **Hub** (the "server") | Any Windows/Mac/Linux machine running `omnipointer host`. It creates the **Group ID**, serves the layout page, and routes input. |
| **Group ID** | A code like `K7QX2-MZP9A`. Devices that know it can join, and it is also the encryption secret. |
| **Controller** | The device whose physical mouse and keyboard are shared. By default this is the hub. Click **"Use this mouse & keyboard"** on any device in the layout page to make it the controller, or open the Android app's trackpad to use a phone. |
| **Target** | Any device the pointer is currently on. |

## Install

**Windows** (no Python needed). In PowerShell:

```powershell
irm http://10.0.0.18/omnipointer/downloads/install-windows.ps1 | iex
```

This installs to `%LOCALAPPDATA%\Programs\OmniPointer` with Start Menu and Desktop shortcuts. Run the same command again to update. The installer checks the download against the website's checksum. If OmniPointer is running, the installer closes it, updates it, and starts it again with the same options; a hub started from the menu comes back as a hub. You can also unzip `OmniPointer-Windows-x64-portable.zip` and run `OmniPointer.exe`.
On work PCs, Microsoft Defender may not let a script start a program it has just downloaded, so the restart can fail with "Access is denied". The update itself is done: start OmniPointer from the Start Menu.
Only use the single-file `OmniPointer-Windows-x64.exe` on personal PCs. It unpacks DLLs into `%TEMP%`, and Application Control policies on managed PCs block that with the error *"Bad Image … ucrtbase.dll (0xc0e90002)"*.

**macOS** (needs Python 3.10+). In Terminal:

```bash
curl -fsSL http://10.0.0.18/omnipointer/downloads/install-macos.sh | bash
```

This installs to `~/.omnipointer` and links the `omnipointer` command into `/usr/local/bin`, or into `~/.local/bin`, which it adds to your PATH in `~/.zprofile` (or your bash profile). Open a new Terminal window to use it. The installer also asks macOS for the permissions described below.

You can also install the Python package:

**Windows / macOS / Linux** (Python 3.10+):

```bash
pip install ./OmniPointer            # or: pip install website/downloads/omnipointer-*.whl (after scripts\build.ps1)
```

* **macOS**: OmniPointer needs **Accessibility** and **Input Monitoring**. The installer, `omnipointer host` and `omnipointer join` ask macOS for them, which adds your Terminal to both lists in *System Settings → Privacy & Security* (an app isn't listed until it asks). Turn Terminal on in both lists, then quit and reopen it. Newer macOS versions call the Accessibility list **Device Control and Data Access**. Run `omnipointer permissions` to check at any time. If Terminal still isn't listed, add it with the **+** button.
* **Windows**: allow Python through the firewall when asked (Private networks).
* **Linux (X11)**: joins as a target only (it can receive input but can't share its own mouse). `pynput` is installed automatically.

**Android / Fire TV**: download `OmniPointer-Android.apk` from the website. The easiest setup is from a Windows PC on the same Wi-Fi:

```powershell
irm http://10.0.0.18/omnipointer/downloads/setup-android.ps1 | iex
```

The script gets `adb` if needed, then installs the app over ADB (Fire TV by IP address, a phone by USB), grants it `WRITE_SECURE_SETTINGS`, and switches on its accessibility service. With that permission the app turns the service back on after reboots and updates.
* **Fire TV needs this.** Fire OS only lists Amazon's own features under Accessibility, so OmniPointer can't be switched on from the TV. First turn on *Settings → My Fire TV → Developer options → ADB debugging*. If Developer options is missing, go to *My Fire TV → About* and select the device name 7 times. The app shows the TV's IP address.
* On a phone you can also just open the APK. If **Play Protect** says *"App blocked to protect your device"*, it's because Play Protect blocks sideloaded apps that use Accessibility. Use the script, or temporarily turn off *Play Store → Play Protect → ⚙ → Scan apps with Play Protect* while you install.
* On **Android 13+**, go to *App info → ⋮ → Allow restricted settings* before enabling the accessibility service. The app has a button for this. The script makes this step unnecessary.
* **Full keyboard on Fire TV / Android TV.** Before Android 13, an accessibility service can't press arrow keys, OK or Back in other apps, so at first the keyboard only types into text boxes. Select **Enable all keyboard keys** in the app (the setup script does this for you), or **Enable all keys** on the TV's card in the layout page. The TV asks *"Allow USB debugging?"*. Tick *Always allow* and choose OK. A small helper then runs through the TV's ADB debugging, the way scrcpy does, so every key works like a USB keyboard: arrows, Enter = OK, Esc = Back, Menu, and typing anywhere. The mouse wheel also scrolls for real. ADB debugging must stay on.
  * Fire OS 7.6.6.9 / 8.1.0.3 and later close ADB connections that come from the TV itself. On those, the hub connects to the TV's ADB over Wi-Fi with its own key (`~/.omnipointer/adbkey`), starts the helper and sends it the keys. The TV must be connected to the hub when you enable it.
  * The helper comes back by itself after the TV or the hub restarts.
To rebuild it: `cd android && gradlew assembleDebug` (needs JDK 17 and the Android SDK). Unit tests: `gradlew testDebugUnitTest`.

## Use

1. **Start the hub** on the machine you want as the server:
   ```bash
   omnipointer host
   ```
   It prints the **Group ID** and opens the layout page (`http://127.0.0.1:47812/?t=…`).
2. **Join from every other device** on the same Wi-Fi:
   ```bash
   omnipointer join K7QX2-MZP9A          # the Group ID is remembered, so next time just: omnipointer join
   omnipointer join K7QX2-MZP9A --host 192.168.1.20   # if UDP discovery is blocked on your network
   ```
   On Android / Fire TV, open the app, enter the Group ID, tap **Connect**, then tap **Enable cursor & input** and turn on the *OmniPointer* accessibility service.
3. **Arrange the screens**: drag each device's screen in the layout page so it matches where it sits on your desk. Edges snap together, and a **blue line** marks every edge where the pointer crosses to another device. If two screens have no blue line between them, drag one until it snaps against the other. A screen dropped on top of another slides out until they just touch. Each screen shows a live preview, which you can turn off with **Screen previews**. Click **Identify** to flash a device's name on its screen, and watch the green glow and red dot to see where the pointer is.
4. **Test it**: push the mouse into an edge that touches another screen. The pointer and keyboard now control that device, and on Windows the PC's own cursor is hidden until the pointer comes back. To come back, push a little past the edge. A twitch or a curving hand right after crossing doesn't send the pointer back: for 0.3 s after it arrives, it can't return to the device it just left.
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

The download site lives in `website/`, and the NAS copy is at **http://10.0.0.18/omnipointer/**.

```powershell
.\scripts\build.ps1        # builds into website\downloads: Windows .exe + portable .zip (PyInstaller), Android .apk, wheel,
                           # macOS/Linux install scripts, source zip, plus manifest.json (sizes + SHA-256)
.\scripts\deploy-nas.ps1   # mirrors website\ to \\10.0.0.18\web\omnipointer and adds a tile to the NAS homepage
```

`build.ps1 -BaseUrl <url>` changes the URL baked into the install scripts. Building the APK needs JDK 17 and the Android SDK, and the `.exe` needs `pip install pyinstaller`.

## Logs

`host` and `join` write `~/.omnipointer/logs/omnipointer.log` (`%USERPROFILE%\.omnipointer\logs` on Windows). It's rotated at 2 MB and keeps 3 old files. The log records the version, the displays, devices joining and leaving with their layout, every time the pointer moves between devices (with the reason and coordinates), and pushes against an edge where no device is placed, or where the device there is offline or has its screen off (at most one line per edge every 5 seconds). Run with `-v` (for example `omnipointer -v host`) for more detail.

## Development

```bash
python -m unittest discover -s tests        # router, key tables, crypto, full hub+client end-to-end
python -m omnipointer host --backend fake   # dry run without touching your real mouse
```

Layout of the code:

* `omnipointer/layout.py`: the screen geometry and routing state machine (pure logic, fully unit-tested)
* `omnipointer/hub.py`, `client.py`, `agent.py`: networking and device roles
* `omnipointer/files.py`: file transfers (chunked, flow-controlled, mirrored in `android/.../Transfers.kt`)
* `omnipointer/adb.py`, `tvinput.py`: the hub's ADB link that gives Fire TVs every key
* `omnipointer/crypto.py`: wire protocol (mirrored in `android/.../Crypto.kt`)
* `omnipointer/platforms/`: Windows (low-level hooks + SendInput via ctypes, clipboard in `winclip.py`), macOS (Quartz event tap, NSPasteboard), Linux (pynput), fake
* `omnipointer/web/`: the drag-and-drop layout page
* `android/`: Android / Fire TV app (Kotlin; accessibility service plus trackpad)

## Known limitations

* The clipboard shares text and files, not images. Copied files follow the pointer between Windows and Mac computers only (phones and TVs get files dropped on them in the layout page). There's no dragging files across screens yet.
* The secure desktop (UAC prompts, the Windows lock screen) and the macOS login window can't receive injected input. This is an OS restriction.
* Android has no public API to inject a real mouse, so clicks are tap gestures and typing goes through accessibility. Some apps and games ignore these.
* Android and Fire TV can't be the **hub**. A phone can be the **controller** through the trackpad screen. Fire TV is a target only.
* Discovery assumes broadcast works on your Wi-Fi. If it doesn't (guest networks, client isolation), use `--host <hub-ip>`.
