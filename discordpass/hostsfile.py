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

BEGIN = "# >>> discordpass baslangic - elle duzenleme, kaldirmak icin: python -m discordpass hosts --kaldir"
END = "# <<< discordpass bitis"

HOSTS_PATH = os.path.join(
    os.environ.get("SystemRoot", r"C:\Windows"),
    "System32", "drivers", "etc", "hosts")

# hosts dosyasi joker karakter desteklemez, bu yuzden masaustu istemcisinin
# konustugu sabit alan adlarini tek tek yaziyoruz. Sesli sohbet sunuculari
# (*.discord.media) dinamik uretildigi icin buraya giremez; onlar zaten UDP
# uzerinden ve SNI tasimadan calisir, dolayisiyla DPI'in yakalayacagi bir sey
# yoktur.
PINNED_HOSTS = (
    "discord.com",
    "discordapp.com",
    "www.discord.com",
    "updates.discord.com",
    "status.discord.com",
    "cdn.discordapp.com",
    "media.discordapp.net",
    "images-ext-1.discordapp.net",
    "images-ext-2.discordapp.net",
    "discord.gg",
    "gateway.discord.gg",
    "remote-auth-gateway.discord.gg",
    "latency.discord.media",
    "router.discordapp.net",
    "discordstatus.com",
)


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def _read(path=HOSTS_PATH):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _strip_block(text):
    """Var olan discordpass blogunu metinden cikarir."""
    out, inside = [], False
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith(BEGIN[:30]):
            inside = True
            continue
        if inside:
            if stripped.startswith(END[:20]):
                inside = False
            continue
        out.append(line)
    return "".join(out)


def status(path=HOSTS_PATH):
    """(kurulu_mu, yonlendirilen_alan_adlari) dondurur."""
    text = _read(path)
    if BEGIN[:30] not in text:
        return False, []
    names, inside = [], False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(BEGIN[:30]):
            inside = True
            continue
        if inside:
            if s.startswith(END[:20]):
                break
            parts = s.split()
            if len(parts) >= 2 and not s.startswith("#"):
                names.append(parts[1])
    return True, names


def install(entries=PINNED_HOSTS, path=HOSTS_PATH, log=print):
    """Alan adlarini 127.0.0.1'e yonlendirir. Yonetici hakki gerekir."""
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
        body += "\n"
    block = [BEGIN]
    for name in entries:
        block.append("127.0.0.1 %s" % name)
    block.append(END)
    new = body + "\n".join(block) + "\n"

    with open(path, "w", encoding="utf-8") as fh:
        fh.write(new)
    log("  %d alan adi 127.0.0.1'e yonlendirildi" % len(entries))
    return len(entries)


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
    body = _strip_block(text)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body)
    log("  hosts kayitlari kaldirildi")
    return True


def flush_dns(log=print):
    """Windows DNS onbellegini temizler (eski cevaplar takili kalmasin)."""
    import subprocess
    try:
        subprocess.run(["ipconfig", "/flushdns"], capture_output=True, timeout=15,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        log("  DNS onbellegi temizlendi")
    except (OSError, subprocess.SubprocessError):
        pass
