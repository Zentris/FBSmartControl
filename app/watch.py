"""Überwachung: Konfiguration, Ereignisprotokoll und Zustandsverfolgung (ohne Netz, testbar)."""
import os
import threading
import time

from .envfile import load_env, save_env

MIN_INTERVAL = 10
DEFAULT_INTERVAL = 60
MAX_INTERVAL = 3600
EVENT_FILE_MAX = 1_000_000


def norm_ain(s):
    return "".join(str(s).split())


def now_epoch():
    return int(time.time())


def ts_string(epoch):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(epoch)) if epoch else ""


def fmt_dur(secs):
    s = max(0, int(secs))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60} s"
    return f"{s // 3600} h {(s % 3600) // 60} min"


class Paths:
    def __init__(self, data_dir):
        self.dir = data_dir
        self.conf = os.path.join(data_dir, "watch.conf")
        self.events = os.path.join(data_dir, "events.log")


class WatchConfig:
    def __init__(self, interval=DEFAULT_INTERVAL, confirm=1, devices=None):
        self.interval = min(max(int(interval), MIN_INTERVAL), MAX_INTERVAL)
        self.confirm = min(max(int(confirm), 1), 20)
        self.devices = []
        for a in devices or []:
            a = str(a).strip()
            if a and not any(norm_ain(d) == norm_ain(a) for d in self.devices):
                self.devices.append(a)

    def __eq__(self, o):
        return isinstance(o, WatchConfig) and (self.interval, self.confirm, self.devices) == (
            o.interval, o.confirm, o.devices)

    def watches(self, ain):
        return any(norm_ain(d) == norm_ain(ain) for d in self.devices)

    def to_dict(self):
        return {"interval": self.interval, "confirm": self.confirm, "devices": list(self.devices)}

    @staticmethod
    def load(path):
        m = load_env(path)

        def num(key, default):
            try:
                return int(m.get(key, "").strip())
            except ValueError:
                return default

        return WatchConfig(num("WATCH_INTERVAL", DEFAULT_INTERVAL), num("WATCH_CONFIRM", 1),
                           m.get("WATCH_DEVICES", "").split(";"))

    def save(self, path):
        save_env(path, {"WATCH_INTERVAL": self.interval, "WATCH_CONFIRM": self.confirm,
                        "WATCH_DEVICES": ";".join(self.devices)})


# ---- Ereignisse ----------------------------------------------------------------------------

LEVEL_ORDER = {"ERROR": 3, "WARN": 4, "INFO": 6, "DEBUG": 7, "TRACE": 8}


def _clean(s):
    return str(s).replace("\t", " ").replace("\n", " ").replace("\r", " ")


class Event:
    """kind: START, STOP, CONFIG, LOST, RESTORED, MISSING, BOX_DOWN, AUTH_FAILED, BOX_UP"""

    def __init__(self, now, level, kind, ain="", name="", msg=""):
        self.ts = ts_string(now)
        self.level, self.kind, self.ain, self.name, self.msg = level, kind, ain, name, msg

    def to_line(self):
        return "\t".join(_clean(x) for x in (self.ts, self.level, self.kind, self.ain, self.name, self.msg))

    def to_dict(self):
        return {"ts": self.ts, "level": self.level, "kind": self.kind, "ain": self.ain,
                "name": self.name, "msg": self.msg}

    @staticmethod
    def from_line(line):
        p = line.rstrip("\n").split("\t", 5)
        if len(p) != 6 or p[1] not in LEVEL_ORDER:
            return None
        e = Event(0, p[1], p[2], p[3], p[4], p[5])
        e.ts = p[0]
        return e


class EventLog:
    """Ereignisdatei (Tab-getrennt), Rotation bei 1 MB, eine Altdatei."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()

    def append(self, ev):
        with self._lock:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            try:
                if os.path.getsize(self.path) > EVENT_FILE_MAX:
                    os.replace(self.path, self.path + ".1")
            except OSError:
                pass
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(ev.to_line() + "\n")

    def read(self, maximum=500):
        """Letzte Ereignisse, neueste zuerst."""
        lines = []
        with self._lock:
            for f in (self.path + ".1", self.path):
                try:
                    with open(f, encoding="utf-8") as fh:
                        lines.extend(fh.read().splitlines())
                except OSError:
                    pass
        evs = [e for e in (Event.from_line(line) for line in lines[-maximum:]) if e]
        evs.reverse()
        return evs


# ---- Zustandsverfolgung --------------------------------------------------------------------

UNKNOWN, OK, LOST, MISSING = "unknown", "ok", "lost", "missing"


class Tracked:
    def __init__(self, ain):
        self.ain, self.name, self.state, self.since = ain, "", UNKNOWN, 0
        self.bad, self.first_bad = 0, 0

    def label(self):
        return f"{self.name} ({self.ain})" if self.name else self.ain


class Tracker:
    def __init__(self):
        self.devs = []
        self.confirm = 1
        self.problem = None   # (Beginn, "BOX_DOWN" | "AUTH_FAILED")
        self.cycles = 0

    def set_config(self, cfg):
        """Konfiguration übernehmen; Zustände bekannter Geräte bleiben erhalten."""
        self.confirm = max(1, cfg.confirm)
        self.devs = [t for t in self.devs if cfg.watches(t.ain)]
        for a in cfg.devices:
            if not any(norm_ain(t.ain) == norm_ain(a) for t in self.devs):
                self.devs.append(Tracked(a))

    def update(self, now, devices=None, problem=None):
        """Abfrageergebnis auswerten. `devices`: Geräteliste, oder `problem`: ("auth"|"down", Text)."""
        ev = []
        self.cycles += 1
        if problem is not None:
            kind, text = ("AUTH_FAILED", f"Anmeldung an der FRITZ!Box abgelehnt: {problem[1]}") \
                if problem[0] == "auth" else ("BOX_DOWN", f"FRITZ!Box nicht erreichbar: {problem[1]}")
            if not self.problem or self.problem[1] != kind:
                since = self.problem[0] if self.problem else now
                self.problem = (since, kind)
                ev.append(Event(now, "ERROR", kind, msg=text))
            return ev
        if self.problem:
            since, _ = self.problem
            self.problem = None
            ev.append(Event(now, "INFO", "BOX_UP",
                            msg=f"FRITZ!Box wieder erreichbar (Ausfall {fmt_dur(now - since)})"))
        for t in self.devs:
            d = next((x for x in devices if norm_ain(x.ain) == norm_ain(t.ain)), None)
            if d is not None:
                if d.name:
                    t.name = d.name
                if d.present:
                    t.bad = 0
                    if t.state == UNKNOWN:
                        t.state, t.since = OK, now
                    elif t.state in (LOST, MISSING):
                        ev.append(Event(now, "INFO", "RESTORED", t.ain, t.name,
                                        f"Kontakt wiederhergestellt: {t.label()} – Ausfall {fmt_dur(now - t.since)}"))
                        t.state, t.since = OK, now
                else:
                    if t.bad == 0:
                        t.first_bad = now
                    t.bad += 1
                    if t.bad >= self.confirm and t.state != LOST:
                        beim_start = t.state == UNKNOWN
                        t.state, t.since = LOST, t.first_bad
                        ev.append(Event(now, "WARN", "LOST", t.ain, t.name,
                                        f"Kontaktverlust: {t.label()}"
                                        + (" (beim Start bereits festgestellt)" if beim_start else "")))
            else:
                if t.bad == 0:
                    t.first_bad = now
                t.bad += 1
                if t.bad >= self.confirm and t.state != MISSING:
                    t.state, t.since = MISSING, t.first_bad
                    ev.append(Event(now, "WARN", "MISSING", t.ain, t.name,
                                    f"Gerät nicht mehr in der FRITZ!Box vorhanden: {t.label()}"))
        return ev

    def snapshot(self):
        return [{"ain": t.ain, "name": t.name, "state": t.state, "since": t.since} for t in self.devs]

    def box_status(self):
        """('unknown'|'ok'|'down'|'auth', seit)"""
        if self.problem:
            return ("auth" if self.problem[1] == "AUTH_FAILED" else "down"), self.problem[0]
        return ("unknown", 0) if self.cycles == 0 else ("ok", 0)
