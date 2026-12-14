# Android shell

A thin WebView app around the phone screen at `/app`. The phone in this setup
runs Chrome 83 and cannot execute the Svelte dashboard, so the shell loads the
server-rendered page instead: no JavaScript framework, a meta refresh every five
seconds, and everything is drawn by `web.py`.

What it does:

- opens `http://192.168.0.100:8090/app` by default; when the server requires an
  `access_token`, bake the start address into the build with
  `-DefaultUrl "http://192.168.0.100:8090/app?token=..."` - only the build copy
  changes, the repository source keeps the plain URL;
- keeps cookies, so the token is stored once as an HttpOnly cookie and later
  reloads work without it in the address;
- long-press anywhere to change the address (saved in preferences) or reload;
- Back goes through the WebView history, then closes the app;
- dark status and navigation bars, no action bar.

The address is editable because the computer's IP can change; there is no
discovery or cloud relay on purpose.

## Build

No Gradle, no Android Studio: `aapt2`, `javac`, `d8` and `apksigner` are enough.
You need JDK 17, build-tools and one platform. On Windows:

```powershell
# once: download the tools
#   build-tools_r33.0.2-windows.zip  -> D:\android-sdk\build-tools\android-13
#   platform-30_r03.zip              -> D:\android-sdk\platforms\android-11
#   Temurin JDK 17                   -> D:\android-sdk\jdk-17...

pwsh -File android\build.ps1 -Sdk D:\android-sdk
# or with a token-bearing start address for your phone:
pwsh -File android\build.ps1 -Sdk D:\android-sdk -DefaultUrl "http://192.168.0.100:8090/app?token=..."
```

`build.ps1` produces `android\dnevnik.apk`, signed with a debug key kept in
`.build\debug.keystore` between builds so `adb install -r` accepts updates.
Replace the key with your own before sharing the APK:

```powershell
keytool -genkeypair -keystore release.keystore -alias diary -keyalg RSA -keysize 2048 -validity 10000
apksigner sign --ks release.keystore --out dnevnik-release.apk dnevnik.apk
```

## Install

```bash
adb install -r android/dnevnik.apk
adb shell am start -n ru.blinov.dnevnik/.MainActivity
```
