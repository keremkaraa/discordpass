"""Gercek Discord'un ayar dosyasini ve kok baslaticisini inceler."""
import glob
import json
import os
import re
import sys
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
root = os.path.join(os.environ["LOCALAPPDATA"], "Discord")
for path in glob.glob(root + r"\app-*\resources\app.asar"):
    text = open(path, "rb").read().decode("utf-8", "replace")
    at = text.index('OBSOLETED_SETTINGS=["USE_NEW_UPDATER"')
    print("-- AYAR", re.sub(r"\s+", " ", text[at:at + 2600]))
    for m in list(re.finditer("splashFailOpenAttempted|updateCheckDeadlineMs", text))[:12]:
        print("-- SURE", m.start(), re.sub(r"\s+", " ", text[max(0, m.start() - 200):m.end() + 420]))
    for m in list(re.finditer("LAUNCHER_SETTINGS_FILE", text))[:8]:
        print("-- TOML", m.start(), re.sub(r"\s+", " ", text[max(0, m.start() - 200):m.end() + 420]))
url = "https://updates.discord.com/distributions/app/manifests/latest?channel=stable&platform=win&arch=x64&platform_version=10.0.26100&client_version=101316"
with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})) as r:
    print("-- LISTE", r.status, dict(r.headers))
    body = r.read().decode()
print("-- ADRESLER", sorted(set(re.findall(r"https?://[^/\"]+/", body))), len(body))
print("-- BAS", body[:500])
print("-- ALANLAR", list(json.loads(body)))
