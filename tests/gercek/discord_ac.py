"""Gercek Discord'u programin masaustu oturumuyla acar ve guncelleyiciyi izler.

GitHub'in Windows makinesinde calisir (derleme disi, elle bakilacak deneme).
"""
import base64
import glob
import io
import os
import re
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from PIL import ImageGrab                        # noqa: E402

from discordpass import launcher, relay, session  # noqa: E402
from discordpass.config import Config           # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
START = time.monotonic()
LOGS = os.path.join(os.environ["APPDATA"], "discord", "logs")


def say(*parts, **kw):
    print("%6.1f" % (time.monotonic() - START), *parts, flush=True, **kw)


# Ortam: HIZ        toplam indirme siniri (bayt/sn)
#        SERTIFIKA  1 ise yanitinda acik "discord" adi gecen baglanti donar
#        KOPRU      0 ise guncelleme koprusu, SURE 0 ise emniyet suresi kapali
RATE = int(os.environ.get("HIZ") or 0)
CENSOR = os.environ.get("SERTIFIKA") == "1"
if os.environ.get("KOPRU") == "0":
    def refuse(self, timeout=0):
        raise OSError("deneme icin kapali")
    session.UpdateBridge.check = refuse
if os.environ.get("SURE") == "0":
    real_edit = launcher._edit_settings

    def edit(path, change):
        def without(data):
            change(data)
            data.pop(launcher.DEADLINE, None)
        return real_edit(path, without)
    launcher._edit_settings = edit
gate = threading.Lock()
names = {}          # sunucu soketi -> alan adi
frozen = set()


def hello_info(data):
    """Istemcinin TLS surumleri ve ALPN'i."""
    out = ["%d bayt" % len(data)]
    p = 5 + 4 + 2 + 32
    try:
        p += 1 + data[p]
        p += 2 + int.from_bytes(data[p:p + 2], "big")
        p += 1 + data[p] + 2
        while p + 4 <= len(data):
            kind, size = int.from_bytes(data[p:p + 2], "big"), int.from_bytes(data[p + 2:p + 4], "big")
            body = data[p + 4:p + 4 + size]
            if kind == 43:
                out.append("surumler " + body[1:].hex(" ", 2))
            if kind == 16:
                out.append("alpn %r" % body[2:])
            p += 4 + size
    except IndexError:
        out.append("?")
    return ", ".join(out)


real_open = relay.Dialer.open


def dialer_open(self, host, port, first):
    say("   hello", host, hello_info(first) if port == 443 else "http")
    s, reply, strategy = real_open(self, host, port, first)
    names[s.fileno()] = host
    frozen.discard(s.fileno())
    if CENSOR and b"discord" in reply:
        reply = reply[:reply.index(b"discord")]
        frozen.add(s.fileno())
        say("   donduruldu (sertifika acik gitti)", host)
    return s, reply, strategy


relay.Dialer.open = dialer_open


def shot(label):
    try:
        im = ImageGrab.grab()
        w, h = im.size
        im = im.crop((w // 2 - 330, h // 2 - 240, w // 2 + 330, h // 2 + 240)).resize((440, 320))
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=55)
        print("RESIM %s %s" % (label, base64.b64encode(buf.getvalue()).decode()), flush=True)
    except OSError as exc:
        say("ekran alinamadi", exc)


# her tunelin ne kadar veri tasidigini gorelim
real_pump = relay.pump


def pump(a, b, ready=None):
    began = time.monotonic()
    counts = [0, 0]
    host = names.get(b.fileno(), "?")

    class Counting:
        def __init__(self, sock, slot):
            self.sock, self.slot = sock, slot

        def recv(self, n):
            data = self.sock.recv(n)
            if self.slot == 1:
                if RATE:
                    with gate:
                        time.sleep(len(data) / RATE)
                if CENSOR and (self.sock.fileno() in frozen or b"discord" in data):
                    if self.sock.fileno() not in frozen:
                        say("   donduruldu (sertifika acik gitti)", host)
                    while True:
                        time.sleep(1)
                        self.sock.getpeername()
            counts[self.slot] += len(data)
            return data

        def __getattr__(self, name):
            return getattr(self.sock, name)
    try:
        peer = b.getpeername()[0]
    except OSError:
        peer = "?"
    result = real_pump(Counting(a, 0), Counting(b, 1), ready)
    say("   tunel bitti %s %s: giden %d, gelen %d, %.1f sn" % (host, peer, *counts, time.monotonic() - began))
    return result


relay.pump = pump


def curl(tls, url):
    out = subprocess.run(["curl.exe", "-4", "-s", "-o", "NUL", "-m", "20", "--tls-max", tls, "-w",
                          "kod=%{http_code} boyut=%{size_download} tls=%{time_appconnect} toplam=%{time_total} ip=%{remote_ip} %{errormsg}",
                          url], capture_output=True, text=True)
    say("curl TLS", tls, url[:44], out.stdout.strip())


cfg = Config()
cfg.strategy = sys.argv[1] if len(sys.argv) > 1 else cfg.strategy
say("yontem", cfg.strategy)
for old in glob.glob(os.path.join(LOGS, "Discord_updater*")):
    os.remove(old)
s = session.Session(cfg, session.DESKTOP, log=lambda m: say("OTURUM", m), engine_log=lambda m: say("MOTOR", m))
s.start()
urls = ("https://updates.discord.com/distributions/app/manifests/latest?channel=stable&platform=win&arch=x64",
        "https://stable.dl2.discordapp.net/")
threads = [threading.Thread(target=curl, args=(t, u)) for u in urls for t in ("1.2", "1.3")]
if not RATE and not CENSOR:
    [t.start() for t in threads]
seen = 0
next_shot = 4
began = time.monotonic()
end = time.monotonic() + (45 if CENSOR else 60)
while time.monotonic() < end:
    time.sleep(1)
    if time.monotonic() - began > next_shot:
        shot("%02d" % next_shot)
        next_shot += 12
    for path in glob.glob(os.path.join(LOGS, "Discord_updater_rCURRENT.log")):
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
        for line in lines[seen:]:
            if re.search(r"updater_client::db|Module to be|updater_client\]:   |received command|Install of module|Requesting installation", line):
                continue
            say("DISCORD", re.sub(r"^\[[^\]]*\] ", "", line)[:420])
        seen = len(lines)
for path in glob.glob(os.path.join(LOGS, "*")):
    say("dosya", os.path.basename(path), os.path.getsize(path))
    if "updater" not in path.lower():
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if re.search("splash|update", line, re.I) and '"progress":0.' not in line:
                    say("  KAYIT", line.strip()[:260])
say("ulasilan", s.stats.snapshot())
settings = os.path.join(os.environ["APPDATA"], "discord", "settings.json")
say("ayar (acikken)", open(settings, encoding="utf-8").read())
exe = os.path.join(os.environ["LOCALAPPDATA"], "Discord", "Discord.exe")
if CENSOR and os.path.isfile(exe):
    say("KISAYOL: kullanici Discord'u kapatip kisayoldan aciyor")
    launcher.close_discord("Discord")
    launcher._spawn([exe])
    for i in (12, 24):
        time.sleep(12)
        shot("k%d" % i)
s.stop()
time.sleep(1)
say("ayar (kesince)", open(settings, encoding="utf-8").read())
say("gunluk", *launcher.updater_log(), sep="\n       ")
os._exit(0)
