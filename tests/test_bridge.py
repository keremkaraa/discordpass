"""Guncelleme koprusunun testleri: sertifikayi okuyan denetim cihazina karsi.

Taklit cihaz sunucudan gelen baytlarda "discord" adini gorurse baglantiyi
DONDURUR (kesmez). TLS 1.2'de sertifika acik gittigi icin yakalanir, TLS 1.3'te
sifrelidir ve gecer.
"""

import http.client
import http.server
import json
import os
import re
import socket
import ssl
import tempfile
import threading
import time
import unittest
from unittest import mock

from discordpass import bridge, relay
from discordpass.config import Config
from discordpass.sniproxy import SniProxy
from tests.test_engine import FakeResolver

# Yalnizca bu testler icin uretildi; hicbir yerde gecerli degildir.
CERT = """\
-----BEGIN CERTIFICATE-----
MIIByTCCAXCgAwIBAgIUAZMW/X+2D6UCyZkS5LOgnrq1BIAwCgYIKoZIzj0EAwIw
GzEZMBcGA1UEAwwQZGlzY29yZHBhc3MgdGVzdDAgFw0yNjEyMjcxMDEwNTNaGA8y
MTI2MTIwMzEwMTA1M1owGzEZMBcGA1UEAwwQZGlzY29yZHBhc3MgdGVzdDBZMBMG
ByqGSM49AgEGCCqGSM49AwEHA0IABHWjp7qQ7qLpnWJ+CWs/cazZhYpqLsqV7fx1
x+bnqQ1YoQP9el12r6j3IQy5k0yKkJpJI2XVYQY4AspeYfp51omjgY8wgYwwHQYD
VR0OBBYEFN8TkJ5tNBdNno7BjtTVsW3pvgIgMB8GA1UdIwQYMBaAFN8TkJ5tNBdN
no7BjtTVsW3pvgIgMA8GA1UdEwEB/wQFMAMBAf8wOQYDVR0RBDIwMIITdXBkYXRl
cy5kaXNjb3JkLmNvbYIZc3RhYmxlLmRsMi5kaXNjb3JkYXBwLm5ldDAKBggqhkjO
PQQDAgNHADBEAiA7nlJUXDkyx/FtZ6+pZjrNxf7v7MRqs4NZQ7TwzVmakQIgD73K
p0Ciii/0OnA7054hyer7hehUZujEBqnWK4m077E=
-----END CERTIFICATE-----
"""
KEY = """\
-----BEGIN PRIVATE KEY-----
MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgTwgkPPiEM5NOv7Cz
vDA21zINYNycQ5BkoQCkVHO6gX+hRANCAAR1o6e6kO6i6Z1ifglrP3Gs2YWKai7K
le38dcfm56kNWKED/Xpddq+o9yEMuZNMipCaSSNl1WEGOALKXmH6edaJ
-----END PRIVATE KEY-----
"""
PACKAGE = os.urandom(300000)
LIST = {"full": {"host_version": [1, 0, 9275], "package_sha256": "aa",
                 "url": "https://stable.dl2.discordapp.net/distro/full.distro"},
        "modules": {"x": {"url": "https://dl.discordapp.net/distro/x"}},
        "help": "https://support.discord.com/"}


class Origin(http.server.BaseHTTPRequestHandler):
    """Discord'un guncelleme sunuculari."""

    def do_GET(self):
        self.server.seen.append((self.headers["Host"], self.path,
                                 self.connection.version()))
        if self.path.startswith("/distributions/"):
            body, status = json.dumps(LIST).encode(), 200
        elif self.headers["Range"]:
            first, last = re.findall(r"\d+", self.headers["Range"])
            body, status = PACKAGE[int(first):int(last) + 1], 206
        else:
            body, status = PACKAGE, 200
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(body)

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


class BridgeCase(unittest.TestCase):
    def setUp(self):
        with tempfile.TemporaryDirectory() as folder:
            pem = os.path.join(folder, "x.pem")
            with open(pem, "w") as fh:
                fh.write(CERT + KEY)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(pem)
        self.origin = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Origin)
        self.origin.daemon_threads, self.origin.seen = True, []
        self.origin.handle_error = lambda *a: None
        self.origin.socket = context.wrap_socket(
            self.origin.socket, server_side=True, do_handshake_on_connect=False)
        threading.Thread(target=self.origin.serve_forever, daemon=True).start()
        self.addCleanup(self.origin.server_close)
        self.addCleanup(self.origin.shutdown)

        self.line = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.line.close)
        threading.Thread(target=self._inspect, daemon=True).start()

        self.lines = []
        self.sni = SniProxy(Config(frag_delay_ms=1), FakeResolver(), port=0,
                            log=self.lines.append)
        self.sni.bind()
        self.sni.start()
        self.addCleanup(self.sni.stop)
        self.sni.port = self.line.getsockname()[1]

        self.trust = ssl.create_default_context(cadata=CERT)
        self.trust.minimum_version = ssl.TLSVersion.TLSv1_3

    def _inspect(self):
        """Denetim cihazi: sunucunun yanitinda adi gorurse baglantiyi dondurur.

        Yanit birkac pakete yayildigi icin adin oncesi istemciye ulasmistir.
        """
        def carry(src, dst, watch):
            try:
                while data := src.recv(65536):
                    if watch and b"discord" in data:
                        dst.sendall(data[:data.index(b"discord")])
                        frozen.append((src, dst))
                        return
                    dst.sendall(data)
                dst.shutdown(socket.SHUT_WR)
            except OSError:
                pass

        frozen = []
        while True:
            try:
                client, _ = self.line.accept()
                server = socket.create_connection(self.origin.server_address)
            except OSError:
                return
            for args in ((client, server, False), (server, client, True)):
                threading.Thread(target=carry, args=args, daemon=True).start()

    def open(self, context=None):
        b = bridge.UpdateBridge(self.sni.address, log=self.lines.append,
                                context=context or self.trust)
        b.start()
        self.addCleanup(b.stop)
        return b

    def get(self, url, method="GET", **headers):
        host, path = re.fullmatch(r"http://([^/]+)(/.*)", url).groups()
        client = http.client.HTTPConnection(host, timeout=15)
        self.addCleanup(client.close)
        client.request(method, path, headers=headers)
        response = client.getresponse()
        return response, response.read()

    def test_updaters_own_tls12_is_frozen_and_reported(self):
        """Koprusuz hal: Discord'un "Checking for updates" ekraninda kalmasi."""
        old = ssl.create_default_context(cadata=CERT)
        old.maximum_version = ssl.TLSVersion.TLSv1_2
        before = self.sni.dialer._strategies("updates.discord.com")[0]
        with mock.patch.object(relay, "HANDSHAKE_WAIT", 0.5), \
                mock.patch.object(relay, "POLL", 0.2):
            raw = socket.create_connection(self.sni.address, 10)
            self.addCleanup(raw.close)
            with self.assertRaises(OSError):
                old.wrap_socket(raw, server_hostname="updates.discord.com")
            deadline = time.time() + 5
            while not self.lines and time.time() < deadline:
                time.sleep(0.02)
        self.assertEqual(self.sni.stats.snapshot()["reached"], {})
        self.assertIn("yarida kesildi", "".join(self.lines))
        self.assertNotEqual(self.sni.dialer._strategies("updates.discord.com")[0], before)

    def test_bridge_gets_the_list_and_the_packages(self):
        b = self.open()
        b.check()
        response, body = self.get(b.endpoint + "distributions/app/manifests/latest?x=1")
        self.assertEqual(response.status, 200)
        listed = json.loads(body)
        self.assertEqual(listed["help"], LIST["help"])
        self.assertEqual(listed["full"]["package_sha256"], "aa")
        self.assertTrue(listed["modules"]["x"]["url"].startswith(b.endpoint))
        url = listed["full"]["url"]
        self.assertEqual(self.get(url)[1], PACKAGE)
        response, body = self.get(url, Range="bytes=10-19")
        self.assertEqual((response.status, body), (206, PACKAGE[10:20]))
        response, body = self.get(url, method="HEAD")
        self.assertEqual((response.getheader("Content-Length"), body),
                         (str(len(PACKAGE)), b""))
        self.assertEqual(self.origin.seen[-1],
                         ("stable.dl2.discordapp.net", "/distro/full.distro", "TLSv1.3"))
        self.assertEqual({row[2] for row in self.origin.seen}, {"TLSv1.3"})
        self.assertEqual(self.sni.stats.snapshot()["reached"],
                         {"updates.discord.com": 2, "stable.dl2.discordapp.net": 3})

    def test_unknown_certificate_is_refused(self):
        b = self.open(bridge._context())
        with self.assertRaisesRegex(OSError, "502"):
            b.check()
        self.assertEqual(self.origin.seen, [])

    def test_only_update_servers_are_served(self):
        b = self.open()
        for path in ("/", "/distributions/x", "/discordpassx/y"):
            self.assertEqual(self.get(b.origin[:-len(bridge.PREFIX)] + path)[0].status, 404)
        # paket sunucusu olmayan bir ad yol sayilir, oraya baglanilmaz
        self.assertEqual(b.route("/discordpass/paket/evil.com/x")[0], "updates.discord.com")
        self.assertEqual(b.route("/discordpass/paket/a.dl2.discordapp.net.evil.com/x")[0],
                         "updates.discord.com")


if __name__ == "__main__":
    unittest.main()
