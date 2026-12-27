"""Teshis ve otomatik strateji secimi.

Uc soruyu ayri ayri olcer:
  1. ISP DNS'i yaniltiyor mu?  (sistem cozumu ile DoH cozumu ayni mi)
  2. TCP el sikismasi kuruluyor mu?  (IP bazli engel var mi)
  3. TLS el sikismasi kesiliyor mu?  (SNI bazli DPI var mi)
ve ardindan hangi parcalama stratejisinin gercekten calistigini dener.

TLS el sikismasini MemoryBIO uzerinden yurutuyoruz: boylece ClientHello'yu
tele yazilmadan once elimize alip parcalayabiliyoruz.
"""

from __future__ import annotations

import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor

from . import tlsutil
from .config import DOH_CANDIDATES, STRATEGY_HELP, STRATEGY_ORDER
from .doh import DohResolver, check_server
from .relay import write_fragmented

# Son ikisi masaustu uygulamasinin guncelleyicisi: discord.com acilip bunlar
# acilmiyorsa tarayici calisir ama uygulama "Update failed" ekraninda kalir.
TEST_HOSTS = ("discord.com", "gateway.discord.gg", "cdn.discordapp.com",
              "updates.discord.com", "stable.dl2.discordapp.net")


class Result:
    def __init__(self, ok, detail="", seconds=0.0):
        self.ok = ok
        self.detail = detail
        self.seconds = seconds

    def __bool__(self):
        return self.ok


def system_resolve(host):
    try:
        infos = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
        return sorted({i[4][0] for i in infos})
    except OSError as exc:
        return ["<hata: %s>" % exc]


def tls_handshake(host, ip, strategy, timeout=8.0, delay_ms=6):
    """Verilen IP'ye baglanip stratejiyle TLS el sikismasi dener."""
    ctx = ssl.create_default_context()
    inb, outb = ssl.MemoryBIO(), ssl.MemoryBIO()
    obj = ctx.wrap_bio(inb, outb, server_hostname=host)

    started = time.time()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    sock.settimeout(timeout)
    try:
        sock.connect((ip, 443))
    except OSError as exc:
        sock.close()
        return Result(False, "TCP baglanamadi: %s" % exc, time.time() - started)

    try:
        first = True
        while True:
            try:
                obj.do_handshake()
                return Result(True, "el sikismasi tamam (%s)" % obj.version(),
                              time.time() - started)
            except ssl.SSLWantReadError:
                pass

            out = outb.read()
            if out:
                if first:
                    chunks = tlsutil.build_chunks(out, strategy)
                    write_fragmented(sock, chunks, delay_ms)
                    first = False
                else:
                    sock.sendall(out)

            data = sock.recv(65536)
            if not data:
                return Result(False, "sunucu veri gondermeden kapatti",
                              time.time() - started)
            inb.write(data)
    except ConnectionResetError:
        return Result(False, "baglanti sifirlandi (RST) - DPI mudahalesi",
                      time.time() - started)
    except socket.timeout:
        return Result(False, "zaman asimi - sessizce dusuruldu",
                      time.time() - started)
    except ssl.SSLError as exc:
        return Result(False, "TLS hatasi: %s" % exc, time.time() - started)
    except OSError as exc:
        return Result(False, "soket hatasi: %s" % exc, time.time() - started)
    finally:
        try:
            sock.close()
        except OSError:
            pass


def _parallel(fn, items):
    """fn'i butun ogelere ayni anda uygular, sonuclari sirasiyla dondurur."""
    items = list(items)
    with ThreadPoolExecutor(max_workers=max(1, len(items))) as pool:
        return list(zip(items, pool.map(fn, items)))


def scan_doh(cfg, log=print):
    """Aday DoH sunucularini tarar, calisanlari cfg'ye yazar."""
    working = []
    for server, (ok, detail, secs) in _parallel(
            lambda s: check_server(s, cfg.connect_timeout), DOH_CANDIDATES):
        if ok:
            working.append((secs, server))
        log("  %-18s %-9s %5.2fs  %s"
            % (server, "TAMAM" if ok else "kullanilmaz", secs, detail))
    working.sort()
    if working:
        cfg.doh_servers = [s for _secs, s in working]
    return [s for _secs, s in working]


def _resolve_or_none(resolver, host):
    try:
        return sorted(resolver.resolve(host))
    except Exception:
        return None


def diagnose(cfg, log=print, step=lambda state, text: None):
    """Tam teshis. Calisan bir strateji bulursa adini dondurur, yoksa None.

    log  : komut satiri icin ayrintili cikti
    step : arayuz icin ozet; durum "ok" / "warn" / "error"
    """
    log("=" * 66)
    log("0) DNS-over-HTTPS SUNUCULARI  -  hangileri bu makineden kullanilabilir")
    log("=" * 66)
    working = scan_doh(cfg, log)
    if not working:
        log("\nHicbir DoH sunucusuna ulasilamadi. Internet baglantisini kontrol et.")
        step("error", "Şifreli DNS sunucularına ulaşılamadı. İnternet bağlantını kontrol et")
        return None
    log("  -> kullanilacak sira: %s" % ", ".join(cfg.doh_servers))
    log("")
    step("ok", "Şifreli DNS: %d sunucu çalışıyor" % len(working))

    resolver = DohResolver(cfg.doh_servers, log=(log if cfg.verbose else (lambda *a: None)))

    log("=" * 66)
    log("1) DNS KONTROLU  -  ISP cozumu ile DoH cozumu karsilastiriliyor")
    log("=" * 66)

    targets = {}
    poisoned = False
    for host, (sys_ips, doh_ips) in _parallel(
            lambda h: (system_resolve(h), _resolve_or_none(resolver, h)), TEST_HOSTS):
        if not doh_ips:
            log("  %-26s DoH BASARISIZ" % host)
            continue
        targets[host] = doh_ips[0]
        same = bool(set(sys_ips) & set(doh_ips))
        poisoned = poisoned or not same
        log("  %s" % host)
        log("      sistem : %s" % ", ".join(sys_ips))
        log("      DoH    : %s" % ", ".join(doh_ips))
        log("      -> %s" % ("ESLESIYOR" if same else "FARKLI  <-- DNS yanitiliyor"))

    if not targets:
        log("\nDoH sunucularina hic ulasilamadi. Internet baglantisini kontrol et.")
        step("error", "Discord'un adresi öğrenilemedi. İnternet bağlantını kontrol et")
        return None
    if poisoned:
        step("warn", "Sağlayıcın Discord için yanlış adres veriyor (bu aşılıyor)")
    else:
        step("ok", "Sağlayıcının verdiği adresler doğru")

    def attempt(strategy):
        return dict(_parallel(
            lambda h: tls_handshake(h, targets[h], strategy,
                                    cfg.connect_timeout, cfg.frag_delay_ms), targets))

    log("")
    log("=" * 66)
    log("2) TLS KONTROLU  -  gercek IP'ye SNI ile baglanmayi deniyoruz")
    log("=" * 66)
    base = attempt("direct")
    for host, res in base.items():
        log("  %-26s @ %-15s %s" % (host, targets[host], res.detail))

    if all(base.values()):
        log("")
        log("SONUC: Bu baglantida SNI bazli DPI engeli goremedim.")
        if poisoned:
            log("Ama DNS yanitiliyor: tek basina DoH cozumu yeterli olabilir.")
            log("Onerilen strateji: direct  (yalnizca DoH devrede)")
        else:
            log("Discord'a zaten erisebiliyor olman lazim.")
        step("ok", "Bağlantı kesilmiyor, paket bölmeye gerek yok")
        return "direct"
    step("warn", "%d adresin %d tanesinde bağlantı kesiliyor, yöntem aranıyor"
         % (len(base), sum(not r for r in base.values())))

    log("")
    log("=" * 66)
    log("3) STRATEJI TARAMASI  -  hangi parcalama engeli asiyor")
    log("=" * 66)

    winner, best = None, 0
    for strat in STRATEGY_ORDER:
        if strat == "direct":
            continue
        results = attempt(strat)
        score = sum(map(bool, results.values()))
        bad = ["%s: %s" % (h, r.detail) for h, r in results.items() if not r]
        log("  %-16s %d/%d   %s" % (strat, score, len(results),
                                    bad[0] if bad else "hepsi gecti"))
        if score > best:
            winner, best = strat, score
        if score == len(results):
            break

    log("")
    if winner:
        log("SONUC: '%s' calisiyor (%d/%d adres)." % (winner, best, len(targets)))
        log("       %s" % STRATEGY_HELP.get(winner, ""))
        step("ok" if best == len(targets) else "warn",
             "Çalışan yöntem bulundu: %s (%d/%d adres)" % (winner, best, len(targets)))
    else:
        log("SONUC: Denenen stratejilerin hicbiri bu baglantida ise yaramadi.")
        log("       Bu, engelin SNI'den daha derin uygulandigini gosterir")
        log("       (IP bazli engel ya da baglanti kotasi). Bu durumda yerel")
        log("       parcalama yeterli degil; yurt disinda kendi sunucun")
        log("       uzerinden tunel kurmak gerekir.")
        step("error", "Hiçbir yöntem bu bağlantıda işe yaramadı. Engel adres "
                      "bazlı olabilir; bunun için VPN gerekir")
    return winner


def verify(cfg, log=print):
    """Secili strateji ile butun test adreslerini dogrular."""
    resolver = DohResolver(cfg.doh_servers, log=(lambda *a: None))
    ok_count = 0
    for host in TEST_HOSTS:
        try:
            ip = resolver.resolve(host)[0]
        except Exception as exc:
            log("  %-26s DNS hatasi: %s" % (host, exc))
            continue
        res = tls_handshake(host, ip, cfg.strategy, cfg.connect_timeout, cfg.frag_delay_ms)
        log("  %-26s %-9s %s" % (host, "BASARILI" if res.ok else "basarisiz", res.detail))
        ok_count += bool(res.ok)
    return ok_count, len(TEST_HOSTS)
