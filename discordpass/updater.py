"""Yeni surum denetimi ve programin kendini guncellemesi.

GitHub'daki son yayina bakilir. Yeni surum varsa exe programin yanina iner,
GitHub'in bildirdigi SHA-256 ozetiyle karsilastirilir ve calisan dosyayla yer
degistirir:

    discordpass.exe.yeni   inen dosya
    discordpass.exe.eski   bir onceki surum; yeni surum acilinca siler

Windows calisan bir exe'nin silinmesine izin vermez ama adinin degismesine
verir; ayri bir kurulum programi gerekmemesinin nedeni bu.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import namedtuple

from . import __version__

REPO = "keremkaraa/discordpass"
ASSET = "discordpass.exe"
API = "https://api.github.com/repos/%s/releases/latest" % REPO
PAGE = "https://github.com/%s/releases/latest" % REPO
DOWNLOADS = "https://github.com/%s/releases/download/" % REPO

FLAG = "--guncellendi"      # yeni surum bununla acilir: [eski surec no, "baglan"]
CREATE_NO_WINDOW = 0x08000000

Release = namedtuple("Release", "version url size sha256")


class UpdateError(Exception):
    """Guncelleme yapilamadi. Mesaj dogrudan kullaniciya gosterilir."""


# ---------------------------------------------------------------- denetim

def _key(version):
    """"1.10.0" -> (1, 10); sondaki sifirlar sayilmaz."""
    parts = [int(n) for n in re.findall(r"\d+", version)]
    while parts and not parts[-1]:
        parts.pop()
    return tuple(parts)


def _curl(url):
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                       "System32", "curl.exe")
    process = subprocess.Popen(
        [exe, "-fsSL", "--proto", "=https", "--connect-timeout", "20",
         "-A", "discordpass", url],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0)
    with process:
        while True:
            chunk = process.stdout.read(65536)
            if not chunk:
                break
            yield chunk
    if process.returncode:
        raise OSError("curl hatasi %d" % process.returncode)


def _fetch(url):
    """Adresin icerigini parca parca verir."""
    request = urllib.request.Request(url, headers={"User-Agent": "discordpass"})
    try:
        response = urllib.request.urlopen(request, timeout=20)
    except urllib.error.URLError as exc:
        if not isinstance(exc.reason, ssl.SSLCertVerificationError):
            raise
        # Windows kok sertifikalarin bir kismini ancak ilk gerektiginde indirir
        # ve Python bunu tetiklemez. Windows'un kendi curl'u tetikler;
        # dogrulama orada da acik.
        yield from _curl(url)
        return
    with response:
        while True:
            chunk = response.read(65536)
            if not chunk:
                return
            yield chunk


def check(current=__version__):
    """Kurulabilir yeni bir yayin varsa Release, yoksa None. Ag hatasi disari cikar.

    Yayin acildiktan sonra exe birkac dakika sonra eklenir (derle.yml). O ana
    kadar yeni surum yokmus gibi davranilir; sonraki denetimde gorulur.
    """
    data = json.loads(b"".join(_fetch(API)))
    version = data["tag_name"].lstrip("vV")
    if _key(version) <= _key(current):
        return None
    for asset in data.get("assets", ()):
        kind, _, digest = (asset.get("digest") or "").partition(":")
        if (asset["name"] == ASSET and kind == "sha256"
                and asset["browser_download_url"].startswith(DOWNLOADS)):
            return Release(version, asset["browser_download_url"],
                           asset["size"], digest.lower())
    return None


def can_install():
    """Kaynaktan calisirken degistirilecek bir exe yok, yalnizca sayfa acilabilir."""
    return bool(getattr(sys, "frozen", False))


# ------------------------------------------------------------ indirme, kurma

def _remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def download(release, progress=lambda percent: None):
    """Yeni exe'yi indirip dogrular, dosya yolunu dondurur."""
    path = sys.executable + ".yeni"
    digest, done, shown = hashlib.sha256(), 0, -1
    try:
        with open(path, "wb") as out:
            for chunk in _fetch(release.url):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if done > release.size:
                    break
                if done * 100 // release.size != shown:
                    shown = done * 100 // release.size
                    progress(shown)
    except PermissionError as exc:
        _remove(path)
        raise UpdateError("Programın bulunduğu klasöre yazılamıyor. Programı "
                          "başka bir klasöre taşıyıp yeniden dene.") from exc
    except OSError as exc:
        _remove(path)
        raise UpdateError("Güncelleme indirilemedi. İnternet bağlantını "
                          "kontrol edip yeniden dene.") from exc
    if done != release.size or digest.hexdigest() != release.sha256:
        _remove(path)
        raise UpdateError("İnen dosya eksik ya da bozuk, kurulmadı. "
                          "Yeniden dene.")
    return path


def _replace(source, target, tries=15):
    """os.replace; antivirus yeni inen exe'yi tararken kisa sure kilitleyebilir."""
    while True:
        try:
            return os.replace(source, target)
        except PermissionError:
            tries -= 1
            if not tries:
                raise
            time.sleep(0.3)


def install(path, reconnect=False):
    """Inen exe'yi calisanin yerine koyar ve baslatir.

    Basarili donerse cagiran hemen kapanmali: exe degistigi icin bu surec
    paketinden artik yeni modul yukleyemez.
    """
    exe = sys.executable
    old = exe + ".eski"
    moved = False
    try:
        _replace(exe, old)
        moved = True
        _replace(path, exe)
        _start(exe, reconnect)
    except OSError as exc:
        if moved:
            _replace(old, exe)
        _remove(path)
        raise UpdateError("Güncelleme kurulamadı, eski sürüm duruyor. Antivirüs "
                          "programın engellemiş olabilir.") from exc


def _start(exe, reconnect):
    args = [exe, FLAG, str(os.getpid())] + ["baglan"] * bool(reconnect)
    process = subprocess.Popen(args, cwd=os.path.dirname(exe))
    # Yeni surum bizim kapanmamizi bekler; hemen kapandiysa acilamamistir.
    try:
        process.wait(2)
    except subprocess.TimeoutExpired:
        return
    raise OSError("yeni surum hemen kapandi (%d)" % process.returncode)


def wait_for_exit(pid, alive, timeout=20):
    """Guncellemeyi baslatan eski surecin kapanmasini bekler."""
    deadline = time.monotonic() + timeout
    while alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)


def clean_up(timeout=20):
    """Onceki guncellemeden kalan dosyalari siler."""
    if not getattr(sys, "frozen", False):
        return
    deadline = time.monotonic() + timeout
    while not all([_remove(sys.executable + end) for end in (".eski", ".yeni")]):
        if time.monotonic() > deadline:
            return
        time.sleep(0.5)
