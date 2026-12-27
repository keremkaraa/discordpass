"""Discord guncelleyicisi icin yerel TLS 1.3 koprusu.

Discord'un penceresi Chromium'dur ve TLS 1.3 konusur; guncelleyicisi ise
(updater.node, schannel) Windows 11'de bile yalnizca TLS 1.2 kullanir. TLS
1.2'de sunucunun sertifikasi, yani "discord.com" adi, acik gider. Bazi hatlarda
denetim cihazi bu yaniti okuyup baglantiyi dondurur: ClientHello'yu bolmek ise
yaramaz ve Discord "Checking for updates..." ekraninda zaman asimi olmadan
bekler. Tarayici ayni hatta sorunsuz calisir.

Kopru guncelleyicinin isteklerini bu bilgisayarin icinden duz HTTP ile alir,
gercek sunucuya TLS 1.3 ile ve sertifikasini DOGRULAYARAK iletir. Discord'a
adresi NEW_UPDATE_ENDPOINT ayariyla soylenir (bkz. launcher.redirect_updates).
Buradan yalnizca guncelleme listesi ve paketleri gecer; oturum, mesaj ve hesap
verisi gecmez.

    updater.node --http--> kopru --TLS 1.3--> SniProxy --parcalanmis--> Discord
"""

from __future__ import annotations

import http.client
import http.server
import json
import re
import socket
import ssl
import threading

from . import roots

PREFIX = "/discordpass"         # ayardaki adresin bize ait oldugunu gosterir
LISTS = "updates.discord.com"
PACKAGES = r"(?:dl[\w-]*|[\w-]+\.dl2)\.discordapp\.net"
PROBE = "/distributions/app/manifests/latest?channel=stable&platform=win&arch=x64"

TIMEOUT = 30                    # sunucudan tek parca veri icin
MAX_LIST = 16 * 1024 * 1024     # guncelleme listesi 12 KB dolayinda

# Bir baglantiya ozgu basliklar iletilmez (RFC 9110 7.6.1). Boyutu ve
# sikistirmayi da biz belirliyoruz: listeyi degistirebilmek icin duz istiyoruz.
SKIP = {"connection", "keep-alive", "proxy-connection", "te", "trailer",
        "transfer-encoding", "upgrade", "host", "accept-encoding", "content-length"}


def _context():
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_verify_locations(cadata=roots.PEM)
    return context


class _Upstream(http.client.HTTPSConnection):
    """Gercek sunucuya, bizim parcalayan dinleyicimiz uzerinden baglanir."""

    def __init__(self, host, via, context):
        super().__init__(host, timeout=TIMEOUT, context=context)
        self._via, self._tls = via, context

    def connect(self):
        raw = socket.create_connection(self._via, self.timeout)
        try:
            self.sock = self._tls.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60

    def do_GET(self):
        self.close_connection = True
        target = self.server.bridge.route(self.path)
        if target is None:
            self.send_error(404)
            return
        host, path = target
        headers = {k: v for k, v in self.headers.items() if k.lower() not in SKIP}
        upstream = response = None
        try:
            for last in (False, True):
                upstream = self.server.bridge.connect(host)
                try:
                    upstream.request(self.command, path, headers=headers)
                    response = upstream.getresponse()
                    break
                except (OSError, http.client.HTTPException) as exc:
                    upstream.close()
                    if last:
                        self.server.bridge.failed(host, exc)
                        self.send_error(502)
                        return
            self._relay(host, response)
        except (OSError, http.client.HTTPException) as exc:
            # Yanitin ortasinda kesildi: istemci eksik boyuttan anlar ve
            # kendisi yeniden dener.
            self.server.bridge.failed(host, exc)
        finally:
            if upstream is not None:
                upstream.close()

    do_HEAD = do_GET

    def _relay(self, host, response):
        body, size = None, response.getheader("Content-Length")
        if host == LISTS and self.command == "GET":
            body = self.server.bridge.rewrite(response.read(MAX_LIST))
            size = len(body)
        self.send_response_only(response.status, response.reason)
        for name, value in response.getheaders():
            if name.lower() not in SKIP:
                self.send_header(name, value)
        if size is not None:
            self.send_header("Content-Length", str(size))
        self.send_header("Connection", "close")
        self.end_headers()
        if body is not None:
            self.wfile.write(body)
        elif self.command == "GET":
            while True:
                chunk = response.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
        self.server.bridge.passed(host, response.status)

    def log_message(self, *args):
        pass


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    # Windows'ta SO_REUSEADDR portu baska bir surecin "calmasina" izin verir.
    allow_reuse_address = False


class UpdateBridge:
    """via: parcalayan TLS dinleyicisinin (ip, port) adresi."""

    def __init__(self, via, log=lambda *a: None, context=None):
        self.via = via
        self.log = log
        self._context = context or _context()
        self._server = _Server(("127.0.0.1", 0), _Handler)
        self._server.bridge = self
        self.origin = "http://127.0.0.1:%d%s" % (self._server.server_port, PREFIX)
        self.endpoint = self.origin + "/"
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        kwargs={"poll_interval": 0.2}, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        if self._thread.is_alive():
            self._server.shutdown()
        self._server.server_close()

    def connect(self, host):
        return _Upstream(host, self.via, self._context)

    @staticmethod
    def route(target):
        """Yerel yol -> (sunucu, yol). Kapsam disiysa None."""
        if not target.startswith(PREFIX + "/"):
            return None
        path = target[len(PREFIX):]
        package = re.match(r"/paket/(%s)(/.*)$" % PACKAGES, path)
        return package.groups() if package else (LISTS, path)

    def rewrite(self, body):
        """Listedeki paket adreslerini de kopruye cevirir.

        Paketlerin SHA-256 ozetleri listede durur ve Discord indirdigini
        bunlarla karsilastirir; onlara dokunmuyoruz.
        """
        return re.sub(rb"https://(%s)/" % PACKAGES.encode(),
                      self.origin.encode() + rb"/paket/\1/", body)

    def passed(self, host, status):
        self.log("  = %s: TLS 1.3 koprusunden gecti (%d)" % (host, status))

    def failed(self, host, exc):
        self.log("  x %s:443 baglanamadi: kopru: %s" % (host, exc))

    def check(self, timeout=20):
        """Guncelleme listesi gercekten alinabiliyor mu? Alinamiyorsa OSError."""
        client = http.client.HTTPConnection(*self._server.server_address,
                                            timeout=timeout)
        try:
            client.request("GET", PREFIX + PROBE)
            response = client.getresponse()
            if response.status != 200:
                raise OSError("sunucu %d yanitini verdi" % response.status)
            if "full" not in json.loads(response.read()):
                raise OSError("beklenmeyen guncelleme listesi")
        except (http.client.HTTPException, ValueError) as exc:
            raise OSError(str(exc)) from exc
        finally:
            client.close()
