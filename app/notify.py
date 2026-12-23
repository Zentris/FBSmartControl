"""Benachrichtigungen: ntfy (auch ntfy-kompatible Server) und WhatsApp (WAHA oder CallMeBot).

Je bis zu 9 Konten, Konfiguration in der .env (NTFY_<n>_… bzw. WHATSAPP_<n>_…, siehe .env.example).
Ausfall = hohe Priorität (ntfy), Wiederkehr = normale Priorität. WhatsApp kennt keine Priorität.
Je Konto ein eigener Thread mit Wiederholungen, damit ein nicht erreichbarer Server die anderen nicht aufhält.
"""
import base64
import http.client
import json
import os
import queue
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import NAME, VERSION
from .logsetup import log, scrub_sid

PRIORITY_NAMES = {"min": 1, "low": 2, "default": 3, "high": 4, "urgent": 5, "max": 5}
DEFAULT_ALERT, DEFAULT_OK = 4, 3
TIMEOUT = 10
RETRY_DELAYS = (0, 5, 20)       # Sekunden vor Versuch 1, 2, 3
MAX_ACCOUNTS = 9
CALLMEBOT_URL = "https://api.callmebot.com/whatsapp.php"

# Ereignisart -> (Priorität: "alert"|"ok", Titel, Tags). Nicht aufgeführte Arten werden nicht gemeldet.
KINDS = {
    "LOST": ("alert", "Kontaktverlust: {name}", ["warning"]),
    "MISSING": ("alert", "Gerät fehlt: {name}", ["warning"]),
    "RESTORED": ("ok", "Kontakt wieder da: {name}", ["white_check_mark"]),
    "BOX_DOWN": ("alert", "FRITZ!Box nicht erreichbar", ["warning"]),
    "AUTH_FAILED": ("alert", "FRITZ!Box: Anmeldung abgelehnt", ["warning"]),
    "BOX_UP": ("ok", "FRITZ!Box wieder erreichbar", ["white_check_mark"]),
}


def parse_priority(value, default):
    """1..5 oder min/low/default/high/urgent/max."""
    v = str(value or "").strip().lower()
    if v in PRIORITY_NAMES:
        return PRIORITY_NAMES[v]
    if v.isdigit() and 1 <= int(v) <= 5:
        return int(v)
    if v:
        log.warning("Ungültige ntfy-Priorität '%s' – verwende %d", value, default)
    return default


def parse_bool(value):
    return str(value or "").strip().lower() in ("1", "true", "yes", "ja", "on")


def http_send(req, hint="", secrets=()):
    """Anfrage senden, Antworttext zurückgeben. Wirft RuntimeError mit lesbarem Text ohne Zugangsdaten."""
    def clean(text):
        text = scrub_sid(text)
        for s in secrets:
            if s:
                text = text.replace(s, "***")
        return text
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise RuntimeError(f"Anmeldung abgelehnt (HTTP {e.code}){hint}") from None
        try:
            body = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", e.read(300).decode("utf-8", "replace"))).strip()
        except Exception:  # noqa: BLE001 – Fehlertext ist nur ein Zusatz
            body = ""
        raise RuntimeError(clean(f"HTTP {e.code}" + (f": {body[:150]}" if body else ""))) from None
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
        raise RuntimeError(clean(getattr(e, "reason", e) or type(e).__name__)) from None


class _Base:
    kind = ""
    alerts_only = False
    id = ""

    def __init__(self, index, name):
        self.index = index
        self.name = name
        self.last_ok = 0.0
        self.last_error = ""

    def base_dict(self, detail):
        return {"id": self.id, "kind": self.kind, "name": self.name, "detail": detail,
                "last_ok": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.last_ok)) if self.last_ok else "",
                "last_error": self.last_error}


class Account(_Base):
    """ntfy-Konto."""
    kind = "ntfy"

    def __init__(self, index, url, topic, name="", user="", password="", token=""):
        super().__init__(index, name.strip() or f"ntfy-{index}")
        self.url = url.strip().rstrip("/")
        self.topic = topic.strip()
        self.user, self.password, self.token = user, password, token.strip()
        self.tags = []          # zusätzliche Tags, kommen zu den festen Tags dazu

    @property
    def auth(self):
        if self.token:
            return "Token"
        if self.user:
            return "Benutzer/Passwort"
        return "ohne"

    def headers(self):
        h = {"Content-Type": "application/json", "User-Agent": f"{NAME}/{VERSION}"}
        if self.token:
            h["Authorization"] = "Bearer " + self.token
        elif self.user:
            raw = f"{self.user}:{self.password}".encode("utf-8")
            h["Authorization"] = "Basic " + base64.b64encode(raw).decode("ascii")
        return h

    def describe(self):
        return f"{self.name} (ntfy {self.url}, Topic {self.topic}, Anmeldung: {self.auth})"

    def to_dict(self):
        d = self.base_dict(f"ntfy {self.url} · Topic {self.topic} · Anmeldung: {self.auth}"
                           + (f" · Tags {', '.join(self.tags)}" if self.tags else ""))
        d.update(url=self.url, topic=self.topic, auth=self.auth)
        return d

    def send(self, msg):
        payload = {"topic": self.topic, "title": msg["title"], "message": msg["message"],
                   "priority": msg["priority"],
                   "tags": msg["tags"] + [t for t in self.tags if t not in msg["tags"]]}
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode("utf-8"), headers=self.headers(),
                                     method="POST")
        http_send(req, f" – Zugangsdaten oder Schreibrecht auf '{self.topic}' prüfen",
                  (self.password, self.token))


class WhatsAppAccount(_Base):
    """WhatsApp-Empfänger über WAHA (eigenes Gateway im Netz) oder CallMeBot (Internetdienst)."""
    kind = "whatsapp"

    def __init__(self, index, provider, to, url="", apikey="", session="default", name="", alerts_only=False):
        super().__init__(index, name.strip() or f"whatsapp-{index}")
        self.provider = provider.strip().lower()
        self.to = to.strip()
        self.url = url.strip().rstrip("/")
        self.apikey = apikey.strip()
        self.session = session.strip() or "default"
        self.alerts_only = alerts_only

    @property
    def digits(self):
        return re.sub(r"\D", "", self.to)

    @property
    def chat_id(self):
        return self.to if "@" in self.to else f"{self.digits}@c.us"

    def masked_to(self):
        return "…" + self.digits[-3:] if "@" not in self.to else self.to.split("@")[0][:3] + "…@" + self.to.split("@")[1]

    @staticmethod
    def text(msg):
        icon = "⚠️" if msg.get("alert") else "✅"
        return f"{icon} *{msg['title']}*\n{msg['message']}"

    def describe(self):
        ziel = self.url or CALLMEBOT_URL
        return (f"{self.name} (WhatsApp über {self.provider} {ziel}, Empfänger {self.masked_to()}"
                f"{', nur Ausfälle' if self.alerts_only else ''})")

    def to_dict(self):
        ziel = "" if self.provider == "callmebot" and not self.url else f" {self.url}"
        return self.base_dict(f"WhatsApp über {self.provider}{ziel} · Empfänger {self.masked_to()}"
                              + (" · nur Ausfälle" if self.alerts_only else ""))

    def send(self, msg):
        if self.provider == "waha":
            headers = {"Content-Type": "application/json", "User-Agent": f"{NAME}/{VERSION}"}
            if self.apikey:
                headers["X-Api-Key"] = self.apikey
            body = {"session": self.session, "chatId": self.chat_id, "text": self.text(msg)}
            req = urllib.request.Request(self.url + "/api/sendText", data=json.dumps(body).encode("utf-8"),
                                         headers=headers, method="POST")
            http_send(req, " – API-Key von WAHA prüfen", (self.apikey,))
        else:   # callmebot
            q = urllib.parse.urlencode({"phone": "+" + self.digits, "text": self.text(msg), "apikey": self.apikey})
            req = urllib.request.Request(f"{self.url or CALLMEBOT_URL}?{q}",
                                         headers={"User-Agent": f"{NAME}/{VERSION}"})
            http_send(req, " – API-Key von CallMeBot prüfen", (self.apikey,))


def _text(d, key):
    return str(d.get(key) or "").strip()


def parse_tags(value):
    """Kommagetrennt oder mit Leerzeichen getrennt -> Liste ohne Doppelte, Reihenfolge bleibt."""
    out = []
    for t in re.split(r"[,\s]+", str(value or "")):
        if t and t not in out:
            out.append(t)
    return out


def build_ntfy(d, index):
    """ntfy-Konto aus einem dict; ValueError mit lesbarem Text bei ungültigen Angaben."""
    url, topic = _text(d, "url"), _text(d, "topic")
    if not url or not topic:
        raise ValueError("URL und Topic müssen ausgefüllt sein")
    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        raise ValueError("die URL muss mit http:// oder https:// beginnen")
    user, password, token = _text(d, "user"), str(d.get("password") or ""), _text(d, "token")
    if token:
        user = password = ""
    elif bool(user) != bool(password):
        raise ValueError("Benutzer und Passwort gehören zusammen")
    acc = Account(index, url, topic, _text(d, "name"), user, password, token)
    acc.tags = parse_tags(d.get("tags"))
    acc.id = _text(d, "id")
    return acc


def build_whatsapp(d, index, alerts_only=False):
    provider, to = _text(d, "provider").lower(), _text(d, "to")
    if provider not in ("waha", "callmebot"):
        raise ValueError("Anbieter muss waha oder callmebot sein")
    if not re.sub(r"\D", "", to) and "@" not in to:
        raise ValueError("Empfänger fehlt (Rufnummer international, z. B. 491701234567)")
    url = _text(d, "url")
    if provider == "waha" and urllib.parse.urlparse(url).scheme not in ("http", "https"):
        raise ValueError("die Adresse von WAHA (http://…) fehlt")
    if provider == "callmebot" and not _text(d, "apikey"):
        raise ValueError("der API-Key von CallMeBot fehlt")
    acc = WhatsAppAccount(index, provider, to, url, _text(d, "apikey"), _text(d, "session") or "default",
                          _text(d, "name"), alerts_only)
    acc.id = _text(d, "id")
    return acc


def load_accounts(env):
    """ntfy-Konten aus einem Mapping (z. B. os.environ). Unvollständige Einträge werden gemeldet und ignoriert."""
    out = []
    for n in range(1, MAX_ACCOUNTS + 1):
        p = f"NTFY_{n}_"
        vals = {k[len(p):].lower(): v for k, v in env.items() if k.startswith(p) and str(v).strip()}
        if not vals:
            continue
        if bool(vals.get("user")) != bool(vals.get("password")) and not vals.get("token"):
            log.warning("%sUSER und %sPASSWORD gehören zusammen – Konto %d wird ohne Anmeldung genutzt", p, p, n)
            vals.pop("user", None)
            vals.pop("password", None)
        try:
            out.append(build_ntfy(vals, n))
        except ValueError as e:
            log.warning("%s…: %s – Konto %d wird ignoriert", p, e, n)
    return out


def load_whatsapp(env):
    """WhatsApp-Konten aus einem Mapping. WHATSAPP_ALERTS_ONLY=1: nur Ausfälle melden, keine Wiederkehr."""
    out = []
    alerts_only = parse_bool(env.get("WHATSAPP_ALERTS_ONLY"))
    for n in range(1, MAX_ACCOUNTS + 1):
        p = f"WHATSAPP_{n}_"
        v = {k[len(p):].lower(): x for k, x in env.items() if k.startswith(p) and str(x).strip()}
        if not v:
            continue
        try:
            out.append(build_whatsapp(v, n, alerts_only))
        except ValueError as e:
            log.warning("%s…: %s – Konto %d wird ignoriert", p, e, n)
    return out


# ---- Konfiguration (data/notify.json, bearbeitbar in der Oberfläche) ----

def default_config():
    return {"version": 1, "prio_alert": DEFAULT_ALERT, "prio_ok": DEFAULT_OK, "whatsapp_alerts_only": False,
            "ntfy": [], "whatsapp": []}


def _new_id():
    return secrets.token_hex(4)


def config_from_env(env):
    """Erstbefüllung aus den NTFY_*/WHATSAPP_*-Zeilen der .env."""
    cfg = default_config()
    cfg["prio_alert"] = parse_priority(env.get("NTFY_PRIORITY_ALERT"), DEFAULT_ALERT)
    cfg["prio_ok"] = parse_priority(env.get("NTFY_PRIORITY_OK"), DEFAULT_OK)
    cfg["whatsapp_alerts_only"] = parse_bool(env.get("WHATSAPP_ALERTS_ONLY"))
    for a in load_accounts(env):
        cfg["ntfy"].append({"id": _new_id(), "name": a.name, "url": a.url, "topic": a.topic, "user": a.user,
                            "password": a.password, "token": a.token, "tags": ", ".join(a.tags)})
    for a in load_whatsapp(env):
        cfg["whatsapp"].append({"id": _new_id(), "name": a.name, "provider": a.provider, "to": a.to, "url": a.url,
                                "session": a.session, "apikey": a.apikey})
    return cfg


def build_accounts(cfg):
    """Konten aus der Konfiguration; ValueError nennt das fehlerhafte Konto."""
    out = []
    for i, d in enumerate(cfg.get("ntfy", []), 1):
        try:
            out.append(build_ntfy(d, i))
        except ValueError as e:
            raise ValueError(f"ntfy-Konto {i}: {e}") from None
    for i, d in enumerate(cfg.get("whatsapp", []), 1):
        try:
            out.append(build_whatsapp(d, i, bool(cfg.get("whatsapp_alerts_only"))))
        except ValueError as e:
            raise ValueError(f"WhatsApp-Konto {i}: {e}") from None
    return out


def public_config(cfg):
    """Konfiguration für die Oberfläche: Geheimnisse nie ausliefern, nur ob sie gesetzt sind."""
    out = {k: cfg.get(k) for k in ("version", "prio_alert", "prio_ok", "whatsapp_alerts_only")}
    out["ntfy"] = []
    for d in cfg.get("ntfy", []):
        out["ntfy"].append({"id": d.get("id", ""), "name": d.get("name", ""), "url": d.get("url", ""),
                            "topic": d.get("topic", ""), "user": d.get("user", ""), "tags": d.get("tags", ""),
                            "auth": "token" if d.get("token") else "basic" if d.get("user") else "none",
                            "secret_set": bool(d.get("token") or d.get("password"))})
    out["whatsapp"] = []
    for d in cfg.get("whatsapp", []):
        out["whatsapp"].append({"id": d.get("id", ""), "name": d.get("name", ""),
                                "provider": d.get("provider", "waha"), "to": d.get("to", ""),
                                "url": d.get("url", ""), "session": d.get("session", "default"),
                                "secret_set": bool(d.get("apikey"))})
    return out


def merge_config(old, new):
    """Neue Eingaben aus der Oberfläche prüfen und mit der alten Konfiguration zusammenführen.
    Leere Geheimnisfelder behalten den gespeicherten Wert; Anmeldeart 'none' löscht ihn."""
    if not isinstance(new, dict):
        raise ValueError("Ungültige Eingabe")
    cfg = default_config()
    for key, default in (("prio_alert", DEFAULT_ALERT), ("prio_ok", DEFAULT_OK)):
        try:
            v = int(new.get(key, default))
        except (TypeError, ValueError):
            raise ValueError("Priorität muss 1 bis 5 sein") from None
        if not 1 <= v <= 5:
            raise ValueError("Priorität muss 1 bis 5 sein")
        cfg[key] = v
    cfg["whatsapp_alerts_only"] = bool(new.get("whatsapp_alerts_only"))
    olds = {d.get("id"): d for kind in ("ntfy", "whatsapp") for d in old.get(kind, [])}
    for kind in ("ntfy", "whatsapp"):
        entries = new.get(kind) or []
        if not isinstance(entries, list) or len(entries) > MAX_ACCOUNTS:
            raise ValueError(f"Höchstens {MAX_ACCOUNTS} {kind}-Konten")
        for d in entries:
            if not isinstance(d, dict):
                raise ValueError("Ungültige Eingabe")
            prev = olds.get(d.get("id")) or {}
            e = {"id": prev.get("id") or _new_id()}
            if kind == "ntfy":
                mode = d.get("auth", "none")
                e.update(name=_text(d, "name"), url=_text(d, "url"), topic=_text(d, "topic"), user="", password="",
                         token="", tags=", ".join(parse_tags(d.get("tags"))))
                if mode == "token":
                    e["token"] = _text(d, "token") or prev.get("token", "")
                    if not e["token"]:
                        raise ValueError(f"ntfy-Konto '{e['name'] or e['topic']}': Token fehlt")
                elif mode == "basic":
                    e["user"] = _text(d, "user")
                    e["password"] = str(d.get("password") or "") or prev.get("password", "")
            else:
                e.update(name=_text(d, "name"), provider=_text(d, "provider").lower(), to=_text(d, "to"),
                         url=_text(d, "url"), session=_text(d, "session") or "default",
                         apikey=_text(d, "apikey") or prev.get("apikey", ""))
            cfg[kind].append(e)
    build_accounts(cfg)     # Prüfung, wirft ValueError
    return cfg


class NotifyStore:
    """Liest und schreibt data/notify.json (enthält Zugangsdaten, daher Rechte 0600)."""

    def __init__(self, path):
        self.path = path

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                cfg = json.load(f)
            base = default_config()
            base.update({k: cfg[k] for k in base if k in cfg})
            build_accounts(base)
            return base
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as e:
            bad = self.path + ".defekt"
            log.error("%s ist unbrauchbar (%s) – umbenannt nach %s, Benachrichtigung ist aus", self.path, e, bad)
            try:
                os.replace(self.path, bad)
            except OSError:
                pass
            return default_config()

    def save(self, cfg):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)


class _Worker(threading.Thread):
    def __init__(self, acc, on_failure):
        super().__init__(name=f"{acc.kind}-{acc.index}", daemon=True)
        self.acc, self.on_failure = acc, on_failure
        self.q = queue.Queue()

    def run(self):
        while True:
            job = self.q.get()
            if job is None:
                return
            msg, delays = job
            err = ""
            for i, d in enumerate(delays):
                if d:
                    time.sleep(d)
                try:
                    self.acc.send(msg)
                    self.acc.last_ok, self.acc.last_error = time.time(), ""
                    log.debug("Benachrichtigung %s: gesendet (%s)", self.acc.name, msg["title"])
                    err = ""
                    break
                except Exception as e:  # noqa: BLE001 – der Thread darf nie sterben
                    err = str(e) or type(e).__name__
                    log.debug("Benachrichtigung %s: Versuch %d/%d fehlgeschlagen: %s", self.acc.name, i + 1,
                              len(delays), err)
            if err:
                self.acc.last_error = err
                log.warning("Benachrichtigung %s: '%s' nicht zugestellt: %s", self.acc.name, msg["title"], err)
                if self.on_failure:
                    try:
                        self.on_failure(self.acc, msg, err)
                    except Exception:  # noqa: BLE001
                        log.exception("Fehler im Fehlerhandler")


class Notifier:
    def __init__(self, accounts, prio_alert=DEFAULT_ALERT, prio_ok=DEFAULT_OK, on_failure=None):
        self.prio_alert, self.prio_ok = prio_alert, prio_ok
        self.on_failure = on_failure
        self.accounts = list(accounts)
        self._workers = [_Worker(a, self._failed) for a in self.accounts]
        self._started = False
        self._lock = threading.Lock()

    def _failed(self, acc, msg, err):
        if self.on_failure:
            self.on_failure(acc, msg, err)

    @property
    def enabled(self):
        return bool(self.accounts)

    def start(self):
        with self._lock:
            self._started = True
            for w in self._workers:
                w.start()

    def stop(self):
        with self._lock:
            workers = list(self._workers)
        for w in workers:
            w.q.put(None)
        for w in workers:
            if w.is_alive():
                w.join(timeout=3)

    def configure(self, accounts, prio_alert, prio_ok):
        """Konten und Prioritäten zur Laufzeit austauschen (Oberfläche). Wartende Meldungen des alten Satzes
        werden noch abgearbeitet. Der Zustand (zuletzt gesendet/Fehler) bleibt je Konto-ID erhalten."""
        with self._lock:
            old = {a.id: a for a in self.accounts if a.id}
            for a in accounts:
                o = old.get(a.id)
                if o and o.kind == a.kind:
                    a.last_ok, a.last_error = o.last_ok, o.last_error
            retired = self._workers
            self.accounts = list(accounts)
            self.prio_alert, self.prio_ok = prio_alert, prio_ok
            self._workers = [_Worker(a, self._failed) for a in self.accounts]
            if self._started:
                for w in self._workers:
                    w.start()
        for w in retired:
            if w.is_alive():
                w.q.put(None)

    def payload_for(self, ev):
        """Meldung (dict) für ein Ereignis, None wenn es nicht gemeldet wird."""
        spec = KINDS.get(ev.kind)
        if spec is None:
            return None
        art, title, tags = spec
        return {"title": title.format(name=ev.name or ev.ain),
                "message": ev.msg,
                "priority": self.prio_alert if art == "alert" else self.prio_ok,
                "tags": tags + [NAME],
                "alert": art == "alert"}

    def notify_event(self, ev):
        msg = self.payload_for(ev)
        if msg is None or not self.enabled:
            return
        with self._lock:
            workers = list(self._workers)
        for w in workers:
            if msg["alert"] or not w.acc.alerts_only:
                w.q.put((dict(msg), RETRY_DELAYS))

    def send_test(self):
        """Testmeldung (normale Priorität), ein Versuch je Konto, wartet auf das Ergebnis."""
        res = []
        for acc in list(self.accounts):
            msg = {"title": f"{NAME} Testmeldung",
                   "message": f"Testmeldung von {NAME} {VERSION} – die Benachrichtigung funktioniert.",
                   "priority": self.prio_ok, "tags": ["white_check_mark", NAME], "alert": False}
            try:
                acc.send(msg)
                acc.last_ok, acc.last_error = time.time(), ""
                res.append({"name": acc.name, "ok": True, "error": ""})
            except Exception as e:  # noqa: BLE001
                acc.last_error = str(e) or type(e).__name__
                res.append({"name": acc.name, "ok": False, "error": acc.last_error})
        return res

    def status(self):
        return {"accounts": [a.to_dict() for a in self.accounts],
                "prio_alert": self.prio_alert, "prio_ok": self.prio_ok}
