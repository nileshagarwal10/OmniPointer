# OmniPointer on Google Play

The Android app can go on Google Play. This page says what Google requires, how the Play build meets it, and the
Play Console steps, with the answers to give.

## What Google requires

**Using the accessibility service is allowed, with conditions.** OmniPointer controls the device through Android's
AccessibilityService API, which Google Play restricts
([Use of the AccessibilityService API](https://support.google.com/googleplay/android-developer/answer/10964491)):

- Only apps that mainly help people with disabilities may call themselves accessibility tools (`isAccessibilityTool`).
  OmniPointer isn't one, so it must not set that flag (it doesn't).
- Every other app must show a **prominent disclosure in the app**, on its own: what the service accesses, how that
  data is used and shared, and an explicit consent (a button to agree) **before** it sends the user to turn the
  service on. A privacy policy, the store listing or the service's description in Settings don't count.
- The app must fill in the **accessibility declaration** in Play Console, with a short **video**: opening the app,
  the disclosure and consent, what happens when the user declines (and the disclosure showing again), turning the
  service on, and the feature that uses it.
- The service may only do narrow, clearly understood actions for the user, and nothing autonomous. OmniPointer only
  replays the mouse and keyboard input that the user makes on their own computer.

Apps that control a device remotely, such as TeamViewer, AnyDesk and KDE Connect, use the same API on Google Play.
Google reviews these apps by hand and rejects them when the disclosure, the declaration and the video don't match
what the app does, so keep all three in line with the code.

Other requirements:

- **Target API level 36** (Android 16) for new apps and updates since 31 August 2026
  ([target API requirements](https://developer.android.com/google/play/requirements/target-sdk)).
- **Device and Network Abuse**: no getting around Android's protections, no code downloaded from outside Play
  ([policy](https://support.google.com/googleplay/android-developer/answer/16559646)). The website's build switches
  its own accessibility service on with `WRITE_SECURE_SETTINGS` granted over ADB, and on TVs runs a helper through
  the device's ADB. The Play build has neither.
- **A privacy policy** at a public address: https://omnipointer.mlife.ai/privacy.html (`website/privacy.html`).
- **Data safety form**: data that never leaves the device, or that leaves it end-to-end encrypted so that only the
  sender and recipient can read it, isn't "collected". OmniPointer has no servers: devices send data only to each
  other, encrypted with keys derived from the Group ID. So it collects and shares nothing.
- **Testing before production.** Anant Studio is a personal developer account created after 13 November 2023, so an
  app can reach production only after a **closed test with at least 12 testers who stayed opted in for 14 days in a
  row**, followed by an application for production access
  ([testing requirements](https://support.google.com/googleplay/android-developer/answer/14151465)).

## The Google Play build

The Android app has two builds of the same code (`android/app/build.gradle.kts`):

| | full | play |
|---|---|---|
| For | the website's APK, the desktop app's **Add a phone or TV**, Fire TV and Android TV | Google Play: phones and tablets |
| Turning on the accessibility service | in the app (with the disclosure), or by itself once ADB granted `WRITE_SECURE_SETTINGS` | only in Settings, after the disclosure. Turned on in Settings without it, the service switches itself off and the app shows the disclosure |
| TV launcher, banner, full keyboard helper over ADB, boot receiver | yes (`src/full`) | no (`src/play` has a stub) |
| Permissions | network, `WRITE_SECURE_SETTINGS`, boot, storage up to Android 9 | network, storage up to Android 9 |

Both show the disclosure (`AccessibilityConsent.kt`) before opening Settings → Accessibility, and link to the privacy
policy. `AccessibilityConsent.TEXT`, the privacy policy and the Play Console declaration describe the same things:
change one, change the others.

Build the bundle to upload:

```powershell
.\scripts\build-play.ps1     # build\play\OmniPointer-<version>.aab, signed with the upload key
```

It checks that the bundle is signed with the upload key, isn't debuggable and has the Play manifest. Raise
`versionCode` in `android/app/build.gradle.kts` before every upload: Play refuses a code it has seen.

## The upload key

Google Play signs the app that users get with its own key (Play App Signing). Uploads are signed with OmniPointer's
**upload key**, which is kept outside the repository:

- `%USERPROFILE%\OmniPointer\upload.jks`: PKCS12, alias `omnipointer-upload`, CN=Anant Studio, OU=OmniPointer.
- `%USERPROFILE%\OmniPointer\upload.pass.dpapi`: its password, encrypted for your Windows account (DPAPI), which
  `build-play.ps1` reads. Only this Windows account on this PC can read it.
- Certificate fingerprints: SHA-1 `7F:07:56:2E:9F:63:42:96:07:20:A2:33:21:8F:A7:C4:81:18:00:BB`, SHA-256
  `7F:88:1E:E0:A4:C9:E1:06:1D:71:55:A0:BB:D5:F9:C9:5D:01:DF:2E:A3:69:01:D4:4E:A5:F5:5A:47:3F:14:5A`.
- Back them up: they aren't on OneDrive. `.\scripts\backup-upload-key.ps1` asks for the Vaultwarden master password
  and saves the item **OmniPointer / Upload Keystore** (the password, the alias, the fingerprints, and `upload.jks`
  attached); `-DryRun` only checks the key. If the key is lost anyway, Play Console can reset the upload key
  (*Test and release → App integrity → Request upload key reset*).

The app from Google Play and the website's APK are signed differently, so Android can't update one with the other:
moving between them means uninstalling first.

## Play Console steps

### 1. Create the app

*Home → Create app*: name **OmniPointer**, package name **com.omnipointer.app** (Play reserves it here: *Check
availability*), default language English (United States), **App**, **Free**, and the two declarations (Developer
Program Policies, US export laws). Leave *automatic protection* on: it only affects copies of the Google Play build
installed from somewhere else, not the website's APK. Done on 24 Dec 2026: app ID 4975086931920093273.

### 2. Store listing

- **App name:** OmniPointer
- **Short description** (80 characters at most): Use your computer's mouse and keyboard on your phone and tablet.
- **Full description:**

  > OmniPointer lets one mouse and keyboard control your computers, phone and tablet. Move the pointer past the edge
  > of your computer's screen and it carries on onto your Android device: tap, scroll, type, and copy and paste there
  > with the mouse and keyboard you already use.
  >
  > How it works
  > • Install the free OmniPointer app on your Windows, Mac or Linux computer (omnipointer.mlife.ai) and start it. It
  >   shows a Group ID.
  > • Open OmniPointer on your phone or tablet, enter the Group ID and tap Connect (same Wi-Fi).
  > • Turn on OmniPointer's accessibility service when the app asks. It tells you first what the service does.
  > • Put the device next to your computer's screen on the layout page, then move the mouse across.
  >
  > What you can do
  > • Click to tap, hold to long-press, drag to swipe and scroll with the wheel. Right-click is Back, middle-click is
  >   Home.
  > • Type into any text field with your computer's keyboard. Media and volume keys work too.
  > • Copy on one device and paste on another, when clipboard sharing is on in the desktop app.
  > • Send files to your computer with Share → OmniPointer, and receive files from it.
  > • Use your phone as a trackpad and keyboard for your computer.
  >
  > Private by design
  > OmniPointer has no account and no servers. Your devices talk only to each other on your network, and everything
  > they send is encrypted with keys derived from your Group ID. Nothing is sent to us or to anyone else.
  >
  > Accessibility service
  > To let your shared mouse and keyboard control the device, OmniPointer uses Android's AccessibilityService API. It
  > shows a pointer; taps, swipes and scrolls where you point; types into the focused text field; sends text you
  > copy with Ctrl+C to your other devices; and shows a small preview of the screen on your computer's layout page.
  > It does this only for the devices in your own OmniPointer group, and only after you agree in the app. You can
  > turn it off at any time in Settings → Accessibility.
  >
  > Needs the free OmniPointer desktop app on a computer on the same network.

- **Graphics:** app icon `packaging/play/icon-512.png`; feature graphic `packaging/play/feature-graphic-1024x500.png`
  (both from `python scripts/make_icons.py`); phone screenshots `packaging/play/screenshots/` (1080 × 1920: the
  pointer on the home screen, typing into a search box, the connected main screen, the trackpad), taken from the
  Google Play build on an Android emulator with the demo hub below. Retake them when those screens change. Tablet
  screenshots are optional. Upload them with *Open asset library → upload*, or pick them from the library one at a
  time and *Attach to listing* to keep the screenshots in order.
- **AI labels:** the listing's *Review* step asks whether any asset was made with AI. The icon and the feature graphic
  are drawn from the crest, which an AI image model generated (mlife-site `brand/k-crest-tools/PROMPTS.md`), so they
  are labeled; the screenshots aren't. Then press **Save** on the Review step: labeling the assets doesn't save the
  listing by itself.
- **Category:** Tools. **Contact email:** anantstudiodev@gmail.com. **Website:** https://omnipointer.mlife.ai
- **Privacy policy:** https://omnipointer.mlife.ai/privacy.html

### 3. App content

| Form | Answer |
|---|---|
| Privacy policy | https://omnipointer.mlife.ai/privacy.html |
| Ads | No ads |
| Sign in details (was *App access*) | Yes, restricted: "actions to be carried out on another device". Instructions below; no login is needed |
| Content rating | Category *All Other App Types*; no to every question (users don't interact with other people or exchange content with them: files and text only go between one person's own devices). Result: Everyone, PEGI 3, USK 0, 3+ elsewhere |
| Target audience | 18 and over (not designed for children) |
| Government apps, financial features, health apps | No / none |
| Advertising ID | No |
| Data safety | Collects no data; shares no data. Devices send data only to each other, end-to-end encrypted, never to the developer or third parties |
| Foreground services | None (the app has no foreground service) |
| Accessibility API | Below. Play Console only asks for it (*Accessibility services*) once a release with the bundle is rolled out; a draft release isn't enough |

**Sign in details instructions** (for Google's reviewers; the field takes 500 characters at most). Name: *Desktop
companion app (no login)*; tick *Sign in details in this declaration provide full access to all the features*:

> No login or account. OmniPointer is the phone side of a desktop app. 1) On a Windows, Mac or Linux computer, install
> OmniPointer from https://omnipointer.mlife.ai, open it, choose Host and press Start: it shows a Group ID. 2) On the
> phone (same Wi-Fi), enter that Group ID and tap Connect. 3) Tap Enable cursor & input, read the disclosure, tap
> Agree and turn on OmniPointer in Accessibility. 4) On the computer's layout page, put the phone next to the screen
> and move the mouse onto it.

**Accessibility API declaration** (*App content → Accessibility services*, saved on 24 Dec 2026):

1. *Usage: why does your app need to use the AccessibilityServices API?* **App functionality.**
2. *Sensitive data: do you collect and/or share any personal or sensitive user data using the AccessibilityServices
   API?* **No.** What the service reads (the focused text field, text the user copies, a small screen preview) goes
   only to the user's own devices in their OmniPointer group, end-to-end encrypted, never to the developer or third
   parties, and isn't stored. Under Google Play's definitions that's neither collecting nor sharing.
3. *Prominent disclosure video:* https://www.youtube.com/watch?v=oaIQ-IkGIP0 (unlisted, 68 s with captions, on the
   *Anant Studio Dev* YouTube channel of anantstudiodev@gmail.com; YouTube doesn't accept "Anant Studio" as a
   channel name), and tick *I acknowledge that my video meets the video requirements of prominent disclosure*.

The form has no field for the core feature. If a reviewer asks for it: OmniPointer lets the user's own computer
mouse and keyboard control this device. The service shows the pointer, performs taps, swipes and scrolls
(dispatchGesture) and Back, Home and Recents (global actions) where the user points, types the user's keys into the
focused text field, sends text the user copies with Ctrl+C to the user's other devices, and takes a small screen
preview for the desktop app's layout page. Every action answers the user's own mouse or keyboard input; nothing is
automatic.

**The video.** The one linked above was recorded this way on an Android 15 emulator, then captioned
(`build\play\OmniPointer-accessibility-video.mp4`); record it again when the disclosure or the setup changes. Record
the phone's screen (Quick Settings → Screen record), about 1 to 2 minutes, with captions.
`python scripts/play_demo_hub.py` (from the repository folder, on a computer on the phone's Wi-Fi) plays
step 5 for you: it acts as a hub and sends the phone a short demo (the pointer gliding in, Home, the app list opened
and scrolled, "settings" typed into its search box, Back), so nobody has to move the computer's mouse during the
recording. It prints the Group ID and the computer's address to enter in the app; press Enter to play the demo.
An Android emulator works as well as a phone: it reaches the computer as 10.0.2.2, so run the demo hub with
`--bind 127.0.0.1`, enter 10.0.2.2 as the Hub IP, and record with `adb shell screenrecord`.

1. Open OmniPointer, with the Group ID entered and connected.
2. Tap **Enable cursor & input (Accessibility)**. The disclosure appears: scroll slowly through all of it.
3. Tap **No thanks**: the message says the service stays off. Tap the button again: the disclosure shows again.
4. Tap **Agree**: Settings → Accessibility opens. Turn on OmniPointer and allow it.
5. The shared mouse controls the phone: the pointer appears; a click goes Home, a drag opens the app list, the wheel
   scrolls, keys type, a right-click goes Back (the demo hub, or a real hub with the mouse moved onto the phone).

### 4. Test, then publish

1. **Internal testing** (optional, no review wait): *Test and release → Testing → Internal testing → Create
   release*, upload `build\play\OmniPointer-<version>.aab`, add yourself as a tester and install it from the link.
   Release 8 (0.3.3) is rolled out there (24 Dec 2026), which is what made Play ask for the Accessibility API
   declaration; it has no testers yet, so nobody can install it until you add some (*Testers* tab). Until Google
   reviews the app, testers see it as "com.omnipointer.app (unreviewed)".
2. **Closed testing** (required): create a closed track, add **at least 12 testers** (a Google Group or a list of
   emails), roll out the release, and send them the opt-in link. They must stay opted in for **14 days in a row**.
3. After 14 days with 12 or more testers: *Dashboard → Apply for production* and answer the questions about the test.
   Google reviews the app, including the accessibility declaration, before it's public.

Also on the account: declare your **trader status** by February 2027 (*Home*), or Google removes the apps.
