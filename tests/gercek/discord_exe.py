"""Paketlenmis exe'yi ve iki kontrol durumunu gercek Discord'la dener."""
import base64
import glob
import io
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from PIL import ImageGrab                       # noqa: E402

from discordpass import launcher, session       # noqa: E402
from discordpass.config import Config           # noqa: E402

AD, START = os.environ["AD"], time.monotonic()
SETTINGS = os.path.join(os.environ["APPDATA"], "discord", "settings.json")


def say(*parts):
    print("%6.1f" % (time.monotonic() - START), *parts, flush=True)


def shot(label):
    im = ImageGrab.grab()
    im.thumbnail((900, 700))
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=60)
    print("RESIM %s %s" % (label, base64.b64encode(buf.getvalue()).decode()), flush=True)


def settings():
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            return re.sub(r"\s+", " ", fh.read())
    except OSError as exc:
        return exc


def splash():
    out = []
    for path in glob.glob(os.path.join(os.environ["APPDATA"], "discord", "logs", "*.log")):
        with open(path, encoding="utf-8", errors="replace") as fh:
            out += re.findall(r'onStateUpdate: \{"status":"([\w-]+)"|(splashScreen: [^\n]{0,160})', fh.read())
    flat = [a or b for a, b in out]
    return [x for i, x in enumerate(flat) if not i or x != flat[i - 1]]


def watch(seconds, label):
    for i in range(1, 4):
        time.sleep(seconds / 3)
        shot("%s%d" % (label, i))
        say("acilis ekrani", splash())


if AD.startswith("exe"):
    p = subprocess.Popen([r"dist\discordpass.exe", "--guncellendi", "1", "baglan"])
    watch(54, "a")
    say("ayar", settings())
    say("gunluk\n   ", "\n    ".join(launcher.updater_log(lines=8)))
    subprocess.run(["taskkill", "/F", "/T", "/IM", "discordpass.exe"], capture_output=True)
    time.sleep(2)
    with open(os.path.join(os.environ["SystemRoot"], r"System32\drivers\etc\hosts")) as fh:
        say("cokmeden sonra hosts temiz:", "discord.com" not in fh.read(), "ayar", settings())
    launcher.restore_updates()
    say("yeniden acilinca ayar", settings())
elif AD == "kopru-sonra-sure":
    log = lambda m: say("OTURUM", m)            # noqa: E731
    s = session.Session(Config(), session.DESKTOP, log=log, engine_log=lambda m: None)
    s.start()
    watch(24, "a")
    s.stop()
    # Liste artik alinamiyor: adres bosluga gidiyor, yalnizca sure var.
    say("--- ikinci acilis, guncelleme sunucusu yanitsiz")
    session.UpdateBridge.check = lambda self, timeout=0: (_ for _ in ()).throw(OSError("deneme"))
    from discordpass import relay
    real = relay.Dialer.open

    def dead(self, host, port, first):
        if host == "updates.discord.com":
            time.sleep(4)
            raise OSError("deneme: engelli")
        return real(self, host, port, first)
    relay.Dialer.open = dead
    s = session.Session(Config(), session.DESKTOP, log=log, engine_log=lambda m: None)
    s.start()
    watch(42, "b")
    say("gunluk\n   ", "\n    ".join(launcher.updater_log(lines=8)))
    s.stop()
else:
    exe = launcher.find_discord()[0][1]
    say("programsiz", exe)
    launcher._spawn([exe])
    watch(30, "a")
    say("gunluk\n   ", "\n    ".join(launcher.updater_log(lines=8)))
os._exit(0)
