"""Discord'u ya da tarayiciyi yerel proxy'ye yonlendirerek baslatir.

Discord bir Electron uygulamasi oldugu icin Chromium'un
--proxy-server bayragini kabul eder. socks5:// semasi kullanildiginda
Chromium alan adi cozumlemesini de proxy'ye devreder; bu tam olarak
istedigimiz sey, cunku DNS'i biz DoH ile cozecegiz.
"""

from __future__ import annotations

import ctypes
import glob
import json
import os
import re
import subprocess
import sys
import time

FLAVORS = ("Discord", "DiscordPTB", "DiscordCanary", "DiscordDevelopment")

# Grafik arayuz --noconsole olarak paketlendiginde yardimci komutlar
# (tasklist, ipconfig) bir an icin siyah konsol penceresi actirir.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED = getattr(subprocess, "DETACHED_PROCESS", 0)


def _version_key(path):
    """'...\\app-1.0.9273\\Discord.exe' -> (1, 0, 9273)

    Metin olarak siralamak yaniltir: "app-1.0.10000" < "app-1.0.9273".
    """
    folder = os.path.basename(os.path.dirname(path))
    return tuple(int(n) for n in re.findall(r"\d+", folder))


def version_of(exe):
    return ".".join(map(str, _version_key(exe)))


def find_discord():
    """Kurulu Discord surumlerini (ad, exe yolu) olarak dondurur."""
    bases = [os.environ.get("LOCALAPPDATA", "")]
    # Tum kullanicilar icin yapilan kurulum ProgramData/<kullanici> altina gider.
    shared = os.environ.get("PROGRAMDATA")
    if shared:
        bases += glob.glob(os.path.join(glob.escape(shared), "*"))
    found = []
    for flavor in FLAVORS:
        for base in bases:
            root = os.path.join(base, flavor)
            exes = glob.glob(os.path.join(glob.escape(root), "app-*", flavor + ".exe"))
            if exes:
                found.append((flavor, max(exes, key=_version_key)))
                break
            direct = os.path.join(root, flavor + ".exe")
            if os.path.isfile(direct):
                found.append((flavor, direct))
                break
    return found


def restore_host_update(log=print):
    """Eski surumun kapattigi Discord guncellemesini geri acar.

    discordpass 1.0, "Update failed" ekranini atlatmak icin Discord'un ayar
    dosyasina SKIP_HOST_UPDATE yaziyordu. Guncelleyici artik dogrudan
    yonlendirildigi icin buna gerek yok; anahtar durdukca Discord eski
    surumunde kalabilir. Yalnizca bizim ekledigimizi (yedekte olmayani) sileriz.
    """
    path = os.path.join(os.environ.get("APPDATA", ""), "discord", "settings.json")
    try:
        with open(path + ".discordpass-yedek", encoding="utf-8") as fh:
            before = json.load(fh)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return
    if "SKIP_HOST_UPDATE" in before or "SKIP_HOST_UPDATE" not in data:
        return
    del data["SKIP_HOST_UPDATE"]
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        log("Discord'un otomatik güncellemesi yeniden açıldı")
    except OSError:
        pass


def is_running(flavor):
    try:
        # Cikti bayt olarak okunuyor: Turkce Windows'ta tasklist OEM kod
        # sayfasiyla yazar, metin olarak cozmeye calismak hata verebilir.
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq %s.exe" % flavor, "/NH"],
            capture_output=True, timeout=10, creationflags=NO_WINDOW,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return ("%s.exe" % flavor).lower().encode() in out.lower()


def close_discord(flavor, timeout=8):
    """Calisan Discord'u kapatir. Kapandiysa True."""
    deadline = time.monotonic() + timeout
    while is_running(flavor):
        if time.monotonic() > deadline:
            return False
        try:
            subprocess.run(["taskkill", "/F", "/T", "/IM", "%s.exe" % flavor],
                           capture_output=True, timeout=10,
                           creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            return False
        time.sleep(0.4)
    return True


def _spawn(args, cwd=None):
    """Bagimsiz bir surec baslatir."""
    if getattr(sys, "frozen", False) and os.name == "nt":
        # PyInstaller DLL arama yolunu kendi gecici klasorune cevirir ve bu
        # ayar cocuk sureclere gecer; Discord bizim DLL'lerimizi yuklemesin.
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    return subprocess.Popen(args, cwd=cwd, creationflags=DETACHED,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)


def launch(port, flavor=None, log=print):
    """Discord'u baslatir. (surec, exe yolu) ya da basarisizsa None doner.

    --proxy-server yalnizca Chromium tarafini yonlendirir. Guncelleyici ayri
    bir kod yolu; onu hosts + saydam dinleyici yakalar. Ikisi birlikte gerekli:
      - bayrak olmadan  : *.discord.media gibi onceden bilinemeyen adlar kacar
      - hosts olmadan   : uygulama "Update failed" ekranindan oteye gecemez
    """
    found = find_discord()
    if flavor:
        found = [f for f in found if f[0].lower() == flavor.lower()] or found
    if not found:
        log("Kurulu bir Discord bulunamadı")
        return None
    name, exe = found[0]

    if is_running(name):
        # Bayrak yalnizca ilk acilista islenir ve pencereyi kapatmak Discord'u
        # kapatmaz (sistem tepsisinde kalir), o yuzden yeniden baslatiyoruz.
        log("%s zaten açık, yeniden başlatılıyor" % name)
        if not close_discord(name):
            log("%s kapatılamadı. Sistem tepsisindeki simgeye sağ tıklayıp "
                "\"Quit %s\" de, sonra yeniden dene." % (name, name))
            return None

    restore_host_update(log)

    # Not: --proxy-bypass-list=<-loopback> kullanmiyoruz. Chromium loopback'i
    # zaten ortuk olarak baypas eder; o bayrak bunu TERSINE cevirip 127.0.0.1
    # trafigini de proxy'ye sokar ve Discord'un yerel RPC'sini bozabilir.
    log("%s %s açılıyor" % (name, version_of(exe)))
    try:
        process = _spawn([exe, "--proxy-server=socks5://127.0.0.1:%d" % port],
                         cwd=os.path.dirname(exe))
    except OSError as exc:
        log("%s başlatılamadı: %s" % (name, exc))
        return None
    return process, exe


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


def launch_browser(port, which=None, url="https://discord.com/app", log=print):
    """Tarayiciyi ayri bir profille, proxy'ye bagli olarak acar.

    Ayri profil kullanmamizin sebebi: Chromium proxy bayragini yalnizca
    surec ilk acilisinda isler, ve zaten calisan normal pencerelerin
    ayarlarina dokunmak istemiyoruz. Bu profil yalnizca Discord icindir;
    kullanicinin gunluk tarayicisi hic etkilenmez.
    """
    found = find_browsers()
    if which:
        found = [b for b in found if b[0].lower() == which.lower()] or found
    if not found:
        log("Chrome, Edge ya da Brave bulunamadı")
        return False
    name, exe = found[0]

    profile = os.path.join(
        os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
        "discordpass", "%s-profil" % name.lower())
    os.makedirs(profile, exist_ok=True)

    log("%s açılıyor (Discord için ayrı profil)" % name)
    try:
        _spawn([exe,
                "--user-data-dir=%s" % profile,
                "--proxy-server=socks5://127.0.0.1:%d" % port,
                "--no-first-run",
                "--no-default-browser-check",
                url])
    except OSError as exc:
        log("%s başlatılamadı: %s" % (name, exc))
        return False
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
