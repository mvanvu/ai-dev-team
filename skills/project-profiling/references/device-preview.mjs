#!/usr/bin/env node
// Opens the app on the user's own phone over the local network: prints an address the user types on the phone.
// No companion app: the phone uses its browser, Android's built-in Wireless debugging, or installs the APK.
//
// Usage: node $TEAM_BIN/device-preview.mjs <mode> [options]
//   web <dir>          serve a built web app (SPA fallback to index.html) on this machine's LAN address
//   url <url>          print the address of a dev server that already listens on all interfaces (localhost is replaced
//                      by the LAN address; the server must be started with --host 0.0.0.0 or similar)
//   apk <file.apk>     serve one APK for download; the phone installs it (allow "install unknown apps")
//   android-code <pair ip:port> <6-digit code> [<connect ip:port>]
//                      pair the phone with adb (Android 11+, Developer options → Wireless debugging → "Pair device
//                      with pairing code": the IP:port and code of that dialog, and as <connect ip:port> the one on
//                      the Wireless debugging screen itself), then connect; prints the device serial for
//                      `flutter run -d <serial>` or `npx cap run android --target <serial>`
// Options: --host <ip>      LAN address to use (default: a private RFC 1918 address, a Wi-Fi interface first, since
//                           phones join over Wi-Fi; every other LAN address is listed so the user can say which
//                           network the phone is on). Without --host a public, link-local or CGNAT address is never used
//          --port <n>       port for web/apk (default: a free random port)
//          --minutes <n>    web/apk server stops by itself after n minutes (default 30)
// web/apk serve only requests that carry the random key of the printed address (?k=..., then a cookie the first page sets).
// web refuses a project root (a folder with package.json or .git) and never serves dot-files (.env, .git).
// Exit: 0 done (server stopped, or device connected), 1 failure, 64 usage error.
// Only the local network is used. Exposing the app to the internet (a tunnel) is never done by this script.

import { createServer } from 'node:http';
import { createReadStream, existsSync, realpathSync, statSync } from 'node:fs';
import { homedir, networkInterfaces } from 'node:os';
import { extname, join, normalize, resolve, sep, basename } from 'node:path';
import { execFileSync } from 'node:child_process';
import { randomInt } from 'node:crypto';

// RFC 1918 only: a public address would put the app on the internet, and link-local (169.254) or CGNAT
// (100.64/10, also VPN overlays) addresses are not the Wi-Fi the phone shares.
const PRIVATE = /^(192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.)/;

const args = process.argv.slice(2);
const mode = args.shift();
const opt = (name, fallback) => {
  const i = args.indexOf(`--${name}`);
  if (i < 0) return fallback;
  const v = args[i + 1];
  args.splice(i, 2);
  return v;
};
const explicitHost = opt('host', '');
const host = explicitHost || lanAddress();
const port = Number(opt('port', '0'));
const minutes = Number(opt('minutes', '30'));
const target = args[0];

function usage(msg) {
  if (msg) console.error(msg);
  console.error('usage: node device-preview.mjs web <dir> | url <url> | apk <file.apk> | android-code <pair ip:port> <code> [<connect ip:port>] [--host ip] [--port n] [--minutes n]');
  console.error('android-code: on the phone, Wireless debugging → "Pair device with pairing code"; give the IP:port and code of that dialog, then the IP:port of the Wireless debugging screen.');
  process.exit(64);
}

function lanAddresses() {
  const skip = /^(docker|br-|veth|virbr|lo|cni|flannel|tun|tap|wg|tailscale|zt)/;
  const found = [];
  for (const [name, list] of Object.entries(networkInterfaces())) {
    if (skip.test(name)) continue;
    for (const a of list || []) {
      if (a.family !== 'IPv4' || a.internal) continue;
      // Phones join over Wi-Fi, so wireless interfaces (wl*, wlan*, en0 on macOS laptops) come first.
      if (!PRIVATE.test(a.address)) continue;
      const rank = /^(wl|wlan|wifi)/.test(name) ? 0 : 1;
      found.push({ name, address: a.address, rank });
    }
  }
  return found.sort((a, b) => a.rank - b.rank);
}

function lanAddress() {
  const all = lanAddresses();
  if (all.length > 1) {
    console.log(`LAN addresses: ${all.map((a) => `${a.address} (${a.name})`).join(', ')} — using ${all[0].address}.`);
    console.log('If the phone is on another of these networks, run again with --host <that address>.');
  }
  return all[0] ? all[0].address : '';
}

const TYPES = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css',
  '.json': 'application/json', '.webmanifest': 'application/manifest+json', '.svg': 'image/svg+xml',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.gif': 'image/gif',
  '.ico': 'image/x-icon', '.woff2': 'font/woff2', '.woff': 'font/woff', '.ttf': 'font/ttf', '.wasm': 'application/wasm',
  '.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.mp4': 'video/mp4', '.apk': 'application/vnd.android.package-archive',
};

// Every request must carry the address's random key: the URL's ?k=<key> once (the answer sets a cookie for the
// page's own requests), then the cookie. Anyone else on the network gets 403.
// Typed by hand on a phone, so short and without the look-alikes i, l, o, 0 and 1.
const KEY_CHARS = 'abcdefghjkmnpqrstuvwxyz23456789';
const KEY = Array.from({ length: 8 }, () => KEY_CHARS[randomInt(KEY_CHARS.length)]).join('');

function keyOk(req) {
  // Read without resolving a URL: a path such as // does not parse as one.
  const query = new URLSearchParams((req.url || '').replace(/^[^?]*/, '')).get('k');
  const cookie = (req.headers.cookie || '').split(/;\s*/).some((c) => c === `dp_key=${KEY}`);
  return { ok: query === KEY || cookie, fromQuery: query === KEY };
}

function needHost() {
  if (host) return;
  console.error('device-preview: no private LAN address (192.168.x, 10.x, 172.16-31.x) found; pass --host <ip> once the user confirms that address is the network the phone is on');
  process.exit(1);
}

function serve(handler, label) {
  needHost();
  if (explicitHost && !PRIVATE.test(host)) console.log(`Warning: ${host} is not a private LAN address; anyone who can reach it and has the address's key can open the app.`);
  const server = createServer((req, res) => {
    try {
      const key = keyOk(req);
      // <link rel="manifest"> is fetched without cookies: the manifest is served without the key.
      const manifest = /(\.webmanifest|\/manifest\.json)$/i.test((req.url || '/').split('?')[0]);
      if (!key.ok && !manifest) { res.writeHead(403, { 'Content-Type': 'text/plain' }); res.end('Open the full address again, with its key.\n'); return; }
      if (key.fromQuery) res.setHeader('Set-Cookie', `dp_key=${KEY}; Path=/; HttpOnly; SameSite=Lax`);
      handler(req, res, key.ok);
    } catch (error) {
      if (!res.headersSent) res.writeHead(error instanceof URIError ? 400 : 500);
      res.end();
    }
  });
  server.listen(port, host, () => {
    const url = `http://${host}:${server.address().port}/?k=${KEY}`;
    console.log(`\n${label} — open this address on the phone (same Wi-Fi as this machine):\n${url}\n`);
    console.log(`Serving on the local network only. Stops by itself in ${minutes} min; Ctrl-C stops it now.`);
  });
  const stop = () => { server.close(); process.exit(0); };
  setTimeout(stop, minutes * 60 * 1000).unref();
  process.on('SIGINT', stop);
  process.on('SIGTERM', stop);
}

function sendFile(res, file) {
  res.writeHead(200, {
    'Content-Type': TYPES[extname(file).toLowerCase()] || 'application/octet-stream',
    'Content-Length': statSync(file).size,
    'Cache-Control': 'no-store',
  });
  createReadStream(file).on('error', () => res.destroy()).pipe(res);
}

function webMode(dir) {
  const root = resolve(dir || '');
  if (!dir || !existsSync(join(root, 'index.html'))) usage(`device-preview web: ${root} has no index.html (build the web app first)`);
  // A project root (Vite keeps index.html there) would put .env, .git and the sources on the network.
  if (['package.json', '.git'].some((name) => existsSync(join(root, name)))) {
    usage(`device-preview web: ${root} is a project root (package.json or .git); give the build output folder (dist/, build/web/)`);
  }
  const realRoot = realpathSync(root);
  serve((req, res, keyed) => {
    const path = decodeURIComponent((req.url || '/').split('?')[0]);
    // No dot-files or dot-folders (.env, .git), except .well-known (asset links, PWA metadata).
    if (path.split(/[\\/]/).some((part) => part.startsWith('.') && part !== '.well-known')) { res.writeHead(404); res.end(); return; }
    const file = normalize(join(root, path));
    if (!file.startsWith(root + sep) && file !== root) { res.writeHead(403); res.end(); return; }
    if (existsSync(file) && statSync(file).isFile()) {
      // A symlink inside the build folder must not lead outside it.
      const real = realpathSync(file);
      if (!real.startsWith(realRoot + sep)) { res.writeHead(403); res.end(); return; }
      sendFile(res, real);
    } else if (keyed) sendFile(res, join(root, 'index.html'));
    // Without the key only an existing manifest is answered, never the fallback page.
    else { res.writeHead(404); res.end(); }
  }, 'Web app');
}

function apkMode(file) {
  if (!file || !existsSync(file) || extname(file) !== '.apk') usage('device-preview apk: give the path of a built .apk');
  const name = basename(file);
  serve((req, res) => {
    const path = (req.url || '/').split('?')[0];
    if (path === '/') {
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
      res.end(`<!doctype html><meta name="viewport" content="width=device-width"><p style="font:18px sans-serif;padding:24px"><a href="/${encodeURIComponent(name)}?k=${KEY}">Download ${name}</a></p>`);
    } else if (decodeURIComponent(path.slice(1)) === name) {
      res.setHeader('Content-Disposition', `attachment; filename="${name}"`);
      sendFile(res, file);
    } else { res.writeHead(404); res.end(); }
  }, `APK ${name}`);
}

function urlMode(url) {
  if (!url) usage('device-preview url: give the dev server URL, e.g. http://localhost:5173/');
  const u = URL.canParse(url) ? new URL(url) : null;
  if (!u || !/^https?:$/.test(u.protocol)) usage(`device-preview url: not an http(s) address: ${url}`);
  if (['localhost', '127.0.0.1', '0.0.0.0', '::1', '[::1]'].includes(u.hostname)) {
    needHost();
    u.hostname = host;
  }
  console.log(`\nDev server — open this address on the phone (the server must listen on all interfaces, e.g. --host 0.0.0.0):\n${u}\n`);
}

// adb from PATH, else from the usual Android SDK locations (Android Studio does not put it on PATH).
const ADB = (() => {
  const sdks = [process.env.ANDROID_HOME, process.env.ANDROID_SDK_ROOT, join(homedir(), 'Android', 'Sdk'), join(homedir(), 'Library', 'Android', 'sdk')];
  for (const sdk of sdks) {
    const bin = sdk && join(sdk, 'platform-tools', process.platform === 'win32' ? 'adb.exe' : 'adb');
    if (bin && existsSync(bin)) return bin;
  }
  return 'adb';
})();

function adb(...a) { return execFileSync(ADB, a, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }); }

function needAdb() {
  try { adb('version'); } catch { console.error('device-preview: adb not found on PATH, $ANDROID_HOME, $ANDROID_SDK_ROOT or ~/Android/Sdk (install Android platform-tools)'); process.exit(1); }
}

// adb connect exits 0 even when it fails; only "connected to" (or "already connected") means a device is there.
function connect(addr) {
  let out = '';
  try { out = adb('connect', addr).trim(); } catch (error) { out = String(error.stdout || error.message).trim(); }
  console.log(out);
  return /\b(already )?connected to\b/.test(out) && !/failed|cannot|unable/i.test(out);
}

const CONNECT_HELP = (pairAddr) => `Paired${pairAddr ? ` (${pairAddr})` : ''}, but no device is connected yet, so there is no serial to run on.
Ask the user for the IP:port shown on the phone's Wireless debugging screen itself (not the pairing dialog), then run:
  adb connect <ip:port>
and use that ip:port as the serial: flutter run -d <ip:port>   |   npx cap run android --target <ip:port>`;

function printRun(serial) {
  console.log(`\nadb: ${ADB}`);
  console.log(`Device serial: ${serial}\nRun the app on it: flutter run -d ${serial}   |   npx cap run android --target ${serial}`);
  console.log('A dev server or demo the app calls must be reachable at this machine\'s address on the phone\'s network.');
  console.log('Some brands (vivo, Xiaomi, OPPO, realme) need "Install via USB" in Developer options, and the phone asks to allow each install.');
  console.log('Keep the phone unlocked while it is connected (auto-lock off): a locked screen drops the connection.');
  console.log('Debug builds are slow; judge smoothness with: flutter run --profile -d ' + serial);
  console.log(`Disconnect when done: adb disconnect ${serial}`);
}

function androidCode(pairAddr, code, connectAddr) {
  if (!pairAddr || !code) usage('device-preview android-code: give <pair ip:port> <6-digit code> [<connect ip:port>]');
  needAdb();
  let out = '';
  try { out = adb('pair', pairAddr, code).trim(); } catch (error) { out = `${error.stdout || ''}${error.stderr || ''}`.trim() || error.message; }
  if (!/successfully paired/i.test(out)) {
    console.error(`${out}\nPairing failed: ask for a new code; the dialog must stay open.`);
    process.exit(1);
  }
  console.log(out);
  if (!connectAddr || !connect(connectAddr)) { console.error(CONNECT_HELP(pairAddr)); process.exit(1); }
  printRun(connectAddr);
}

if (mode === 'web') webMode(target);
else if (mode === 'apk') apkMode(target);
else if (mode === 'url') urlMode(target);
else if (mode === 'android-code') androidCode(args[0], args[1], args[2]);
else usage();
