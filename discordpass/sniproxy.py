"""Saydam SNI yonlendiricisi (443 ve 80).

hosts dosyasi Discord alan adlarini yerel makineye yonlendirdiginde baglantilar
buraya duser. Uygulama tarafinda hicbir ayar gerekmez; bu yuzden Chromium'un
disinda kalan katmanlar da (Discord'un kendi guncelleyicisi, modul indirmesi,
native istekler) yakalanir. Guncelleyici 1.0.9273'ten beri ne --proxy-server
bayragina ne de HTTP_PROXY degiskenlerine bakiyor; onu yonlendirmenin yolu bu.

TLS burada SONLANDIRILMAZ. Biz yalnizca ClientHello'yu okuyup SNI'yi
ogreniyor, gercek sunucuya baglanip baytlari parcalayarak aktariyoruz.
Sifreleme ucu uca istemci ile Discord arasinda kalir, sertifika dogrulamasi
gercek sunucuya karsi yapilir - araya girmiyoruz.
"""

from __future__ import annotations

from . import tlsutil
from .relay import HELLO_WAIT, Listener, PortBusy, read_first_flight

# 127.0.0.1:443 baska bir programda (IIS, VMware, yerel gelistirme sunucusu)
# olabilir. 127.0.0.0/8'in tamami yerel makinedir; digerine geceriz.
LOOPBACKS = ("127.0.0.1", "127.13.37.1", "127.13.37.2")


class SniProxy(Listener):
    """Tek bir port (443 ya da 80) icin saydam yonlendirici."""

    def __init__(self, cfg, resolver, port=443, host="127.0.0.1",
                 stats=None, log=print, pacer=None):
        super().__init__(cfg, resolver, stats=stats, log=log, pacer=pacer)
        self.host = host
        self.port = port

    def bind(self):
        return self._bind(self.host, self.port,
                          "Bu portu baska bir program kullaniyor olabilir.")

    @classmethod
    def bind_any(cls, cfg, resolver, port=443, **kw):
        """Bos bir yerel adres bulup dinlemeye baslar."""
        for host in LOOPBACKS:
            srv = cls(cfg, resolver, port=port, host=host, **kw)
            try:
                srv.bind()
                return srv
            except PortBusy as exc:
                busy = exc
        raise busy

    def _handle(self, conn):
        conn.settimeout(HELLO_WAIT)
        first = read_first_flight(conn, self.port)
        host = (self._http_host(first) if self.port == 80
                else self._sni_host(first))
        if not host:
            return
        if not self.cfg.matches(host):
            # hosts dosyasina yalnizca Discord alan adlarini yaziyoruz;
            # buraya baska bir sey duserse aktarmayi reddediyoruz.
            self.log("  x %s kapsam disi, reddedildi" % host)
            return
        self._tunnel(conn, host, self.port, first)

    @staticmethod
    def _sni_host(hello):
        sni = tlsutil.find_sni(hello)
        if not sni:
            return None
        off, ln = sni
        return hello[off:off + ln].decode("ascii", "replace")

    @staticmethod
    def _http_host(request):
        idx = request.lower().find(b"\r\nhost:")
        if idx < 0:
            return None
        start = idx + len(b"\r\nhost:")
        end = request.find(b"\r\n", start)
        host = request[start:end].strip().decode("ascii", "replace")
        return host.rsplit(":", 1)[0] if host.count(":") == 1 else host
