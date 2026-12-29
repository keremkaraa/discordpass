"""Yerel SOCKS5 proxy.

Discord (Electron/Chromium tabanli) --proxy-server=socks5://... ile
baslatildiginda alan adi cozumlemesini de proxy'ye devreder. Yani buraya
"discord.com" ismi gelir; IP'yi biz DoH ile cozer, ClientHello'yu parcalayarak
yazariz. Discord disindaki her sey hicbir mudahale olmadan duz gecer.
"""

from __future__ import annotations

import socket
import struct

from .doh import DohResolver
from .relay import (HELLO_WAIT, Listener, PortBusy, close_quietly, pump,
                    read_first_flight, recv_exact)

SOCKS_VERSION = 5
CMD_CONNECT = 1
ATYP_IPV4 = 1
ATYP_DOMAIN = 3
ATYP_IPV6 = 4

REP_OK = 0
REP_HOST_UNREACHABLE = 4
REP_CMD_NOT_SUPPORTED = 7


class ProxyServer(Listener):
    def __init__(self, cfg, log=print, resolver=None, stats=None, pacer=None):
        if resolver is None:
            resolver = DohResolver(
                cfg.doh_servers, log=(log if cfg.verbose else (lambda *a: None)))
        super().__init__(cfg, resolver, stats=stats, log=log, pacer=pacer)

    def bind(self, tries=1):
        """Dinleme portunu acar.

        Ayri bir metod, cunku bunun hatasi kullaniciya ulasmali; serve_forever
        bir is parcaciginda calisirsa oradaki istisna sessizce kaybolur.

        tries > 1 ise port doluysa sonraki portlar da denenir. 1080 yaygin bir
        port: ByeDPI ve benzeri araclar da onu kullanir.
        """
        host, first = self.cfg.listen_host, self.cfg.listen_port
        for port in range(first, first + tries):
            try:
                return self._bind(
                    host, port,
                    "Muhtemelen baska bir discordpass penceresi zaten calisiyor.\n"
                    "Onu kapat, ya da baska bir port kullan:  -p %d" % (port + 1))
            except PortBusy as exc:
                busy = exc
        raise busy

    def _handle(self, conn):
        conn.settimeout(60)

        # 1) yontem pazarligi
        ver, nmethods = struct.unpack("!BB", recv_exact(conn, 2))
        if ver != SOCKS_VERSION:
            return
        recv_exact(conn, nmethods)
        conn.sendall(struct.pack("!BB", SOCKS_VERSION, 0))  # kimlik dogrulama yok

        # 2) istek
        ver, cmd, _rsv, atyp = struct.unpack("!BBBB", recv_exact(conn, 4))
        if ver != SOCKS_VERSION:
            return
        if atyp == ATYP_IPV4:
            host = socket.inet_ntop(socket.AF_INET, recv_exact(conn, 4))
        elif atyp == ATYP_DOMAIN:
            host = recv_exact(conn, recv_exact(conn, 1)[0]).decode("ascii", "replace")
        elif atyp == ATYP_IPV6:
            host = socket.inet_ntop(socket.AF_INET6, recv_exact(conn, 16))
        else:
            self._reply(conn, REP_CMD_NOT_SUPPORTED)
            return
        port = struct.unpack("!H", recv_exact(conn, 2))[0]

        if cmd != CMD_CONNECT:
            self._reply(conn, REP_CMD_NOT_SUPPORTED)
            return

        if atyp == ATYP_DOMAIN and self.cfg.matches(host):
            # Once "tamam" deyip ClientHello'yu aliyoruz: sunucuya baglanmak
            # icin nasil bolunecegini (ve bolunmus halinin gecip gecmedigini)
            # bilmemiz gerekiyor.
            self._reply(conn, REP_OK)
            conn.settimeout(HELLO_WAIT)
            self._tunnel(conn, host, port, read_first_flight(conn, port))
        else:
            self._passthrough(conn, host, port)

    def _passthrough(self, conn, host, port):
        """Discord disi trafik: sistem cozumleyicisi, mudahale yok."""
        try:
            upstream = socket.create_connection((host, port), self.cfg.connect_timeout)
        except OSError as exc:
            self.stats.errored()
            self.log("  x %s:%d baglanamadi: %s" % (host, port, exc))
            self._reply(conn, REP_HOST_UNREACHABLE)
            return
        try:
            upstream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self._reply(conn, REP_OK)
            self.stats.succeeded(host, tunneled=False)
            if self.cfg.verbose:
                self.log("  . %s:%d" % (host, port))
            pump(conn, upstream, pacer=self.pacer)
        finally:
            close_quietly(upstream)

    def _reply(self, conn, code):
        try:
            conn.sendall(struct.pack("!BBBB4sH", SOCKS_VERSION, code, 0,
                                     ATYP_IPV4, b"\0\0\0\0", 0))
        except OSError:
            pass
