"""Discord istemcisini yerel proxy'ye yonlendirerek baslatir.

Discord bir Electron uygulamasi oldugu icin Chromium'un
--proxy-server bayragini kabul eder. socks5:// semasi kullanildiginda
Chromium alan adi cozumlemesini de proxy'ye devreder; bu tam olarak
istedigimiz sey, cunku DNS'i biz DoH ile cozecegiz.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess

FLAVORS = ("Discord", "DiscordPTB", "DiscordCanary", "DiscordDevelopment")

# Grafik arayuz --noconsole olarak paketlendiginde yardimci komutlar
# (tasklist, ipconfig) bir an icin siyah konsol penceresi actirir.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED = getattr(subprocess, "DETACHED_PROCESS", 0)


def find_discord():
    """Kurulu Discord surumlerini (ad, exe yolu) olarak dondurur."""
    local = os.environ.get("LOCALAPPDATA", "")
    found = []
    for flavor in FLAVORS:
        root = os.path.join(local, flavor)
        if not os.path.isdir(root):
            continue
        exes = glob.glob(os.path.join(root, "app-*", flavor + ".exe"))
        if exes:
            # surum klasorleri isim sirasina gore artar; en yenisini al
            found.append((flavor, sorted(exes)[-1]))
        else:
            direct = os.path.join(root, flavor + ".exe")
            if os.path.isfile(direct):
                found.append((flavor, direct))
    return found


def skip_host_update(log=print):
    """Discord'un acilistaki 'host update' kontrolunu kapatir.

    Discord acilirken once kendi surumunu guncellemeye calisir. Bu kontrol
    Chromium'un ag yigini devreye girmeden once, native kodla yapildigi icin
    --proxy-server bayragini gormez; engelli bir agda "Update failed -
    retrying in N sec" ekraninda sonsuza kadar takilir ve uygulama hic
    acilmaz. SKIP_HOST_UPDATE bu adimi atlatir, Electron baslar ve asil
    trafik proxy uzerinden gider.

    Discord'u guncellemek gerektiginde bu anahtari kaldirip engelsiz bir
    aga baglanmak (ya da kurulumu yeniden indirmek) yeterli.
    """
    path = os.path.join(os.environ.get("APPDATA", ""), "discord", "settings.json")
    if not os.path.isdir(os.path.dirname(path)):
        return False
    data = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {}
        if data.get("SKIP_HOST_UPDATE") is True:
            return True
        backup = path + ".discordpass-yedek"
        if not os.path.exists(backup):
            try:
                shutil.copy(path, backup)
                log("  Discord ayarlari yedeklendi: %s" % backup)
            except OSError:
                pass
    data["SKIP_HOST_UPDATE"] = True
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
    except OSError as exc:
        log("  SKIP_HOST_UPDATE yazilamadi: %s" % exc)
        return False
    log("  SKIP_HOST_UPDATE etkinlestirildi (guncelleme ekraninda takilmamak icin)")
    return True


def is_running(flavor):
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq %s.exe" % flavor, "/NH"],
            capture_output=True, text=True, timeout=10,
            creationflags=NO_WINDOW,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return ("%s.exe" % flavor).lower() in out.lower()


def launch(cfg, flavor=None, log=print, use_proxy_flag=True):
    """Discord'u baslatir. Basarili olursa True doner.

    use_proxy_flag=False, `sistem` (hosts + saydam dinleyici) modu icindir:
    orada yonlendirmeyi hosts dosyasi yapar, SOCKS5 proxy hic acilmaz.
    Bayragi yine de vermek Discord'u bos bir porta yollar ve uygulama
    ERR_PROXY_CONNECTION_FAILED ile acilmaz.
    """
    found = find_discord()
    if not found:
        log("Discord kurulumu bulunamadi (%LOCALAPPDATA%\\Discord bekleniyordu).")
        log("")
        log("Masaustu uygulamasi olmadan da kullanabilirsin: proxy calisirken")
        log("  python -m discordpass pac")
        log("ile PAC dosyasi uret, tarayiciya tanit ve discord.com/app adresine git.")
        log("")
        log("Uygulamayi kurduktan sonra elle baslatmak icin:")
        log('  Discord.exe --proxy-server="socks5://%s:%d"'
            % (cfg.listen_host, cfg.listen_port))
        return False

    if flavor:
        found = [f for f in found if f[0].lower() == flavor.lower()] or found
    name, exe = found[0]

    if is_running(name):
        log("%s su anda calisiyor." % name)
        log("Chromium proxy bayragi yalnizca uygulama ilk acilisinda islenir;")
        log("bu yuzden once tamamen kapatman gerekiyor (sistem tepsisindeki")
        log("simgeye sag tikla -> Quit %s). Sonra bu komutu tekrar calistir." % name)
        return False

    skip_host_update(log)

    # Not: --proxy-bypass-list=<-loopback> kullanmiyoruz. Chromium loopback'i
    # zaten ortuk olarak baypas eder; o bayrak bunu TERSINE cevirip 127.0.0.1
    # trafigini de proxy'ye sokar ve Discord'un yerel RPC'sini bozabilir.
    args = [exe]
    if use_proxy_flag:
        args.append("--proxy-server=socks5://%s:%d"
                    % (cfg.listen_host, cfg.listen_port))
    log("Baslatiliyor: %s" % name)
    log("  %s" % exe)
    if use_proxy_flag:
        log("  proxy: socks5://%s:%d" % (cfg.listen_host, cfg.listen_port))
    else:
        log("  yonlendirme: hosts + saydam dinleyici (proxy bayragi yok)")
    try:
        subprocess.Popen(args, cwd=os.path.dirname(exe), creationflags=DETACHED,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        log("Baslatilamadi: %s" % exc)
        return False
    return True


BROWSERS = (
    ("Chrome", (r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
                r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
                r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")),
    ("Edge", (r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
              r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe")),
    ("Brave", (r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
               r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe")),
)


def find_browsers():
    """Kurulu Chromium tabanli tarayicilari (ad, exe) olarak dondurur."""
    out = []
    for name, paths in BROWSERS:
        for raw in paths:
            p = os.path.expandvars(raw)
            if os.path.isfile(p):
                out.append((name, p))
                break
    return out


def launch_browser(cfg, which=None, url="https://discord.com/app", log=print):
    """Tarayiciyi ayri bir profille, proxy'ye bagli olarak acar.

    Ayri profil kullanmamizin sebebi: Chromium proxy bayragini yalnizca
    surec ilk acilisinda isler, ve zaten calisan normal pencerelerin
    ayarlarina dokunmak istemiyoruz. Bu profil yalnizca Discord icindir;
    kullanicinin gunluk tarayicisi hic etkilenmez.
    """
    found = find_browsers()
    if not found:
        log("Chromium tabanli tarayici bulunamadi (Chrome / Edge / Brave).")
        log("Firefox kullaniyorsan PAC yontemi icin:  python -m discordpass pac")
        return False

    if which:
        found = [b for b in found if b[0].lower() == which.lower()] or found
    name, exe = found[0]

    profile = os.path.join(
        os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
        "discordpass", "%s-profil" % name.lower())
    os.makedirs(profile, exist_ok=True)

    args = [
        exe,
        "--user-data-dir=%s" % profile,
        "--proxy-server=socks5://%s:%d" % (cfg.listen_host, cfg.listen_port),
        "--no-first-run",
        "--no-default-browser-check",
        url,
    ]
    log("Tarayici aciliyor: %s" % name)
    log("  profil : %s" % profile)
    log("  proxy  : socks5://%s:%d" % (cfg.listen_host, cfg.listen_port))
    log("  adres  : %s" % url)
    try:
        subprocess.Popen(args, creationflags=DETACHED,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        log("Tarayici baslatilamadi: %s" % exc)
        return False
    log("")
    log("Bu pencere yalnizca Discord icin ayrilmis ayri bir profil kullaniyor;")
    log("gunluk tarayicin ve oturumlarin etkilenmez.")
    return True


def write_pac(cfg, path, log=print):
    """Tarayici icin PAC dosyasi uretir: sadece Discord proxy'den gecer."""
    rules = []
    for suf in cfg.suffixes:
        rules.append('      host === "%s" || shExpMatch(host, "*.%s")' % (suf, suf))
    pac = "\n".join([
        "// discordpass tarafindan uretildi",
        "// Yalnizca Discord alan adlari yerel proxy'ye gider, gerisi DIRECT.",
        "function FindProxyForURL(url, host) {",
        "  host = host.toLowerCase();",
        "  if (",
        " ||\n".join(rules),
        "  ) {",
        '    return "SOCKS5 %s:%d";' % (cfg.listen_host, cfg.listen_port),
        "  }",
        '  return "DIRECT";',
        "}",
        "",
    ])
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(pac)
    log("PAC dosyasi yazildi: %s" % path)
    log("")
    log("Tarayicida kullanmak icin (Windows sistem ayarlarina dokunmadan):")
    log("  Firefox : Ayarlar -> Ag Ayarlari -> Otomatik proxy yapilandirma URL'si")
    log("            file:///%s" % path.replace("\\", "/"))
    log("  Chrome/Edge sistem proxy'sini kullanir; onlar icin Windows")
    log("  'Otomatik olarak proxy kurulum betigi kullan' alanina ayni URL girilir.")
    return path
