"""Ayarlar, hedef alan adi listesi ve strateji tanimlari."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field


def _base_dir():
    """Ayarlarin ve uretilen dosyalarin konacagi dizin.

    PyInstaller ile paketlendiginde __file__ gecici cikarma dizinini
    (_MEIxxxxx) gosterir; oraya yazilan her sey exe kapaninca silinir.
    Bu yuzden exe modunda kullanicinin veri klasorunu kullaniyoruz -
    boylece exe salt okunur bir yerde (Program Files, USB bellek) da durabilir.
    Kaynaktan calisirken proje klasoru daha pratik.
    """
    if getattr(sys, "frozen", False):
        root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        path = os.path.join(root, "discordpass")
        try:
            os.makedirs(path, exist_ok=True)
            return path
        except OSError:
            return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


BASE_DIR = _base_dir()
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

# Sadece bu alan adlari (ve alt alan adlari) icin DoH + parcalama uygulanir.
# Geri kalan her sey proxy'den duz gecer, sisteme hic dokunulmaz.
DISCORD_SUFFIXES = (
    "discord.com",
    "discordapp.com",
    "discordapp.net",
    "discord.gg",
    "discord.media",
    "discordcdn.com",
    "discord.dev",
    "discord.app",
    "discordstatus.com",
    # davet, hediye ve etkinlik (Activities) alan adlari
    "discord.co",
    "discord.new",
    "discord.gift",
    "discord.gifts",
    "discord.store",
    "discord.tools",
    "dis.gd",
    "discordsays.com",
    "discordactivities.com",
    "discord-activities.com",
)

# DNS-over-HTTPS sunuculari. Dogrudan IP ile baglanildigi icin
# TLS ClientHello'da SNI gonderilmez -> DPI ne sorguladigimizi goremez.
# Sertifika yine de IP-SAN uzerinden dogrulanir.
#
# Bir sunucunun burada calismasi icin iki sart var:
#   - HTTP/1.1 kabul etmeli. Python'un http.client'i HTTP/2 konusmaz;
#     Quad9 RFC 8484 s5.2'ye dayanarak HTTP/2 zorunlu tutar ve 505 doner.
#   - Sertifikasinda IP-SAN bulunmali ve zinciri yerel kok deposundan
#     dogrulanabilmeli. Cloudflare'in 1.1.1.1 zinciri bazi Windows
#     kurulumlarinda "unable to get local issuer certificate" verir.
# `teshis` komutu bunlari olcup calisanlari config.json'a yazar.
DOH_SERVERS = ("8.8.8.8", "8.8.4.4", "94.140.14.14", "208.67.222.222")

# `teshis` sirasinda taranan tam aday listesi.
DOH_CANDIDATES = (
    "8.8.8.8",          # Google
    "8.8.4.4",          # Google
    "94.140.14.14",     # AdGuard
    "208.67.222.222",   # OpenDNS
    "1.1.1.1",          # Cloudflare
    "1.0.0.1",          # Cloudflare
    "9.9.9.9",          # Quad9
    "149.112.112.112",  # Quad9
)

# Otomatik teshiste denenecek stratejiler, en cok ise yarayandan basa dogru.
#   record:*  -> ClientHello birden fazla TLS record'una bolunur
#   tcp:*     -> tek record, birden fazla TCP yazimina bolunur
#   direct    -> hicbir mudahale yok (kontrol testi)
STRATEGY_ORDER = (
    "record:sni-mid",
    "record:shred:4",
    "record:1",
    "tcp:sni-mid",
    "tcp:sni-split",
    "tcp:shred:2",
    "tcp:split:1",
    "tcp:split:3",
    "direct",
)

STRATEGY_HELP = {
    "record:sni-mid": "ClientHello, SNI'nin tam ortasindan iki ayri TLS record'una bolunur",
    "record:shred:4": "SNI bolgesi 4 baytlik ayri TLS record'larina ufalanir (en agresif)",
    "record:1": "Ilk TLS record'u yalnizca 1 bayt tasir, kalani ikinci record'da",
    "tcp:sni-mid": "Tek record, SNI ortasindan iki TCP segmentine bolunur",
    "tcp:sni-split": "SNI kendi TCP segmentine izole edilir",
    "tcp:shred:2": "SNI bolgesi 2 baytlik TCP yazimlarina ufalanir",
    "tcp:split:1": "Ilk bayttan sonra bolunur",
    "tcp:split:3": "3. bayttan sonra bolunur",
    "direct": "Mudahale yok",
}


@dataclass
class Config:
    listen_host: str = "127.0.0.1"
    listen_port: int = 1080
    strategy: str = "record:sni-mid"
    frag_delay_ms: int = 6
    connect_timeout: float = 8.0
    doh_servers: list = field(default_factory=lambda: list(DOH_SERVERS))
    extra_suffixes: list = field(default_factory=list)
    mode: str = ""              # son kullanilan mod; bos = ilk acilis
    verbose: bool = False

    @property
    def suffixes(self) -> tuple:
        return tuple(DISCORD_SUFFIXES) + tuple(self.extra_suffixes)

    def matches(self, host: str) -> bool:
        """host bizim ilgilendigimiz alan adlarindan biri mi?"""
        h = host.lower().rstrip(".")
        for suf in self.suffixes:
            if h == suf or h.endswith("." + suf):
                return True
        return False

    def save(self, path: str = CONFIG_PATH) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(asdict(self), fh, indent=2, ensure_ascii=False)

    @classmethod
    def load(cls, path: str = CONFIG_PATH) -> "Config":
        if not os.path.exists(path):
            return cls()
        try:
            with open(path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            return cls()
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in raw.items() if k in known})
