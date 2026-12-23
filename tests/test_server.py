import os

import pytest

from app.devices import parse_list
from app.server import create_app
from app.watch import Paths, WatchConfig

HERE = os.path.dirname(os.path.abspath(__file__))


class FakeService:
    def __init__(self):
        with open(os.path.join(HERE, "beispiel.xml"), encoding="utf-8") as f:
            self.devs = parse_list(f.read())

    def devices(self, max_age=0):
        return self.devs, 1_700_000_000

    def cached(self):
        return self.devs, 1_700_000_000


class FakeMonitor:
    def __init__(self, d):
        from app.watch import EventLog
        self.cfg = WatchConfig()
        self.events = EventLog(Paths(d).events)
        self.saved = None

    def alive(self):
        return True

    def status(self):
        return {"alive": True, "last_check": "", "config": self.cfg.to_dict(),
                "box": {"status": "ok", "since": ""}, "devices": [], "problem": False}

    def set_config(self, cfg):
        self.cfg = self.saved = cfg


@pytest.fixture
def client(tmp_path):
    mon = FakeMonitor(str(tmp_path))
    app = create_app({"user": "wiese", "password": "geheim", "data_dir": str(tmp_path)}, FakeService(), mon)
    app.testing = True
    c = app.test_client()
    c.mon = mon
    return c


def anmelden(c, pw="geheim"):
    return c.post("/login", data={"username": "wiese", "password": pw})


def test_ohne_anmeldung_gesperrt(client):
    assert client.get("/").status_code == 302
    for url in ("/api/devices", "/api/watch", "/api/device?ain=x"):
        assert client.get(url).status_code == 401
    assert client.get("/healthz").status_code == 200       # ohne Anmeldung für den Docker-Healthcheck


def test_login(client):
    assert anmelden(client, "falsch").status_code == 401
    assert client.get("/api/devices").status_code == 401
    assert anmelden(client).status_code == 302
    j = client.get("/api/devices").get_json()
    assert [d["name"] for d in j["devices"]] == ["Wohnzimmer", "Steckdose & Co", "Heizung alle"]
    d = client.get("/api/device?ain=11657 0258381").get_json()
    assert d["sections"][0]["name"] == "Allgemein" and d["raw"].startswith("<device")
    assert client.get("/api/device?ain=unbekannt").status_code == 404


def test_post_braucht_header(client):
    anmelden(client)
    body = {"interval": 30, "confirm": 2, "devices": ["11657 0258381"]}
    assert client.post("/api/watch/config", json=body).status_code == 400
    r = client.post("/api/watch/config", json=body, headers={"X-Requested-With": "fbsmart"})
    assert r.status_code == 200 and client.mon.saved.interval == 30 and client.mon.saved.confirm == 2
    assert client.get("/api/devices").get_json()["devices"][0]["watched"] is True


def test_logout(client):
    anmelden(client)
    assert client.post("/logout").status_code == 302
    assert client.get("/api/devices").status_code == 401


def test_sperre_nach_fehlversuchen(client, monkeypatch):
    monkeypatch.setattr("app.server.time.sleep", lambda s: None)
    for _ in range(5):
        anmelden(client, "falsch")
    r = anmelden(client)                                   # richtiges Passwort, aber gesperrt
    assert r.status_code == 401 and "Fehlversuche" in r.get_data(as_text=True)


def test_version_in_ueberschrift(client):
    anmelden(client)
    from app import VERSION
    html = client.get("/").get_data(as_text=True)
    assert f'<span class="version">v{VERSION}</span>' in html


def test_notify_api(tmp_path):
    from app.notify import Account, Notifier
    mon = FakeMonitor(str(tmp_path))
    n = Notifier([Account(1, "http://127.0.0.1:1", "t", user="u", password="geheim")])
    app = create_app({"user": "wiese", "password": "geheim", "data_dir": str(tmp_path)}, FakeService(), mon, n)
    c = app.test_client()
    assert c.post("/api/notify/test", headers={"X-Requested-With": "fbsmart"}).status_code == 401
    anmelden(c)
    assert c.post("/api/notify/test").status_code == 400                       # ohne XHR-Header
    r = c.post("/api/notify/test", headers={"X-Requested-With": "fbsmart"}).get_json()
    assert r["results"][0]["ok"] is False and r["accounts"][0]["last_error"]
    w = c.get("/api/watch").get_json()
    assert w["notify"]["accounts"][0]["name"] == "ntfy-1" and w["notify"]["prio_alert"] == 4
    assert "geheim" not in str(w)
    # ohne Konten: 400
    app2 = create_app({"user": "wiese", "password": "geheim", "data_dir": str(tmp_path)}, FakeService(), mon)
    c2 = app2.test_client(); anmelden(c2)
    assert c2.post("/api/notify/test", headers={"X-Requested-With": "fbsmart"}).status_code == 400


def test_settings_api(tmp_path):
    import json, stat
    from app.notify import Notifier
    mon = FakeMonitor(str(tmp_path))
    n = Notifier([])
    n.start()
    app = create_app({"user": "wiese", "password": "geheim", "data_dir": str(tmp_path)}, FakeService(), mon, n)
    c = app.test_client()
    X = {"X-Requested-With": "fbsmart"}
    assert c.get("/api/settings").status_code == 401
    anmelden(c)
    g = c.get("/api/settings").get_json()
    assert g["config"]["ntfy"] == [] and g["config"]["prio_alert"] == 4
    body = {"prio_alert": 5, "prio_ok": 3, "whatsapp_alerts_only": True,
            "ntfy": [{"name": "Haus", "url": "http://127.0.0.1:1", "topic": "Heizung", "auth": "basic",
                      "user": "u", "password": "geheimespw"}],
            "whatsapp": [{"name": "Ich", "provider": "waha", "to": "+49 170 1", "url": "http://127.0.0.1:1",
                          "apikey": "wakey"},
                         {"name": "Partner", "provider": "callmebot", "to": "491702", "apikey": "cmb"}]}
    assert c.post("/api/settings", json=body).status_code == 400                    # ohne XHR-Header
    r = c.post("/api/settings", json=body, headers=X)
    assert r.status_code == 200, r.get_data(as_text=True)
    j = r.get_json()
    assert [a.name for a in n.accounts] == ["Haus", "Ich", "Partner"] and n.prio_alert == 5
    assert n.accounts[1].alerts_only is True
    for geheim in ("geheimespw", "wakey", "cmb"):
        assert geheim not in r.get_data(as_text=True)
    assert j["config"]["ntfy"][0]["secret_set"] is True and j["config"]["ntfy"][0]["auth"] == "basic"
    path = os.path.join(str(tmp_path), "notify.json")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert json.load(open(path))["ntfy"][0]["password"] == "geheimespw"
    # Speichern ohne erneute Eingabe der Geheimnisse behält sie (Zustellung am Passwort erkennbar)
    cfg = j["config"]
    cfg["ntfy"][0]["topic"] = "Heizung2"
    r = c.post("/api/settings", json=cfg, headers=X)
    assert r.status_code == 200
    d = json.load(open(path))
    assert d["ntfy"][0]["password"] == "geheimespw" and d["ntfy"][0]["topic"] == "Heizung2"
    assert d["whatsapp"][0]["apikey"] == "wakey" and d["ntfy"][0]["id"] == cfg["ntfy"][0]["id"]
    # Anmeldeart "ohne" löscht die Zugangsdaten
    cfg["ntfy"][0]["auth"] = "none"
    c.post("/api/settings", json=cfg, headers=X)
    assert json.load(open(path))["ntfy"][0]["password"] == ""
    # Validierung
    bad = {"ntfy": [{"name": "x", "url": "ftp://x", "topic": "t", "auth": "none"}]}
    r = c.post("/api/settings", json=bad, headers=X)
    assert r.status_code == 400 and "ntfy-Konto 1" in r.get_json()["error"]
    assert c.post("/api/settings", json={"whatsapp": [{"provider": "callmebot", "to": "49170"}]},
                  headers=X).status_code == 400
    assert c.post("/api/settings", json={"prio_alert": 9}, headers=X).status_code == 400
    assert len(json.load(open(path))["whatsapp"]) == 2          # Fehler ändern nichts
    n.stop()


def test_config_aus_env_und_defekte_datei(tmp_path):
    from app.notify import NotifyStore, build_accounts, config_from_env
    env = {"NTFY_1_URL": "http://n:80", "NTFY_1_TOPIC": "Heizung", "NTFY_PRIORITY_ALERT": "5",
           "WHATSAPP_1_PROVIDER": "callmebot", "WHATSAPP_1_TO": "49170", "WHATSAPP_1_APIKEY": "k",
           "WHATSAPP_ALERTS_ONLY": "1"}
    cfg = config_from_env(env)
    assert cfg["prio_alert"] == 5 and cfg["whatsapp_alerts_only"] and len(build_accounts(cfg)) == 2
    st = NotifyStore(str(tmp_path / "notify.json"))
    assert st.load() is None
    st.save(cfg)
    assert st.load()["ntfy"][0]["topic"] == "Heizung"
    (tmp_path / "notify.json").write_text("{kaputt")
    assert st.load()["ntfy"] == [] and (tmp_path / "notify.json.defekt").exists() and st.load() is None
