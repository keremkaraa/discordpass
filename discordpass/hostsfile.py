"""Windows hosts dosyasinin yonetimi.

Masaustu Discord'un tum trafigini yakalayabilmek icin alan adlarini
127.0.0.1'e yonlendiririz. Boylece yalnizca Chromium degil, Discord'un
guncelleme/modul indirmesini yapan Node.js katmani ve native istekler de
bizim yerel dinleyicimize duser.

Yazdigimiz her sey iki isaret satiri arasinda tutulur; kaldirma islemi
yalnizca o blogu siler, dosyanin geri kalanina dokunmaz.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import stat
import subprocess

BEGIN = "# >>> discordpass baslangic - elle duzenleme, kaldirmak icin: python -m discordpass hosts --kaldir"
END = "# <<< discordpass bitis"

HOSTS_PATH = os.path.join(
    os.environ.get("SystemRoot", r"C:\Windows"),
    "System32", "drivers", "etc", "hosts")

# hosts dosyasi joker karakter desteklemez, bu yuzden masaustu istemcisinin
# konustugu sabit alan adlarini tek tek yaziyoruz. Listede olmayan dinamik
# adlar (sesli sohbetin *.discord.media sunuculari gibi) Chromium'un proxy
# bayragi uzerinden yakalanir; bkz. launcher.launch.
#
# Guncelleyici ise bayragi GORMEZ, yalnizca buradaki adlar ise yarar. Discord
# yeni surumunu ve modullerini "<kanal>.dl2.discordapp.net" adresinden indirir;
# bu adlar eksik oldugunda guncelleme cikana kadar her sey calisir, ciktigi gun
# uygulama "Update failed" ekraninda kalir.
PINNED_HOSTS = (
    # guncelleyici
    "updates.discord.com",
    "stable.dl2.discordapp.net",
    "ptb.dl2.discordapp.net",
    "canary.dl2.discordapp.net",
    "development.dl2.discordapp.net",
    "dl.discordapp.net",
    "dl-ptb.discordapp.net",
    "dl-canary.discordapp.net",
    # uygulama
    "discord.com",
    "www.discord.com",
    "ptb.discord.com",
    "canary.discord.com",
    "discordapp.com",
    "cdn.discordapp.com",
    "media.discordapp.net",
    "images-ext-1.discordapp.net",
    "images-ext-2.discordapp.net",
    "router.discordapp.net",
    "status.discord.com",
    "discordstatus.com",
    # mesajlasma ve ses
    "discord.gg",
    "gateway.discord.gg",
    "gateway-us-east1-b.discord.gg",
    "gateway-us-east1-c.discord.gg",
    "gateway-us-east1-d.discord.gg",
    "remote-auth-gateway.discord.gg",
    "latency.discord.media",
)


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


# latin-1 her bayti birebir karsilar. Dosyada kullanicinin baska bir kodlamayla
# yazdigi satirlar olabilir; UTF-8 varsayip geri yazmak onlari bozardi.
_ENCODING = "latin-1"


def _read(path=HOSTS_PATH):
    """Dosyayi okur; yoksa bos doner.

    Dosya var ama okunamiyorsa (antivirus kilidi gibi) istisna yukari cikar:
    "bos" sayip uzerine yazmak kullanicinin kayitlarini silerdi.
    """
    if not os.path.exists(path):
        return ""
    with open(path, encoding=_ENCODING, newline="") as fh:
        return fh.read()


def _write(path, text):
    """Dosyayi yazar; salt okunur isaretliyse gecici olarak kaldirir."""
    mode = os.stat(path).st_mode if os.path.exists(path) else None
    read_only = mode is not None and not mode & stat.S_IWRITE
    if read_only:
        os.chmod(path, mode | stat.S_IWRITE)
    try:
        with open(path, "w", encoding=_ENCODING, newline="") as fh:
            fh.write(text)
    finally:
        if read_only:
            os.chmod(path, mode)


def _strip_block(text):
    """Var olan discordpass blogunu metinden cikarir."""
    out, held, inside = [], [], False
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith(BEGIN[:30]):
            inside = True
            continue
        if inside:
            if stripped.startswith(END[:20]):
                inside, held = False, []
            elif not stripped.startswith("127."):
                held.append(line)       # bizim yazdigimiz bir satir degil
            continue
        out.append(line)
    # Bitis isareti silinmisse blogun sonunu bilemeyiz; kullanicinin
    # satirlarini atmak yerine geri koyuyoruz.
    return "".join(out + held)


def entries(path=HOSTS_PATH):
    """Bizim yazdigimiz (adres, alan_adi) ciftleri; blok yoksa None."""
    try:
        lines = [line.strip() for line in _read(path).splitlines()]
    except OSError:
        return None
    found = None
    for s in lines:
        if s.startswith(BEGIN[:30]):
            found = []
        elif found is not None:
            if s.startswith(END[:20]):
                break
            parts = s.split()
            if len(parts) >= 2 and not s.startswith("#"):
                found.append((parts[0], parts[1]))
    return found


def status(path=HOSTS_PATH):
    """(kurulu_mu, yonlendirilen_alan_adlari) dondurur."""
    found = entries(path)
    return found is not None, [name for _addr, name in found or ()]


def install(names=PINNED_HOSTS, path=HOSTS_PATH, log=print, address="127.0.0.1"):
    """Alan adlarini yerel dinleyiciye yonlendirir. Yonetici hakki gerekir."""
    if not is_admin():
        raise PermissionError(
            "hosts dosyasini degistirmek icin yonetici hakki gerekiyor.\n"
            "PowerShell'i 'Yonetici olarak calistir' ile acip komutu tekrarla.")

    text = _read(path)
    backup = path + ".discordpass-yedek"
    if not os.path.exists(backup):
        try:
            shutil.copy(path, backup)
            log("  hosts yedeklendi: %s" % backup)
        except OSError as exc:
            log("  yedek alinamadi (%s), yine de devam ediliyor" % exc)

    body = _strip_block(text)
    if body and not body.endswith("\n"):
        body += "\r\n"
    block = [BEGIN] + ["%s %s" % (address, name) for name in names] + [END]
    _write(path, body + "\r\n".join(block) + "\r\n")
    log("  %d alan adi %s adresine yonlendirildi" % (len(names), address))
    return len(names)


def remove(path=HOSTS_PATH, log=print):
    """discordpass blogunu kaldirir. Yonetici hakki gerekir."""
    if not is_admin():
        raise PermissionError(
            "hosts dosyasini degistirmek icin yonetici hakki gerekiyor.\n"
            "PowerShell'i 'Yonetici olarak calistir' ile acip komutu tekrarla.")
    text = _read(path)
    if BEGIN[:30] not in text:
        log("  hosts dosyasinda discordpass kaydi yok, degisiklik yapilmadi")
        return False
    _write(path, _strip_block(text))
    log("  hosts kayitlari kaldirildi")
    return True


def flush_dns(log=print):
    """Windows DNS onbellegini temizler (eski cevaplar takili kalmasin)."""
    try:
        subprocess.run(["ipconfig", "/flushdns"], capture_output=True, timeout=15,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        log("  DNS onbellegi temizlendi")
    except (OSError, subprocess.SubprocessError):
        pass
