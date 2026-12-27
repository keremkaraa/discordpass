"""Guncelleyici: yerel bir sunucudaki sahte GitHub yayinina karsi."""

import hashlib
import http.server
import json
import os
import ssl
import sys
import tempfile
import threading
import unittest
import urllib.error
from unittest import mock

from discordpass import updater

NEW = b"MZ" + os.urandom(200_000)


class UpdaterCase(unittest.TestCase):
    def setUp(self):
        self.files = {}
        files = self.files

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = files.get(self.path)
                self.send_response(200 if body is not None else 404)
                self.send_header("Content-Length", str(len(body or b"")))
                self.end_headers()
                self.wfile.write(body or b"")

            def log_message(self, *args):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.base = "http://127.0.0.1:%d" % srv.server_port

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.exe = os.path.join(folder.name, "discordpass.exe")
        with open(self.exe, "wb") as fh:
            fh.write(b"eski")
        for target, name, value in (
                (updater, "API", self.base + "/latest"),
                (updater, "DOWNLOADS", self.base + "/dl/"),
                (sys, "executable", self.exe)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(sys, "frozen", True, create=True)
        p.start()
        self.addCleanup(p.stop)

    def publish(self, tag="v2.0.0", name="discordpass.exe", digest=None, url=None):
        self.files["/dl/x.exe"] = NEW
        self.files["/latest"] = json.dumps({"tag_name": tag, "assets": [{
            "name": name, "size": len(NEW),
            "browser_download_url": url or self.base + "/dl/x.exe",
            "digest": digest or "sha256:" + hashlib.sha256(NEW).hexdigest(),
        }]}).encode()

    def folder(self):
        return sorted(os.listdir(os.path.dirname(self.exe)))

    def read(self):
        with open(self.exe, "rb") as fh:
            return fh.read()

    def test_versions_compare_as_numbers(self):
        for tag, newer in (("v1.10.0", True), ("1.9.1", True), ("v1.9", False),
                           ("v1.9.0", False), ("v1.8.7", False)):
            self.publish(tag)
            self.assertEqual(updater.check("1.9.0") is not None, newer, tag)

    def test_release_without_a_trusted_exe_only_opens_the_page(self):
        for change in ({"name": "discordpass.zip"}, {"digest": "md5:00"},
                       {"url": "https://example.com/discordpass.exe"}):
            self.publish(**change)
            found = updater.check("1.0")
            self.assertEqual(found.version, "2.0.0")
            self.assertFalse(updater.can_install(found), change)

    def test_no_release_is_an_error_not_an_update(self):
        with self.assertRaises(urllib.error.HTTPError):
            updater.check("1.0")

    def test_download_and_swap(self):
        self.publish()
        seen = []
        path = updater.download(updater.check("1.0"), seen.append)
        self.assertEqual((seen[-1], seen), (100, sorted(set(seen))))
        self.assertEqual(self.read(), b"eski")
        with mock.patch.object(updater, "_start") as start:
            updater.install(path, True)
        start.assert_called_once_with(self.exe, True)
        self.assertEqual(self.read(), NEW)
        self.assertEqual(self.folder(), ["discordpass.exe", "discordpass.exe.eski"])
        updater.clean_up()
        self.assertEqual(self.folder(), ["discordpass.exe"])

    def test_tampered_file_is_never_kept(self):
        for body in (NEW[:-1] + bytes([NEW[-1] ^ 1]), NEW[:-10], NEW + b"x"):
            self.publish()
            self.files["/dl/x.exe"] = body
            with self.assertRaisesRegex(updater.UpdateError, "bozuk"):
                updater.download(updater.check("1.0"))
            self.assertEqual(self.folder(), ["discordpass.exe"])

    def test_failed_start_restores_the_old_version(self):
        self.publish()
        path = updater.download(updater.check("1.0"))
        with mock.patch.object(updater, "_start", side_effect=OSError("engellendi")):
            with self.assertRaisesRegex(updater.UpdateError, "eski sürüm duruyor"):
                updater.install(path)
        self.assertEqual((self.read(), self.folder()), (b"eski", ["discordpass.exe"]))

    def test_missing_root_certificate_falls_back_to_windows(self):
        refused = urllib.error.URLError(ssl.SSLCertVerificationError(1, "kok yok"))
        with mock.patch.object(updater.urllib.request, "urlopen", side_effect=refused), \
                mock.patch.object(updater, "_curl", return_value=iter([b"a", b"b"])) as curl:
            self.assertEqual(b"".join(updater._fetch("https://x")), b"ab")
        curl.assert_called_once_with("https://x")


if __name__ == "__main__":
    unittest.main()
