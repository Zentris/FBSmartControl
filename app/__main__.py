"""Startpunkt: python -m app  (im Container Port 9999)."""
import argparse
import os
import signal
import sys

from . import NAME, VERSION
from . import logsetup
from .fritz import FritzService
from .logsetup import log


def main(argv=None):
    p = argparse.ArgumentParser(prog=NAME, description="FRITZ!Box Smart-Home: Weboberfläche und Überwachung")
    p.add_argument("-V", "--version", action="store_true", help="Version ausgeben")
    p.add_argument("--host", default=os.environ.get("FBSMART_HOST", "0.0.0.0"), help="Bindeadresse (Standard 0.0.0.0)")
    p.add_argument("--port", type=int, default=int(os.environ.get("FBSMART_PORT", "9999")), help="Port (Standard 9999)")
    p.add_argument("--data-dir", default=os.environ.get("FBSMART_DATA", "/data"), help="Datenordner (Standard /data)")
    p.add_argument("--log-level", help="ERROR|WARN|INFO|DEBUG|TRACE (auch FBSMART_LOG_LEVEL)")
    p.add_argument("-v", action="store_true", help="entspricht --log-level DEBUG")
    p.add_argument("--trace", action="store_true", help="entspricht --log-level TRACE")
    a = p.parse_args(argv)
    if a.version:
        print(f"{NAME} {VERSION}")
        return 0

    name = "TRACE" if a.trace else "DEBUG" if a.v else a.log_level or os.environ.get("FBSMART_LOG_LEVEL") or "INFO"
    level = logsetup.parse_level(name)
    if level is None:
        print(f"Fehler: Ungültiges Log-Level: {name}", file=sys.stderr)
        return 2
    logfile = os.environ.get("FBSMART_LOG_FILE") or None
    logsetup.setup(level, logfile)
    log.info("%s %s gestartet", NAME, VERSION)

    url = os.environ.get("FB_URL", "http://fritz.box")
    user = os.environ.get("FB_USER", "")
    password = os.environ.get("FB_PASSWORD", "")
    if not user or not password:
        log.error("FB_USER und/oder FB_PASSWORD fehlen (.env) – Anmeldung an der Weboberfläche ist nicht möglich")
    log.debug("Konfiguration: url=%s user=%s data=%s host=%s port=%d", url, user, a.data_dir, a.host, a.port)

    from .monitor import Monitor
    from .notify import Notifier, NotifyStore, build_accounts, config_from_env
    from .server import create_app

    store = NotifyStore(os.path.join(a.data_dir, "notify.json"))
    ncfg = store.load()
    if ncfg is None:
        ncfg = config_from_env(os.environ)
        if ncfg["ntfy"] or ncfg["whatsapp"]:
            store.save(ncfg)
            log.info("Benachrichtigung: Konfiguration aus der .env nach %s übernommen – ab jetzt Änderungen in der "
                     "Oberfläche (Reiter Einstellungen), NTFY_*/WHATSAPP_* in der .env werden nicht mehr gelesen", store.path)
    accounts = build_accounts(ncfg)
    notifier = Notifier(accounts, ncfg["prio_alert"], ncfg["prio_ok"])
    if accounts:
        log.info("Benachrichtigung: %d Konto/Konten, ntfy: Ausfall mit Priorität %d, Wiederkehr mit Priorität %d",
                 len(accounts), notifier.prio_alert, notifier.prio_ok)
        for acc in accounts:
            log.info("Benachrichtigung: %s", acc.describe())
    else:
        log.info("Benachrichtigung: nicht konfiguriert (Oberfläche, Reiter Einstellungen)")

    service = FritzService(url, user, password)
    monitor = Monitor(service, a.data_dir, notifier)
    notifier.on_failure = monitor.notify_failed
    app = create_app({"user": user, "password": password, "data_dir": a.data_dir,
                      "session_hours": int(os.environ.get("FBSMART_SESSION_HOURS", "168"))}, service, monitor,
                     notifier, store)
    notifier.start()
    monitor.start()

    from waitress import create_server
    server = create_server(app, host=a.host, port=a.port, threads=8, ident=NAME, clear_untrusted_proxy_headers=True)

    def shutdown(signum, _frame):
        log.info("Signal %s empfangen, beende", signal.Signals(signum).name)
        server.close()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    log.info("Weboberfläche auf http://%s:%d", a.host, a.port)
    try:
        server.run()
    except OSError:
        pass   # Server wurde per Signal geschlossen
    finally:
        monitor.stop()
        notifier.stop()
        service.close()
        log.info("%s beendet", NAME)
    return 0


if __name__ == "__main__":
    sys.exit(main())
