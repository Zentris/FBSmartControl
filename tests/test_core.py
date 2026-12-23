import os

from app import VERSION
from app.devices import parse_list
from app.envfile import parse_env, save_env
from app.fritz import compute_response, normalize_base
from app.logsetup import parse_level, scrub_sid
from app.render import function_bits, health, hkr_temp, sections, summary
from app.watch import (Event, EventLog, Tracker, WatchConfig, fmt_dur)

HERE = os.path.dirname(os.path.abspath(__file__))


def beispiel():
    with open(os.path.join(HERE, "beispiel.xml"), encoding="utf-8") as f:
        return parse_list(f.read())


def test_pbkdf2_testvektor_avm():
    assert compute_response("2$10000$5A1711$2000$5A1722", "1example!") == \
        "5A1722$1798a1672bca7c6463d6b245f82b53703b0f50813401b03e4045a5861e689adb"


def test_md5_testvektor_avm():
    assert compute_response("1234567z", "äbc") == "1234567z-9e224a41eeefa284df7bb0f26c2913e2"


def test_sid_wird_entfernt():
    m = "http://x/webservices/homeautoswitch.lua?switchcmd=a&sid=a1b2c3d4e5f60718: Connection Failed"
    assert scrub_sid(m) == "http://x/webservices/homeautoswitch.lua?switchcmd=a&sid=…: Connection Failed"
    assert scrub_sid("ohne") == "ohne"


def test_base_url():
    assert normalize_base("fritz.box/") == "http://fritz.box"
    assert normalize_base("http://192.168.178.1") == "http://192.168.178.1"


def test_loglevel():
    assert parse_level("warn") is not None and parse_level("TRACE") is not None
    assert parse_level("quatsch") is None


def test_version_format():
    assert len(VERSION.split(".")) == 3


def test_parse_beispiel():
    d = beispiel()
    assert len(d) == 3
    assert d[0].name == "Wohnzimmer" and d[0].ain == "11657 0258381"
    assert d[0].get("hkr.tsoll") == "44" and d[0].present and not d[1].present
    assert d[1].name == "Steckdose & Co"
    assert d[2].is_group and d[2].product == "Gruppe"
    assert d[0].raw.startswith("<device") and d[0].raw.rstrip().endswith("</device>")


def test_falsches_xml():
    for bad in ("<foo/>", "kein xml"):
        try:
            parse_list(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_render():
    d = beispiel()
    assert hkr_temp("43") == "21,5 °C" and hkr_temp("253") == "AUS" and hkr_temp("254") == "EIN"
    assert summary(d[0]) == "Ist 21,5 °C / Soll 22,0 °C"
    assert summary(d[1]) == "Schalter an, 12,50 W"
    assert [health(x) for x in d] == ["ok", "bad", "ok"]
    assert "Heizkörperregler" in function_bits("64")
    rows = dict((n, r) for n, r in sections(d[1]))
    assert ("Verbunden", "nein", "bad") in rows["Allgemein"]
    assert ("Spannung", "230,1 V", "") in rows["Energiemessung"]


def test_envfile(tmp_path):
    p = tmp_path / "x.conf"
    p.write_text("# Kommentar\nA=1\nB='zwei'\n")
    save_env(str(p), {"A": 5, "C": "neu"})
    t = p.read_text()
    assert "# Kommentar" in t and parse_env(t) == {"A": "5", "B": "zwei", "C": "neu"}


def test_watchconfig(tmp_path):
    c = WatchConfig(5, 99, ["a b", "ab", " ", "c"])
    assert c.interval == 10 and c.confirm == 20 and c.devices == ["a b", "c"]
    assert c.watches("ab") and not c.watches("x")
    p = str(tmp_path / "w.conf")
    c.save(p)
    assert WatchConfig.load(p) == c
    assert WatchConfig.load(str(tmp_path / "fehlt")).interval == 60


def test_event_roundtrip(tmp_path):
    log = EventLog(str(tmp_path / "events.log"))
    log.append(Event(1_700_000_000, "WARN", "LOST", "1 2", "Name\tmit Tab", "Meldung\nzwei Zeilen"))
    log.append(Event(1_700_000_100, "INFO", "RESTORED", "1 2", "Name", "ok"))
    evs = log.read()
    assert [e.kind for e in evs] == ["RESTORED", "LOST"]      # neueste zuerst
    assert evs[1].name == "Name mit Tab" and "\n" not in evs[1].msg


def test_fmt_dur():
    assert fmt_dur(5) == "5 s" and fmt_dur(125) == "2 min 5 s" and fmt_dur(3700) == "1 h 1 min"


def _setze(devs, present_map):
    for d in devs:
        d.fields = [(k, present_map.get(d.ain, v) if k == "present" else v) for k, v in d.fields]
    return devs


def test_tracker_verlust_und_wiederkehr():
    t = Tracker()
    t.set_config(WatchConfig(60, 1, ["11657 0258381"]))
    assert t.update(1000, devices=beispiel()) == []                     # ok beim Start
    ev = t.update(1060, devices=_setze(beispiel(), {"11657 0258381": "0"}))
    assert [e.kind for e in ev] == ["LOST"] and ev[0].level == "WARN"
    assert t.update(1120, devices=_setze(beispiel(), {"11657 0258381": "0"})) == []   # nicht doppelt melden
    ev = t.update(1180, devices=beispiel())
    assert [e.kind for e in ev] == ["RESTORED"] and "Ausfall 2 min 0 s" in ev[0].msg


def test_tracker_bestaetigung():
    t = Tracker()
    t.set_config(WatchConfig(60, 3, ["11657 0258381"]))
    t.update(0, devices=beispiel())
    bad = lambda: _setze(beispiel(), {"11657 0258381": "0"})  # noqa: E731
    assert t.update(60, devices=bad()) == [] and t.update(120, devices=bad()) == []
    assert [e.kind for e in t.update(180, devices=bad())] == ["LOST"]
    assert t.snapshot()[0]["since"] == 60                                # Beginn = erste Fehlabfrage
    t2 = Tracker()
    t2.set_config(WatchConfig(60, 3, ["11657 0258381"]))
    t2.update(0, devices=beispiel())
    t2.update(60, devices=bad())
    t2.update(120, devices=beispiel())                                   # Aussetzer kürzer als 3 Abfragen
    assert t2.update(180, devices=bad()) == []


def test_tracker_start_verloren_und_fehlt():
    t = Tracker()
    t.set_config(WatchConfig(60, 1, ["08761 0000434", "9999 9999"]))
    ev = t.update(0, devices=beispiel())
    assert sorted(e.kind for e in ev) == ["LOST", "MISSING"]
    assert any("beim Start" in e.msg for e in ev)


def test_tracker_box_ausfall():
    t = Tracker()
    t.set_config(WatchConfig(60, 1, ["11657 0258381"]))
    assert t.box_status() == ("unknown", 0)
    ev = t.update(0, problem=("down", "weg"))
    assert [e.kind for e in ev] == ["BOX_DOWN"] and t.box_status() == ("down", 0)
    assert t.update(60, problem=("down", "weg")) == []                   # nur einmal melden
    ev = t.update(120, problem=("auth", "falsch"))
    assert [e.kind for e in ev] == ["AUTH_FAILED"] and t.box_status()[0] == "auth"
    ev = t.update(180, devices=beispiel())
    assert [e.kind for e in ev] == ["BOX_UP"] and t.box_status() == ("ok", 0)
