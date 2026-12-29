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
    t.sendall(("GET %s?%s HTTP/1.0\r\nHost: %s\r\nUser-Agent: Mozilla/5.0\r\nConnection: close\r\n\r\n" % (u.path, u.query, u.hostname)).encode())
    got = bytearray(); n = 0
    while n < limit and (d := t.recv(65536)):
        n += len(d)
        if len(got) < 3_000_000: got += d
    t.close(); return n, bytes(got)
def server(p):
    s = ProxyServer(cfg, log=lambda m: None, resolver=res, pacer=p); s.bind(tries=5); s.start(); return s
plain = server(None)
body = get(plain, "https://updates.discord.com/distributions/app/manifests/latest?channel=stable&platform=win&arch=x64", 1 << 24)[1]
url = json.loads(body.split(b"\r\n\r\n", 1)[1])["full"]["url"]
print("dosya", url.split("/")[2], "bosta", ["%.0f" % probe() for _ in range(5)], flush=True)
import threading
def trial(label, before=None, at64=None, later=None):
    """Programdaki sira: 64 KB serbest, sonra saniyede 1 MB okunur."""
    u = urllib.parse.urlsplit(url); raw = socket.socket()
    if before: raw.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, before)
    raw.connect((res.resolve(u.hostname)[0], 443))
    t = ssl.create_default_context().wrap_socket(raw, server_hostname=u.hostname)
    t.sendall(("GET %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: Mozilla/5.0\r\n\r\n" % (u.path, u.hostname)).encode())
    n = 0
    while n < 65536: n += len(t.recv(16384))
    if at64: t.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, at64)
    def pace(sec):
        start, m = time.monotonic(), 0
        while time.monotonic() - start < sec:
            m += len(t.recv(16384)); time.sleep(max(0, start + m / 1e6 - time.monotonic()))
    pace(3)
    if later:
        t.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, later); start = time.monotonic(); m = 0
        while m < 20_000_000: m += len(t.recv(65536))
        out.append("%-34s sonra buyuyunce %.0f Mbit/s" % (label, m * 8 / (time.monotonic() - start) / 1e6)); return
    time.sleep(1)
    fd = socket.socket(fileno=t.detach()); fd.setblocking(False); left = 0
    try:
        while d := fd.recv(65536): left += len(d)
    except BlockingIOError: pass
    out.append("%-34s biriken %d KB" % (label, left // 1024)); fd.close()
out = []
jobs = [("sinirsiz",), ("64 KB'tan sonra 48 KB", None, 49152), ("baglanmadan once 48 KB", 49152), ("baglanmadan once 256 KB", 262144),
        ("once 1 MB, 64 KB'tan sonra 48 KB", 1 << 20, 49152), ("once 256 KB, sonra 48 KB", 262144, 49152),
        ("once 48 KB, sonra 1 MB", 49152, None, 1 << 20), ("once 1 MB, 48 KB, sonra 1 MB", 1 << 20, 49152, 1 << 20), ("64 KB'tan sonra 48 KB, sonra 1 MB", None, 49152, 1 << 20)]
ts = [threading.Thread(target=trial, args=j) for j in jobs]
[t.start() for t in ts]; [t.join(40) for t in ts]; print("\n".join(sorted(out)), flush=True)
os._exit(0)
