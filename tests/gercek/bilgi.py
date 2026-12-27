"""Gercek Discord'un guncelleme ayarlarini nasil okudugunu dosyalarindan cikarir."""
import glob
import os
import re
import socket
import ssl
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
root = os.path.join(os.environ["LOCALAPPDATA"], "Discord")
for base, _dirs, files in os.walk(root):
    for f in files:
        if f.endswith(".asar"):
            print("ASAR", os.path.join(base, f)[len(root):], os.path.getsize(os.path.join(base, f)))
seen = set()
for path in glob.glob(root + r"\app-*\resources\*.asar") + glob.glob(root + r"\app-*\modules\*\*\*.asar"):
    text = open(path, "rb").read().decode("utf-8", "replace")
    print("=====", path[len(root):])
    for word in ("UPDATE_ENDPOINT", "externally modified", "UPDATE_CHECK_DEADLINE", "SKIP_HOST_UPDATE",
                 "updates.discord.com", "settings.json", "launcher_settings"):
        for m in list(re.finditer(re.escape(word), text))[:6]:
            piece = re.sub(r"\s+", " ", text[max(0, m.start() - 260):m.end() + 330])
            if piece[200:320] in seen:
                continue
            seen.add(piece[200:320])
            print("--", word, "@", m.start(), ":", piece)
for path in glob.glob(root + r"\*.exe") + glob.glob(root + r"\app-*\updater.node"):
    data = open(path, "rb").read()
    print("=====", path[len(root):], len(data))
    for word in (b"launcher_settings", b"UPDATE_ENDPOINT", b"update_endpoint", b"updates.discord.com", b"127.0.0.1", b"localhost"):
        for m in list(re.finditer(re.escape(word), data))[:4]:
            print("--", word.decode(), ":", re.sub(rb"[^ -~]+", b"|", data[max(0, m.start() - 160):m.end() + 200]).decode())
for path in glob.glob(os.path.join(os.environ["APPDATA"], "discord", "*.json")) + glob.glob(os.path.join(os.environ["APPDATA"], "discord", "*.toml")):
    print("DOSYA", path, open(path, encoding="utf-8", errors="replace").read()[:600])
for host in ("updates.discord.com", "stable.dl2.discordapp.net", "dl.discordapp.net"):
    ctx = ssl.create_default_context()
    try:
        with ctx.wrap_socket(socket.create_connection((host, 443), 10), server_hostname=host) as s:
            print("TLS", host, s.version(), s.cipher()[0])
            for c in s.get_unverified_chain():
                info = ssl._ssl.Certificate.get_info
                d = info(ssl._ssl.enum_certificates and c) if not isinstance(c, bytes) else None
                print("   ", d and (d.get("subject"), d.get("issuer")) or len(c))
    except Exception as exc:
        print("TLS", host, type(exc).__name__, exc)
