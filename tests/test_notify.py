import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app import notify
from app.notify import Account, Notifier, WhatsAppAccount, load_accounts, load_whatsapp, parse_priority
from app.watch import Event


class Fake(HTTPServer):
    def __init__(self, status=200):
        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n))
                body["_path"], body["_key"] = self.path, self.headers.get("X-Api-Key")
                self.server.got.append((self.headers.get("Authorization"), body))
                self.send_response(self.server.status)
                self.end_headers()
                self.wfile.write(b"{}")

            def do_GET(self):
                self.server.got.append((None, {"path": self.path}))
                self.send_response(self.server.status)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a):
                pass
        super().__init__(("127.0.0.1", 0), H)
        self.status, self.got = status, []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"


@pytest.fixture
def srv():
    s = Fake()
    yield s
    s.shutdown()


def test_prioritaet():
    assert parse_priority("high", 3) == 4 and parse_priority("5", 3) == 5 and parse_priority("", 3) == 3
    assert parse_priority("quatsch", 4) == 4 and parse_priority("9", 4) == 4


def test_konten_laden():
    env = {"NTFY_1_URL": "http://a:8080/", "NTFY_1_TOPIC": "heizung", "NTFY_1_TOKEN": "tk_x",
           "NTFY_2_URL": "http://a:8088", "NTFY_2_TOPIC": "Gästezimmer", "NTFY_2_USER": "u", "NTFY_2_PASSWORD": "p",
           "NTFY_2_NAME": "NotifyNG",
           "NTFY_3_URL": "http://b", "NTFY_4_URL": "ftp://x", "NTFY_4_TOPIC": "t", "NTFY_5_TOPIC": "nur-topic",
           "OTHER": "x"}
    acc = load_accounts(env)
    assert [a.index for a in acc] == [1, 2]
    assert acc[0].url == "http://a:8080" and acc[0].auth == "Token" and acc[0].name == "ntfy-1"
    assert acc[1].name == "NotifyNG" and acc[1].topic == "Gästezimmer" and acc[1].auth == "Benutzer/Passwort"
    assert load_accounts({}) == []


def test_header_ohne_passwort_im_klartext():
    a = Account(1, "http://x", "t", user="wiese", password="geheim")
    assert a.headers()["Authorization"] == "Basic " + base64.b64encode(b"wiese:geheim").decode()
    assert Account(1, "http://x", "t", token="tk_1").headers()["Authorization"] == "Bearer tk_1"
    assert "Authorization" not in Account(1, "http://x", "t").headers()
    assert "geheim" not in a.describe() and "geheim" not in str(a.to_dict())


def test_ereignisse_prioritaet_und_text():
    n = Notifier([], 4, 3)
    lost = n.payload_for(Event(0, "WARN", "LOST", "1 2", "Wohnzimmer", "Kontaktverlust: Wohnzimmer (1 2)"))
    assert lost["priority"] == 4 and lost["title"] == "Kontaktverlust: Wohnzimmer" and "warning" in lost["tags"]
    ok = n.payload_for(Event(0, "INFO", "RESTORED", "1 2", "Wohnzimmer", "Kontakt wiederhergestellt"))
    assert ok["priority"] == 3 and ok["title"] == "Kontakt wieder da: Wohnzimmer" and "white_check_mark" in ok["tags"]
    assert n.payload_for(Event(0, "WARN", "MISSING", "1 2", "", "x"))["title"] == "Gerät fehlt: 1 2"   # ohne Namen: AIN
    assert n.payload_for(Event(0, "INFO", "BOX_UP", msg="x"))["priority"] == 3
    assert n.payload_for(Event(0, "ERROR", "BOX_DOWN", msg="x"))["priority"] == 4
    for kind in ("START", "STOP", "CONFIG", "NOTIFY_FAILED"):
        assert n.payload_for(Event(0, "INFO", kind)) is None


def test_zustellung_an_zwei_konten(srv):
    srv2 = Fake()
    try:
        accs = [Account(1, srv.url, "heizung", token="tk"), Account(2, srv2.url, "Gästezimmer", user="u", password="p")]
        n = Notifier(accs, 4, 3)
        n.start()
        n.notify_event(Event(0, "WARN", "LOST", "1 2", "Wohnzimmer", "Kontaktverlust"))
        n.notify_event(Event(0, "INFO", "RESTORED", "1 2", "Wohnzimmer", "Kontakt wieder da"))
        n.stop()
        for s, topic in ((srv, "heizung"), (srv2, "Gästezimmer")):
            assert [(p["topic"], p["priority"]) for _, p in s.got] == [(topic, 4), (topic, 3)]
        assert srv.got[0][0] == "Bearer tk" and srv2.got[0][0].startswith("Basic ")
        assert accs[0].last_ok > 0 and accs[0].last_error == ""
    finally:
        srv2.shutdown()


def test_testmeldung_und_fehler(srv):
    srv.status = 403
    a = Account(1, srv.url, "t", user="u", password="p")
    res = Notifier([a, Account(2, "http://127.0.0.1:1", "t")]).send_test()
    assert not res[0]["ok"] and "Anmeldung abgelehnt" in res[0]["error"] and "p" != res[0]["error"]
    assert not res[1]["ok"] and a.last_error
    srv.status = 200
    assert Notifier([a]).send_test()[0]["ok"] and a.last_error == ""
    assert srv.got[-1][1]["priority"] == 3


def test_wiederholung_und_fehlerereignis(srv, monkeypatch):
    monkeypatch.setattr(notify, "RETRY_DELAYS", (0, 0, 0))
    srv.status = 500
    fails = []
    n = Notifier([Account(1, srv.url, "t")], on_failure=lambda acc, p, e: fails.append((acc.name, p["title"], e)))
    n.start()
    n.notify_event(Event(0, "WARN", "LOST", "1", "X", "m"))
    n.stop()
    assert len(srv.got) == 3 and len(fails) == 1 and fails[0][:2] == ("ntfy-1", "Kontaktverlust: X")
    assert fails[0][2].startswith("HTTP 500")


def test_whatsapp_laden():
    env = {"WHATSAPP_1_PROVIDER": "waha", "WHATSAPP_1_URL": "http://w:3000/", "WHATSAPP_1_TO": "+49 170 1234567",
           "WHATSAPP_2_PROVIDER": "callmebot", "WHATSAPP_2_TO": "491709999999", "WHATSAPP_2_APIKEY": "k",
           "WHATSAPP_3_PROVIDER": "waha", "WHATSAPP_3_TO": "491701111111",            # URL fehlt
           "WHATSAPP_4_PROVIDER": "callmebot", "WHATSAPP_4_TO": "49170",              # APIKEY fehlt
           "WHATSAPP_5_PROVIDER": "signal", "WHATSAPP_5_TO": "49170",                 # unbekannt
           "WHATSAPP_6_PROVIDER": "waha", "WHATSAPP_6_URL": "http://w", "WHATSAPP_6_TO": "abc",   # keine Nummer
           "WHATSAPP_ALERTS_ONLY": "1"}
    a = load_whatsapp(env)
    assert [x.index for x in a] == [1, 2] and all(x.alerts_only for x in a)
    assert a[0].url == "http://w:3000" and a[0].chat_id == "491701234567@c.us" and a[0].masked_to() == "…567"
    assert "1234567" not in a[0].describe() and "k" != a[1].to_dict()["detail"]
    assert load_whatsapp({}) == [] and not load_whatsapp({"WHATSAPP_1_PROVIDER": "waha", "WHATSAPP_1_URL": "http://w", "WHATSAPP_1_TO": "491"})[0].alerts_only


def test_whatsapp_waha(srv):
    a = WhatsAppAccount(1, "waha", "+49 170 1234567", srv.url, "geheim", "default")
    n = Notifier([a])
    n.start()
    n.notify_event(Event(0, "WARN", "LOST", "1 2", "Wohnzimmer", "Kontaktverlust: Wohnzimmer (1 2)"))
    n.stop()
    _, b = srv.got[0]
    assert b["_path"] == "/api/sendText" and b["_key"] == "geheim" and b["session"] == "default"
    assert b["chatId"] == "491701234567@c.us" and b["text"] == "⚠️ *Kontaktverlust: Wohnzimmer*\nKontaktverlust: Wohnzimmer (1 2)"
    assert WhatsAppAccount(1, "waha", "123456-789@g.us", srv.url).chat_id == "123456-789@g.us"


def test_whatsapp_callmebot(srv):
    a = WhatsAppAccount(1, "callmebot", "+491701234567", srv.url + "/whatsapp.php", "k3y")
    assert Notifier([a]).send_test()[0]["ok"]
    path = srv.got[0][1]["path"]
    assert path.startswith("/whatsapp.php?") and "phone=%2B491701234567" in path and "apikey=k3y" in path
    assert "Testmeldung" in path


def test_whatsapp_nur_ausfaelle_und_fehlertext(srv):
    a = WhatsAppAccount(1, "waha", "491701234567", srv.url, "geheim", alerts_only=True)
    b = WhatsAppAccount(2, "waha", "491701234568", srv.url, "geheim")
    n = Notifier([a, b])
    n.start()
    n.notify_event(Event(0, "WARN", "LOST", "1", "X", "m"))
    n.notify_event(Event(0, "INFO", "RESTORED", "1", "X", "m"))
    n.stop()
    chats = [x[1]["chatId"] for x in srv.got]
    assert chats.count("491701234567@c.us") == 1 and chats.count("491701234568@c.us") == 2
    srv.status = 401
    r = Notifier([a]).send_test()[0]
    assert not r["ok"] and "API-Key von WAHA" in r["error"] and "geheim" not in r["error"]


def test_zusaetzliche_tags(srv):
    from app.notify import build_ntfy, parse_tags
    assert parse_tags(" house,heizung  fire , house") == ["house", "heizung", "fire"] and parse_tags("") == []
    a = build_ntfy({"url": srv.url, "topic": "t", "tags": "house, heizung"}, 1)
    n = Notifier([a])
    n.start()
    n.notify_event(Event(0, "WARN", "LOST", "1", "X", "m"))
    n.stop()
    assert srv.got[0][1]["tags"] == ["warning", "fbsmart", "house", "heizung"]
    assert "Tags house, heizung" in a.to_dict()["detail"]
