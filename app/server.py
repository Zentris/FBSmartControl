"""Flask-Web-Oberfläche: Anmeldung mit den FRITZ!Box-Zugangsdaten aus der .env, Geräte, Überwachung."""
import hmac
import os
import secrets
import time
from datetime import timedelta

from flask import Flask, jsonify, redirect, render_template, request, send_from_directory, session, url_for

from . import NAME, VERSION
from .fritz import AuthError, FritzError
from .logsetup import log
from .notify import Notifier, NotifyStore, build_accounts, default_config, merge_config, public_config
from .render import device_detail, device_json
from .watch import MIN_INTERVAL, MAX_INTERVAL, WatchConfig

MAX_FAILS = 5          # Fehlversuche je Adresse, danach Sperre
LOCK_SECS = 60


def _secret_key(data_dir):
    path = os.path.join(data_dir, "secret.key")
    try:
        with open(path, encoding="utf-8") as f:
            key = f.read().strip()
            if len(key) >= 32:
                return key
    except OSError:
        pass
    key = secrets.token_hex(32)
    os.makedirs(data_dir, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(key)
    return key


def create_app(settings, service, monitor, notifier=None, store=None):
    """settings: dict mit user, password, data_dir, session_hours."""
    app = Flask(__name__)
    app.secret_key = _secret_key(settings["data_dir"])
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_NAME="fbsmart_session",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=settings.get("session_hours", 168)),
        JSON_AS_ASCII=False,
    )
    notifier = notifier if notifier is not None else Notifier([])
    store = store or NotifyStore(os.path.join(settings["data_dir"], "notify.json"))
    fails = {}   # Adresse -> (Anzahl, gesperrt bis)

    def configured():
        return bool(settings["user"]) and bool(settings["password"])

    @app.context_processor
    def inject():
        return {"version": VERSION, "name": NAME}

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def logged_in():
        return session.get("user") is not None

    def api_guard():
        """None, wenn zugelassen; sonst Fehlerantwort. POST verlangt zusätzlich den XHR-Header (CSRF)."""
        if not logged_in():
            return jsonify(error="Nicht angemeldet"), 401
        if request.method != "GET" and request.headers.get("X-Requested-With") != "fbsmart":
            return jsonify(error="Ungültige Anfrage"), 400
        return None

    # ---- Seiten ----
    @app.get("/healthz")
    def healthz():
        ok = monitor.alive()
        return ("ok", 200) if ok else ("Überwachung antwortet nicht", 503)

    @app.get("/favicon.ico")
    def favicon():
        return send_from_directory(app.static_folder, "favicon.ico", mimetype="image/x-icon")

    @app.get("/")
    def index():
        if not logged_in():
            return redirect(url_for("login"))
        return render_template("index.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        error = None
        if request.method == "POST":
            ip = request.remote_addr or "?"
            count, until = fails.get(ip, (0, 0.0))
            if until > time.time():
                error = f"Zu viele Fehlversuche. Bitte {int(until - time.time()) + 1} s warten."
            elif not configured():
                error = "FB_USER und FB_PASSWORD fehlen in der .env des Servers."
            else:
                u = request.form.get("username", "")
                p = request.form.get("password", "")
                ok_u = hmac.compare_digest(u.encode(), settings["user"].encode())
                ok_p = hmac.compare_digest(p.encode(), settings["password"].encode())
                if ok_u and ok_p:
                    fails.pop(ip, None)
                    session.clear()
                    session["user"] = u
                    session.permanent = True
                    log.info("Anmeldung an der Weboberfläche: '%s' von %s", u, ip)
                    return redirect(url_for("index"))
                count += 1
                fails[ip] = (0, time.time() + LOCK_SECS) if count >= MAX_FAILS else (count, 0.0)
                log.warning("Fehlgeschlagene Anmeldung an der Weboberfläche von %s", ip)
                time.sleep(1)   # bremst Raten
                error = "Benutzer oder Passwort falsch."
        elif logged_in():
            return redirect(url_for("index"))
        return render_template("login.html", error=error, configured=configured()), (401 if error else 200)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    # ---- API ----
    @app.get("/api/devices")
    def api_devices():
        if (r := api_guard()) is not None:
            return r
        error = None
        try:
            devs, ts = service.devices(max_age=0 if request.args.get("refresh") else 5)
        except (FritzError, ValueError) as e:
            devs, ts = service.cached()
            error = str(e)
            log.debug("Abruf für die Oberfläche fehlgeschlagen: %s", e)
        cfg = monitor.cfg
        return jsonify(
            error=error,
            auth_error=isinstance(error, str) and "Anmeldung abgelehnt" in error,
            updated=time.strftime("%H:%M:%S", time.localtime(ts)) if ts else "",
            devices=[device_json(d, cfg.watches(d.ain)) for d in (devs or [])],
        )

    @app.get("/api/device")
    def api_device():
        if (r := api_guard()) is not None:
            return r
        ain = request.args.get("ain", "")
        devs, _ = service.cached()
        for d in devs or []:
            if d.ain == ain:
                return jsonify(device_detail(d))
        return jsonify(error="Gerät nicht gefunden"), 404

    @app.get("/api/watch")
    def api_watch():
        if (r := api_guard()) is not None:
            return r
        st = monitor.status()
        devs, _ = service.cached()
        known = [{"ain": d.ain, "label": f"{d.name or d.ain} – {d.product}"} for d in (devs or []) if not d.is_group]
        for a in st["config"]["devices"]:
            if not any(k["ain"].replace(" ", "") == a.replace(" ", "") for k in known):
                known.append({"ain": a, "label": f"{a} (nicht in der aktuellen Liste)"})
        st["known"] = known
        st["events"] = [e.to_dict() for e in monitor.events.read(500)]
        st["limits"] = {"min": MIN_INTERVAL, "max": MAX_INTERVAL}
        st["notify"] = notifier.status()
        return jsonify(st)

    @app.post("/api/notify/test")
    def api_notify_test():
        if (r := api_guard()) is not None:
            return r
        if not notifier.enabled:
            return jsonify(error="Keine Benachrichtigungskonten konfiguriert"), 400
        res = notifier.send_test()
        for x in res:
            (log.info if x["ok"] else log.warning)("Testmeldung an %s: %s", x["name"], "ok" if x["ok"] else x["error"])
        return jsonify(results=res, **notifier.status())

    def _settings_reply():
        cfg = store.load() or default_config()
        return jsonify(config=public_config(cfg), notify=notifier.status())

    @app.get("/api/settings")
    def api_settings():
        if (r := api_guard()) is not None:
            return r
        return _settings_reply()

    @app.post("/api/settings")
    def api_settings_save():
        if (r := api_guard()) is not None:
            return r
        old = store.load() or default_config()
        try:
            cfg = merge_config(old, request.get_json(silent=True))
        except ValueError as e:
            return jsonify(error=str(e)), 400
        try:
            store.save(cfg)
        except OSError as e:
            log.error("notify.json konnte nicht geschrieben werden: %s", e)
            return jsonify(error="Speichern fehlgeschlagen: " + str(e.strerror or e)), 500
        notifier.configure(build_accounts(cfg), cfg["prio_alert"], cfg["prio_ok"])
        log.info("Benachrichtigung konfiguriert: %d ntfy-, %d WhatsApp-Konto/Konten", len(cfg["ntfy"]),
                 len(cfg["whatsapp"]))
        return _settings_reply()

    @app.post("/api/watch/config")
    def api_watch_config():
        if (r := api_guard()) is not None:
            return r
        data = request.get_json(silent=True) or {}
        try:
            cfg = WatchConfig(int(data.get("interval", 60)), int(data.get("confirm", 1)),
                              [str(a) for a in data.get("devices", [])])
        except (TypeError, ValueError):
            return jsonify(error="Ungültige Werte"), 400
        monitor.set_config(cfg)
        log.info("Überwachung konfiguriert: %d Gerät(e), Intervall %d s", len(cfg.devices), cfg.interval)
        return jsonify(ok=True, config=cfg.to_dict())

    return app
