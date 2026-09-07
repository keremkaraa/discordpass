"""Yerel SOCKS5 proxy ve baglanti aktarimi.

Discord (Electron/Chromium tabanli) --proxy-server=socks5://... ile
baslatildiginda alan adi cozumlemesini de proxy'ye devreder. Yani buraya
"discord.com" ismi gelir; IP'yi biz DoH ile cozer, ClientHello'yu parcalayarak
yazariz. Discord disindaki her sey hicbir mudahale olmadan duz gecer.
"""

from __future__ import annotations

import os
import socket
import struct
import threading
import time

from . import tlsutil
from .doh import DohResolver

SOCKS_VERSION = 5
CMD_CONNECT = 1
ATYP_IPV4 = 1
ATYP_DOMAIN = 3
ATYP_IPV6 = 4

REP_OK = 0
REP_GENERAL_FAIL = 1
REP_HOST_UNREACHABLE = 4
REP_CMD_NOT_SUPPORTED = 7

BUF = 65536


class PortBusy(OSError):
    """Dinleme portu baska bir surec tarafindan tutuluyor."""


def recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("baglanti beklenmedik sekilde kapandi")
        buf += chunk
    return buf


def write_fragmented(sock, chunks, delay_ms):
    """Parcalari ayri ayri, aralarinda gecikmeyle yazar.

    TCP_NODELAY acik oldugu icin her yazim kendi segmentine cikar; kisa uyku
    cekirdegin parcalari tek segmentte birlestirmesini engeller.
    """
    delay = max(0, delay_ms) / 1000.0
    last = len(chunks) - 1
    for i, chunk in enumerate(chunks):
        sock.sendall(chunk)
        if delay and i != last:
            time.sleep(delay)


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.total = 0
        self.tunneled = 0
        self.plain = 0
        self.failed = 0
        self.active = 0

    def snapshot(self):
        with self.lock:
            return dict(total=self.total, tunneled=self.tunneled,
                        plain=self.plain, failed=self.failed, active=self.active)


class ProxyServer:
    def __init__(self, cfg, log=print):
        self.cfg = cfg
        self.log = log
        self.stats = Stats()
        self.resolver = DohResolver(
            cfg.doh_servers, log=(log if cfg.verbose else (lambda *a: None))
        )
        self._sock = None
        self._stop = threading.Event()

    # ------------------------------------------------------------------ sunucu

    def bind(self):
        """Dinleme portunu acar.

        Ayri bir metod, cunku bunun hatasi kullaniciya ulasmali; serve_forever
        bir is parcaciginda calisirsa oradaki istisna sessizce kaybolur.
        """
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name == "nt":
            # Windows'ta SO_REUSEADDR, halihazirda dinleyen bir soketin
            # portunu "calmaya" izin verir: iki ornek ayni anda 1080'i
            # dinleyebilir ve baglantilarin hangisine gidecegi belirsizlesir.
            # SO_EXCLUSIVEADDRUSE tekil kullanimi zorunlu kilar.
            try:
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except (AttributeError, OSError):
                pass
        else:
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.bind((self.cfg.listen_host, self.cfg.listen_port))
        except OSError as exc:
            srv.close()
            raise PortBusy(
                "%s:%d acilamadi (%s).\n"
                "Muhtemelen baska bir discordpass penceresi zaten calisiyor.\n"
                "Onu kapat, ya da baska bir port kullan:  -p 1081"
                % (self.cfg.listen_host, self.cfg.listen_port, exc)) from exc
        srv.listen(128)
        srv.settimeout(0.5)
        self._sock = srv
        return srv

    def serve_forever(self):
        srv = self._sock or self.bind()
        self.log("SOCKS5 dinleniyor -> %s:%d   strateji: %s"
                 % (self.cfg.listen_host, self.cfg.listen_port, self.cfg.strategy))
        try:
            while not self._stop.is_set():
                try:
                    conn, _addr = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                threading.Thread(target=self._safe_handle, args=(conn,),
                                 daemon=True).start()
        finally:
            try:
                srv.close()
            except OSError:
                pass

    def stop(self):
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass

    # ------------------------------------------------------------ SOCKS5 akisi

    def _safe_handle(self, conn):
        with self.stats.lock:
            self.stats.total += 1
            self.stats.active += 1
        upstream = None
        try:
            upstream = self._handle(conn)
        except Exception as exc:
            if self.cfg.verbose:
                self.log("  ! baglanti hatasi: %s" % exc)
        finally:
            with self.stats.lock:
                self.stats.active -= 1
            for s in (conn, upstream):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass

    def _handle(self, conn):
        conn.settimeout(60)

        # 1) yontem pazarligi
        ver, nmethods = struct.unpack("!BB", recv_exact(conn, 2))
        if ver != SOCKS_VERSION:
            return None
        recv_exact(conn, nmethods)
        conn.sendall(struct.pack("!BB", SOCKS_VERSION, 0))  # kimlik dogrulama yok

        # 2) istek
        ver, cmd, _rsv, atyp = struct.unpack("!BBBB", recv_exact(conn, 4))
        if ver != SOCKS_VERSION:
            return None
        if atyp == ATYP_IPV4:
            host = socket.inet_ntop(socket.AF_INET, recv_exact(conn, 4))
            by_name = False
        elif atyp == ATYP_DOMAIN:
            ln = recv_exact(conn, 1)[0]
            host = recv_exact(conn, ln).decode("ascii", "replace")
            by_name = True
        elif atyp == ATYP_IPV6:
            host = socket.inet_ntop(socket.AF_INET6, recv_exact(conn, 16))
            by_name = False
        else:
            self._reply(conn, REP_CMD_NOT_SUPPORTED)
            return None
        port = struct.unpack("!H", recv_exact(conn, 2))[0]

        if cmd != CMD_CONNECT:
            self._reply(conn, REP_CMD_NOT_SUPPORTED)
            return None

        target = by_name and self.cfg.matches(host)

        # 3) hedefe bagla
        try:
            upstream = self._connect(host, port, use_doh=target)
        except Exception as exc:
            with self.stats.lock:
                self.stats.failed += 1
            self.log("  x %s:%d baglanamadi: %s" % (host, port, exc))
            self._reply(conn, REP_HOST_UNREACHABLE)
            return None

        self._reply(conn, REP_OK)

        with self.stats.lock:
            if target:
                self.stats.tunneled += 1
            else:
                self.stats.plain += 1
        if self.cfg.verbose or target:
            self.log("  %s %s:%d" % ("~" if target else ".", host, port))

        # 4) ilk istemci yazimini yakala; ClientHello ise parcala
        if target:
            self._send_first_write(conn, upstream, host, port)

        self._pump(conn, upstream)
        return upstream

    def _connect(self, host, port, use_doh):
        addrs = self.resolver.resolve_shuffled(host) if use_doh else [host]
        last = None
        for addr in addrs:
            try:
                if use_doh:
                    family = socket.AF_INET6 if ":" in addr else socket.AF_INET
                    s = socket.socket(family, socket.SOCK_STREAM)
                    s.settimeout(self.cfg.connect_timeout)
                    s.connect((addr, port))
                else:
                    # Discord disi trafik: sistem cozumleyicisi, mudahale yok
                    s = socket.create_connection((addr, port), self.cfg.connect_timeout)
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                s.settimeout(60)
                return s
            except OSError as exc:
                last = exc
        raise last or OSError("adres bulunamadi")

    def _send_first_write(self, conn, upstream, host, port):
        """Istemcinin ilk paketini okuyup parcalanmis halde iletir."""
        try:
            conn.settimeout(15)
            first = conn.recv(BUF)
        except socket.timeout:
            return
        finally:
            conn.settimeout(60)
        if not first:
            raise ConnectionError("istemci veri gondermeden kapandi")

        if port == 80:
            chunks = tlsutil.split_http_host(first)
        elif first[:1] == b"\x16":
            chunks = tlsutil.build_chunks(first, self.cfg.strategy)
        else:
            chunks = [first]

        if self.cfg.verbose and len(chunks) > 1:
            self.log("    %s -> %d parca %s"
                     % (host, len(chunks), [len(c) for c in chunks][:8]))
        write_fragmented(upstream, chunks, self.cfg.frag_delay_ms)

    def _pump(self, a, b):
        """Iki soket arasinda cift yonlu bayt aktarimi."""
        done = threading.Event()

        def copy(src, dst):
            try:
                while not done.is_set():
                    data = src.recv(BUF)
                    if not data:
                        break
                    dst.sendall(data)
            except OSError:
                pass
            finally:
                done.set()
                for s in (src, dst):
                    try:
                        s.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

        t = threading.Thread(target=copy, args=(b, a), daemon=True)
        t.start()
        copy(a, b)
        t.join(timeout=5)

    def _reply(self, conn, code, bind_addr="0.0.0.0", bind_port=0):
        try:
            conn.sendall(
                struct.pack("!BBBB", SOCKS_VERSION, code, 0, ATYP_IPV4)
                + socket.inet_aton(bind_addr)
                + struct.pack("!H", bind_port)
            )
        except OSError:
            pass
