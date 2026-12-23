# Changelog

## 1.4.0 – 2026-11-30

### Hinzugefügt
- ntfy-Konten haben ein Feld **Zusätzliche Tags** (Reiter Einstellungen), mit Komma oder Leerzeichen getrennt. Sie kommen zu den bisherigen festen Tags (`warning`/`white_check_mark` und `fbsmart`) dazu, die bleiben unverändert.

## 1.3.0 – 2026-11-30

### Hinzugefügt
- Neuer Reiter **Einstellungen**: ntfy- und WhatsApp-Konten (je bis zu 9, also auch zwei oder mehr WhatsApp-Empfänger) werden komplett im Browser angelegt, geändert und gelöscht. Dazu die ntfy-Prioritäten für Ausfall/Wiederkehr und die Option „WhatsApp nur bei Ausfällen“. Änderungen gelten sofort ohne Neustart; je Konto wird der letzte Versand bzw. Fehler angezeigt.
- Konfiguration liegt in `data/notify.json` (Rechte 600). Passwörter, Token und API-Keys werden nie an den Browser geliefert; ein leeres Feld behält den gespeicherten Wert.

### Geändert
- Die Benachrichtigungskonten wandern vom Bereich „Überwachung“ in den Reiter „Einstellungen“.
- `NTFY_*`/`WHATSAPP_*` (und `NTFY_PRIORITY_*`, `WHATSAPP_ALERTS_ONLY`) in der `.env` werden nur noch einmalig übernommen, wenn es noch keine `notify.json` gibt. Danach gilt ausschließlich die Oberfläche.

### Hinweis zum Update
Beim ersten Start mit 1.3.0 werden vorhandene Konten aus der `.env` automatisch nach `data/notify.json` übernommen, es ist nichts zu tun. Spätere Änderungen in der `.env` an diesen Zeilen haben keine Wirkung mehr; die Zeilen können entfernt werden.

## 1.2.0 – 2026-11-30

### Hinzugefügt
- WhatsApp-Benachrichtigung, konfigurierbar in der `.env` (`WHATSAPP_<n>_…`, bis zu 9 Empfänger). Zwei Wege: **WAHA** (eigenes WhatsApp-Gateway im Heimnetz) oder **CallMeBot** (Internetdienst). Gemeldet werden dieselben Ereignisse wie bei ntfy; mit `WHATSAPP_ALERTS_ONLY=1` nur Ausfälle, keine Wiederkehr.
- Favicon: gelbes Warndreieck für den Browser-Reiter (SVG, dazu `favicon.ico` als Rückfalllösung).
- README: Hinweis, dass Topic-Namen bei ntfy und NotifyNG groß-/kleinschreibungsabhängig sind.

### Geändert
- Der Abschnitt „Benachrichtigung“ auf der Seite „Überwachung“ zeigt jetzt ntfy- und WhatsApp-Konten (Rufnummern gekürzt), die Testmeldung geht an alle.
- Zustellfehler enthalten, soweit vorhanden, den Fehlertext des Servers (ohne Zugangsdaten).

### Behoben
- Ein unerwarteter Fehler beim Senden (z. B. abgebrochene Verbindung mitten in der Antwort) konnte den Sende-Thread eines Kontos beenden; Fehler werden jetzt immer abgefangen und als Zustellfehler gemeldet.

### Hinweis zum Update
Die `.env` wird nie überschrieben. Neue `WHATSAPP_*`-Zeilen aus `.env.example` von Hand übernehmen, danach `docker compose up -d`. Ohne diese Zeilen ändert sich am Verhalten nichts.

## 1.1.0 – 2026-11-30

### Hinzugefügt
- Benachrichtigung per ntfy (auch ntfy-kompatible Server) mit bis zu 9 Konten, je mit eigener URL, eigenem Topic und eigener Anmeldung (Token oder Benutzer/Passwort). Konfiguration in der `.env` (`NTFY_1_URL`, `NTFY_1_TOPIC`, … siehe `.env.example`).
- Ausfall eines Geräts, Gerät fehlt in der FRITZ!Box, FRITZ!Box nicht erreichbar und abgelehnte Anmeldung werden mit hoher Priorität (4) gemeldet; die Wiederkehr von Gerät und FRITZ!Box mit normaler Priorität (3). Prioritäten einstellbar (`NTFY_PRIORITY_ALERT`, `NTFY_PRIORITY_OK`). Tags `warning`/`white_check_mark` und `fbsmart`.
- Jedes Konto sendet in einem eigenen Thread mit bis zu 3 Versuchen (sofort, nach 5 s, nach 20 s). Ein nicht erreichbarer Server hält weder die anderen Konten noch die Überwachung auf. Scheitert die Zustellung endgültig, steht das als Warnung im Journal und in der Ereignisliste.
- Seite „Überwachung“: Anzeige der ntfy-Konten (ohne Zugangsdaten) mit letztem Sendestatus und Knopf „Testmeldung senden“.

### Hinweis zum Update
Die `.env` wird nie überschrieben. Die neuen `NTFY_*`-Zeilen aus `.env.example` müssen von Hand in die vorhandene `.env` übernommen werden. Nach einer Änderung der `.env`: `docker compose up -d`.

## 1.0.0 – 2026-11-25

Neuer Unterbau: Die Anwendung läuft jetzt als Docker-Container auf einem Server ohne Bildschirm. Die Rust-Programme (0.1.0 bis 0.3.0) sind damit abgelöst; Funktionen und Texte wurden übernommen.

### Hinzugefügt
- Weboberfläche auf Port 9999 statt Desktop-GUI: Geräteliste mit Suche und Filter „Nur Probleme“, Details in Abschnitten, Reiter „XML“, automatische Aktualisierung, Seite „Überwachung“ mit Zustand und Ereignisliste.
- Anmeldung an der Weboberfläche mit den FRITZ!Box-Zugangsdaten aus der `.env` (`FB_USER`, `FB_PASSWORD`). Sitzung 7 Tage gültig (`FBSMART_SESSION_HOURS`), Sperre von 60 s nach 5 Fehlversuchen, Abmelden-Knopf.
- Hell/Dunkel/System-Design und Skalierung der Schrift (70–320 %, Standard 125 %); beides wird im Browser gemerkt.
- Überwachungsdienst läuft im selben Container: Kontaktverlust und Wiederkehr der ausgewählten DECT-Geräte, FRITZ!Box nicht erreichbar, abgelehnte Anmeldung, verschwundene Geräte. Intervall (Standard 60 s) und „Verlust melden nach n Fehlabfragen“ sind in der Oberfläche einstellbar und gelten sofort.
- Meldungen gehen ins Journal (Docker-Logtreiber `journald`, Kennung `fbsmart`) und in die Ereignisliste (`data/events.log`).
- Docker-Healthcheck (`/healthz`), `docker-compose.override.example.yml`, `update.sh` für Docker.
- `--version`/`-V`, `--log-level`, `-v`, `--trace` (auch per `FBSMART_LOG_LEVEL`).

### Geändert
- Zugangsdaten stehen nur noch in der `.env` (kein Anmeldedialog, keine Eingabe im Browser).
- Zahlen mit Dezimalkomma (21,5 °C).
- Der Datenordner heißt weiterhin `data/`; `watch.conf` und `events.log` aus der Rust-Version werden unverändert weiterverwendet.

