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


def _settings_path(flavor):
    return os.path.join(os.environ.get("APPDATA", ""), flavor.lower(), "settings.json")


def _edit_settings(path, change):
    """Discord'un ayar dosyasinda change(data) uygular. Yazildiysa True.

    Discord dosyayi acilista okur ve disaridan degistigini gorurse uzerine
    yazmaz; o yuzden Discord acikken yapilan temizlik de kalicidir.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError):
        return False                # okuyamadigimiz dosyaya dokunmuyoruz
    if not isinstance(data, dict):
        return False
    before = dict(data)
    change(data)
    if data == before:
        return False
    temporary = path + ".discordpass-yeni"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(temporary, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        os.replace(temporary, path)
    except OSError:
        return False
    return True


# Discord'un kendi ayarlari. Ilki guncelleyicinin sunucusunu degistirir.
# Ikincisi acilistaki guncelleme denetimine sure koyar: asilirsa Discord
# beklemeyi birakip kurulu surumle acilir. Suredeki kusurat, degeri bizim
# yazdigimizi anlamak icin.
ENDPOINT = "NEW_UPDATE_ENDPOINT"
DEADLINE, DEADLINE_MS = "DESKTOP_TTI_UPDATE_CHECK_DEADLINE_MS", 20013


def _drop_redirect(data):
    if re.match(r"http://127\.0\.0\.1:\d+/discordpass/", str(data.get(ENDPOINT))):
        del data[ENDPOINT]
    if data.get(DEADLINE) == DEADLINE_MS:
        del data[DEADLINE]


def redirect_updates(flavor, endpoint=None):
    """Guncelleyiciyi endpoint'e yonlendirir. Discord KAPALIYKEN cagrilmali."""
    def change(data):
        _drop_redirect(data)
        # Baska bir sunucu elle ayarlandiysa ona karismiyoruz; bu bilgisayari
        # gosteren bir adres ise baska bir aractan kalmistir.
        local = re.match(r"https?://(127\.|localhost)", str(data.get(ENDPOINT, "http://127.")))
        if endpoint and local:
            data[ENDPOINT] = endpoint
        data.setdefault(DEADLINE, DEADLINE_MS)
    return _edit_settings(_settings_path(flavor), change)


def restore_updates():
    """redirect_updates'in yazdiklarini butun surumlerden siler."""
    for flavor in FLAVORS:
        path = _settings_path(flavor)
        if os.path.isfile(path):
            _edit_settings(path, _drop_redirect)


def restore_host_update(log=print):
    """Eski surumun kapattigi Discord guncellemesini geri acar.

    discordpass 1.0, "Update failed" ekranini atlatmak icin Discord'un ayar
    dosyasina SKIP_HOST_UPDATE yaziyordu. Guncelleyici artik dogrudan
    yonlendirildigi icin buna gerek yok; anahtar durdukca Discord eski
    surumunde kalabilir. Yalnizca bizim ekledigimizi (yedekte olmayani) sileriz.
    """
    path = _settings_path("discord")
    try:
        with open(path + ".discordpass-yedek", encoding="utf-8") as fh:
            before = json.load(fh)
    except (OSError, ValueError):
        return
    if ("SKIP_HOST_UPDATE" not in before
            and _edit_settings(path, lambda data: data.pop("SKIP_HOST_UPDATE", None))):
        log("Discord'un otomatik güncellemesi yeniden açıldı")


def updater_log(flavor="discord", lines=12):
    """Discord guncelleyicisinin son satirlari: takilirsa nedeni burada yazar."""
    path = os.path.join(os.environ.get("APPDATA", ""), flavor.lower(), "logs",
                        "Discord_updater_rCURRENT.log")
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()[-60000:].splitlines()
    except OSError:
        return []
    keep = [line for line in text
            if re.search(r"ERROR|WARN|manifest for|complete|Already up", line)]
    # Kullanici adi kayitlarla birlikte paylasilmasin.
    return [re.sub(r"(?i)(users\\+)[^\\\"]+", r"\1***", line)[:400]
            for line in keep[-lines:]]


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


def launch(port, flavor=None, log=print, updates=None):
    """Discord'u baslatir. (surec, exe yolu) ya da basarisizsa None doner.

    --proxy-server yalnizca Chromium tarafini yonlendirir. Guncelleyici ayri
    bir kod yolu; onu hosts + saydam dinleyici yakalar. Ikisi birlikte gerekli:
      - bayrak olmadan  : *.discord.media gibi onceden bilinemeyen adlar kacar
      - hosts olmadan   : uygulama "Update failed" ekranindan oteye gecemez
    updates verilirse guncelleyici o adresteki kopruyu kullanir (bridge.py).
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
    redirect_updates(name, updates)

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
