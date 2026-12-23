"""Anmeldung an der FRITZ!Box (PBKDF2 ab FRITZ!OS 7.24, sonst MD5) und Abruf der Geräteliste."""
import hashlib
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from . import NAME, VERSION
from .devices import parse_list
from .logsetup import log, mask_sid, scrub_sid, trace

NULL_SID = "0000000000000000"
TIMEOUT = 10


class FritzError(Exception):
    """FRITZ!Box nicht erreichbar oder unerwartete Antwort."""


class AuthError(FritzError):
    """Anmeldung abgelehnt."""


def compute_response(challenge, password):
    """Antwort auf die Challenge (reine Funktion, ohne Netz)."""
    if challenge.startswith("2$"):
        p = challenge[2:].split("$")
        if len(p) != 4:
            raise FritzError(f"Unbekanntes Challenge-Format: {challenge}")
        try:
            iter1, salt1, iter2, salt2 = int(p[0]), bytes.fromhex(p[1]), int(p[2]), bytes.fromhex(p[3])
        except ValueError as e:
            raise FritzError(f"Ungültige Challenge: {challenge}") from e
        h1 = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt1, iter1)
        h2 = hashlib.pbkdf2_hmac("sha256", h1, salt2, iter2)
        return f"{p[3]}${h2.hex()}"
    # älteres Verfahren: MD5 über UTF-16LE von "<challenge>-<passwort>", Zeichen > 255 als '.'
    text = "".join(c if ord(c) <= 255 else "." for c in f"{challenge}-{password}")
    return f"{challenge}-{hashlib.md5(text.encode('utf-16-le')).hexdigest()}"


def normalize_base(url):
    u = url.strip().rstrip("/")
    return u if "://" in u else f"http://{u}"


def _tag(xml, name):
    try:
        for el in ET.fromstring(xml).iter(name):
            return (el.text or "").strip()
    except ET.ParseError:
        pass
    return None


class Fritz:
    """Eine Sitzung an der FRITZ!Box (nicht thread-sicher; sperrt der Aufrufer)."""

    def __init__(self, url, user, password):
        self.base = normalize_base(url)
        self.user = user
        self.password = password
        self.sid = NULL_SID

    def _get(self, path, **query):
        url = f"{self.base}/{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        return self._open(urllib.request.Request(url, headers={"User-Agent": f"{NAME}/{VERSION}"}))

    def _post(self, path, query, form):
        url = f"{self.base}/{path}?" + urllib.parse.urlencode(query)
        req = urllib.request.Request(
            url, data=urllib.parse.urlencode(form).encode(), headers={"User-Agent": f"{NAME}/{VERSION}"}
        )
        return self._open(req)

    def _open(self, req):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raise FritzError(f"HTTP-Status {e.code} von {self.base}") from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            reason = getattr(e, "reason", e)
            if "unknown url type" in str(reason).lower() and self.base.startswith("https"):
                raise FritzError(f"HTTPS wird nicht unterstützt, bitte http:// verwenden ({self.base})") from None
            raise FritzError(f"Verbindung zu {self.base} fehlgeschlagen: {scrub_sid(reason)}") from None

    def login(self):
        log.debug("Anmeldung an %s als '%s'", self.base, self.user)
        body = self._get("login_sid.lua", version="2")
        trace("login_sid.lua (Challenge): %s", body)
        challenge = _tag(body, "Challenge")
        if not challenge:
            raise FritzError("Keine Challenge von der FRITZ!Box erhalten")
        response = compute_response(challenge, self.password)
        body = self._post("login_sid.lua", {"version": "2"}, {"username": self.user, "response": response})
        sid = _tag(body, "SID") or NULL_SID
        if sid == NULL_SID:
            block = _tag(body, "BlockTime") or "0"
            if block.isdigit() and int(block) > 0:
                raise AuthError(f"Anmeldung abgelehnt, die FRITZ!Box sperrt weitere Versuche für {block} s")
            raise AuthError("Anmeldung abgelehnt (Benutzer oder Passwort falsch?)")
        log.debug("Angemeldet, SID %s", mask_sid(sid))
        self.sid = sid

    def device_list_xml(self):
        """Geräteliste als XML. Bei abgelaufener Session wird einmal neu angemeldet."""
        for versuch in range(2):
            if self.sid == NULL_SID:
                self.login()
            log.debug("Rufe getdevicelistinfos ab (SID %s)", mask_sid(self.sid))
            abgelaufen = False
            try:
                body = self._get("webservices/homeautoswitch.lua", switchcmd="getdevicelistinfos", sid=self.sid)
                if body.lstrip().startswith("<"):
                    trace("getdevicelistinfos: %s", body)
                    return body
                abgelaufen = True
            except FritzError as e:
                if "403" not in str(e):
                    raise
                abgelaufen = True
            if versuch == 0:
                log.warning("Session abgelaufen oder ungültig, melde neu an")
                self.sid = NULL_SID
            elif abgelaufen:
                break
        raise FritzError("Zugriff verweigert oder unerwartete Antwort – hat der Benutzer das Recht „Smart Home“?")

    def logout(self):
        if self.sid == NULL_SID:
            return
        sid, self.sid = self.sid, NULL_SID
        try:
            self._get("login_sid.lua", logout="1", sid=sid)
            log.debug("Abgemeldet (SID %s): ok", mask_sid(sid))
        except FritzError:
            log.debug("Abgemeldet (SID %s): fehlgeschlagen", mask_sid(sid))


class FritzService:
    """Eine gemeinsame Sitzung für Web-Oberfläche und Überwachung, mit kurzem Zwischenspeicher."""

    def __init__(self, url, user, password):
        self._fb = Fritz(url, user, password)
        self._lock = threading.Lock()
        self._devices = None
        self._ts = 0.0

    def devices(self, max_age=0.0):
        """(Geräte, Zeitpunkt). Wirft FritzError/AuthError."""
        with self._lock:
            if self._devices is not None and time.time() - self._ts < max_age:
                return self._devices, self._ts
            devs = parse_list(self._fb.device_list_xml())
            self._devices, self._ts = devs, time.time()
            return devs, self._ts

    def cached(self):
        with self._lock:
            return self._devices, self._ts

    def close(self):
        with self._lock:
            self._fb.logout()
