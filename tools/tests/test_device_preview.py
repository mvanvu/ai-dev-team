"""Cases of skills/project-profiling/references/device-preview.mjs."""

import http.client
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "skills/project-profiling/references/device-preview.mjs"
NODE = shutil.which("node")
NO_LAN = ("data:text/javascript,import os from 'node:os';import {syncBuiltinESMExports} from 'node:module';"
          "os.networkInterfaces=()=>({});syncBuiltinESMExports();")


def run(*args, node_args=(), env=None):
    return subprocess.run([NODE, *node_args, str(SCRIPT), *args], capture_output=True, text=True,
                          timeout=30, env=env)


@unittest.skipUnless(NODE, "node is not installed")
class UrlMode(unittest.TestCase):
    def test_localhost_without_host(self):
        done = run("url", "http://localhost:1/")
        self.assertNotIn("ReferenceError", done.stderr)
        if done.returncode:
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertIn("no private LAN address", done.stderr)
        else:
            self.assertNotIn("localhost", done.stdout)

    def test_no_lan_address(self):
        done = run("url", "http://localhost:1/", node_args=("--import", NO_LAN))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("no private LAN address", done.stderr)
        self.assertNotIn("localhost", done.stdout)

    def test_not_a_url(self):
        for bad in ("notaurl", "localhost:5173"):
            done = run("url", bad, "--host", "127.0.0.1")
            self.assertEqual(done.returncode, 64, done.stdout + done.stderr)
            self.assertIn("usage:", done.stderr)


@unittest.skipUnless(NODE, "node is not installed")
class WebMode(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        (root / "index.html").write_text("<h1>preview</h1>")
        (root / ".env").write_text("SECRET=1")
        self.server = subprocess.Popen(
            [NODE, str(SCRIPT), "web", str(root), "--host", "127.0.0.1", "--minutes", "2"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop)
        lines = queue.Queue()
        threading.Thread(target=lambda: [lines.put(line) for line in self.server.stdout], daemon=True).start()
        found = None
        while not found:
            found = re.search(r":(\d+)/\?k=(\w+)", lines.get(timeout=20))
        self.port, self.key = int(found[1]), found[2]

    def stop(self):
        self.server.terminate()
        self.server.wait(timeout=10)
        self.server.stdout.close()
        self.server.stderr.close()

    def get(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            # request() would parse an absolute-form path to build the Host header.
            conn.putrequest("GET", path, skip_host=True)
            conn.putheader("Host", "127.0.0.1")
            conn.endheaders()
            answer = conn.getresponse()
            return answer.status, answer.read().decode()
        finally:
            conn.close()

    def test_key(self):
        self.assertEqual(self.get("/")[0], 403)
        self.assertEqual(self.get(f"/?k={self.key}"), (200, "<h1>preview</h1>"))
        self.assertEqual(self.get(f"/.env?k={self.key}")[0], 404)

    def test_malformed_path_keeps_the_server(self):
        for path in ("//", "//[", "http://[", "/%E0%A4%A"):
            self.assertIn(self.get(path)[0], (400, 403), path)
        self.assertEqual(self.get(f"/%E0%A4%A?k={self.key}")[0], 400)
        self.assertEqual(self.get(f"/?k={self.key}")[0], 200)

    def test_missing_manifest(self):
        for path in ("/nothere.webmanifest", "/sub/manifest.json"):
            self.assertEqual(self.get(path)[0], 404, path)


@unittest.skipUnless(NODE and os.name == "posix", "needs node and a shell script as adb")
class AndroidCode(unittest.TestCase):
    def pair(self, body):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        adb = Path(scratch.name) / "adb"
        adb.write_text(f'#!/bin/sh\n[ "$1" = version ] && exit 0\n{body}\n')
        adb.chmod(0o755)
        # HOME and the SDK variables are replaced so a real adb is never found.
        env = {"PATH": f"{scratch.name}{os.pathsep}/usr/bin{os.pathsep}/bin", "HOME": scratch.name}
        return run("android-code", "192.168.0.2:1", "123456", env=env)

    def test_pair_exits_non_zero(self):
        self.check(self.pair('echo "error: protocol fault" >&2; exit 1'), "protocol fault")

    def test_pair_prints_a_failure(self):
        self.check(self.pair('echo "Failed: Wrong password"'), "Wrong password")

    def check(self, done, said):
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(said, done.stderr)
        self.assertIn("ask for a new code; the dialog must stay open", done.stderr)
        self.assertNotIn("at ", done.stderr.split(said)[0])
        self.assertNotIn("Paired", done.stdout + done.stderr)

    def test_paired(self):
        done = self.pair('[ "$1" = pair ] && echo "Successfully paired to x" && exit 0')
        self.assertIn("Paired (192.168.0.2:1), but no device is connected", done.stderr)


if __name__ == "__main__":
    unittest.main()
