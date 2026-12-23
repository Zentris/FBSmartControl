"""Logging: Stufen ERROR, WARN, INFO, DEBUG, TRACE.

Im Container geht alles nach stdout/stderr (Docker-Logtreiber journald, Kennung "fbsmart").
WARN und ERROR laufen über stderr, damit der Treiber sie mit höherer Priorität einträgt.
Optional zusätzlich eine rotierende Logdatei (FBSMART_LOG_FILE): 1 MB oder montags, 4 Altdateien.
Der Zeitstempel kommt vom Journal und steht deshalb nicht in der Meldung (nur in der Datei).
"""
import datetime
import logging
import os
import re
import sys
from logging.handlers import RotatingFileHandler

TRACE = 5
logging.addLevelName(TRACE, "TRACE")

LEVELS = {
    "ERROR": logging.ERROR,
    "WARN": logging.WARNING,
    "WARNING": logging.WARNING,
    "INFO": logging.INFO,
    "DEBUG": logging.DEBUG,
    "TRACE": TRACE,
}

log = logging.getLogger("fbsmart")


def parse_level(text):
    """Stufenname -> logging-Level, None bei ungültigem Namen."""
    return LEVELS.get(str(text).strip().upper())


def level_name(levelno):
    return {logging.WARNING: "WARN"}.get(levelno, logging.getLevelName(levelno))


def trace(msg, *args):
    log.log(TRACE, msg, *args)


def mask_sid(sid):
    return (sid[:4] + "…") if sid else "-"


def scrub_sid(text):
    """Session-IDs aus Meldungen entfernen (Fehlertexte können die komplette URL enthalten)."""
    return re.sub(r"sid=[0-9a-fA-F]+", "sid=…", str(text))


class _Format(logging.Formatter):
    def __init__(self, with_time):
        super().__init__()
        self.with_time = with_time

    def format(self, record):
        msg = f"[{level_name(record.levelno)}] {record.getMessage()}"
        if record.exc_info:
            msg += "\n" + self.formatException(record.exc_info)
        if self.with_time:
            msg = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S ") + msg
        return msg


class _StdHandler(logging.Handler):
    """INFO und darunter nach stdout, WARN und ERROR nach stderr."""

    def emit(self, record):
        try:
            stream = sys.stderr if record.levelno >= logging.WARNING else sys.stdout
            stream.write(self.format(record) + "\n")
            stream.flush()
        except Exception:  # Logging darf das Programm nie stören
            self.handleError(record)


class WeeklySizeHandler(RotatingFileHandler):
    """Rotiert bei 1 MB oder wenn eine neue ISO-Woche (Montag) beginnt, was zuerst eintritt."""

    @staticmethod
    def _week(ts=None):
        d = datetime.date.fromtimestamp(ts) if ts is not None else datetime.date.today()
        return d.isocalendar()[:2]

    def __init__(self, path, max_bytes=1_000_000, backups=4):
        super().__init__(path, maxBytes=max_bytes, backupCount=backups, encoding="utf-8")
        try:
            self._cur_week = self._week(os.path.getmtime(path))
        except OSError:
            self._cur_week = self._week()

    def shouldRollover(self, record):
        if self._week() != self._cur_week:
            return True
        return super().shouldRollover(record)

    def doRollover(self):
        super().doRollover()
        self._cur_week = self._week()


def setup(level=logging.INFO, logfile=None):
    log.handlers.clear()
    log.setLevel(level)
    log.propagate = False
    std = _StdHandler()
    std.setFormatter(_Format(with_time=sys.stderr.isatty()))
    log.addHandler(std)
    if logfile:
        try:
            os.makedirs(os.path.dirname(logfile) or ".", exist_ok=True)
            fh = WeeklySizeHandler(logfile)
            fh.setFormatter(_Format(with_time=True))
            log.addHandler(fh)
        except OSError as e:
            log.warning("Logdatei %s nicht nutzbar: %s", logfile, e)
