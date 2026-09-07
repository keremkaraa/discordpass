"""discordpass grafik arayuzu.

Terminal estetigi: koyu zemin, neon vurgular, tek genislikli yazi tipi.
Tkinter kullanir - Python ile birlikte gelir, ek paket gerekmez.

Motor tarafi degismez; buradaki is yalnizca ProxyServer / SniProxy
orneklerini bir is parcaciginda calistirip durumlarini ekrana tasimak.
"""

from __future__ import annotations

import ctypes
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont

from . import hostsfile, launcher, probe
from .config import STRATEGY_HELP, Config
from .doh import DohResolver
from .proxy import PortBusy, ProxyServer, Stats
from .sniproxy import SniProxy

# ------------------------------------------------------------------- palet

BG = "#070a0f"          # ana zemin
PANEL = "#0d1219"       # panel zemini
EDGE = "#1b2430"        # cerceve
NEON = "#00ff9f"        # birincil vurgu
CYAN = "#00d4ff"        # ikincil vurgu
AMBER = "#ffc857"       # uyari
RED = "#ff2d55"         # hata
TEXT = "#c8d6e5"        # govde yazisi
DIM = "#4a5568"         # sonuk yazi

MONO = "Consolas"

TITLE = "D I S C O R D P A S S"
SUBTITLE = "// dpi atlatma  ·  yalnizca discord trafigi"


def is_frozen():
    return getattr(sys, "frozen", False)


def relaunch_as_admin(args=()):
    """Kendini yonetici haklariyla yeniden baslatir (UAC istemi cikar)."""
    try:
        if is_frozen():
            exe, params = sys.executable, " ".join(args)
        else:
            exe = sys.executable
            params = "-m discordpass.gui " + " ".join(args)
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
        return rc > 32
    except Exception:
        return False


class Led(tk.Canvas):
    """Kucuk durum lambasi."""

    def __init__(self, master, size=12, **kw):
        super().__init__(master, width=size, height=size, bg=PANEL,
                         highlightthickness=0, **kw)
        self._dot = self.create_oval(2, 2, size - 2, size - 2,
                                     fill=DIM, outline="")

    def set(self, color):
        self.itemconfig(self._dot, fill=color)


class App:
    def __init__(self, root):
        self.root = root
        self.cfg = Config.load()
        self.q = queue.Queue()
        self.stats = Stats()
        self.servers = []          # SniProxy listesi (sistem modu)
        self.socks = None          # ProxyServer (tarayici modu)
        self.running = False
        self.mode = tk.StringVar(value="tarayici")
        self.busy = False

        root.title("discordpass")
        root.configure(bg=BG)
        root.geometry("760x620")
        root.minsize(680, 560)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._build()
        self._refresh_hosts_badge()
        self.root.after(120, self._drain)
        self.log("hazir. mod sec ve BAGLAN'a bas.", CYAN)
        if not hostsfile.is_admin():
            self.log("yonetici degil - SISTEM modu icin yetki istenecek", DIM)

    # ------------------------------------------------------------- arayuz

    def _build(self):
        big = tkfont.Font(family=MONO, size=9)
        head = tkfont.Font(family=MONO, size=8)

        # ---- ust bant: banner + durum lambasi
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=16, pady=(12, 6))

        brand = tk.Frame(top, bg=BG)
        brand.pack(side="left")
        tk.Label(brand, text=TITLE, font=(MONO, 17, "bold"),
                 fg=NEON, bg=BG).pack(anchor="w")
        tk.Label(brand, text=SUBTITLE, font=(MONO, 8),
                 fg=DIM, bg=BG).pack(anchor="w", pady=(2, 0))

        status = tk.Frame(top, bg=BG)
        status.pack(side="right", anchor="n", pady=6)
        row = tk.Frame(status, bg=PANEL, padx=10, pady=6)
        row.pack()
        self.led = Led(row)
        self.led.pack(side="left", padx=(0, 8))
        self.state_lbl = tk.Label(row, text="KAPALI", font=(MONO, 10, "bold"),
                                  fg=DIM, bg=PANEL)
        self.state_lbl.pack(side="left")

        self._rule()

        # ---- mod secimi
        modf = tk.Frame(self.root, bg=BG)
        modf.pack(fill="x", padx=16, pady=(8, 4))
        tk.Label(modf, text="MOD", font=(MONO, 9, "bold"), fg=DIM,
                 bg=BG).pack(side="left", padx=(0, 14))

        for value, label, hint in (
            ("tarayici", "TARAYICI", "Chrome ayri profille acilir"),
            ("sistem", "SISTEM", "masaustu uygulamasi - yonetici"),
        ):
            rb = tk.Radiobutton(
                modf, text=label, value=value, variable=self.mode,
                font=(MONO, 9, "bold"), fg=TEXT, bg=BG, selectcolor=PANEL,
                activebackground=BG, activeforeground=NEON,
                highlightthickness=0, bd=0, command=self._on_mode)
            rb.pack(side="left", padx=(0, 6))
            tk.Label(modf, text=hint, font=(MONO, 8), fg=DIM,
                     bg=BG).pack(side="left", padx=(0, 18))

        # ---- eylem dugmeleri
        btns = tk.Frame(self.root, bg=BG)
        btns.pack(fill="x", padx=16, pady=(10, 6))

        self.main_btn = self._button(btns, "BAGLAN", self.toggle, NEON, wide=True)
        self.main_btn.pack(side="left")
        self._button(btns, "TESHIS", self.run_probe, CYAN).pack(side="left", padx=(10, 0))
        self.hosts_btn = self._button(btns, "HOSTS TEMIZLE", self.clean_hosts, AMBER)
        self.hosts_btn.pack(side="left", padx=(10, 0))

        self._rule()

        # ---- durum tablosu
        info = tk.Frame(self.root, bg=PANEL, padx=14, pady=10)
        info.pack(fill="x", padx=16, pady=(8, 6))
        self.vals = {}
        for i, (key, label) in enumerate((
            ("dns", "DNS"), ("strateji", "STRATEJI"),
            ("baglanti", "BAGLANTI"), ("hosts", "HOSTS"),
        )):
            tk.Label(info, text=label, font=(MONO, 8, "bold"), fg=DIM,
                     bg=PANEL).grid(row=i, column=0, sticky="w", pady=1)
            v = tk.Label(info, text="-", font=(MONO, 9), fg=TEXT, bg=PANEL,
                         anchor="w")
            v.grid(row=i, column=1, sticky="w", padx=(18, 0), pady=1)
            self.vals[key] = v
        info.grid_columnconfigure(1, weight=1)

        self.vals["dns"].config(text="%d DoH sunucusu hazir" % len(self.cfg.doh_servers))
        self.vals["strateji"].config(text=self.cfg.strategy)
        self.vals["baglanti"].config(text="0")

        # ---- kayit penceresi
        logf = tk.Frame(self.root, bg=BG)
        logf.pack(fill="both", expand=True, padx=16, pady=(6, 14))
        tk.Label(logf, text="> kayitlar", font=(MONO, 8, "bold"), fg=DIM,
                 bg=BG).pack(anchor="w", pady=(0, 4))

        wrap = tk.Frame(logf, bg=EDGE, padx=1, pady=1)
        wrap.pack(fill="both", expand=True)
        self.text = tk.Text(wrap, bg=PANEL, fg=TEXT, font=(MONO, 9),
                            bd=0, highlightthickness=0, wrap="none",
                            padx=10, pady=8, state="disabled")
        self.text.pack(side="left", fill="both", expand=True)
        sb = tk.Scrollbar(wrap, command=self.text.yview, bg=PANEL,
                          troughcolor=BG, bd=0, highlightthickness=0,
                          activebackground=DIM)
        sb.pack(side="right", fill="y")
        self.text.config(yscrollcommand=sb.set)
        for name, color in (("neon", NEON), ("cyan", CYAN), ("amber", AMBER),
                            ("red", RED), ("dim", DIM), ("text", TEXT)):
            self.text.tag_config(name, foreground=color)

    def _rule(self):
        tk.Frame(self.root, bg=EDGE, height=1).pack(fill="x", padx=16, pady=2)

    def _button(self, parent, label, cmd, color, wide=False):
        b = tk.Button(parent, text=label, command=cmd,
                      font=(MONO, 10, "bold"), fg=color, bg=PANEL,
                      activebackground=EDGE, activeforeground=color,
                      bd=0, highlightthickness=1, highlightbackground=EDGE,
                      padx=22 if wide else 14, pady=8, cursor="hand2")
        return b

    # -------------------------------------------------------------- kayit

    def log(self, msg, color=TEXT):
        tag = {NEON: "neon", CYAN: "cyan", AMBER: "amber",
               RED: "red", DIM: "dim"}.get(color, "text")
        self.q.put(("log", (str(msg), tag)))

    def _engine_log(self, msg):
        """Motorden gelen satirlari sadelestirip aktarir."""
        s = str(msg).strip()
        if not s:
            return
        if s.startswith("~"):
            self.q.put(("log", (s[1:].strip(), "neon")))
        elif s.startswith("x"):
            self.q.put(("log", (s[1:].strip(), "red")))
        elif s.startswith("."):
            return                                  # Discord disi trafik: sessiz
        else:
            self.q.put(("log", (s, "dim")))

    def _drain(self):
        """is parcaciklarindan gelen olaylari arayuze isler."""
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    line, tag = payload
                    self.text.config(state="normal")
                    self.text.insert("end", "[%s] " % time.strftime("%H:%M:%S"), "dim")
                    self.text.insert("end", line + "\n", tag)
                    if float(self.text.index("end-1c").split(".")[0]) > 500:
                        self.text.delete("1.0", "100.0")
                    self.text.see("end")
                    self.text.config(state="disabled")
                elif kind == "state":
                    self._set_state(*payload)
                elif kind == "busy":
                    self.busy = payload
                    self.main_btn.config(state="disabled" if payload else "normal")
                elif kind == "field":
                    key, value = payload
                    self.vals[key].config(text=value)
                elif kind == "btn":
                    text, color = payload
                    self.main_btn.config(text=text, fg=color)
                elif kind == "hosts":
                    self._refresh_hosts_badge()
        except queue.Empty:
            pass

        if self.running:
            s = self.stats.snapshot()
            self.vals["baglanti"].config(
                text="%d discord  /  %d diger" % (s["tunneled"], s["plain"]))
        self.root.after(160, self._drain)

    def _set_state(self, label, color):
        self.led.set(color)
        self.state_lbl.config(text=label, fg=color)

    def _refresh_hosts_badge(self):
        try:
            installed, names = hostsfile.status()
        except OSError:
            installed, names = False, []
        if installed:
            self.vals["hosts"].config(text="%d kayit YAZILI" % len(names), fg=AMBER)
            self.hosts_btn.config(state="normal")
        else:
            self.vals["hosts"].config(text="temiz", fg=TEXT)
            self.hosts_btn.config(state="disabled")

    def _on_mode(self):
        if self.mode.get() == "sistem" and not hostsfile.is_admin():
            self.log("SISTEM modu yonetici ister - BAGLAN'a basinca yetki istenir",
                     AMBER)

    # ------------------------------------------------------------ eylemler

    def toggle(self):
        if self.busy:
            return
        if self.running:
            self.disconnect()
        else:
            self.connect()

    def connect(self):
        if self.mode.get() == "sistem" and not hostsfile.is_admin():
            self.log("yonetici yetkisi isteniyor...", AMBER)
            if relaunch_as_admin(["--sistem"]):
                self.root.after(400, self.root.destroy)
            else:
                self.log("yetki alinamadi - yonetici olarak yeniden ac", RED)
            return
        self.q.put(("busy", True))
        threading.Thread(target=self._connect_worker, daemon=True).start()

    def _connect_worker(self):
        mode = self.mode.get()
        try:
            if mode == "sistem":
                self._start_system()
            else:
                self._start_browser()
        except PortBusy as exc:
            self.log(str(exc).splitlines()[0], RED)
            self.log("baska bir discordpass penceresi acik olabilir", DIM)
            self._teardown()
        except Exception as exc:
            self.log("%s: %s" % (type(exc).__name__, exc), RED)
            self._teardown()
        finally:
            self.q.put(("busy", False))

    def _start_browser(self):
        self.cfg.verbose = False
        self.socks = ProxyServer(self.cfg, log=self._engine_log)
        self.socks.bind()
        self.socks.stats = self.stats
        threading.Thread(target=self.socks.serve_forever, daemon=True).start()
        self.running = True
        self.q.put(("state", ("ACIK", NEON)))
        self.log("SOCKS5 dinleniyor 127.0.0.1:%d" % self.cfg.listen_port, CYAN)
        self.q.put(("btn", ("KES", RED)))
        if launcher.launch_browser(self.cfg, log=self._engine_log):
            self.log("tarayici acildi - discord.com/app", NEON)

    def _start_system(self):
        resolver = DohResolver(self.cfg.doh_servers, log=lambda *a: None)
        for port in (443, 80):
            srv = SniProxy(self.cfg, resolver, port=port,
                           stats=self.stats, log=self._engine_log)
            srv.bind()
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.servers.append(srv)
        self.log("saydam dinleyici 443 + 80 acik", CYAN)

        hostsfile.install(log=self._engine_log)
        hostsfile.flush_dns(log=lambda *a: None)
        self.running = True
        self.q.put(("state", ("ACIK", NEON)))
        self.q.put(("hosts", None))
        self.q.put(("btn", ("KES", RED)))
        # Bu modda yonlendirmeyi hosts yapar; proxy bayragi verilmez.
        launcher.launch(self.cfg, log=self._engine_log, use_proxy_flag=False)
        self.log("discord baslatildi", NEON)

    def disconnect(self):
        self.q.put(("busy", True))
        threading.Thread(target=self._disconnect_worker, daemon=True).start()

    def _disconnect_worker(self):
        try:
            self._teardown()
            self.log("baglanti kesildi", DIM)
        finally:
            self.q.put(("busy", False))

    def _teardown(self):
        for srv in self.servers:
            try:
                srv.stop()
            except Exception:
                pass
        self.servers = []
        if self.socks is not None:
            try:
                self.socks.stop()
            except Exception:
                pass
            self.socks = None
        if hostsfile.status()[0]:
            try:
                hostsfile.remove(log=self._engine_log)
                hostsfile.flush_dns(log=lambda *a: None)
            except (PermissionError, OSError) as exc:
                self.log("hosts kaldirilamadi: %s" % exc, RED)
        self.running = False
        self.q.put(("state", ("KAPALI", DIM)))
        self.q.put(("btn", ("BAGLAN", NEON)))
        self.q.put(("hosts", None))

    def run_probe(self):
        if self.busy:
            return
        self.q.put(("busy", True))
        threading.Thread(target=self._probe_worker, daemon=True).start()

    def _probe_worker(self):
        try:
            self.log("teshis basliyor...", CYAN)
            winner = probe.diagnose(self.cfg, log=self._probe_log)
            if winner:
                self.cfg.strategy = winner
                self.cfg.save()
                self.q.put(("field", ("strateji", winner)))
                self.q.put(("field", ("dns", "%d DoH sunucusu hazir"
                                      % len(self.cfg.doh_servers))))
                self.log("secilen strateji: %s" % winner, NEON)
                self.log(STRATEGY_HELP.get(winner, ""), DIM)
            else:
                self.log("calisan strateji bulunamadi", RED)
        except Exception as exc:
            self.log("teshis hatasi: %s" % exc, RED)
        finally:
            self.q.put(("busy", False))

    def _probe_log(self, msg):
        """Teshis ciktisindan yalnizca anlamli satirlari gecirir."""
        s = str(msg).strip()
        if not s or set(s) <= {"=", " "}:
            return
        low = s.lower()
        if "tamam" in low or "basarili" in low:
            self.q.put(("log", (s, "neon")))
        elif "kullanilmaz" in low or "basarisiz" in low or "rst" in low:
            self.q.put(("log", (s, "red")))
        elif "farkli" in low or "yanitiliyor" in low:
            self.q.put(("log", (s, "amber")))
        elif s.startswith(("0)", "1)", "2)", "3)", "SONUC")):
            self.q.put(("log", (s, "cyan")))

    def clean_hosts(self):
        if not hostsfile.is_admin():
            self.log("hosts temizligi yonetici ister", AMBER)
            if relaunch_as_admin(["--temizle"]):
                self.root.after(400, self.root.destroy)
            return
        try:
            hostsfile.remove(log=self._engine_log)
            hostsfile.flush_dns(log=lambda *a: None)
            self.log("hosts temizlendi", NEON)
        except (PermissionError, OSError) as exc:
            self.log("temizlenemedi: %s" % exc, RED)
        self._refresh_hosts_badge()

    def on_close(self):
        if self.running or hostsfile.status()[0]:
            self.log("kapatiliyor, temizlik yapiliyor...", DIM)
            self._teardown()
        self.root.destroy()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    root = tk.Tk()
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)   # keskin yazi
    except Exception:
        pass
    app = App(root)

    if "--temizle" in argv:
        root.after(300, app.clean_hosts)
    elif "--sistem" in argv:
        app.mode.set("sistem")
        root.after(300, app.connect)

    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
