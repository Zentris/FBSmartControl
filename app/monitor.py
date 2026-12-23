"""Hintergrund-Thread: fragt die FRITZ!Box regelmäßig ab und meldet Kontaktverlust."""
import logging
import threading
import time

from . import NAME, VERSION
from .fritz import AuthError, FritzError
from .logsetup import TRACE, log
from .watch import (EventLog, Event, Paths, Tracker, WatchConfig, fmt_dur, now_epoch, ts_string)

AUTH_RETRY_SECS = 300   # nach abgelehnter Anmeldung nicht schneller (Sperre der FRITZ!Box vermeiden)
LEVELS = {"ERROR": logging.ERROR, "WARN": logging.WARNING, "INFO": logging.INFO,
          "DEBUG": logging.DEBUG, "TRACE": TRACE}


class Monitor:
    def __init__(self, service, data_dir, notifier=None):
        self.svc = service
        self.notifier = notifier
        self.paths = Paths(data_dir)
        self.events = EventLog(self.paths.events)
        self.tracker = Tracker()
        self.cfg = WatchConfig.load(self.paths.conf)
        self.tracker.set_config(self.cfg)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._poll_now = threading.Event()
        self._conf_sig = self._sig()
        self.heartbeat = 0.0
        self.last_check = 0
        self.started = 0
        self._thread = threading.Thread(target=self._run, name="monitor", daemon=True)

    # ---- Steuerung ----
    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=15)

    def set_config(self, cfg):
        """Neue Einstellungen speichern und sofort übernehmen."""
        with self._lock:
            cfg.save(self.paths.conf)
            self._conf_sig = self._sig()
            self._apply(cfg)

    # ---- intern ----
    def _sig(self):
        import os
        try:
            st = os.stat(self.paths.conf)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _emit(self, ev):
        log.log(LEVELS.get(ev.level, logging.INFO), "%s", ev.msg)
        try:
            self.events.append(ev)
        except OSError as e:
            log.error("Ereignis nicht gespeichert: %s", e)
        if self.notifier:
            self.notifier.notify_event(ev)

    def notify_failed(self, acc, payload, err):
        """Zustellung endgültig fehlgeschlagen: in die Ereignisliste, aber nicht erneut melden."""
        try:
            self.events.append(Event(now_epoch(), "WARN", "NOTIFY_FAILED",
                                     msg=f"Benachrichtigung {acc.name}: '{payload['title']}' nicht zugestellt: {err}"))
        except OSError:
            pass

    def _apply(self, cfg):
        with self._lock:
            changed = cfg != self.cfg
            self.cfg = cfg
            self.tracker.set_config(cfg)
            if changed:
                self._emit(Event(now_epoch(), "INFO", "CONFIG",
                                 msg=f"Konfiguration geändert: {len(cfg.devices)} Gerät(e), "
                                     f"Intervall {cfg.interval} s, Bestätigung nach {cfg.confirm} Abfrage(n)"))
            self._poll_now.set()

    def _reload_if_changed(self):
        sig = self._sig()
        if sig != self._conf_sig:
            self._conf_sig = sig
            self._apply(WatchConfig.load(self.paths.conf))

    def _poll(self):
        now = now_epoch()
        try:
            devs, _ = self.svc.devices(max_age=0)
            evs = self.tracker.update(now, devices=devs)
        except AuthError as e:
            evs = self.tracker.update(now, problem=("auth", str(e)))
        except (FritzError, ValueError) as e:
            evs = self.tracker.update(now, problem=("down", str(e)))
        except Exception as e:  # unerwarteter Fehler darf den Thread nie beenden
            log.exception("Unerwarteter Fehler bei der Abfrage")
            evs = self.tracker.update(now, problem=("down", f"{type(e).__name__}: {e}"))
        self.last_check = now
        for e in evs:
            self._emit(e)

    def _run(self):
        self.started = now_epoch()
        c = self.cfg
        self._emit(Event(self.started, "INFO", "START",
                         msg=f"Überwachung gestartet ({NAME} {VERSION}): {len(c.devices)} Gerät(e), "
                             f"Intervall {c.interval} s"))
        next_poll = 0.0
        try:
            while not self._stop.is_set():
                self._reload_if_changed()
                if self._poll_now.is_set() or time.time() >= next_poll:
                    self._poll_now.clear()
                    if self.cfg.devices:
                        self._poll()
                        wait = self.cfg.interval
                        if self.tracker.box_status()[0] == "auth":
                            wait = max(wait, AUTH_RETRY_SECS)
                    else:
                        wait = 1
                    next_poll = time.time() + wait
                self.heartbeat = time.time()
                self._stop.wait(1)
        finally:
            self._emit(Event(now_epoch(), "INFO", "STOP",
                             msg=f"Überwachung beendet (Laufzeit {fmt_dur(now_epoch() - self.started)})"))

    # ---- Status für die Oberfläche ----
    def alive(self):
        return self._thread.is_alive() and time.time() - self.heartbeat < 60

    def status(self):
        with self._lock:
            now = now_epoch()
            box, since = self.tracker.box_status()
            devs = [dict(d, since_text=ts_string(d["since"]),
                         duration=fmt_dur(now - d["since"]) if d["since"] else "")
                    for d in self.tracker.snapshot()]
            return {
                "alive": self.alive(),
                "last_check": ts_string(self.last_check),
                "config": self.cfg.to_dict(),
                "box": {"status": box, "since": ts_string(since)},
                "devices": devs,
                "problem": box in ("down", "auth") or any(d["state"] in ("lost", "missing") for d in devs),
            }
