"""GECICI: hiz ayari gercek Windows'ta ve gercek Discord sunucusuyla."""
import json, os, socket, ssl, struct, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from discordpass import pacer, session
from discordpass.config import Config
from discordpass.doh import DohResolver
from discordpass.proxy import ProxyServer
cfg = Config(); res = DohResolver(cfg.doh_servers)
def probe(): return session.ping(res.resolve(session.PING_HOST)[0])
def get(proxy, url, limit, first=None):
    u = urllib.parse.urlsplit(url); h = u.hostname.encode()
    s = socket.create_connection(proxy.address); s.sendall(b"\5\1\0"); s.recv(2)
    s.sendall(b"\5\1\0\3" + bytes([len(h)]) + h + struct.pack(">H", 443)); s.recv(10)
    t = ssl.create_default_context().wrap_socket(s, server_hostname=u.hostname)
    t.sendall(("GET %s?%s HTTP/1.1\r\nHost: %s\r\nUser-Agent: Mozilla/5.0\r\nConnection: close\r\n\r\n" % (u.path, u.query, u.hostname)).encode())
    got = bytearray(); n = 0
    while n < limit and (d := t.recv(65536)):
        n += len(d)
        if len(got) < 3_000_000: got += d
    t.close(); return n, bytes(got)
def server(p):
    s = ProxyServer(cfg, log=lambda m: None, resolver=res, pacer=p); s.bind(tries=5); s.start(); return s
plain = server(None)
body = get(plain, "https://updates.discord.com/distributions/app/manifests/latest?channel=stable&platform=win&arch=x64", 1 << 24)[1]
url = json.loads(body[body.index(b"{"):body.rindex(b"}") + 1])["full"]["url"]
print("dosya", url.split("/")[2], "bosta", ["%.0f" % probe() for _ in range(5)], flush=True)
def run(label, prx):
    c, t = time.process_time(), time.monotonic(); n, _ = get(prx, url, 60_000_000); d = time.monotonic() - t
    print("%-14s %.0f MB, %.0f Mbit/s, islemci %%%.0f" % (label, n / 1e6, n * 8 / d / 1e6, 100 * (time.process_time() - c) / d), flush=True)
run("ayarsiz", plain)
p = pacer.Pacer(probe); [p.idle_sample(probe()) for _ in range(10)]; prx = server(p)
run("ayarli 1", prx); print("  hiz siniri %.0f Mbit/s" % (p.down.rate * 8 / 1e6)); time.sleep(1); run("ayarli 2", prx); print("  hiz siniri %.0f Mbit/s" % (p.down.rate * 8 / 1e6))
# okumayi birakinca cekirdek ne kadar biriktiriyor?
u = urllib.parse.urlsplit(url)
for size in (None, 49152, 262144):
    raw = socket.create_connection((res.resolve(u.hostname)[0], 443)); t = ssl.create_default_context().wrap_socket(raw, server_hostname=u.hostname)
    t.sendall(("GET %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: Mozilla/5.0\r\n\r\n" % (u.path, u.hostname)).encode())
    n = 0
    while n < 3_000_000: n += len(t.recv(16384))
    if size: t.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, size)
    for _ in range(40): t.recv(16384)       # eski birikmis bosalsin
    n = 0
    end = time.monotonic() + 1.0
    while time.monotonic() < end: n += len(t.recv(16384)); time.sleep(0.02)
    time.sleep(1.5)
    fd = socket.socket(fileno=t.detach()); fd.setblocking(False); left = 0
    try:
        while d := fd.recv(65536): left += len(d)
    except BlockingIOError: pass
    print("SO_RCVBUF %-7s biriken %d KB" % (size, left // 1024), flush=True); fd.close()
os._exit(0)
