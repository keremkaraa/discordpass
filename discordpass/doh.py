"""DNS-over-HTTPS cozucu.

ISP'nin DNS cevaplarini degistirmesini (zehirleme) devre disi birakir.
DoH sunucusuna dogrudan IP ile baglaniriz; Python IP adresleri icin SNI
uzantisi gondermedigi icin DPI hangi alan adini sordugumuzu goremez.
Sertifika, sertifikadaki IP-SAN alanina karsi yine dogrulanir.
"""

from __future__ import annotations

import http.client
import random
import socket
import ssl
import struct
import threading
import time

TYPE_A = 1
TYPE_AAAA = 28
TYPE_CNAME = 5


class DohError(Exception):
    pass


def _encode_name(name: str) -> bytes:
    out = bytearray()
    for label in name.rstrip(".").split("."):
        raw = label.encode("idna") if any(ord(c) > 127 for c in label) else label.encode("ascii")
        if not 0 < len(raw) < 64:
            raise DohError("gecersiz alan adi etiketi: %r" % label)
        out.append(len(raw))
        out += raw
    out.append(0)
    return bytes(out)


def _build_query(name: str, qtype: int) -> bytes:
    # DoH'ta transaction id 0 olmali (RFC 8484) -> onbellekleme kolaylasir.
    header = struct.pack(">HHHHHH", 0, 0x0100, 1, 0, 0, 0)
    return header + _encode_name(name) + struct.pack(">HH", qtype, 1)


def _read_name(buf: bytes, off: int) -> tuple:
    """Isim sikistirmasini (pointer) cozerek ismi ve bir sonraki offseti dondurur."""
    parts = []
    jumped = False
    after = off
    hops = 0
    while True:
        if off >= len(buf):
            raise DohError("bozuk DNS cevabi")
        length = buf[off]
        if length & 0xC0 == 0xC0:
            if off + 2 > len(buf):
                raise DohError("bozuk DNS isaretcisi")
            ptr = struct.unpack(">H", buf[off:off + 2])[0] & 0x3FFF
            if not jumped:
                after = off + 2
            off = ptr
            jumped = True
            hops += 1
            if hops > 32:
                raise DohError("DNS isaretci dongusu")
            continue
        off += 1
        if length == 0:
            break
        parts.append(buf[off:off + length])
        off += length
    if not jumped:
        after = off
    return b".".join(parts).decode("ascii", "replace"), after


def _parse_response(buf: bytes, qtype: int) -> tuple:
    """(adresler, en_kisa_ttl) dondurur."""
    if len(buf) < 12:
        raise DohError("cok kisa DNS cevabi")
    _, flags, qd, an, _, _ = struct.unpack(">HHHHHH", buf[:12])
    rcode = flags & 0x000F
    if rcode != 0:
        raise DohError("DNS hata kodu %d" % rcode)
    off = 12
    for _ in range(qd):
        _, off = _read_name(buf, off)
        off += 4
    addrs = []
    ttl_min = 300
    for _ in range(an):
        _, off = _read_name(buf, off)
        if off + 10 > len(buf):
            break
        rtype, _rclass, ttl, rdlen = struct.unpack(">HHIH", buf[off:off + 10])
        off += 10
        rdata = buf[off:off + rdlen]
        off += rdlen
        if rtype == qtype:
            if rtype == TYPE_A and rdlen == 4:
                addrs.append(socket.inet_ntop(socket.AF_INET, rdata))
            elif rtype == TYPE_AAAA and rdlen == 16:
                addrs.append(socket.inet_ntop(socket.AF_INET6, rdata))
            if ttl:
                ttl_min = min(ttl_min, ttl)
    return addrs, max(30, min(ttl_min, 3600))


class DohResolver:
    def __init__(self, servers, timeout: float = 6.0, log=None):
        self._servers = list(servers)
        self._timeout = timeout
        self._log = log or (lambda *a: None)
        self._cache = {}
        self._lock = threading.Lock()
        self._ctx = ssl.create_default_context()
        self._ctx.check_hostname = True
        self._ctx.verify_mode = ssl.CERT_REQUIRED

    def _query_one(self, server: str, name: str, qtype: int) -> tuple:
        body = _build_query(name, qtype)
        conn = http.client.HTTPSConnection(
            server, 443, timeout=self._timeout, context=self._ctx
        )
        try:
            conn.request(
                "POST",
                "/dns-query",
                body=body,
                headers={
                    "Content-Type": "application/dns-message",
                    "Accept": "application/dns-message",
                    "Content-Length": str(len(body)),
                },
            )
            resp = conn.getresponse()
            data = resp.read()
            if resp.status != 200:
                raise DohError("DoH HTTP %d" % resp.status)
            return _parse_response(data, qtype)
        finally:
            conn.close()

    def resolve(self, name: str, want_ipv6: bool = False) -> list:
        """Alan adini IP listesine cozer. Once onbellege bakar."""
        qtype = TYPE_AAAA if want_ipv6 else TYPE_A
        key = (name.lower(), qtype)
        now = time.time()
        with self._lock:
            hit = self._cache.get(key)
            if hit and hit[1] > now:
                return list(hit[0])

        last_err = None
        for server in self._servers:
            try:
                addrs, ttl = self._query_one(server, name, qtype)
                if addrs:
                    with self._lock:
                        self._cache[key] = (addrs, now + ttl)
                        # Calisani basa al: yanit vermeyen bir sunucu her yeni
                        # ad icin yeniden zaman asimina ugratmasin.
                        self._servers = sorted(self._servers,
                                               key=lambda s: s != server)
                    self._log("DoH %s -> %s (%s)" % (name, ", ".join(addrs), server))
                    return list(addrs)
                last_err = DohError("bos cevap")
            except Exception as exc:  # aglar guvenilmez; sirayla yedeklere gec
                last_err = exc
                self._log("DoH %s basarisiz (%s): %s" % (server, name, exc))
        if hit:
            return list(hit[0])     # suresi gecmis adres, hic adres olmamasindan iyi
        raise DohError("hicbir DoH sunucusu %s icin cevap veremedi: %s" % (name, last_err))

    def resolve_shuffled(self, name: str) -> list:
        addrs = self.resolve(name)
        random.shuffle(addrs)
        return addrs


def check_server(server: str, timeout: float = 5.0) -> tuple:
    """Bir DoH sunucusu bu makineden kullanilabilir mi?

    (calisiyor_mu, aciklama, gecen_sure) dondurur. Iki tipik hata:
      - HTTP 505: sunucu HTTP/2 zorunlu tutuyor, http.client konusamaz
      - sertifika hatasi: IP-SAN yok ya da zincir yerel olarak dogrulanamiyor
    """
    ctx = ssl.create_default_context()
    started = time.time()
    try:
        body = _build_query("discord.com", TYPE_A)
        conn = http.client.HTTPSConnection(server, 443, timeout=timeout, context=ctx)
        try:
            conn.request("POST", "/dns-query", body=body, headers={
                "Content-Type": "application/dns-message",
                "Accept": "application/dns-message",
                "Content-Length": str(len(body)),
            })
            resp = conn.getresponse()
            data = resp.read()
            if resp.status == 505:
                return False, "HTTP/2 zorunlu tutuyor (505)", time.time() - started
            if resp.status != 200:
                return False, "HTTP %d %s" % (resp.status, resp.reason), time.time() - started
            addrs, _ttl = _parse_response(data, TYPE_A)
            if not addrs:
                return False, "bos cevap", time.time() - started
            return True, "%d adres" % len(addrs), time.time() - started
        finally:
            conn.close()
    except ssl.SSLCertVerificationError as exc:
        return False, "sertifika: %s" % exc.verify_message, time.time() - started
    except Exception as exc:
        return False, "%s: %s" % (type(exc).__name__, exc), time.time() - started
