"""Gercek Discord'u programin masaustu oturumuyla acar ve guncelleyiciyi izler.

GitHub'in Windows makinesinde calisir (derleme disi, elle bakilacak deneme).
"""
import glob
import os
import re
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from discordpass import relay, session          # noqa: E402
from discordpass.config import Config           # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
START = time.monotonic()
LOGS = os.path.join(os.environ["APPDATA"], "discord", "logs")


def say(*parts):
    print("%6.1f" % (time.monotonic() - START), *parts, flush=True)


# her tunelin ne kadar veri tasidigini gorelim
real_pump = relay.pump


def pump(a, b):
    began = time.monotonic()
    counts = [0, 0]

    class Counting:
        def __init__(self, sock, slot):
            self.sock, self.slot = sock, slot

        def recv(self, n):
            data = self.sock.recv(n)
            counts[self.slot] += len(data)
            return data

        def __getattr__(self, name):
            return getattr(self.sock, name)
    try:
        peer = b.getpeername()[0]
    except OSError:
        peer = "?"
    real_pump(Counting(a, 0), Counting(b, 1))
    say("   tunel bitti %s: giden %d, gelen %d, %.1f sn" % (peer, *counts, time.monotonic() - began))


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
[t.start() for t in threads]
seen = 0
end = time.monotonic() + 75
while time.monotonic() < end:
    time.sleep(1)
    for path in glob.glob(os.path.join(LOGS, "Discord_updater_rCURRENT.log")):
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
        for line in lines[seen:]:
            say("DISCORD", re.sub(r"^\[[^\]]*\] ", "", line)[:420])
        seen = len(lines)
say("ulasilan", s.stats.snapshot())
s.stop()
