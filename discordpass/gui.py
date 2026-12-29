"""discordpass grafik arayuzu.

Tkinter kullanir - Python ile birlikte gelir, ek paket gerekmez. Cizim isleri
widgets.py'de, baglantinin kendisi session.py'de; burada yalnizca durum ve
akis var.

Agi bekleyen her sey bir is parcaciginda calisir ve ekrana dokunmaz: olaylari
kuyruga birakir, _drain onlari ana is parcaciginda isler.
"""

from __future__ import annotations

import ctypes
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
import webbrowser

from . import __version__, guard, hostsfile, launcher, probe, updater
from .config import Config
from .session import (BROWSER, DESKTOP, PING_EVERY, PING_HOST, PING_KEEP, Session,
                      SessionError)
from .widgets import (ACCENT, AMBER, BG, ERROR, FAINT, GREEN, MUTED, SIDE, SURFACE,
                      TEXT, Banner, Button, Card, Graph, NavItem, Route, ScrollText,
                      Segmented, Targets, Theme, app_icon_png, mix)

IDLE, BUSY, ON = "kapali", "mesgul", "acik"

UPDATE_EVERY = 6 * 3600     # saniye
UPDATE_RETRY = 10 * 60      # denetim basarisiz olduysa

MODES = ((DESKTOP, "Masaüstü uygulaması"), (BROWSER, "Tarayıcı"))
PAGES = (("home", "home", "Ana sayfa"), ("test", "pulse", "Bağlantı testi"),
         ("log", "list", "Kayıtlar"))

# Baglanti sirasinda gosterilen hedefler: (etiket, alan adi kalibi, beklerken)
UPDATER = ("Güncelleyici", r"updates\.discord\.com|(.+\.)?dl[\w-]*\.discordapp\.net",
           "Bekleniyor")
APP = ("Uygulama", r"((ptb|canary)\.)?discord\.com", "Bekleniyor")
CHAT = ("Mesajlaşma", r"gateway[\w-]*\.discord\.gg", "Bekleniyor")
MEDIA = ("Görseller", r"(cdn|media)\.discordapp\.(com|net)", "Bekleniyor")
VOICE = ("Sesli sohbet", r"(?!latency\.).+\.discord\.media", "Ses kanalına girince")
TARGETS = {DESKTOP: (UPDATER, APP, CHAT, VOICE), BROWSER: (APP, CHAT, MEDIA, VOICE)}


def _ping_stats(pings):
    """Gecikme (ortanca), dalgalanma (ardisik farklarin ortalamasi), kayip."""
    known = sorted(v for v in pings if v is not None)
    if not known:
        return ("–", "–", "%100" if pings else "–")
    steps = [abs(b - a) for a, b in zip(pings, pings[1:]) if None not in (a, b)]
    return ("%d ms" % round(known[len(known) // 2]),
            "%d ms" % round(sum(steps) / len(steps)) if steps else "–",
            "%%%d" % round(100 * (len(pings) - len(known)) / len(pings)))


class App:
    def __init__(self, root, updated=False, reconnect=False):
        self.root = root
        self.cfg = Config.load()
        self.q = queue.Queue()
        self.session = None
        self.state = IDLE
        self.closing = False
        self.error = ""                 # son basarisizligin nedeni
        self.busy_title = ""
        self.busy_detail = ""
        self.notice = None              # (metin, dugme yazisi, eylem)
        self._mentioned = set()
        self._tested = False
        self.update = None              # yeni surum (updater.Release)
        self.update_note = ""           # indirme durumu ya da hata
        self.updating = False
        self.mode = self.cfg.mode
        if self.mode not in (DESKTOP, BROWSER):
            self.mode = DESKTOP if launcher.find_discord() else BROWSER

        found = launcher.find_discord()
        self.version = launcher.version_of(found[0][1]) if found else ""

        self._build()
        if hostsfile.status()[0]:
            self.notice = ("Önceki oturumdan kalan yönlendirme duruyor. Program "
                           "kapalıyken Discord'un açılmasını engeller.",
                           "Temizle", self.clean_hosts)
        self.log("Program %s sürümüne güncellendi" % __version__ if updated
                 else "Hazır", "ok" if updated else "info")
        self.show("home")
        self._render()
        self._drain()
        self._pulse(0)
        for job in (updater.clean_up, self._watch_releases):
            threading.Thread(target=job, daemon=True).start()
        if reconnect:
            root.after(300, self.connect)

    # ------------------------------------------------------------- yerlesim

    def _build(self):
        root, t = self.root, Theme(self.root)
        self.theme, px = t, t.px
        root.title("discordpass")
        root.configure(bg=BG)
        width = min(px(940), int(root.winfo_screenwidth() * 0.95))
        height = min(px(648), int(root.winfo_screenheight() * 0.88))
        root.geometry("%dx%d" % (width, height))
        root.minsize(min(px(860), width), min(px(610), height))
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._icons = [tk.PhotoImage(data=app_icon_png(n))
                       for n in (64, 48, 40, 32, 24, 20, 16)]
        root.iconphoto(True, *self._icons)

        self._build_side()
        self.pages = {}
        for key, build in (("home", self._build_home), ("test", self._build_test),
                           ("log", self._build_log)):
            page = self.pages[key] = tk.Frame(root, bg=BG)
            build(tk.Frame(page, bg=BG))
            page.winfo_children()[0].pack(fill="both", expand=True,
                                          padx=px(20), pady=px(20))

    def _build_side(self):
        t, px = self.theme, self.theme.px
        side = tk.Frame(self.root, bg=SIDE, width=px(200))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)

        head = tk.Frame(side, bg=SIDE)
        head.pack(fill="x", padx=px(20), pady=(px(22), px(24)))
        tk.Label(head, image=t.icon("logo", 28, "#ffffff", ACCENT, SIDE, 8),
                 bg=SIDE, bd=0).pack(side="left")
        tk.Label(head, text="discordpass", font=t.strong, fg=TEXT,
                 bg=SIDE).pack(side="left", padx=(px(8), 0))

        self.nav = {}
        for key, icon, text in PAGES:
            item = NavItem(side, t, icon, text, lambda k=key: self.show(k))
            item.pack(fill="x", padx=px(12), pady=(0, px(4)))
            self.nav[key] = item

        foot = tk.Frame(side, bg=SIDE)
        foot.pack(side="bottom", fill="x", padx=px(22), pady=(0, px(20)))
        self.side_dot = tk.Label(foot, bg=SIDE, bd=0)
        self.side_dot.pack(side="left")
        self.side_state = tk.Label(foot, font=t.small, fg=TEXT, bg=SIDE)
        self.side_state.pack(side="left", padx=(px(6), 0))
        tk.Label(foot, text=__version__, font=t.small, fg=MUTED,
                 bg=SIDE).pack(side="right")

        # ---- yeni surum bildirimi (yalnizca gerektiginde)
        self.update_card = Card(side, t, fill=mix(SIDE, ACCENT, 0.18), padx=14, pady=14)
        inner = self.update_card.inner
        tk.Label(inner, text="Yeni güncelleme var", font=t.strong, fg=TEXT,
                 bg=inner["bg"], bd=0, padx=0, anchor="w").pack(fill="x")
        self.update_lbl = tk.Label(inner, font=t.small, fg=MUTED, bg=inner["bg"],
                                   bd=0, padx=0, anchor="w", justify="left",
                                   width=1, wraplength=px(144))
        self.update_lbl.pack(fill="x", pady=(px(4), px(12)))
        self.update_btn = Button(inner, t, "Güncelle", self.start_update,
                                 kind="primary", height=36)
        self.update_btn.pack(fill="x")

    def _build_home(self, page):
        t, px = self.theme, self.theme.px

        # ---- uygulama, durum, ana eylem
        self.banner = Banner(page, t)
        self.banner.pack(fill="x")
        actions = tk.Frame(self.banner, bg=SURFACE)
        actions.place(x=px(22), rely=1, y=-px(20), anchor="sw")
        self.main_btn = Button(actions, t, "Bağlan", self.toggle, kind="primary",
                               height=42, pad=30)
        self.main_btn.pack(side="left")
        self.mode_pick = Segmented(actions, t, MODES, self.set_mode)
        self.restart_btn = Button(actions, t, "Discord'u yeniden başlat",
                                  self.restart_client, height=42)

        # ---- uyari seridi (yalnizca gerektiginde)
        self.notice_slot = tk.Frame(page, bg=BG)
        self.notice_slot.pack(fill="x")
        self.notice_card = Card(self.notice_slot, t, fill=mix(BG, AMBER, 0.13), pady=10)
        inner = self.notice_card.inner
        self.notice_btn = Button(inner, t, "Temizle", lambda: self.notice[2](),
                                 height=30, pad=14)
        self.notice_btn.pack(side="right", padx=(px(12), 0))
        self.notice_lbl = tk.Label(inner, font=t.small, fg=TEXT, bg=inner["bg"],
                                   justify="left", anchor="w", bd=0, padx=0)
        self.notice_lbl.pack(side="left", fill="x", expand=True)
        self.notice_lbl.bind("<Configure>",
                             lambda e: self.notice_lbl.config(wraplength=e.width))

        # ---- guzergah
        card = Card(page, t)
        card.pack(fill="x", pady=(px(12), 0))
        self.route = Route(card.inner, t)
        self.route.pack(fill="x")

        # ---- gecikme ve hedefler
        row = tk.Frame(page, bg=BG)
        row.pack(fill="both", expand=True, pady=(px(12), 0))
        card = Card(row, t)
        card.pack(side="right", fill="y", padx=(px(12), 0))
        self.targets = Targets(card.inner, t)
        self.targets.pack(fill="both", expand=True)
        card = Card(row, t)
        card.pack(side="left", fill="both", expand=True)
        stats = tk.Frame(card.inner, bg=SURFACE)
        stats.pack(fill="x", pady=(0, px(8)))
        self.stats = []
        for name in ("Gecikme", "Dalgalanma", "Kayıp"):
            cell = tk.Frame(stats, bg=SURFACE)
            cell.pack(side="left", padx=(0, px(30)))
            value = tk.Label(cell, font=t.number, fg=TEXT, bg=SURFACE, bd=0,
                             padx=0, pady=0, anchor="w")
            value.pack(fill="x")
            tk.Label(cell, text=name, font=t.small, fg=MUTED, bg=SURFACE, bd=0,
                     padx=0, pady=0, anchor="w").pack(fill="x")
            self.stats.append(value)
        self.graph = Graph(card.inner, t, PING_KEEP, PING_EVERY)
        self.graph.pack(fill="both", expand=True)

    def _heading(self, page, title, text):
        """Sayfa basligi; dondurdugu cerceveye sagdaki dugme konur."""
        t, px = self.theme, self.theme.px
        head = tk.Frame(page, bg=BG)
        head.pack(fill="x", pady=(0, px(16)))
        words = tk.Frame(head, bg=BG)
        words.pack(side="left", fill="x", expand=True)
        tk.Label(words, text=title, font=t.title, fg=TEXT, bg=BG, bd=0, padx=0,
                 anchor="w").pack(fill="x")
        # width=1: uzun metin dugmenin yerini almasin, kalan genislige sarilsin
        label = tk.Label(words, text=text, font=t.body, fg=MUTED, bg=BG, bd=0,
                         padx=0, anchor="w", justify="left", width=1)
        label.pack(fill="x", pady=(px(2), 0))
        label.bind("<Configure>", lambda e: label.config(wraplength=e.width))
        return head

    def _build_test(self, page):
        t, px = self.theme, self.theme.px
        head = self._heading(page, "Bağlantı testi", "Sağlayıcının engeli nasıl "
                             "uyguladığını ölçer ve çalışan yöntemi kaydeder. "
                             "Sağlayıcın ya da ağın değişince yeniden çalıştır.")
        self.test_btn = Button(head, t, "Testi başlat", self.run_probe,
                               kind="primary", height=42)
        self.test_btn.pack(side="right", padx=(px(20), 0))
        card = Card(page, t, pady=18)
        card.pack(fill="both", expand=True)
        self.method = tk.Label(card.inner, font=t.small, fg=MUTED, bg=SURFACE,
                               bd=0, padx=0, anchor="w")
        self.method.pack(side="bottom", fill="x")
        self.steps = tk.Frame(card.inner, bg=SURFACE)
        self.steps.pack(fill="both", expand=True)
        self._clear_steps("Henüz test yapılmadı.")

    def _build_log(self, page):
        t, px = self.theme, self.theme.px
        head = self._heading(page, "Kayıtlar", "Bir sorun bildirirken bu kayıtları "
                             "kopyalayıp ekleyebilirsin.")
        self.copy_btn = Button(head, t, "Kopyala", self.copy_log, height=42)
        self.copy_btn.pack(side="right", padx=(px(20), 0))
        card = Card(page, t)
        card.pack(fill="both", expand=True)
        card.inner.pack_configure(padx=(px(18), px(8)))
        self.logbox = ScrollText(card.inner, t)
        self.logbox.pack(fill="both", expand=True)

    # ---------------------------------------------------------------- ekran

    def show(self, page):
        self.page = page
        for key, frame in self.pages.items():
            self.nav[key].select(key == page)
            if key == page:
                frame.pack(side="left", fill="both", expand=True)
            else:
                frame.pack_forget()

    def _render(self):
        """Butun ekrani mevcut duruma gore gunceller."""
        idle, on = self.state == IDLE, self.state == ON
        failed = bool(idle and self.error)
        if on:
            title, detail = "Bağlı", ("Bu pencereyi açık bırak, küçültebilirsin. "
                                      "Kapatırsan bağlantı kesilir.")
        elif idle:
            title = "Bağlanamadı" if failed else "Bağlı değil"
            detail = self.error or (
                "İlk bağlantıda ağın birkaç saniye test edilir." if not self.cfg.mode
                else "Kurulu Discord uygulamasını açar. Yönetici onayı ister."
                if self.mode == DESKTOP
                else "Discord'u ayrı bir tarayıcı profilinde açar. Onay gerekmez.")
        else:
            title, detail = self.busy_title, self.busy_detail
        app = "Tarayıcı" if self.mode == BROWSER else (
            "Masaüstü uygulaması" + (" " + self.version if self.version else ""))
        self.banner.set(app=app, title=title, detail=detail, error=failed)
        self.side_state.config(text=title)

        self.main_btn.set("Bağlantıyı kes" if on else "Bağlan",
                          "secondary" if on else "primary")
        self.main_btn.enable(self.state != BUSY)
        self.mode_pick.select(self.mode)
        self.mode_pick.enable(idle)
        gap = (self.theme.px(12), 0)
        for widget, shown in ((self.mode_pick, not on),
                              (self.restart_btn, on and self.mode == DESKTOP)):
            if shown:
                widget.pack(side="left", padx=gap)
            else:
                widget.pack_forget()

        self.test_btn.enable(idle)
        self.method.config(text="Kayıtlı yöntem: %s" % self.cfg.strategy
                           if self.cfg.mode or self._tested else "")

        if self.notice and self.state != BUSY:
            self.notice_lbl.config(text=self.notice[0])
            self.notice_btn.set(self.notice[1])
            self.notice_card.pack(fill="x", pady=(self.theme.px(12), 0))
        else:
            self.notice_card.pack_forget()
            self.notice_slot.config(height=1)       # bos cerceve kendini toplamiyor

        self._render_update()
        self.route.live, self.route.moving = on, self.state == BUSY
        self.route.server = PING_HOST if on else ""
        self.route.draw(0)
        self._live()

    def _render_update(self):
        if self.update is None:
            return
        text = self.update_note or "Sürüm %s" % self.update.version
        if not self.update_note and self.state == ON and updater.can_install():
            text += ". Güncellerken bağlantı kısa süre kesilir."
        self.update_lbl.config(text=text)
        self.update_btn.set("Güncelle" if updater.can_install()
                            else "İndirme sayfası")
        self.update_btn.enable(not self.updating and self.state != BUSY)
        self.update_card.pack(side="bottom", fill="x", padx=self.theme.px(12),
                              pady=(0, self.theme.px(16)))

    def _live(self):
        """Hedefler ve gecikme: baglantinin o anki olculeri."""
        session = self.session if self.state == ON else None
        reached = session.stats.snapshot()["reached"] if session else {}
        rows = []
        for label, pattern, waiting in TARGETS[self.mode]:
            ok = any(re.fullmatch(pattern, host) for host in reached)
            rows.append((label, "Bağlandı" if ok else waiting if session
                         else "Bağlı değil", ok))
        self.targets.set(tuple(rows))
        pings = list(session.pings) if session else []
        self.graph.set(pings)
        for label, text in zip(self.stats, _ping_stats(pings)):
            label.config(text=text)

    def _pulse(self, tick):
        """Durum noktalari ve guzergah; mesgulken nokta parlayip soner."""
        color = {ON: GREEN, IDLE: ERROR if self.error else FAINT}.get(self.state)
        if color is None:
            phase = tick % 16
            color = mix(SURFACE, AMBER, 0.35 + 0.65 * abs(phase - 8) / 8)
        self.banner.set(color=color)
        self._dot = self.theme.dot(8, color, SIDE)
        self.side_dot.config(image=self._dot)
        if self.page == "home" and self.root.state() != "iconic":
            # Baska bir pencere (oyun) ondeyken animasyon dursun.
            if self.state == BUSY or self.state == ON and self.root.tk.call("focus"):
                self.route.draw(tick)
            if self.state == ON and tick % 6 == 0:
                self._live()
        self.root.after(80, self._pulse, tick + 1)

    def _clear_steps(self, text=""):
        for row in self.steps.winfo_children():
            row.destroy()
        if text:
            tk.Label(self.steps, text=text, font=self.theme.body, fg=MUTED,
                     bg=SURFACE, bd=0, padx=0).pack(anchor="w")

    def _add_step(self, state, text):
        t, px = self.theme, self.theme.px
        row = tk.Frame(self.steps, bg=SURFACE)
        row.pack(fill="x", pady=(0, px(12)))
        color = {"ok": GREEN, "warn": AMBER, "error": ERROR}[state]
        tk.Label(row, image=t.dot(9, color, SURFACE), bg=SURFACE, bd=0).pack(
            side="left", anchor="n", pady=(px(5), 0), padx=(0, px(12)))
        label = tk.Label(row, text=text, font=t.body, fg=TEXT, bg=SURFACE, bd=0,
                         padx=0, pady=0, justify="left", anchor="w")
        label.pack(side="left", fill="x", expand=True)
        label.bind("<Configure>", lambda e: label.config(wraplength=e.width))

    # ---------------------------------------------------------------- kayit

    def log(self, message, tag="info"):
        """Her is parcacigindan cagrilabilir."""
        self.q.put(("log", (str(message), tag)))

    def _step(self, message):
        """Baglanma adimi: hem kayda hem buyuk durum yazisina gider."""
        self.log(message)
        self.q.put(("detail", message))

    def _engine_log(self, line):
        """Motorun baglanti satirlari. Ayni alan adi bir kez yazilir."""
        m = re.match(r"\s*([~x*!=]) ([\w-]+(?:\.[\w-]+)+)(?::\d+)?(?: (.*))?$", str(line))
        if not m:
            return
        kind, host, rest = m.groups()
        if (kind, host) in self._mentioned:
            return
        self._mentioned.add((kind, host))
        if kind == "~":
            self.log("%s bağlandı" % host)
        elif kind == "=":
            self.log("%s: güncelleme köprüsünden geçti" % host)
        elif kind == "!":
            self.log("%s yanıtı yarıda kesildi, sonraki denemede başka yöntem "
                     "kullanılacak" % host, "warn")
        elif kind == "*":
            self.log("%s için yöntem değişti: %s" % (host, rest.rsplit(" ", 1)[-1]), "warn")
        else:
            self.log("%s bağlanamadı (%s)" % (host, rest.split(": ", 1)[-1]), "error")

    def copy_log(self):
        self.root.clipboard_clear()
        text = "discordpass %s, mod: %s, yöntem: %s\n%s" % (
            __version__, self.mode, self.cfg.strategy, self.logbox.content())
        updates = launcher.updater_log()
        if updates:
            text += "\nDiscord güncelleyicisi:\n%s\n" % "\n".join(updates)
        self.root.clipboard_append(text)
        self.copy_btn.set("Kopyalandı")
        self.root.after(1500, lambda: self.copy_btn.set("Kopyala"))

    def _drain(self):
        """Is parcaciklarindan gelen olaylari arayuze isler."""
        changed = False
        while True:
            try:
                kind, value = self.q.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self.logbox.add(time.strftime("%H:%M"), *value)
            elif kind == "detail":
                self.busy_detail, changed = value, True
            elif kind == "steps":
                self._clear_steps()
            elif kind == "step":
                self._add_step(*value)
            elif kind == "update":
                if not self.updating:
                    self.update, self.update_note, changed = value, "", True
            elif kind == "update_note":
                self.updating, self.update_note = value
                changed = True
            elif kind == "downloaded":
                self._install(value)
            elif kind == "quit":
                self.root.destroy()
                return
            elif kind == "notice":
                self.notice, changed = value, True
            elif kind == "state":
                self.state, self.error = value
                changed = True
                if self.closing and self.state == IDLE:
                    self.root.destroy()
                    return
        if changed:
            self._render()
        self.root.after(100, self._drain)

    # ------------------------------------------------------------- eylemler

    def _work(self, title, detail, job):
        """job'u is parcaciginda calistirir; dondurdugu durum yeni durum olur."""
        self.state, self.error = BUSY, ""
        self.busy_title, self.busy_detail = title, detail
        self._render()

        def run():
            try:
                self.q.put(("state", (job(), "")))
            except (SessionError, updater.UpdateError) as exc:
                self.log(exc, "error")
                self.q.put(("state", (IDLE, str(exc).splitlines()[0])))
            except Exception as exc:
                self.log("%s: %s" % (type(exc).__name__, exc), "error")
                self.q.put(("state", (IDLE, "Beklenmeyen bir hata oluştu. "
                                            "Ayrıntısı kayıtlarda.")))
        threading.Thread(target=run, daemon=True).start()

    def set_mode(self, mode):
        self.mode, self.error = mode, ""
        self._render()

    def toggle(self):
        if self.state == IDLE:
            self.connect()
        elif self.state == ON:
            self.disconnect()

    def connect(self):
        self._mentioned.clear()
        mode, first_time = self.mode, not self.cfg.mode
        self.notice = None      # kalinti kayitlar zaten yenileriyle degisecek

        def job():
            if first_time:
                self._step("Ağın test ediliyor, yaklaşık 10 saniye sürer")
                self._probe()
            self.cfg.mode = mode
            self.cfg.save()
            session = Session(self.cfg, mode, log=self._step,
                              engine_log=self._engine_log, on_update=self._updated)
            session.start()
            self.session = session
            self.log("Bağlantı hazır", "ok")
            return ON
        self._work("Bağlanıyor", "Hazırlanıyor", job)

    def disconnect(self):
        self._work("Kesiliyor", "Yönlendirme kaldırılıyor", self._stop)

    def _stop(self):
        session, self.session = self.session, None
        if session is not None:
            session.stop()
            self.q.put(("notice", None))
            if hostsfile.status()[0]:
                self.log("Yönlendirme kaldırılamadı", "error")
            else:
                self.log("Bağlantı kesildi")
        return IDLE

    def _updated(self, version):
        self.version = version
        self.log("Discord %s sürümüne güncellendi" % version, "ok")
        self.q.put(("notice", (
            "Discord güncellendi. Sesli sohbet bağlanmazsa bir kez yeniden başlat.",
            "Yeniden başlat", self.restart_client)))

    def restart_client(self):
        session = self.session
        if session is None:
            return
        self.notice = None

        def job():
            if not session.open_client():
                self.log("Discord yeniden başlatılamadı", "error")
            return ON
        self._work("Yeniden başlatılıyor", "Discord kapatılıp açılıyor", job)

    def _probe(self):
        def step(state, text):
            self.log(text, state)
            self.q.put(("step", (state, text)))
        self.q.put(("steps", None))
        winner = probe.diagnose(self.cfg, log=lambda *a: None, step=step)
        if winner is None:
            raise SessionError("Test başarısız oldu, Discord'a ulaşan bir yol "
                               "bulunamadı. Ayrıntısı kayıtlarda.")
        self.cfg.strategy = winner
        self.cfg.save()
        self._tested = True

    def run_probe(self):
        def job():
            self._probe()
            self.log("Test tamamlandı, sonuç kaydedildi", "ok")
            return IDLE
        self._work("Test ediliyor", "Yaklaşık 10 saniye sürer", job)

    def clean_hosts(self):
        def job():
            try:
                guard.clean()
            except guard.GuardError as exc:
                raise SessionError(str(exc)) from exc
            self.log("Kalan yönlendirme temizlendi", "ok")
            self.q.put(("notice", None))
            return IDLE
        self._work("Temizleniyor", "Yönetici onayı bekleniyor", job)

    # ---------------------------------------------------------- guncelleme

    def _watch_releases(self):
        """Is parcacigi: acilista ve belirli araliklarla yeni surume bakar."""
        known, failed = __version__, False
        while True:
            try:
                found = updater.check(known)
            except Exception as exc:        # internet yok, GitHub yanit vermedi...
                if not failed:
                    self.log("Yeni sürüm denetlenemedi (%s)" % exc)
                failed = True
            else:
                failed = False
                if found:
                    known = found.version
                    self.log("Yeni sürüm var: %s" % known, "ok")
                    self.q.put(("update", found))
            time.sleep(UPDATE_RETRY if failed else UPDATE_EVERY)

    def start_update(self):
        release = self.update
        if not updater.can_install():
            webbrowser.open(updater.PAGE)
            return
        self.updating, self.update_note = True, "İndiriliyor"
        self._render_update()

        def run():
            try:
                path = updater.download(release, lambda percent: self.q.put(
                    ("update_note", (True, "İndiriliyor: %%%d" % percent))))
            except updater.UpdateError as exc:
                self.log(exc, "error")
                self.q.put(("update_note", (False, str(exc))))
            else:
                self.q.put(("downloaded", path))
        threading.Thread(target=run, daemon=True).start()

    def _install(self, path):
        """Baglantiyi kapatip yeni surume gecer; bagliysa yeni surum baglanir."""
        if self.state == BUSY:
            self.root.after(200, self._install, path)
            return
        reconnect = self.state == ON

        def job():
            self._stop()
            try:
                updater.install(path, reconnect)
            except updater.UpdateError as exc:
                self.q.put(("update_note", (False, str(exc))))
                raise
            self.q.put(("quit", None))
            return BUSY
        self._work("Güncelleniyor", "Program birazdan yeniden açılacak", job)

    def on_close(self):
        self.closing = True
        if self.state == IDLE:
            self.root.destroy()
        elif self.state == ON:
            self._work("Kapatılıyor", "Yönlendirme kaldırılıyor", self._stop)
        # Mesgulse: suren is bitince asagidaki denetim kapatir.
        else:
            self._close_when_ready()

    def _close_when_ready(self):
        if self.state == ON:
            self.on_close()
        else:
            self.root.after(150, self._close_when_ready)


# ----------------------------------------------------------------- baslangic

def _focus_existing():
    """Program zaten aciksa onun penceresini one getirir."""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32 = ctypes.windll.user32
    except AttributeError:
        return False
    _focus_existing.mutex = k32.CreateMutexW(None, False, "Local\\discordpass-arayuz")
    if ctypes.get_last_error() != 183:      # ERROR_ALREADY_EXISTS
        return False
    window = user32.FindWindowW("TkTopLevel", "discordpass")
    if window:
        user32.ShowWindow(window, 9)        # SW_RESTORE
        user32.SetForegroundWindow(window)
    return True


def _dark_title_bar(root):
    """Baslik cubugunu pencereyle ayni renge getirir (Windows 11; 10'da koyu)."""
    try:
        root.update_idletasks()
        window = ctypes.windll.user32.GetParent(root.winfo_id())
        r, g, b = (int(BG[i:i + 2], 16) for i in (1, 3, 5))
        for attribute, value in ((20, 1), (35, r | g << 8 | b << 16)):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                window, attribute, ctypes.byref(ctypes.c_int(value)), 4)
    except (AttributeError, OSError):
        pass


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == [guard.FLAG]:
        return guard.run(argv[1:])
    if argv[:1] == [guard.CLEAN_FLAG]:
        return guard.run_clean()
    # Bekci ve guncellenen program bu surecten uzun yasar. Bu degisken olmadan
    # PyInstaller onlara bizim gecici klasorumuzu kullandirir, o da biz
    # kapaninca silinir.
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    updated = argv[:1] == [updater.FLAG]
    if updated:
        updater.wait_for_exit(int(argv[1]), guard.alive)
    if _focus_existing():
        return 0
    try:
        # Pencere olusmadan ONCE cagrilmali; sonra etkisiz kalir, yazi bulanir.
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    # Onceki oturum bilgisayar kapanirken yarida kaldiysa ayarlari duruyordur.
    launcher.restore_updates()
    root = tk.Tk()
    root.withdraw()
    App(root, updated=updated, reconnect=updated and "baglan" in argv[2:])
    _dark_title_bar(root)
    root.deiconify()
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
