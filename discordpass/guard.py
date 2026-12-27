"""hosts dosyasinin bekcisi.

hosts'u degistirmek yonetici hakki ister; programin geri kalani istemez. Butun
programi yonetici olarak calistirmak Discord'u da yonetici olarak baslatirdi.
Bunun yerine yalnizca bu isi yapan kucuk bir yardimci surec aciyoruz:

    arayuz (normal yetki)  --UAC-->  bekci (yonetici)
                                       hosts satirlarini ekler,
                                       arayuz yasadigi surece bekler,
                                       satirlari siler ve cikar

Bekci ayri bir surec oldugu icin arayuz cokse ya da Gorev Yoneticisi'nden
sonlandirilsa bile kayitlar temizlenir.

Durdurma isareti bir dosyadir: arayuz dosyayi silince bekci toparlanir. Yetkili
surec bu dosyaya YAZMAZ, yalnizca var olup olmadigina bakar.
"""

from __future__ import annotations

import ctypes
import ipaddress
import os
import subprocess
import sys
import tempfile
import time

from . import hostsfile

FLAG = "--hosts-bekcisi"
CLEAN_FLAG = "--hosts-temizle"

EXIT_OK = 0
EXIT_DENIED = 10        # hosts yazilamadi (yetki ya da antivirus)
EXIT_REVERTED = 11      # yazildi ama baska bir program geri aldi

STILL_ACTIVE = 259
ERROR_CANCELLED = 1223


class GuardError(Exception):
    """hosts yonlendirmesi kurulamadi. Mesaj dogrudan kullaniciya gosterilir."""


# ------------------------------------------------------------ yetkili taraf

def _alive(pid):
    """Surec yasiyor mu?

    OpenProcess yerine listeye bakiyoruz: onay baska bir yonetici hesabiyla
    verildiyse arayuzun surecini acmaya yetkimiz olmayabilir.
    """
    pids, used = (ctypes.c_uint32 * 8192)(), ctypes.c_uint32()
    ok = ctypes.windll.kernel32.K32EnumProcesses(
        pids, ctypes.sizeof(pids), ctypes.byref(used))
    return not ok or pid in pids[:used.value // 4]


def run(argv):
    """Bekci surecinin govdesi: argv = [ana_surec_no, isaret_dosyasi, adres]."""
    pid, flag, address = int(argv[0]), argv[1], argv[2]
    if not ipaddress.ip_address(address).is_loopback:
        return EXIT_DENIED

    def quiet(*_args):
        pass

    try:
        hostsfile.install(log=quiet, address=address)
    except OSError:
        return EXIT_DENIED
    try:
        hostsfile.flush_dns(log=quiet)
        time.sleep(0.3)
        if not hostsfile.status()[0]:
            return EXIT_REVERTED
        while os.path.exists(flag) and _alive(pid):
            time.sleep(0.4)
    finally:
        try:
            hostsfile.remove(log=quiet)
            hostsfile.flush_dns(log=quiet)
        except OSError:
            pass
    return EXIT_OK


def run_clean():
    """Onceki oturumdan kalan kayitlari siler."""
    try:
        hostsfile.remove(log=lambda *a: None)
        hostsfile.flush_dns(log=lambda *a: None)
    except OSError:
        return EXIT_DENIED
    return EXIT_OK


# ------------------------------------------------------------- arayuz tarafi

class _ShellExecuteInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32), ("fMask", ctypes.c_uint32),
        ("hwnd", ctypes.c_void_p), ("lpVerb", ctypes.c_wchar_p),
        ("lpFile", ctypes.c_wchar_p), ("lpParameters", ctypes.c_wchar_p),
        ("lpDirectory", ctypes.c_wchar_p), ("nShow", ctypes.c_int),
        ("hInstApp", ctypes.c_void_p), ("lpIDList", ctypes.c_void_p),
        ("lpClass", ctypes.c_wchar_p), ("hkeyClass", ctypes.c_void_p),
        ("dwHotKey", ctypes.c_uint32), ("hIcon", ctypes.c_void_p),
        ("hProcess", ctypes.c_void_p),
    ]


def self_command(*args):
    """Programin kendisini verilen argumanlarla calistiracak (exe, argumanlar)."""
    if getattr(sys, "frozen", False):
        return sys.executable, list(args)
    # Yetkili surecin calisma dizini System32 olur; paketi "-m" ile bulamaz.
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.isfile(exe):
        exe = sys.executable
    return exe, [os.path.join(root, "discordpass_app.py")] + list(args)


def _run_elevated(exe, args):
    """UAC istemiyle calistirir, surec tutamacini dondurur."""
    info = _ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040 | 0x00000400    # NOCLOSEPROCESS | FLAG_NO_UI
    info.lpVerb = "runas"
    info.lpFile = exe
    info.lpParameters = subprocess.list2cmdline(args)
    info.lpDirectory = os.path.dirname(exe)
    info.nShow = 0
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        if ctypes.get_last_error() == ERROR_CANCELLED:
            raise GuardError("Yönetici onayı verilmedi. Masaüstü modu için "
                             "açılan pencerede \"Evet\" demen gerekiyor.")
        raise GuardError("Yönetici onayı istenemedi (hata %d)."
                         % ctypes.get_last_error())
    return info.hProcess


def clean():
    """Kalan kayitlari yonetici onayiyla siler."""
    process = ctypes.c_void_p(_run_elevated(*self_command(CLEAN_FLAG)))
    ctypes.windll.kernel32.WaitForSingleObject(process, 20000)
    ctypes.windll.kernel32.CloseHandle(process)
    if hostsfile.status()[0]:
        raise GuardError("hosts dosyası temizlenemedi. Antivirüs programın bu "
                         "dosyayı koruyor olabilir.")


class HostsGuard:
    """Bekciyi baslatan ve durduran taraf."""

    def __init__(self):
        self._flag = None
        self._process = None

    def start(self, address="127.0.0.1", timeout=25):
        fd, self._flag = tempfile.mkstemp(prefix="discordpass-", suffix=".acik")
        os.close(fd)
        try:
            exe, args = self_command(FLAG, str(os.getpid()), self._flag, address)
            self._process = _run_elevated(exe, args)
            self._wait_ready([(address, name) for name in hostsfile.PINNED_HOSTS],
                             timeout)
        except BaseException:
            self.stop()
            raise

    def _wait_ready(self, expected, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            code = self._exit_code()
            if code == EXIT_REVERTED:
                raise GuardError("hosts kaydı yazıldı ama hemen geri alındı. "
                                 "Antivirüs programın hosts dosyasını koruyor olabilir.")
            if code is not None:
                raise GuardError("hosts dosyasına yazılamadı. Antivirüs "
                                 "programın bu dosyayı koruyor olabilir.")
            if hostsfile.entries() == expected:
                time.sleep(0.6)         # DNS onbellegi temizlensin
                if self._exit_code() is None:
                    return
                continue
            time.sleep(0.15)
        raise GuardError("hosts yönlendirmesi zamanında kurulamadı.")

    def _exit_code(self):
        """Bekci hala calisiyorsa None."""
        code = ctypes.c_uint32()
        k32 = ctypes.windll.kernel32
        k32.GetExitCodeProcess(ctypes.c_void_p(self._process), ctypes.byref(code))
        return None if code.value == STILL_ACTIVE else code.value

    def stop(self, timeout=8):
        """Bekciye toparlanmasini soyler ve bitmesini bekler."""
        if self._flag:
            try:
                os.remove(self._flag)
            except OSError:
                pass
            self._flag = None
        if self._process:
            k32 = ctypes.windll.kernel32
            k32.WaitForSingleObject(ctypes.c_void_p(self._process),
                                    int(timeout * 1000))
            k32.CloseHandle(ctypes.c_void_p(self._process))
            self._process = None
