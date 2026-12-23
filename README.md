# fbsmart
## FRITZ!Box Smart-Home DECT Geräteüberwachung im Browser, mit Überwachung auf Kontaktverlust und WhatsUp/ntfy-Meldung

Docker-Container für einen Server ohne Bildschirm. Zeigt die Smart-Home-Geräte der FRITZ!Box (z. B. FRITZ!Smart Thermo 301) im Browser und überwacht ausgewählte DECT-Geräte auf Kontaktverlust. Die Weboberfläche läuft auf **Port 9999**.

- **Geräte:** Liste mit Statuspunkt (grün in Ordnung, orange Batterie schwach, rot nicht verbunden oder Fehlercode), Suche, Filter „Nur Probleme“, Details je Gerät, Original-XML.
- **Überwachung:** Geräte ankreuzen, Abfrageintervall (Standard 60 s = 1 min, mindestens 10 s) und „Verlust melden nach n Fehlabfragen“ einstellen. Ereignisse: Kontaktverlust und Wiederkehr, FRITZ!Box nicht erreichbar, Anmeldung abgelehnt, Gerät nicht mehr vorhanden, Start/Ende.
- **Benachrichtigung:** per ntfy an bis zu 9 Konten (z. B. ntfy und NotifyNG) und per WhatsApp (WAHA oder CallMeBot). Ausfall mit hoher, Wiederkehr mit normaler Priorität.
- **Darstellung:** Hell, Dunkel oder System; Schrift mit `A-`/`A+` skalierbar (Standard 125 %). Beides wird im Browser gemerkt.
- **Anmeldung:** mit denselben Zugangsdaten wie für die FRITZ!Box (`FB_USER`/`FB_PASSWORD` aus der `.env`).

## Voraussetzungen

- Docker mit Compose-Plugin auf dem Server, der die FRITZ!Box im Netz erreicht.
- Ein FRITZ!Box-Benutzer mit dem Recht „Smart Home“ (FRITZ!Box → System → FRITZ!Box-Benutzer). Die Verbindung läuft über http (kein https).

## Installation und Update

Das ZIP nie direkt ins Installationsverzeichnis entpacken, sondern in einen Staging-Ordner; nur `update.sh` schreibt ins Ziel.

```bash
# Erstinstallation
unzip fbsmart-1.4.0.zip -d ~/pakete/fbsmart-1.4.0
~/pakete/fbsmart-1.4.0/update.sh -d ~/fbsmart --dry-run     # nur anzeigen
~/pakete/fbsmart-1.4.0/update.sh -d ~/fbsmart
cd ~/fbsmart
cp .env.example .env && nano .env      # FB_URL, FB_USER, FB_PASSWORD, ggf. FBSMART_UID/GID
docker compose up -d --build           # beim ersten Mal von Hand; update.sh startet ohne .env nicht
```

Ab dem zweiten Mal reicht eines von beiden (das Ziel steht dann als `APP_DIR` in der `.env`):

```bash
# Variante A: Staging-Ordner
unzip fbsmart-1.0.1.zip -d ~/pakete/fbsmart-1.0.1 && ~/pakete/fbsmart-1.0.1/update.sh
# Variante B: vorhandenes update.sh verarbeitet das ZIP
cd ~/fbsmart && ./update.sh -z ~/Downloads/fbsmart-1.0.1.zip
```

Die Zielordner werden in dieser Reihenfolge bestimmt: `-d <pfad>`, `APP_DIR` aus der `.env` (zuerst neben dem Skript, dann im aktuellen Ordner), Ordner des Skripts bzw. aktueller Ordner falls dort installiert, sonst `~/fbsmart`. Die erste Logzeile von `update.sh` nennt Ziel und Herkunft.

`update.sh` legt vor jedem Update eine Sicherung in `.backup/` an (die letzten 5 bleiben), baut das Image neu und startet den Container. Der Datenordner `data/` wird nie angefasst.

| Option | Wirkung |
|---|---|
| `-h`, `--help` | Hilfe |
| `-V`, `--version` | Paketversion und installierte Version |
| `-s`, `--status` | installierte Version, Pfad, Containerstatus |
| `-z`, `--zip <datei>` | Paket direkt verarbeiten |
| `-d`, `--dir <pfad>` | Installationsziel |
| `-n`, `--dry-run` | nur anzeigen, nichts ändern |
| `-y`, `--yes` | keine Rückfragen |
| `-f`, `--force` | Downgrade bzw. gleiche Version erneut installieren |
| `--no-restart` | Container nicht neu starten |
| `--rollback` | letzte Sicherung wiederherstellen |
| `--log-level <stufe>`, `-v`, `--trace` | Log-Level von `update.sh` (auch `FBSMART_LOG_LEVEL`) |

Geschützte Dateien (werden nie überschrieben): `.env`, `docker-compose.override.yml`. Weicht eine geschützte Datei von der neuen Vorlage ab, bleibt das Original und die neue Version landet als `<datei>.new`.

**Lokale Anpassungen** (Port, Netzwerk, `extra_hosts` …) gehören nur in `docker-compose.override.yml`; Vorlage: `docker-compose.override.example.yml`. Die `docker-compose.yml` wird bei jedem Update überschrieben.

## Benutzung

Im Browser `http://<server>:9999` öffnen und mit den FRITZ!Box-Zugangsdaten anmelden. Ein anderer Port nach außen: `FBSMART_HOST_PORT` in der `.env`.

Auf der Seite „Überwachung“ die Geräte ankreuzen, Intervall einstellen, „Speichern“. Der Dienst übernimmt Änderungen sofort. Im Reiter steht „(Problem)“ in Rot, solange ein überwachtes Gerät oder die FRITZ!Box ausfällt.

Hinweise:
- Im Container wird `fritz.box` nicht immer aufgelöst. Dann in `FB_URL` die IP der FRITZ!Box eintragen (z. B. `http://192.168.178.1`).
- Nach einer abgelehnten Anmeldung wartet die Überwachung mindestens 5 Minuten, um keine Sperre der FRITZ!Box auszulösen.
- Hinter einem Reverse Proxy (z. B. Nginx Proxy Manager) sieht der Server nur die Adresse des Proxys; die Sperre nach Fehlversuchen gilt dann für alle gemeinsam.
- Es gibt keine Verschlüsselung auf Port 9999. Für HTTPS einen Reverse Proxy davorsetzen.

### Benachrichtigung einrichten (Reiter „Einstellungen“)

Alle Konten für ntfy und WhatsApp (je bis zu 9) legst du im Browser unter **Einstellungen** an, änderst und löschst sie dort. „Speichern“ gilt sofort, ein Neustart ist nicht nötig. Die Testmeldung geht an alle gespeicherten Konten; unter jedem Konto steht, wann zuletzt gesendet wurde oder welcher Fehler auftrat. Gespeichert wird in `data/notify.json` (Rechte 600, enthält Zugangsdaten). Passwörter, Token und API-Keys zeigt die Oberfläche nie an; ein leeres Feld behält den gespeicherten Wert. Zum Entfernen einer ntfy-Anmeldung die Anmeldeart auf „ohne“ stellen.

**Übernahme aus der `.env`:** Existiert `data/notify.json` noch nicht, werden beim ersten Start vorhandene `NTFY_*`/`WHATSAPP_*`-Zeilen der `.env` dorthin übernommen (einmalig). Danach gilt nur noch die Oberfläche, diese Zeilen werden nicht mehr gelesen und können aus der `.env` entfernt werden. Neue Installationen brauchen sie nicht.

### Benachrichtigung per ntfy

**Tags:** Pro Konto lassen sich zusätzliche Tags eintragen, mit Komma oder Leerzeichen getrennt (`house, heizung`). Sie werden zu den festen Tags ergänzt: `warning` bei Ausfall bzw. `white_check_mark` bei Wiederkehr, dazu immer `fbsmart`. Ntfy zeigt Tags mit Emoji-Kürzel (z. B. `house`, `fire`) als Emoji an, andere als Text. In der `.env`-Erstübernahme: `NTFY_1_TAGS`.

Die Einträge lassen sich in den Einstellungen setzen. Die frühere `.env`-Schreibweise (nur noch für die Erstübernahme, siehe oben):

```
NTFY_1_NAME=ntfy
NTFY_1_URL=http://192.168.178.10:8080     # Basis-URL ohne Topic
NTFY_1_TOPIC=heizung
NTFY_1_TOKEN=tk_…                         # oder NTFY_1_USER + NTFY_1_PASSWORD, oder gar nichts
NTFY_2_NAME=NotifyNG
NTFY_2_URL=http://192.168.178.10:8088
NTFY_2_TOPIC=heizung
NTFY_2_USER=…
NTFY_2_PASSWORD=…
```

| Ereignis | Priorität |
|---|---|
| Kontaktverlust eines Geräts, Gerät fehlt in der FRITZ!Box, FRITZ!Box nicht erreichbar, Anmeldung abgelehnt | 4 (hoch), einstellbar in den Einstellungen (früher `NTFY_PRIORITY_ALERT`) |
| Kontakt wiederhergestellt, FRITZ!Box wieder erreichbar | 3 (normal), einstellbar in den Einstellungen (früher `NTFY_PRIORITY_OK`) |

Start, Stopp und Konfigurationsänderungen werden nicht gemeldet. Wurde ein Gerät schon vor einem Neustart des Containers vermisst, kommt die Ausfallmeldung nach dem Start erneut (mit dem Zusatz „beim Start bereits festgestellt“).

**Topic-Namen sind groß-/kleinschreibungsabhängig:** `heizung` und `Heizung` sind verschiedene Topics. Ein Versand mit „ok“ erscheint nur dort, wo genau diese Schreibweise abonniert ist. Der Benutzer braucht Schreibrecht auf das Topic. Auf der Seite „Überwachung“ zeigt der Abschnitt „Benachrichtigung (ntfy)“ die Konten und den letzten Sendestatus; „Testmeldung senden“ schickt eine Meldung mit normaler Priorität an alle Konten. Zustellung: bis zu 3 Versuche je Konto (sofort, nach 5 s, nach 20 s). Scheitert sie endgültig, erscheint eine Warnung im Journal und in der Ereignisliste. Gesendet wird per JSON an die Basis-URL (wie die Home-Assistant-Integration); der Server muss das unterstützen. Zugangsdaten stehen nie im Log.

### Benachrichtigung per WhatsApp

WhatsApp bietet für Privatleute keine offizielle Schnittstelle. `fbsmart` unterstützt deshalb zwei Wege; die offizielle Meta-Cloud-API (Vorlagen, Firmenkonto) ist nicht eingebaut. Gemeldet werden dieselben Ereignisse wie bei ntfy, mit Symbol statt Priorität (⚠️ Ausfall, ✅ Wiederkehr). Mit der Option „WhatsApp nur bei Ausfällen“ (früher `WHATSAPP_ALERTS_ONLY=1`) kommen nur die Ausfälle. Beliebig viele Empfänger (bis 9) lassen sich anlegen, z. B. zwei Handys.

**WAHA** (empfohlen, alles bleibt im Heimnetz): ein eigener Docker-Container ([WAHA](https://waha.devlike.pro), Image `devlikeapro/waha`), der sich per QR-Code wie WhatsApp Web mit einem WhatsApp-Konto koppelt. Am besten ein eigenes Konto/eine eigene Nummer dafür nehmen, die Nutzung ist inoffiziell und kann gegen die WhatsApp-Bedingungen verstoßen. Die kostenlose Ausführung kennt nur die Sitzung `default`.

```
WHATSAPP_1_NAME=Handy Wiese
WHATSAPP_1_PROVIDER=waha
WHATSAPP_1_TO=491701234567                 # Rufnummer international ohne + und Nullen, oder Gruppen-ID …@g.us
WHATSAPP_1_URL=http://192.168.178.20:3000  # Adresse von WAHA
WHATSAPP_1_SESSION=default
WHATSAPP_1_APIKEY=                         # nur falls WAHA mit API-Key läuft (X-Api-Key)
```

**CallMeBot** (kostenlos, nur an die eigene Nummer, kein eigenes Gateway): Der Dienst läuft im Internet, die Meldungen (mit Gerätenamen) gehen also über fremde Server. Den API-Key gibt es nach einmaliger Freischaltung über callmebot.com (Anleitung dort).

```
WHATSAPP_2_PROVIDER=callmebot
WHATSAPP_2_TO=491701234567
WHATSAPP_2_APIKEY=…
```

Jeder Empfänger ist ein eigenes Konto (`WHATSAPP_1_…` bis `WHATSAPP_9_…`) und kann einen anderen Weg nutzen. Unvollständige Einträge werden beim Start als Warnung gemeldet und ignoriert. Zustellung, Wiederholungen und Testmeldung funktionieren wie bei ntfy. Rufnummern erscheinen in Oberfläche und Log nur gekürzt, API-Keys nie.

### Daten (`<APP_DIR>/data/`)

| Datei | Inhalt |
|---|---|
| `watch.conf` | Einstellungen der Überwachung (`WATCH_INTERVAL`, `WATCH_CONFIRM`, `WATCH_DEVICES`) |
| `events.log` | Ereignisse, Tab-getrennt (1 MB, eine Altdatei `events.log.1`) |
| `notify.json` | Benachrichtigungskonten (ntfy, WhatsApp) und Prioritäten, geschrieben von der Oberfläche (Rechte 600) |
| `secret.key` | Schlüssel für die Anmelde-Cookies (Rechte 600) |

Von der Rust-Version (0.3.0) lassen sich `watch.conf` und `events.log` unverändert in diesen Ordner kopieren.

## Logs ansehen

Der Container schreibt mit dem Docker-Logtreiber `journald` ins Journal, Kennung `fbsmart`:

```bash
journalctl -t fbsmart                 # alles
journalctl -t fbsmart -f              # live mitlesen
journalctl -t fbsmart -p warning      # nur WARN und schlimmer
journalctl -t fbsmart --since today
journalctl CONTAINER_TAG=fbsmart      # gleichwertig
docker logs -f fbsmart                # direkt aus dem Container
```

Der Docker-Treiber kennt nur stdout und stderr: INFO und darunter erscheinen mit Priorität 6, WARN und ERROR (stderr) mit Priorität 3. Jede Meldung beginnt mit `[ERROR]`, `[WARN]`, `[INFO]`, `[DEBUG]` oder `[TRACE]`.

Log-Level per `FBSMART_LOG_LEVEL` in der `.env` (ERROR, WARN, INFO, DEBUG, TRACE; Standard INFO), danach `docker compose up -d`. Zum Testen: `docker compose run --rm fbsmart python -m app --trace`. TRACE enthält die Rohantworten der FRITZ!Box. Passwörter und vollständige Session-IDs stehen nie im Log. `update.sh` loggt unter der Kennung `fbsmart-update`.

Ohne journald: im Override `json-file` mit Rotation wählen (Vorlage in `docker-compose.override.example.yml`) oder `FBSMART_LOG_FILE=/data/logs/fbsmart.log` setzen. Diese Datei hat Zeitstempel in Lokalzeit und rotiert bei 1 MB oder jeden Montag, was zuerst eintritt; 4 alte Dateien bleiben erhalten.

## Version

```bash
docker exec fbsmart python -m app --version     # fbsmart 1.4.0
```

Die Version steht in der Weboberfläche rechts in der Überschrift. Quelle der Wahrheit ist `app/__init__.py`; `update.sh` (`PAKET_VERSION`) und `CHANGELOG.md` müssen vor einem Release übereinstimmen.

## Entwicklung

```bash
pip install -r requirements.txt pytest
python -m pytest -q                              # Tests (u. a. AVM-Testvektoren für die Anmeldung)
FB_URL=http://192.168.178.1 FB_USER=… FB_PASSWORD=… FBSMART_DATA=./data python -m app --port 9999 -v
```

Aufbau: `app/fritz.py` (Anmeldung, Abruf), `app/devices.py` (XML-Parser), `app/render.py` (Anzeige), `app/watch.py` (Konfiguration, Ereignisse, Zustandsverfolgung), `app/monitor.py` (Hintergrund-Thread), `app/notify.py` (ntfy, WhatsApp), `app/static/favicon.*` (Reiter-Symbol), `app/server.py` (Flask), `app/static`, `app/templates` (Oberfläche).
