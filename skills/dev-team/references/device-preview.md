# Device preview (QR to the user's phone)

- **When**: a mobile UI task reaches `done` while the user is present → offer it once per run, one plain-text line, no dialog. The user asks for it or accepts → run `node $TEAM_BIN/device-preview.mjs` on the current build at once, between tasks, without stopping running agents.
- Phone and machine share the Wi-Fi; nothing is installed on the phone except the app under test.
- **Show the QR in the reply**: paste the block characters the script prints between `QR-BEGIN` and `QR-END` inside a code block, with the URL under it (`--light-bg` when the user's terminal has a light background). An image or a browser window is only a fallback.

**Modes**
- `web <dir>`: a built web app, PWA or Flutter web build, served on the LAN address. No native plugins (camera via plugin, printers, push); service workers and camera APIs need HTTPS, which this mode does not provide.
- `url <dev server url>`: a dev server already listening on all interfaces (Vite `--host 0.0.0.0`, `flutter run -d web-server --web-hostname 0.0.0.0`); reloads show changes.
- `apk <file>`: a QR to download a built debug APK; the user allows installs from the browser once.
- `android-pair` (Android 11+, needs adb, found in the Android SDK when it is not on PATH):
  - The user opens Developer options → Wireless debugging → *Pair device with QR code* and scans; the script pairs and connects adb. Then run `flutter run -d <serial>` (hot reload, native features included) or `npx cap run android --target <serial>` (Capacitor, with `--live-reload --host <LAN ip>` for reloads).
  - Some networks block the mDNS it needs: after 90 s the script prints the fallback. Ask the user for the IP:port and 6-digit code of *Pair device with pairing code* and the IP:port on the Wireless debugging screen, then run `android-code <pair ip:port> <code> <connect ip:port>` while that dialog is still open.
  - Before the first install, tell the user to accept the install prompt on the phone, and that some brands (vivo, Xiaomi, OPPO, realme) also need *Install via USB* on in Developer options, often only after signing in to the brand account; otherwise the install waits silently.
- iOS: a native build needs a Mac with Xcode; on other machines the iPhone gets `web` or `url`.

**Rules**
- **Which network**: the script prefers the Wi-Fi interface and lists every LAN address. Ask which network the phone is on when unsure, and point the app's API or demo URL at the address on that network. Such a change is a temporary environment value (`other-systems.md` §6): logged with its undo in `local.md` and reverted when the preview stops, or the demo on `localhost` breaks for the next run.
- During hot reload, ask the user to turn off auto-lock or set it long: a locked screen drops the connection ("Lost connection to device"). A debug build is much slower than the real app: judge smoothness with `flutter run --profile` (or `--release`) over the same connection, or that kind of APK.
- Sign-in uses the profile's `test_logins`, never an admin password from `.env`; without one, the user signs in themselves.
- **Only the local network**: the server binds to a private LAN address (a public, link-local or CGNAT one only when `--host` names it), answers only requests that carry the QR URL's random key, never serves a project root or dot-files (`web` takes the build output folder) and stops by itself after 30 minutes (`--minutes`); the leader stops it when the user is done. Exposing the app on the internet (a tunnel) needs the user's explicit yes each time.
- `local.md` records `device_preview`, the modes this machine supports.
