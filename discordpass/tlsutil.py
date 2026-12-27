"""TLS ClientHello ayristirma ve parcalama stratejileri.

DPI kutusu, TLS ClientHello icindeki SNI uzantisinda duz metin olarak duran
"discord.com" ifadesini gorup baglantiyi RST ile kesiyor. Burada yaptigimiz sey
o ifadeyi tek bir TCP segmentinde / tek bir TLS record'unda birakmamak.
Sunucu tarafi bunlari sorunsuz birlestirir, arada duran DPI genellikle birlestirmez.

Ham soket veya cekirdek suruculuguna gerek yoktur: baglantiyi zaten biz
kurdugumuz icin baytlari nasil yazacagimiza kendimiz karar veriyoruz.
"""

from __future__ import annotations

REC_ALERT = 0x15
REC_HANDSHAKE = 0x16
HS_CLIENT_HELLO = 0x01
EXT_SERVER_NAME = 0x0000


def find_sni(data: bytes):
    """Tam bir ClientHello record'unda SNI konumunu bulur.

    Donen deger: (mutlak_offset, uzunluk) veya bulunamazsa None.
    Offset, `data` icindeki mutlak bayt konumudur.
    """
    if len(data) < 6 or data[0] != REC_HANDSHAKE:
        return None
    rec_len = int.from_bytes(data[3:5], "big")
    body = data[5:5 + rec_len]
    if len(body) < 4 or body[0] != HS_CLIENT_HELLO:
        return None

    hs_len = int.from_bytes(body[1:4], "big")
    if hs_len + 4 > len(body):
        return None  # ClientHello tek record'a sigmamis, dokunmuyoruz

    p = 4 + 2 + 32  # msg basligi + legacy_version + random
    try:
        p += 1 + body[p]                                        # session_id
        p += 2 + int.from_bytes(body[p:p + 2], "big")           # cipher_suites
        p += 1 + body[p]                                        # compression_methods
        if p + 2 > len(body):
            return None
        ext_total = int.from_bytes(body[p:p + 2], "big")
        p += 2
        end = min(p + ext_total, len(body))
        while p + 4 <= end:
            etype = int.from_bytes(body[p:p + 2], "big")
            elen = int.from_bytes(body[p + 2:p + 4], "big")
            p += 4
            if etype == EXT_SERVER_NAME and elen >= 5:
                q = p + 2                # server_name_list uzunlugu
                name_type = body[q]
                q += 1
                hlen = int.from_bytes(body[q:q + 2], "big")
                q += 2
                if name_type == 0 and hlen and q + hlen <= len(body):
                    return (5 + q, hlen)  # record basligi 5 bayt
                return None
            p += elen
    except IndexError:
        return None
    return None


def _clamp_cuts(cuts, limit):
    """Kesim noktalarini temizler: sirali, tekrarsiz ve sinirlar icinde."""
    return sorted({c for c in cuts if 0 < c < limit})


def _slice_at(data: bytes, cuts) -> list:
    cuts = _clamp_cuts(cuts, len(data))
    if not cuts:
        return [data]
    chunks = []
    prev = 0
    for c in cuts:
        chunks.append(data[prev:c])
        prev = c
    chunks.append(data[prev:])
    return [c for c in chunks if c]


def _split_records(data: bytes, body_cuts) -> list:
    """ClientHello'yu ayni basligi tasiyan birden fazla TLS record'una boler.

    TLS'te bir el sikisma mesaji birden fazla record'a yayilabilir; RFC bunu
    acikca serbest birakir ve OpenSSL/BoringSSL (Cloudflare, Discord) kabul eder.
    """
    header = data[0:3]                 # 0x16, surum major, surum minor
    body = data[5:]
    pieces = _slice_at(body, body_cuts)
    return [header + len(p).to_bytes(2, "big") + p for p in pieces]


def parse_strategy(name: str) -> tuple:
    """'record:shred:4' -> ('record', 'shred', 4) seklinde ayristirir."""
    parts = (name or "direct").strip().lower().split(":")
    kind = parts[0]
    mode = parts[1] if len(parts) > 1 else ""
    arg = None
    if len(parts) > 2:
        try:
            arg = int(parts[2])
        except ValueError:
            arg = None
    elif mode.isdigit():
        arg = int(mode)
        mode = "offset"
    return kind, mode, arg


def build_chunks(data: bytes, strategy: str) -> list:
    """ClientHello'yu stratejiye gore tel uzerine yazilacak parcalara boler.

    Her parca ayri bir send() cagrisiyla, aralarinda kisa gecikmeyle gonderilir;
    boylece ayri TCP segmentleri olarak yola cikarlar.
    """
    kind, mode, arg = parse_strategy(strategy)
    if kind == "direct" or not data:
        return [data]

    sni = find_sni(data)

    def sni_mid_abs():
        return sni[0] + sni[1] // 2 if sni else max(1, len(data) // 2)

    if kind == "record":
        body_off = 5  # record govdesi icindeki offsetlere cevirmek icin
        if mode == "shred":
            step = arg or 4
            if not sni:
                return _split_records(data, [max(1, (len(data) - body_off) // 2)])
            start = sni[0] - body_off
            stop = start + sni[1]
            cuts = list(range(start, stop, step)) + [stop]
            return _split_records(data, cuts)
        if mode == "offset":
            return _split_records(data, [arg or 1])
        if mode == "sni-start" and sni:
            return _split_records(data, [sni[0] - body_off])
        # varsayilan: sni-mid
        return _split_records(data, [sni_mid_abs() - body_off])

    if kind == "tcp":
        if mode == "shred":
            step = arg or 2
            if not sni:
                return _slice_at(data, [max(1, len(data) // 2)])
            cuts = list(range(sni[0], sni[0] + sni[1], step)) + [sni[0] + sni[1]]
            return _slice_at(data, cuts)
        if mode == "split" or mode == "offset":
            return _slice_at(data, [arg or 1])
        if mode == "sni-split" and sni:
            return _slice_at(data, [sni[0], sni[0] + sni[1]])
        # varsayilan: sni-mid
        return _slice_at(data, [sni_mid_abs()])

    return [data]


def split_http_host(data: bytes, cut_ratio: float = 0.5) -> list:
    """Duz HTTP istegini Host: basliginin ortasindan boler (port 80 icin)."""
    lower = data.lower()
    idx = lower.find(b"\r\nhost:")
    if idx < 0:
        return [data]
    start = idx + len(b"\r\nhost:")
    end = lower.find(b"\r\n", start)
    if end < 0:
        return [data]
    cut = start + int((end - start) * cut_ratio)
    return _slice_at(data, [cut])


def describe(data: bytes) -> str:
    """Teshis ciktisi icin kisa ozet."""
    sni = find_sni(data)
    if not sni:
        return "ClientHello degil ya da SNI yok (%d bayt)" % len(data)
    off, ln = sni
    return "SNI=%r offset=%d uzunluk=%d toplam=%d bayt" % (
        data[off:off + ln].decode("ascii", "replace"), off, ln, len(data)
    )
