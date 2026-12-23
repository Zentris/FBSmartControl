"""Aufbereitung der Gerätedaten für die Anzeige (deutsche Bezeichnungen und Einheiten)."""
import datetime
import re


def _de(x, nd):
    return f"{x:.{nd}f}".replace(".", ",")


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def norm(path):
    return re.sub(r"\[[^\]]*\]", "", path)


def hkr_temp(v):
    if v == "253":
        return "AUS"
    if v == "254":
        return "EIN"
    n = _num(v)
    return f"{_de(n / 2, 1)} °C" if n is not None else v


def _tenth(v, unit):
    n = _num(v)
    return f"{_de(n / 10, 1)} {unit}" if n is not None else v


def _epoch(v):
    try:
        t = int(v)
    except (TypeError, ValueError):
        return v
    if t == 0:
        return "–"
    return datetime.datetime.fromtimestamp(t).strftime("%d.%m.%Y %H:%M:%S")


def _ja_nein(v):
    return {"1": "ja", "0": "nein"}.get(v, v)


ERRORS = {
    "0": "kein Fehler",
    "1": "keine Adaptierung möglich (korrekt am Heizkörper montiert?)",
    "2": "Ventilhub zu kurz oder Batterieleistung zu schwach",
    "3": "keine Ventilbewegung möglich (Ventilstößel klemmt?)",
    "4": "Installation wird vorbereitet",
    "5": "Installationsmodus, kann auf das Ventil montiert werden",
    "6": "passt sich an den Ventilhub an",
}


def error_text(v):
    return f"{v} – {ERRORS[v]}" if v in ERRORS else v


FUNCTION_BITS = [
    (1, "HAN-FUN-Gerät"), (4, "Licht"), (16, "Alarm-Sensor"), (32, "Taster"), (64, "Heizkörperregler"),
    (128, "Energiemessgerät"), (256, "Temperatursensor"), (512, "Schaltsteckdose"), (1024, "DECT-Repeater"),
    (2048, "Mikrofon"), (8192, "HAN-FUN-Unit"), (32768, "an/aus schaltbar"), (65536, "Helligkeit/Level"),
    (131072, "Farbe"),
]


def function_bits(mask):
    if not str(mask).isdigit():
        return mask
    m = int(mask)
    namen = [n for b, n in FUNCTION_BITS if m & b]
    rest = m & ~sum(b for b, _ in FUNCTION_BITS)
    if rest:
        namen.append(f"weitere Bits 0x{rest:x}")
    return f"{mask} ({', '.join(namen)})"


def format_value(path, v):
    p = norm(path)
    last = p.rsplit(".", 1)[-1]
    if v == "":
        return "–"
    n = _num(v)
    if p in ("hkr.tist", "hkr.tsoll", "hkr.absenk", "hkr.komfort", "hkr.nextchange.tchange"):
        return hkr_temp(v)
    if p == "temperature.celsius":
        return _tenth(v, "°C")
    if p == "temperature.offset":
        return _tenth(v, "K")
    if p == "powermeter.voltage":
        return f"{_de(n / 1000, 1)} V" if n is not None else v
    if p == "powermeter.power":
        return f"{_de(n / 1000, 2)} W" if n is not None else v
    if p == "powermeter.energy":
        return f"{n:.0f} Wh ({_de(n / 1000, 3)} kWh)" if n is not None else v
    if p == "humidity.rel_humidity":
        return f"{v} %"
    if p in ("battery", "hkr.battery"):
        return f"{v} %"
    if p == "hkr.errorcode":
        return error_text(v)
    if p in ("switch.state", "simpleonoff.state"):
        return {"1": "an", "0": "aus"}.get(v, v)
    if p == "alert.state":
        return {"1": "Alarm", "0": "kein Alarm"}.get(v, v)
    if p == "switch.mode":
        return {"auto": "Automatik"}.get(v, v)
    if last in ("lock", "devicelock"):
        return {"1": "gesperrt", "0": "frei"}.get(v, v)
    if last in ("present", "txbusy", "batterylow", "windowopenactiv", "boostactive", "summeractive",
                "holidayactive"):
        return _ja_nein(v)
    if last in ("endperiod", "windowopenactiveendtime", "boostactiveendtime", "lastpressedtimestamp",
                "endtime"):
        return _epoch(v)
    return v


LABELS = {
    "present": "Verbunden", "txbusy": "Sendet gerade", "battery": "Batterieladung",
    "hkr.battery": "Batterieladung", "batterylow": "Batterie schwach", "hkr.batterylow": "Batterie schwach",
    "temperature.celsius": "Temperatur (Sensor)", "temperature.offset": "Temperatur-Offset",
    "hkr.tist": "Ist-Temperatur", "hkr.tsoll": "Soll-Temperatur", "hkr.absenk": "Absenk-Temperatur",
    "hkr.komfort": "Komfort-Temperatur", "hkr.lock": "Tastensperre (App/UI)",
    "hkr.devicelock": "Tastensperre (am Gerät)", "hkr.errorcode": "Fehlercode",
    "hkr.windowopenactiv": "Fenster offen erkannt", "hkr.windowopenactiveendtime": "Fenster-offen bis",
    "hkr.boostactive": "Boost aktiv", "hkr.boostactiveendtime": "Boost bis",
    "hkr.summeractive": "Sommerprogramm aktiv", "hkr.holidayactive": "Urlaubsprogramm aktiv",
    "hkr.nextchange.endperiod": "Nächster Wechsel um", "hkr.nextchange.tchange": "Temperatur nach Wechsel",
    "switch.state": "Schaltzustand", "switch.mode": "Modus", "switch.lock": "Tastensperre (App/UI)",
    "switch.devicelock": "Tastensperre (am Gerät)", "powermeter.voltage": "Spannung",
    "powermeter.power": "Leistung", "powermeter.energy": "Energie gesamt",
    "humidity.rel_humidity": "Relative Luftfeuchte", "alert.state": "Alarmzustand",
    "groupinfo.masterdeviceid": "Master-Geräte-ID", "groupinfo.members": "Mitglieder (Geräte-IDs)",
    "button.lastpressedtimestamp": "Zuletzt gedrückt", "button@identifier": "Taster-AIN",
    "button@id": "Taster-ID",
}


def label(path):
    base = LABELS.get(norm(path))
    if base is None:
        return path
    return base + "".join(re.findall(r"\[[^\]]*\]", path))


SECTIONS = {
    "present": "Allgemein", "txbusy": "Allgemein", "battery": "Batterie", "batterylow": "Batterie",
    "hkr": "Heizkörperregler", "switch": "Schalter", "simpleonoff": "Ein/Aus", "powermeter": "Energiemessung",
    "temperature": "Temperatur", "humidity": "Luftfeuchte", "alert": "Alarmsensor", "button": "Taster",
    "groupinfo": "Gruppe",
}

ATTR_LABELS = {
    "identifier": "AIN", "id": "ID", "functionbitmask": "Funktionen", "fwversion": "Firmware",
    "manufacturer": "Hersteller", "productname": "Produkt",
}


def section_of(path):
    return SECTIONS.get(re.split(r"[.@]", norm(path))[0], "Weitere Werte")


def summary(d):
    teile = []
    if d.get("hkr.tist") is not None:
        soll = d.get("hkr.tsoll") or "-"
        teile.append(f"Ist {hkr_temp(d.get('hkr.tist'))} / Soll {hkr_temp(soll)}")
    elif d.get("switch.state") is not None:
        t = f"Schalter {format_value('switch.state', d.get('switch.state'))}"
        if d.get("powermeter.power") is not None:
            t += f", {format_value('powermeter.power', d.get('powermeter.power'))}"
        teile.append(t)
    elif d.get("temperature.celsius") is not None:
        teile.append(format_value("temperature.celsius", d.get("temperature.celsius")))
    if d.get("batterylow") == "1" or d.get("hkr.batterylow") == "1":
        teile.append("Batterie schwach")
    err = d.get("hkr.errorcode")
    if err is not None and err != "0":
        teile.append("Fehler")
    return ", ".join(teile)


def health(d):
    """'ok' | 'warn' | 'bad'"""
    err = d.get("hkr.errorcode")
    if not d.present or (err is not None and err != "0"):
        return "bad"
    if d.get("batterylow") == "1" or d.get("hkr.batterylow") == "1":
        return "warn"
    return "ok"


def value_class(lbl, value):
    if lbl == "Verbunden" and value == "nein":
        return "bad"
    if lbl == "Fehlercode" and not value.startswith("0"):
        return "bad"
    if lbl in ("Batterie schwach", "Fenster offen erkannt") and value == "ja":
        return "warn"
    return ""


def sections(d):
    """[(Abschnitt, [(Bezeichnung, Wert, Klasse)])]"""
    out = [("Allgemein", [])]
    for k, v in d.attrs:
        val = function_bits(v) if k == "functionbitmask" else (v or "–")
        out[0][1].append((ATTR_LABELS.get(k, k), val, ""))
    for path, v in d.fields:
        sec = section_of(path)
        lbl, val = label(path), format_value(path, v)
        row = (lbl, val, value_class(lbl, val))
        for name, rows in out:
            if name == sec:
                rows.append(row)
                break
        else:
            out.append((sec, [row]))
    return [(n, r) for n, r in out if r]


def device_json(d, watched=False):
    return {
        "ain": d.ain,
        "name": d.name or "(ohne Namen)",
        "product": d.product,
        "is_group": d.is_group,
        "present": d.present,
        "health": health(d),
        "summary": summary(d),
        "watched": watched,
    }


def device_detail(d):
    return {
        "ain": d.ain,
        "name": d.name or "(ohne Namen)",
        "product": d.product,
        "present": d.present,
        "sections": [{"name": n, "rows": [list(r) for r in rows]} for n, rows in sections(d)],
        "raw": d.raw,
    }
