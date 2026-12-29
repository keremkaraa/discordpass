"""Bir baglanti oturumu: dinleyiciler, yonlendirme ve istemcinin acilmasi.

Arayuz ve komut satiri ayni oturumu kullanir; hangi adimin hangi sirayla
yapilacagi yalnizca burada tanimlidir.

    masaustu : SOCKS5 + saydam 443/80 + guncelleme koprusu + hosts bekcisi
               + Discord uygulamasi
    tarayici : SOCKS5 + ayri profille acilan tarayici
"""

from __future__ import annotations

import os
import socket
import threading
import time
from collections import deque

from . import launcher
from .bridge import UpdateBridge
from .doh import DohResolver
from .guard import GuardError, HostsGuard
from .pacer import Pacer
from .proxy import ProxyServer
from .relay import PortBusy, Stats
from .sniproxy import SniProxy

DESKTOP = "masaustu"
BROWSER = "tarayici"

PING_HOST = "gateway.discord.gg"    # mesajlasmanin gectigi sunucu
PING_EVERY = 2                      # saniye
PING_KEEP = 60                      # son iki dakika
SPIKE_GAP = 10                      # sicrama kayitlari arasinda en az (saniye)


def ping(address, port=443, timeout=2.0):
    """TCP el sikismasinin suresi (ms). Yanit yoksa None."""
    started = time.perf_counter()
    try:
        socket.create_connection((address, port), timeout).close()
    except OSError:
        return None
    return (time.perf_counter() - started) * 1000


class SessionError(Exception):
    """Oturum kurulamadi. Mesaj dogrudan kullaniciya gosterilir."""


class Session:
    def __init__(self, cfg, mode, log=print, engine_log=None,
                 on_update=None, flavor=None, browser=None, url=None):
        self.cfg = cfg
        self.mode = mode
        self.log = log
        self.engine_log = engine_log or log     # tek tek baglanti satirlari
        self.on_update = on_update or (lambda version: None)
        self.flavor = flavor
        self.browser = browser
        self.url = url or "https://discord.com/app"
        self.stats = Stats()
        self.port = None
        self.pacer = None
        self.pings = deque(maxlen=PING_KEEP)    # ms; None = yanit gelmedi
        self._listeners = []
        self._guard = None
        self._bridge = None
        self._stopped = threading.Event()
        self._client = None         # (surec, exe yolu)

    def start(self):
        try:
            self._start()
        except (PortBusy, GuardError) as exc:
            self.stop()
            raise SessionError(str(exc)) from exc
        except BaseException:
            self.stop()
            raise

    def _start(self):
        # Yonetici onayi istemeden once elde olmayani soyle.
        if self.mode == DESKTOP and not launcher.find_discord():
            raise SessionError("Bu bilgisayarda Discord uygulaması bulunamadı. "
                               "Kurduktan sonra yeniden dene ya da tarayıcı "
                               "modunu kullan.")
        if self.mode == BROWSER and not launcher.find_browsers():
            raise SessionError("Chrome, Edge ya da Brave bulunamadı. "
                               "Birini kurup yeniden dene.")

        resolver = DohResolver(
            self.cfg.doh_servers,
            log=self.engine_log if self.cfg.verbose else (lambda *a: None))

        def probe():
            try:
                return ping(resolver.resolve(PING_HOST)[0])
            except Exception:           # DoH yanit vermedi: o da bir kayip
                return None
        self.pacer = Pacer(probe)

        proxy = ProxyServer(self.cfg, log=self.engine_log, resolver=resolver,
                            stats=self.stats, pacer=self.pacer)
        proxy.bind(tries=10)
        self._listeners.append(proxy)
        self.port = proxy.address[1]

        if self.mode == DESKTOP:
            self._redirect_system(resolver)
        for listener in self._listeners:
            listener.start()
        if self.mode == DESKTOP:
            self._pin_hosts()
            self._bridge_updates()

        # Discord acilir acilmaz indirmeye baslayabilir; hattin bosken nasil
        # oldugu ondan once bilinsin.
        threading.Thread(target=self._measure, args=(probe,), daemon=True).start()
        if not self.open_client():
            raise SessionError("Discord açılamadı. Ayrıntılar kayıtlarda.")
        if self.mode == DESKTOP:
            threading.Thread(target=self._watch_update, daemon=True).start()

    def _redirect_system(self, resolver):
        kw = dict(stats=self.stats, log=self.engine_log, pacer=self.pacer)
        try:
            tls = SniProxy.bind_any(self.cfg, resolver, port=443, **kw)
        except PortBusy as exc:
            raise SessionError("443 numaralı port kullanımda. IIS, VMware ya da "
                               "başka bir engel aşma aracı açıksa kapatıp "
                               "yeniden dene.") from exc
        self._listeners.append(tls)
        try:
            plain = SniProxy(self.cfg, resolver, port=80, host=tls.host, **kw)
            plain.bind()
            self._listeners.append(plain)
        except PortBusy:
            pass    # Discord duz HTTP kullanmiyor; 80 yalnizca yonlendirme icin

    def _pin_hosts(self):
        address = self._listeners[1].host
        self.log("Yönetici onayı bekleniyor")
        self._guard = HostsGuard()
        self._guard.start(address)
        try:
            seen = socket.gethostbyname("updates.discord.com")
        except OSError:
            seen = None
        if seen != address:
            self.log("Uyarı: Windows hosts kaydını dikkate almıyor (%s). VPN ya da "
                     "DNS programı açıksa kapatmayı dene." % (seen or "çözülemedi"))
        else:
            self.log("Discord adresleri bu bilgisayara yönlendirildi")

    def _bridge_updates(self):
        """Guncelleyicinin TLS 1.2 istegini TLS 1.3 ile tasiyacak kopru.

        Kurulamazsa oturum yine acilir: guncelleyici kendi yolundan dener ve
        launcher'in koydugu sure sayesinde Discord en gec yarim dakikada acilir.
        """
        bridge = UpdateBridge(self._listeners[1].address, log=self.engine_log)
        bridge.start()
        try:
            bridge.check()
        except OSError as exc:
            bridge.stop()
            self.log("Güncelleme köprüsü kurulamadı (%s). Discord kendi "
                     "yolundan deneyecek" % exc)
            return
        self._bridge = bridge
        self.log("Güncelleme köprüsü hazır")

    def open_client(self):
        """Discord'u (ya da tarayiciyi) acar; aciksa yeniden baslatir."""
        if self.mode == DESKTOP:
            self._client = launcher.launch(
                self.port, self.flavor, log=self.log,
                updates=self._bridge and self._bridge.endpoint)
            return self._client is not None
        return launcher.launch_browser(self.port, self.browser, self.url,
                                       log=self.log)

    def _measure(self, probe):
        """Discord sunucusuna olan gecikmeyi duzenli araliklarla olcer."""
        before, moved, noted = time.monotonic(), 0, 0.0
        while not self._stopped.is_set():
            started = time.monotonic()
            value = probe()
            self.pings.append(value)
            self.pacer.idle_sample(value)
            now, total = time.monotonic(), sum(self.pacer.total)
            if now - noted > SPIKE_GAP and self._note_spike(
                    value, (total - moved) * 8 / (now - before) / 1e6):
                noted = now
            before, moved = now, total
            self._stopped.wait(max(0.2, PING_EVERY - (now - started)))

    def _note_spike(self, value, speed):
        """Gecikme sicradiysa, nedeni ayirt edilebilsin diye kayda gecirir."""
        base = self.pacer.base
        if value is None or base is None or value < base + max(40, base):
            return False
        self.log("Gecikme sıçradı: %d yerine %d ms. O sırada Discord %s"
                 % (base, value, ("%.1f Mbit/s veri aktarıyordu" % speed).replace(".", ",")
                    if speed >= 0.3 else "neredeyse hiç veri aktarmıyordu"))
        return True

    def _watch_update(self):
        """Discord guncellenip kendini yeniden baslatirsa haber verir.

        Yeni surum acilirken bizim --proxy-server bayragimiz tasinmaz. hosts
        kayitlari uygulamayi calisir tutar, ama sesli sohbetin degisken adli
        sunuculari kapsam disi kalir; bir kez daha bizden acilmasi gerekir.
        """
        while not self._stopped.wait(3):
            client = self._client
            if client is None or client[0].poll() is None:
                continue
            name = os.path.splitext(os.path.basename(client[1]))[0]
            newest = dict(launcher.find_discord()).get(name)
            if newest and newest != client[1] and launcher.is_running(name):
                self._client = None
                self.on_update(launcher.version_of(newest))

    def stop(self):
        self._stopped.set()
        # Once yonlendirme kalksin: dinleyici olmadan hosts kaydi kalirsa
        # Discord'a hic erisilemez.
        if self._guard is not None:
            self._guard.stop()
            self._guard = None
        if self.mode == DESKTOP:
            launcher.restore_updates()
        if self._bridge is not None:
            self._bridge.stop()
            self._bridge = None
        for listener in self._listeners:
            listener.stop()
        self._listeners = []
