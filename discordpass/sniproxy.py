"""Saydam SNI yonlendiricisi (443 ve 80).

hosts dosyasi Discord alan adlarini 127.0.0.1'e yonlendirdiginde baglantilar
buraya duser. Uygulama tarafinda hicbir ayar gerekmez; bu yuzden Chromium'un
disinda kalan katmanlar da (Discord'un modul indirmesini yapan Node.js kodu,
native istekler) yakalanir. Masaustu Discord'un guncelleme ekraninda takilip
kalmasinin sebebi tam olarak buydu.

TLS burada SONLANDIRILMAZ. Biz yalnizca ClientHello'yu okuyup SNI'yi
ogreniyor, gercek sunucuya baglanip baytlari parcalayarak aktariyoruz.
Sifreleme ucu uca istemci ile Discord arasinda kalir, sertifika dogrulamasi
gercek sunucuya karsi yapilir - araya girmiyoruz.
"""

from __future__ import annotations

import socket
import struct
import threading

from . import tlsutil
from .proxy import BUF, PortBusy, Stats, recv_exact, write_fragmented


class SniProxy:
    """Tek bir port (443 ya da 80) icin saydam yonlendirici."""

    def __init__(self, cfg, resolver, port=443, stats=None, log=print):
        self.cfg = cfg
        self.resolver = resolver
        self.port = port
        self.log = log
        self.stats = stats or Stats()
        self._sock = None
        self._stop = threading.Event()

    def bind(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        try:
            srv.bind(("127.0.0.1", self.port))
        except OSError as exc:
            srv.close()
            raise PortBusy(
                "127.0.0.1:%d acilamadi (%s).\n"
                "Bu portu baska bir program kullaniyor olabilir."
                % (self.port, exc)) from exc
        srv.listen(128)
        srv.settimeout(0.5)
        self._sock = srv
        return srv

    def serve_forever(self):
        srv = self._sock or self.bind()
        self.log("Saydam dinleyici -> 127.0.0.1:%d" % self.port)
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

    # ------------------------------------------------------------------ akis

    def _safe_handle(self, conn):
        with self.stats.lock:
            self.stats.total += 1
            self.stats.active += 1
        upstream = None
        try:
            upstream = self._handle(conn)
        except Exception as exc:
            if self.cfg.verbose:
                self.log("  ! %s" % exc)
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
        conn.settimeout(30)
        if self.port == 80:
            first, host = self._read_http(conn)
        else:
            first, host = self._read_client_hello(conn)
        if not host:
            return None

        if not self.cfg.matches(host):
            # hosts dosyasina yalnizca Discord alan adlarini yaziyoruz;
            # buraya baska bir sey duserse aktarmayi reddediyoruz.
            self.log("  x %s kapsam disi, reddedildi" % host)
            return None

        try:
            upstream = self._connect(host)
        except Exception as exc:
            with self.stats.lock:
                self.stats.failed += 1
            self.log("  x %s baglanamadi: %s" % (host, exc))
            return None

        with self.stats.lock:
            self.stats.tunneled += 1
        self.log("  ~ %s:%d" % (host, self.port))

        if self.port == 80:
            chunks = tlsutil.split_http_host(first)
        else:
            chunks = tlsutil.build_chunks(first, self.cfg.strategy)
        if self.cfg.verbose and len(chunks) > 1:
            self.log("    %d parca %s" % (len(chunks), [len(c) for c in chunks][:8]))
        write_fragmented(upstream, chunks, self.cfg.frag_delay_ms)

        self._pump(conn, upstream)
        return upstream

    def _read_client_hello(self, conn):
        """Tam TLS record'unu okur ve SNI'yi cikarir."""
        head = recv_exact(conn, 5)
        if head[0] != 0x16:
            return head, None
        length = struct.unpack(">H", head[3:5])[0]
        if not 0 < length <= 16384:
            return head, None
        body = recv_exact(conn, length)
        hello = head + body
        sni = tlsutil.find_sni(hello)
        if not sni:
            return hello, None
        off, ln = sni
        return hello, hello[off:off + ln].decode("ascii", "replace")

    def _read_http(self, conn):
        """Duz HTTP isteginin basliklarini okur ve Host degerini cikarir."""
        buf = b""
        while b"\r\n\r\n" not in buf and len(buf) < 65536:
            chunk = conn.recv(BUF)
            if not chunk:
                break
            buf += chunk
        lower = buf.lower()
        idx = lower.find(b"\r\nhost:")
        if idx < 0:
            return buf, None
        start = idx + len(b"\r\nhost:")
        end = lower.find(b"\r\n", start)
        host = buf[start:end].strip().decode("ascii", "replace")
        return buf, host.rsplit(":", 1)[0] if host.count(":") == 1 else host

    def _connect(self, host):
        addrs = self.resolver.resolve_shuffled(host)
        last = None
        for addr in addrs:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(self.cfg.connect_timeout)
                s.connect((addr, self.port))
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                s.settimeout(60)
                return s
            except OSError as exc:
                last = exc
        raise last or OSError("adres bulunamadi")

    def _pump(self, a, b):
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
