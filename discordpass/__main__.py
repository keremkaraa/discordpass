"""discordpass - komut satiri arayuzu.

Kullanim:
    python -m discordpass tarayici   proxy + tarayicida Discord web surumu
    python -m discordpass sistem     hosts + saydam 443/80 dinleyici (yonetici)
    python -m discordpass baslat     teshis + SOCKS5 proxy + Discord
    python -m discordpass teshis     engelin nasil uygulandigini olcer
    python -m discordpass proxy      yalnizca SOCKS5 proxy'yi calistirir
    python -m discordpass ac         Discord'u proxy bayragiyla acar
    python -m discordpass hosts      hosts kayitlarini kurar / kaldirir
    python -m discordpass dogrula    secili strateji gercekten calisiyor mu
    python -m discordpass pac        tarayici icin PAC dosyasi uretir
    python -m discordpass ayar       mevcut ayarlari gosterir/degistirir
"""

from __future__ import annotations

import argparse
import atexit
import os
import sys
import threading
import time

from . import hostsfile, launcher, probe
from .config import CONFIG_PATH, STRATEGY_HELP, STRATEGY_ORDER, Config
from .doh import DohResolver
from .proxy import PortBusy, ProxyServer, Stats
from .sniproxy import SniProxy

BANNER = r"""
  discordpass - Discord icin yerel DPI atlatma proxy'si
  yonetici hakki yok . cekirdek surucusu yok . yalnizca Discord trafigi
"""


def _install_console_handler(callback):
    """Konsol penceresi carpi ile kapatilirsa da temizlik yapilsin.

    Windows'ta pencereyi kapatmak KeyboardInterrupt uretmez; CTRL_CLOSE_EVENT
    gelir ve surece kisa bir sure taninir. atexit bu yolda calismadigi icin
    ayrica baglanmak gerekiyor.
    """
    if os.name != "nt":
        return
    try:
        import ctypes
        proto = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)

        def handler(event):
            callback()
            return 0        # 0: digerleri de islesin, surec normal kapansin

        _console_handlers.append(proto(handler))   # cop toplayiciya yem etme
        ctypes.windll.kernel32.SetConsoleCtrlHandler(_console_handlers[-1], True)
    except Exception:
        pass


_console_handlers = []


def _warn_if_hosts_left(command):
    """hosts kayitlari geride kalmissa kullaniciyi uyar."""
    if command in ("hosts", "sistem"):
        return
    try:
        installed, names = hostsfile.status()
    except OSError:
        return
    if not installed:
        return
    print("UYARI: hosts dosyasinda %d discordpass kaydi duruyor." % len(names))
    print("       Saydam dinleyici calismadan bu kayitlar Discord'a erisimi")
    print("       tamamen engeller. Kaldirmak icin (yonetici olarak):")
    print("         python -m discordpass hosts --kaldir\n")


def _apply_overrides(cfg, args):
    if getattr(args, "port", None):
        cfg.listen_port = args.port
    if getattr(args, "strategy", None):
        cfg.strategy = args.strategy
    if getattr(args, "delay", None) is not None:
        cfg.frag_delay_ms = args.delay
    if getattr(args, "verbose", False):
        cfg.verbose = True
    return cfg


def cmd_teshis(cfg, args):
    winner = probe.diagnose(cfg)
    if winner:
        cfg.strategy = winner
    # DoH sunucu sirasi da teshis sirasinda guncellendi, her halukarda kaydet
    cfg.save()
    print("\nAyarlar kaydedildi -> %s" % CONFIG_PATH)
    print("  strateji       : %s" % cfg.strategy)
    print("  DoH sunuculari : %s" % ", ".join(cfg.doh_servers))
    return 0 if winner else 2


def cmd_dogrula(cfg, args):
    print("Strateji: %s" % cfg.strategy)
    print("  %s\n" % STRATEGY_HELP.get(cfg.strategy, ""))
    ok, total = probe.verify(cfg)
    print("\n%d/%d alan adi basarili." % (ok, total))
    return 0 if ok == total else 2


def cmd_proxy(cfg, args, block=True):
    server = ProxyServer(cfg)
    try:
        server.bind()          # hata ana is parcaciginda gorunsun
    except PortBusy as exc:
        print("\n%s" % exc)
        return 1 if block else None
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    time.sleep(0.4)
    if not block:
        return server
    print("Durdurmak icin Ctrl+C.\n")
    try:
        while t.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nKapatiliyor...")
        s = server.stats.snapshot()
        print("Toplam %d baglanti | Discord: %d | diger: %d | basarisiz: %d"
              % (s["total"], s["tunneled"], s["plain"], s["failed"]))
        server.stop()
    return 0


def cmd_ac(cfg, args):
    return 0 if launcher.launch(cfg, getattr(args, "flavor", None)) else 1


def cmd_tarayici(cfg, args):
    """Proxy'yi baslatip tarayiciyi Discord web uygulamasinda acar."""
    server = cmd_proxy(cfg, args, block=False)
    if server is None:
        return 1
    print("")
    if not launcher.launch_browser(cfg, getattr(args, "browser", None),
                                   args.url or "https://discord.com/app"):
        server.stop()
        return 1
    print("")
    print("-" * 66)
    print("Proxy calisiyor. Bu pencereyi ACIK BIRAK - kapatirsan Discord kopar.")
    print("Durdurmak icin Ctrl+C.")
    print("-" * 66)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        s = server.stats.snapshot()
        print("\nToplam %d baglanti | Discord: %d | diger: %d | basarisiz: %d"
              % (s["total"], s["tunneled"], s["plain"], s["failed"]))
        server.stop()
    return 0


def cmd_arayuz(cfg, args):
    """Grafik arayuzu acar."""
    from .gui import main as gui_main
    return gui_main([])


def cmd_hosts(cfg, args):
    """hosts kayitlarini kurar / kaldirir / gosterir."""
    try:
        if args.kaldir:
            hostsfile.remove()
            hostsfile.flush_dns()
        elif args.kur:
            hostsfile.install()
            hostsfile.flush_dns()
    except PermissionError as exc:
        print("\n%s" % exc)
        return 1
    except OSError as exc:
        print("\nhosts dosyasi yazilamadi: %s" % exc)
        return 1

    installed, names = hostsfile.status()
    print("\nhosts durumu: %s" % ("KURULU" if installed else "kurulu degil"))
    print("  dosya: %s" % hostsfile.HOSTS_PATH)
    if installed:
        print("  127.0.0.1'e yonlendirilen %d alan adi:" % len(names))
        for n in names:
            print("      %s" % n)
        print("\n  Kaldirmak icin:  python -m discordpass hosts --kaldir")
        print("  Bu kayitlar dururken saydam dinleyici calismazsa Discord'a")
        print("  hic erisemezsin - once kaldir, sonra normal kullanima don.")
    return 0


def cmd_sistem(cfg, args):
    """hosts + 443/80 saydam dinleyici + Discord.

    Masaustu Discord'un modul indirmesi Node.js katmaninda yapildigi ve
    Chromium'un --proxy-server bayragini gormedigi icin SOCKS5 yontemi
    ona yetmiyor; bu mod tum katmanlari yakalar.
    """
    print(BANNER)

    if not hostsfile.is_admin():
        print("Bu mod hosts dosyasini degistirdigi icin yonetici hakki gerektirir.")
        print("PowerShell'i 'Yonetici olarak calistir' ile acip tekrar dene:")
        print("  python -m discordpass sistem")
        return 1

    if not args.skip_probe:
        winner = probe.diagnose(cfg)
        if winner is None:
            print("\nCalisan bir strateji bulunamadigi icin duruyorum.")
            return 2
        cfg.strategy = winner
        cfg.save()
        print("")

    resolver = DohResolver(cfg.doh_servers,
                           log=(print if cfg.verbose else (lambda *a: None)))
    stats = Stats()
    servers = []
    try:
        for port in (443, 80):
            srv = SniProxy(cfg, resolver, port=port, stats=stats)
            srv.bind()
            servers.append(srv)
    except PortBusy as exc:
        print("\n%s" % exc)
        for s in servers:
            s.stop()
        return 1

    for srv in servers:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    time.sleep(0.4)

    print("")
    try:
        hostsfile.install()
        hostsfile.flush_dns()
    except (PermissionError, OSError) as exc:
        print("hosts yazilamadi: %s" % exc)
        for s in servers:
            s.stop()
        return 1

    # Guvenlik agi: hosts kayitlari dururken dinleyici olmezse Discord'a
    # HIC erisilemez. Normal cikis, Ctrl+C ve konsol penceresinin carpi ile
    # kapatilmasi dahil her yolda temizlemeye calisiyoruz.
    cleaned = threading.Event()

    def cleanup():
        if cleaned.is_set():
            return
        cleaned.set()
        for s in servers:
            s.stop()
        try:
            hostsfile.remove(log=lambda *a: None)
            hostsfile.flush_dns(log=lambda *a: None)
        except (PermissionError, OSError):
            pass

    atexit.register(cleanup)
    _install_console_handler(cleanup)

    print("")
    # Bu modda SOCKS5 acilmaz; yonlendirmeyi hosts yapar. Proxy bayragini
    # vermek Discord'u bos bir porta yollar (ERR_PROXY_CONNECTION_FAILED).
    launcher.launch(cfg, getattr(args, "flavor", None), use_proxy_flag=False)
    print("")
    print("-" * 66)
    print("Saydam mod calisiyor. Bu pencereyi ACIK BIRAK.")
    print("Ctrl+C ile cikinca hosts kayitlari OTOMATIK kaldirilir.")
    print("-" * 66)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        print("\nKapatiliyor...")
        cleanup()
        if hostsfile.status()[0]:
            print("UYARI: hosts kayitlari kaldirilamadi.")
            print("Elle kaldir:  python -m discordpass hosts --kaldir")
        else:
            print("hosts kayitlari kaldirildi.")
        snap = stats.snapshot()
        print("Toplam %d baglanti | Discord: %d | basarisiz: %d"
              % (snap["total"], snap["tunneled"], snap["failed"]))
    return 0


def cmd_pac(cfg, args):
    path = args.output or os.path.join(
        os.path.dirname(CONFIG_PATH), "discord.pac")
    launcher.write_pac(cfg, os.path.abspath(path))
    return 0


def cmd_ayar(cfg, args):
    if args.strategy or args.port or args.delay is not None:
        cfg.save()
        print("Kaydedildi -> %s" % CONFIG_PATH)
    print("\nMevcut ayarlar")
    print("  dinlenen adres : %s:%d" % (cfg.listen_host, cfg.listen_port))
    print("  strateji       : %s" % cfg.strategy)
    print("                   %s" % STRATEGY_HELP.get(cfg.strategy, ""))
    print("  parca gecikmesi: %d ms" % cfg.frag_delay_ms)
    print("  DoH sunuculari : %s" % ", ".join(cfg.doh_servers))
    print("  ayrintili log  : %s" % ("acik" if cfg.verbose else "kapali"))
    print("\nKullanilabilir stratejiler:")
    for s in STRATEGY_ORDER:
        mark = "*" if s == cfg.strategy else " "
        print("  %s %-16s %s" % (mark, s, STRATEGY_HELP.get(s, "")))
    return 0


def cmd_baslat(cfg, args):
    print(BANNER)

    if args.skip_probe:
        print("Teshis atlandi, kayitli strateji kullanilacak: %s\n" % cfg.strategy)
    else:
        winner = probe.diagnose(cfg)
        if winner is None:
            print("\nCalisan bir strateji bulunamadigi icin duruyorum.")
            print("Yine de denemek istersen:  python -m discordpass baslat --atla")
            return 2
        cfg.strategy = winner
        cfg.save()
        print("")

    server = cmd_proxy(cfg, args, block=False)
    if server is None:
        return 1
    print("")
    launcher.launch(cfg, getattr(args, "flavor", None))
    print("")
    print("-" * 66)
    print("Proxy calisiyor. Bu pencereyi ACIK BIRAK - kapatirsan Discord kopar.")
    print("Durdurmak icin Ctrl+C.")
    print("-" * 66)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        s = server.stats.snapshot()
        print("\nToplam %d baglanti | Discord: %d | diger: %d | basarisiz: %d"
              % (s["total"], s["tunneled"], s["plain"], s["failed"]))
        server.stop()
    return 0


def build_parser():
    p = argparse.ArgumentParser(
        prog="discordpass",
        description="Discord icin yerel, hedefli DPI atlatma proxy'si.",
    )
    sub = p.add_subparsers(dest="command")

    def common(sp):
        sp.add_argument("-p", "--port", type=int, help="dinlenecek yerel port")
        sp.add_argument("-s", "--strategy", choices=list(STRATEGY_ORDER),
                        help="parcalama stratejisi")
        sp.add_argument("-d", "--delay", type=int, metavar="MS",
                        help="parcalar arasi gecikme (ms)")
        sp.add_argument("-v", "--verbose", action="store_true",
                        help="her baglantiyi ayrintili yaz")
        return sp

    sp = common(sub.add_parser("baslat", help="teshis + proxy + Discord (varsayilan)"))
    sp.add_argument("--atla", dest="skip_probe", action="store_true",
                    help="teshisi atla, kayitli stratejiyi kullan")
    sp.add_argument("--flavor", help="Discord / DiscordPTB / DiscordCanary")
    sp.set_defaults(func=cmd_baslat)

    sp = common(sub.add_parser("teshis", help="engelin nasil uygulandigini olcer"))
    sp.set_defaults(func=cmd_teshis)

    sp = common(sub.add_parser("proxy", help="yalnizca proxy'yi calistir"))
    sp.set_defaults(func=cmd_proxy)

    sp = common(sub.add_parser("ac", help="Discord'u proxy bayragiyla ac"))
    sp.add_argument("--flavor", help="Discord / DiscordPTB / DiscordCanary")
    sp.set_defaults(func=cmd_ac)

    sp = common(sub.add_parser("arayuz", help="grafik arayuzu ac"))
    sp.set_defaults(func=cmd_arayuz)

    sp = common(sub.add_parser(
        "sistem", help="hosts + saydam 443/80 dinleyici + Discord (yonetici)"))
    sp.add_argument("--atla", dest="skip_probe", action="store_true",
                    help="teshisi atla, kayitli stratejiyi kullan")
    sp.add_argument("--flavor", help="Discord / DiscordPTB / DiscordCanary")
    sp.set_defaults(func=cmd_sistem)

    sp = common(sub.add_parser("hosts", help="hosts kayitlarini kur / kaldir"))
    sp.add_argument("--kur", action="store_true", help="kayitlari ekle")
    sp.add_argument("--kaldir", action="store_true", help="kayitlari sil")
    sp.set_defaults(func=cmd_hosts)

    sp = common(sub.add_parser("tarayici",
                               help="proxy + tarayicida Discord web surumu"))
    sp.add_argument("--browser", help="Chrome / Edge / Brave")
    sp.add_argument("--url", help="acilacak adres (varsayilan discord.com/app)")
    sp.set_defaults(func=cmd_tarayici)

    sp = common(sub.add_parser("dogrula", help="secili strateji calisiyor mu"))
    sp.set_defaults(func=cmd_dogrula)

    sp = common(sub.add_parser("pac", help="tarayici icin PAC dosyasi uret"))
    sp.add_argument("-o", "--output", help="cikti dosyasi")
    sp.set_defaults(func=cmd_pac)

    sp = common(sub.add_parser("ayar", help="ayarlari goster / degistir"))
    sp.set_defaults(func=cmd_ayar)

    return p


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        argv = ["baslat"]
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 1
    cfg = _apply_overrides(Config.load(), args)
    _warn_if_hosts_left(getattr(args, "command", None))
    try:
        return args.func(cfg, args)
    except KeyboardInterrupt:
        print("\nIptal edildi.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
