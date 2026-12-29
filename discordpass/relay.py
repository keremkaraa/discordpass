"""Baglanti aktariminin ortak parcalari.

SOCKS5 sunucusu (proxy.py) ile saydam dinleyici (sniproxy.py) istemciyi farkli
yollardan karsilar, ama sonrasi aynidir: gercek adresi DoH ile bul, ilk paketi
parcalayarak gonder, sonra baytlari iki yone aktar. O ortak kisim burada.
"""

from __future__ import annotations

import select
import socket
import struct
import threading
import time

from . import tlsutil
from .config import STRATEGY_ORDER

BUF = 65536
CHUNK = 16384           # hizi ayarlanan aktarimda bir seferde okunan
HELLO_WAIT = 120        # istemcinin ilk paketi icin (Chromium onden baglanir)
REPLY_WAIT = 5.0        # sunucunun ilk cevabi icin; asilirsa yontem degistirilir
HANDSHAKE_WAIT = 8      # ilk cevaptan sonra el sikismasinin tamamlanmasi icin
IDLE_LIMIT = 600        # IKI yon birden bu kadar sessizse baglanti birakilir
HALF_CLOSED_LIMIT = 60  # bir taraf kapattiktan sonra digerine taninan sure
MAX_ATTEMPTS = 4        # bir baglantida denenecek en fazla yontem
POLL = 2                # sessizlik denetiminin araligi

WAITING, SETTLED, BROKEN = "bekliyor", "tamam", "kesildi"   # el sikismasi
ALERT = bytes([tlsutil.REC_ALERT])


class PortBusy(OSError):
    """Dinleme portu baska bir surec tarafindan tutuluyor."""


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.total = 0
        self.tunneled = 0
        self.plain = 0
        self.failed = 0
        self.active = 0
        self.reached = {}       # alan adi -> basarili baglanti sayisi

    def opened(self):
        with self.lock:
            self.total += 1
            self.active += 1

    def closed(self):
        with self.lock:
            self.active -= 1

    def succeeded(self, host, tunneled=True):
        with self.lock:
            if tunneled:
                self.tunneled += 1
                self.reached[host] = self.reached.get(host, 0) + 1
            else:
                self.plain += 1

    def errored(self):
        with self.lock:
            self.failed += 1

    def snapshot(self):
        with self.lock:
            return dict(total=self.total, tunneled=self.tunneled,
                        plain=self.plain, failed=self.failed,
                        active=self.active, reached=dict(self.reached))


def exclusive_socket():
    """Portu paylasmayan bir dinleme soketi.

    Windows'ta SO_REUSEADDR, halihazirda dinleyen bir soketin portunu
    "calmaya" izin verir: iki ornek ayni anda ayni portu dinleyebilir ve
    baglantilarin hangisine gidecegi belirsizlesir. SO_EXCLUSIVEADDRUSE tekil
    kullanimi zorunlu kilar. Diger sistemlerde REUSEADDR yalnizca TIME_WAIT'i
    atlatir, zararsizdir.
    """
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        try:
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        except OSError:
            pass
    else:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    return srv


def recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("baglanti beklenmedik sekilde kapandi")
        buf += chunk
    return buf


def read_first_flight(sock, port):
    """Istemcinin ilk mesajini EKSIKSIZ okur.

    Guncel Chromium'un ClientHello'su (post-quantum anahtar yuzunden) 1,8 KB
    dolayinda ve tek recv() ile gelmesi garanti degil. Yarim bir record'u
    bolmek uzunluk alanlarini bozar ve el sikismasi coker; bu yuzden record'un
    tamamini bekliyoruz.
    """
    if port == 80:
        buf = b""
        while b"\r\n\r\n" not in buf and len(buf) < BUF:
            chunk = sock.recv(BUF)
            if not chunk:
                break
            buf += chunk
        return buf

    head = recv_exact(sock, 5)
    length = struct.unpack(">H", head[3:5])[0]
    if head[0] != tlsutil.REC_HANDSHAKE or not 0 < length <= 16384:
        return head
    return head + recv_exact(sock, length)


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


def close_quietly(*socks):
    for s in socks:
        if s is not None:
            try:
                s.close()
            except OSError:
                pass


class Dialer:
    """Discord sunucusuna baglanir; engellenirse sessizce baska yontem dener.

    Denetim cihazi baglantiyi, sunucudan tek bayt gelmeden keser. O ana kadar
    istemciye de hicbir sey iletilmemis oldugundan, elimizdeki ClientHello'yu
    yeni bir baglantida farkli bolerek tekrar yollayabiliriz - istemci bunu
    fark etmez. Ise yarayan yontem alan adi basina hatirlanir.
    """

    def __init__(self, cfg, resolver, log=lambda *a: None):
        self.cfg = cfg
        self.resolver = resolver
        self.log = log
        self._learned = {}

    def connect(self, host, port):
        """DoH ile cozup TCP baglantisi kurar."""
        last = None
        for addr in self.resolver.resolve_shuffled(host):
            family = socket.AF_INET6 if ":" in addr else socket.AF_INET
            s = socket.socket(family, socket.SOCK_STREAM)
            try:
                s.settimeout(self.cfg.connect_timeout)
                s.connect((addr, port))
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                return s
            except OSError as exc:
                close_quietly(s)
                last = exc
        raise last or OSError("adres bulunamadi")

    def _strategies(self, host):
        first = self._learned.get(host, self.cfg.strategy)
        rest = [s for s in STRATEGY_ORDER if s != first]
        return ([first] + rest)[:MAX_ATTEMPTS]

    def open(self, host, port, first):
        """(soket, sunucunun_ilk_cevabi, yontem) dondurur."""
        if port == 80 or first[:1] != b"\x16":
            s = self.connect(host, port)
            chunks = tlsutil.split_http_host(first) if port == 80 else [first]
            write_fragmented(s, chunks, self.cfg.frag_delay_ms)
            return s, b"", None

        reason = None
        for strategy in self._strategies(host):
            s = self.connect(host, port)
            try:
                write_fragmented(s, tlsutil.build_chunks(first, strategy),
                                 self.cfg.frag_delay_ms)
                s.settimeout(REPLY_WAIT)
                reply = s.recv(BUF)
                if not reply:
                    raise ConnectionError("sunucu cevap vermeden kapatti")
                if reply[0] == tlsutil.REC_ALERT:
                    raise ConnectionError("sunucu bolunmus istegi reddetti")
                if reply[0] != tlsutil.REC_HANDSHAKE:
                    raise ConnectionError("yanit Discord'dan gelmiyor")
            except OSError as exc:
                close_quietly(s)
                reason = exc
                if self.cfg.verbose:
                    self.log("    %s: %s tutmadi (%s)" % (host, strategy, exc))
                continue
            if strategy != self._learned.get(host, self.cfg.strategy):
                self.log("  * %s icin yontem degisti: %s" % (host, strategy))
                self._learned[host] = strategy
            return s, reply, strategy
        raise reason or OSError("baglanti kurulamadi")


    def distrust(self, host, strategy):
        """Ilk cevap geldi ama gerisi gelmedi: sonraki denemede siradaki yontem.

        Istemciye bayt iletildigi icin ayni baglantida yeniden deneyemeyiz.
        Es zamanli baglantilar da ayni anda dusebilir; yalnizca ilki degistirir.
        """
        current = self._learned.get(host, self.cfg.strategy)
        if strategy != current:
            return
        order = STRATEGY_ORDER[:MAX_ATTEMPTS]
        at = order.index(current) + 1 if current in order else 0
        self._learned[host] = order[at % len(order)]


def pump(a, b, ready=None, pacer=None):
    """Iki soket arasinda cift yonlu bayt aktarimi.

    Sure siniri tek yone degil baglantinin butununa uygulanir. Buyuk bir dosya
    inerken istemci dakikalarca tek bayt gondermeyebilir; yalnizca "bu yonden
    veri gelmedi" diye kesmek uzun indirmeleri (Discord'un guncellemesi dahil)
    yarida birakir.

    ready verilirse istemcinin (a) ikinci mesajinda cagrilir. Istemci o mesaji
    ancak sunucunun yanitini eksiksiz alip dogruladiktan sonra gonderir; yani
    baglantinin gercekten kuruldugunun kaniti odur. Denetim cihazi yaniti
    yarida dondurursa mesaj hic gelmez ve HANDSHAKE_WAIT sonra birakilir.
    El sikismasi sunucu tarafinda kesildiyse ya da donduysa False doner.

    pacer verilirse buyuk aktarimlarin hizini o belirler (pacer.py).
    """
    began = time.monotonic()
    seen = [began]
    limit = [IDLE_LIMIT]
    state = [WAITING if ready else SETTLED]
    over = threading.Event()

    def kill():
        over.set()      # Windows'ta select, burada kapatilan soket icin uyanmaz
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def copy(src, dst):
        passed = pacer.flow(b, up=src is a) if pacer else None
        try:
            while True:
                if not select.select([src], [], [], POLL)[0]:
                    if over.is_set():
                        break
                    if (state[0] is WAITING
                            and time.monotonic() - began > HANDSHAKE_WAIT):
                        state[0] = BROKEN
                        break
                    if time.monotonic() - seen[0] > limit[0]:
                        break
                    continue
                data = src.recv(CHUNK if passed else BUF)
                if state[0] is WAITING:
                    if src is b:
                        state[0] = WAITING if data else BROKEN
                    elif data[:1] == ALERT:     # yaniti gecersiz buldu
                        state[0] = BROKEN
                    else:
                        state[0] = SETTLED      # bossa istemci vazgecti
                        if data:
                            ready()
                if not data:
                    # Yalnizca bu yon bitti; karsi yonde veri surebilir.
                    limit[0] = HALF_CLOSED_LIMIT
                    dst.shutdown(socket.SHUT_WR)
                    return
                seen[0] = time.monotonic()
                dst.sendall(data)
                if passed:
                    passed(len(data))
                seen[0] = time.monotonic()
        except (OSError, ValueError):
            if src is b and state[0] is WAITING:
                state[0] = BROKEN
        kill()

    for s in (a, b):
        s.settimeout(None)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except OSError:
            pass
    t = threading.Thread(target=copy, args=(b, a), daemon=True)
    t.start()
    copy(a, b)
    t.join()
    return state[0] is not BROKEN


class Listener:
    """Baglanti kabul eden sunucularin ortak iskeleti."""

    def __init__(self, cfg, resolver, stats=None, log=print, pacer=None):
        self.cfg = cfg
        self.log = log
        self.stats = stats or Stats()
        self.pacer = pacer
        self.dialer = Dialer(cfg, resolver, log=log)
        self.address = None         # bind() sonrasi (ip, port)
        self._sock = None
        self._stop = threading.Event()

    def _bind(self, host, port, hint):
        srv = exclusive_socket()
        try:
            srv.bind((host, port))
            srv.listen(128)
        except OSError as exc:
            srv.close()
            raise PortBusy("%s:%d acilamadi (%s).\n%s"
                           % (host, port, exc, hint)) from exc
        srv.settimeout(0.5)
        self._sock = srv
        self.address = srv.getsockname()
        return srv

    def start(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def serve_forever(self):
        srv = self._sock or self.bind()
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
            close_quietly(srv)

    def stop(self):
        self._stop.set()
        close_quietly(self._sock)

    def _safe_handle(self, conn):
        self.stats.opened()
        try:
            self._handle(conn)
        except Exception as exc:
            if self.cfg.verbose:
                self.log("  ! baglanti hatasi: %s" % exc)
        finally:
            self.stats.closed()
            close_quietly(conn)

    def _tunnel(self, conn, host, port, first):
        """Discord trafigi: DoH + parcalama + gerekirse yontem degistirme."""
        try:
            upstream, reply, strategy = self.dialer.open(host, port, first)
        except Exception as exc:
            self.stats.errored()
            self.log("  x %s:%d baglanamadi: %s" % (host, port, exc))
            return
        try:
            if reply:
                conn.sendall(reply)

            def ready():
                self.stats.succeeded(host)
                self.log("  ~ %s:%d" % (host, port))
            if strategy is None:        # TLS degil, beklenecek el sikismasi yok
                ready()
            if not pump(conn, upstream, ready if strategy else None,
                        self.pacer):
                self.stats.errored()
                self.log("  ! %s:%d yaniti yarida kesildi" % (host, port))
                self.dialer.distrust(host, strategy)
        finally:
            close_quietly(upstream)

    def bind(self):
        raise NotImplementedError

    def _handle(self, conn):
        raise NotImplementedError
