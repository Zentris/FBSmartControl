#!/usr/bin/env bash
# =============================================================================
# update.sh – Installation und Update (einheitliche Vorlage, programmierrichtlinien)
# Vorlagen-Version: 1.1.0
# =============================================================================
set -Eeuo pipefail

# ---- Projektspezifisch anpassen ---------------------------------------------
PROJEKT="fbsmart"              # = journald-Identifier des Projekts
PAKET_VERSION="1.4.0"              # aus der Quelle der Wahrheit, beim Paketbau prüfen
STANDARD_ZIEL="${HOME}/${PROJEKT}"  # letzte Wahl, siehe „Ziel bestimmen“; unter HOME, nie /opt
ART="docker"                       # docker | systemd | dateien
SYSTEMD_UNIT="${PROJEKT}.service"  # nur bei ART=systemd
# Dateien, die beim Update nie überschrieben werden (relativ zum Ziel).
# docker-compose.override.yml wird nie ausgeliefert, steht aber zur Sicherheit hier.
GESCHUETZT=(.env docker-compose.override.yml)
SICHERUNGEN_BEHALTEN=5
# -----------------------------------------------------------------------------

EXIT_OK=0; EXIT_FEHLER=1; EXIT_AUFRUF=2; EXIT_NICHTS=3
LOG_ID="${PROJEKT}-update"
ENV_LEVEL_VAR="$(echo "${PROJEKT}" | tr '[:lower:]-' '[:upper:]_')_LOG_LEVEL"
LOG_LEVEL="${!ENV_LEVEL_VAR:-INFO}"

ORIG_ARGS=("$@")
ZIEL=""; ZIP=""; DRY=0; JA=0; FORCE=0; NO_RESTART=0; AKTION="update"
TMP_DIR="${_UPDATE_TMP:-}"   # gesetzt, wenn ein älteres update.sh an dieses übergeben hat

# ---- Logging -----------------------------------------------------------------
level_nr() { case "${1^^}" in ERROR) echo 3;; WARN|WARNING) echo 4;; INFO) echo 6;;
             DEBUG) echo 7;; TRACE) echo 8;; *) echo -1;; esac; }
log() {
  local lvl="$1"; shift
  (( $(level_nr "$lvl") <= $(level_nr "$LOG_LEVEL") )) || return 0
  local text="$*" prio
  [[ "$lvl" == TRACE ]] && text="[TRACE] $text"
  printf '[%s] %s\n' "$lvl" "$*" >&2
  case "$lvl" in ERROR) prio=err;; WARN) prio=warning;; INFO) prio=info;; *) prio=debug;; esac
  command -v logger >/dev/null 2>&1 && logger -t "$LOG_ID" -p "user.$prio" -- "$text" 2>/dev/null || true
}
die()  { log ERROR "$1"; exit "${2:-$EXIT_FEHLER}"; }
tu()   { log DEBUG "> $*"; (( DRY )) && return 0; "$@"; }
aufraeumen() { [[ -n "$TMP_DIR" && -d "$TMP_DIR" ]] && rm -rf "$TMP_DIR"; return 0; }
trap aufraeumen EXIT
trap 'die "Abbruch in Zeile $LINENO"' ERR

hilfe() {
  cat <<EOF
${PROJEKT} – Installation und Update (Paket ${PAKET_VERSION})

Aufruf: update.sh [Optionen]

  -h, --help             diese Hilfe
  -V, --version          Paketversion und installierte Version
  -s, --status           installierte Version, Pfad, Dienststatus
  -z, --zip <datei>      Paket direkt verarbeiten (sonst: Ordner dieses Skripts)
  -d, --dir <pfad>       Installationsziel (sonst APP_DIR aus .env, sonst Installationsordner
                         dieses Skripts bzw. des aktuellen Ordners, sonst ${STANDARD_ZIEL})
  -n, --dry-run          nur anzeigen, nichts ändern
  -y, --yes              keine Rückfragen
  -f, --force            Downgrade oder Neuinstallation derselben Version erlauben
      --no-restart       Dienst/Container nicht neu starten
      --rollback         letzte Sicherung wiederherstellen
      --log-level <s>    ERROR|WARN|INFO|DEBUG|TRACE (auch per ${ENV_LEVEL_VAR})
  -v                     entspricht --log-level DEBUG
      --trace            entspricht --log-level TRACE

Exit-Codes: 0 OK, 1 Fehler, 2 falscher Aufruf, 3 nichts zu tun
Geschützte Dateien: ${GESCHUETZT[*]}
EOF
}

# ---- Optionen ----------------------------------------------------------------
while (( $# )); do
  case "$1" in
    -h|--help)    hilfe; exit $EXIT_OK ;;
    -V|--version) AKTION="version" ;;
    -s|--status)  AKTION="status" ;;
    -z|--zip)     [[ $# -ge 2 ]] || die "--zip braucht eine Datei" $EXIT_AUFRUF; ZIP="$2"; shift ;;
    -d|--dir)     [[ $# -ge 2 ]] || die "--dir braucht einen Pfad" $EXIT_AUFRUF; ZIEL="$2"; shift ;;
    -n|--dry-run) DRY=1 ;;
    -y|--yes)     JA=1 ;;
    -f|--force)   FORCE=1 ;;
    --no-restart) NO_RESTART=1 ;;
    --rollback)   AKTION="rollback" ;;
    --log-level)  [[ $# -ge 2 ]] || die "--log-level braucht einen Wert" $EXIT_AUFRUF; LOG_LEVEL="${2^^}"; shift ;;
    -v)           LOG_LEVEL=DEBUG ;;
    --trace)      LOG_LEVEL=TRACE ;;
    *)            log ERROR "Unbekannte Option: $1"; hilfe >&2; exit $EXIT_AUFRUF ;;
  esac
  shift
done
[[ "$LOG_LEVEL" == WARNING ]] && LOG_LEVEL=WARN
(( $(level_nr "$LOG_LEVEL") >= 0 )) || die "Ungültiges Log-Level: $LOG_LEVEL" $EXIT_AUFRUF
# ---- Ziel bestimmen -----------------------------------------------------------
# Reihenfolge: -d  >  APP_DIR aus .env (Ordner dieses Skripts, dann aktueller Ordner)
#              >  Ordner dieses Skripts, falls dort installiert (.version)
#              >  aktueller Ordner, falls dort installiert  >  STANDARD_ZIEL
env_wert() {   # env_wert <datei> <schluessel> – liest einen Wert, ohne die Datei auszuführen
  [[ -f "$1" ]] || return 0
  local z
  z="$(grep -E "^[[:space:]]*(export[[:space:]]+)?$2=" "$1" | tail -n1 | cut -d= -f2- || true)"
  z="$(printf '%s' "$z" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
  z="${z#\"}"; z="${z%\"}"; z="${z#\'}"; z="${z%\'}"
  z="${z/#\~/$HOME}"; z="${z//\$\{HOME\}/$HOME}"; z="${z//\$HOME/$HOME}"
  printf '%s' "$z"
}
ZIEL_QUELLE="${_UPDATE_ZIEL_QUELLE:--d}"   # bei Übergabe von älterem Skript: dessen Herkunftsangabe
if [[ -z "$ZIEL" ]]; then
  SKRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  for kandidat in "$SKRIPT_DIR/.env" "$PWD/.env"; do
    w="$(env_wert "$kandidat" APP_DIR)"
    if [[ -n "$w" ]]; then ZIEL="$w"; ZIEL_QUELLE="APP_DIR aus $kandidat"; break; fi
  done
  if [[ -z "$ZIEL" ]]; then
    for kandidat in "$SKRIPT_DIR" "$PWD"; do
      if [[ -f "$kandidat/.version" ]]; then ZIEL="$kandidat"; ZIEL_QUELLE="installiert in $kandidat"; break; fi
    done
  fi
fi
[[ -n "$ZIEL" ]] || { ZIEL="$STANDARD_ZIEL"; ZIEL_QUELLE="Standard"; }
ZIEL="$(realpath -m "$ZIEL")"

installiert() { [[ -f "$ZIEL/.version" ]] && cat "$ZIEL/.version" || echo "-"; }

dienst_status() {
  case "$ART" in
    docker)  (cd "$ZIEL" 2>/dev/null && docker compose ps) || echo "Container: unbekannt" ;;
    systemd) echo "Unit ${SYSTEMD_UNIT}: $(systemctl is-active "$SYSTEMD_UNIT" 2>/dev/null || true)" ;;
    *)       : ;;
  esac
}

# Projektspezifisch: Datenordner als aktueller Benutzer anlegen (sonst legt Docker ihn als root an)
daten_ordner() {
  [[ -d "$ZIEL/data" ]] && return 0
  log INFO "Lege Datenordner an: $ZIEL/data"
  tu mkdir -p "$ZIEL/data"
}

neustart() {
  (( NO_RESTART )) && { log INFO "Neustart übersprungen (--no-restart)"; return 0; }
  daten_ordner
  case "$ART" in
    docker)
      if [[ -f "$ZIEL/Dockerfile" ]]; then
        log INFO "docker compose build && up -d"
        (( DRY )) || (cd "$ZIEL" && docker compose build --pull && docker compose up -d)
      else
        log INFO "docker compose pull && up -d"
        (( DRY )) || (cd "$ZIEL" && docker compose pull && docker compose up -d)
      fi ;;
    systemd)
      log INFO "systemctl restart ${SYSTEMD_UNIT}"
      tu systemctl daemon-reload; tu systemctl restart "$SYSTEMD_UNIT" ;;
    *) log INFO "Kein Dienst zu starten (ART=dateien)" ;;
  esac
}

ist_geschuetzt() { local d; for d in "${GESCHUETZT[@]}"; do [[ "$1" == "$d" ]] && return 0; done; return 1; }

rueckfrage() {
  (( JA || DRY )) && return 0
  [[ -t 0 ]] || die "Keine Rückfrage möglich (kein Terminal) – mit -y bestätigen" $EXIT_AUFRUF
  local a; read -r -p "$1 [j/N] " a; [[ "$a" =~ ^[jJyY]$ ]] || die "Abgebrochen" $EXIT_NICHTS
}

# ---- Aktionen ohne Paket -----------------------------------------------------
case "$AKTION" in
  version) echo "${PROJEKT} ${PAKET_VERSION} (installiert: $(installiert))"; exit $EXIT_OK ;;
  status)  echo "${PROJEKT} installiert: $(installiert) in ${ZIEL}"; dienst_status; exit $EXIT_OK ;;
  rollback)
    [[ -d "$ZIEL/.backup" ]] || die "Keine Sicherung in $ZIEL/.backup" $EXIT_NICHTS
    LETZTE="$(ls -1d "$ZIEL"/.backup/*/ 2>/dev/null | sort | tail -n1)"
    [[ -n "$LETZTE" ]] || die "Keine Sicherung vorhanden" $EXIT_NICHTS
    ALT="$(cat "$LETZTE/.version" 2>/dev/null || echo "-")"
    log INFO "Rollback ${PROJEKT}: $(installiert) → ${ALT} aus ${LETZTE}"
    rueckfrage "Sicherung $(basename "$LETZTE") wiederherstellen?"
    # Dateien entfernen, die erst mit der aktuellen Version dazukamen
    if [[ -f "$ZIEL/.manifest" ]]; then
      while IFS= read -r f; do
        [[ -n "$f" ]] || continue
        grep -qxF -- "$f" "$LETZTE/.manifest" 2>/dev/null || { log INFO "Entferne neu hinzugekommen: $f"; tu rm -f -- "$ZIEL/$f"; }
      done < "$ZIEL/.manifest"
    fi
    tu cp -a "$LETZTE/." "$ZIEL/"
    (( DRY )) || rm -rf -- "$LETZTE"
    neustart
    log INFO "Rollback fertig: jetzt ${ALT}"
    exit $EXIT_OK ;;
esac

# ---- Paketquelle bestimmen ---------------------------------------------------
if [[ -n "$ZIP" ]]; then
  [[ -f "$ZIP" ]] || die "ZIP nicht gefunden: $ZIP" $EXIT_AUFRUF
  command -v unzip >/dev/null || die "unzip fehlt"
  TMP_DIR="$(mktemp -d)"
  log DEBUG "Entpacke $ZIP nach $TMP_DIR"
  unzip -q "$ZIP" -d "$TMP_DIR"
  QUELLE="$TMP_DIR"
  [[ -f "$QUELLE/update.sh" ]] || die "ZIP enthält kein update.sh in der Wurzel (Projektordner im ZIP?)"
  # Immer das update.sh aus dem Paket ausführen (neue Logik), -z wird dabei entfernt
  if ! cmp -s "$QUELLE/update.sh" "${BASH_SOURCE[0]}"; then
    ARGS=(); skip=0
    for a in "${ORIG_ARGS[@]}"; do
      (( skip )) && { skip=0; continue; }
      [[ "$a" == "-z" || "$a" == "--zip" ]] && { skip=1; continue; }
      ARGS+=("$a")
    done
    # Ermitteltes Ziel ausdrücklich weitergeben (das Paket-Skript liegt im Temp-Ordner)
    [[ "$ZIEL_QUELLE" == "-d" ]] || ARGS+=(-d "$ZIEL")   # Herkunft geht per _UPDATE_ZIEL_QUELLE mit
    log DEBUG "Übergebe an update.sh aus dem Paket"
    trap - EXIT ERR
    _UPDATE_TMP="$TMP_DIR" _UPDATE_ZIEL_QUELLE="$ZIEL_QUELLE" exec bash "$QUELLE/update.sh" "${ARGS[@]}"
  fi
else
  QUELLE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi
[[ "$QUELLE" != "$ZIEL" ]] || die "Paketordner und Ziel sind identisch – ZIP in einen eigenen Ordner entpacken" $EXIT_AUFRUF

# ---- Versionsvergleich -------------------------------------------------------
ALT_VER="$(installiert)"
log INFO "${LOG_ID} ${PAKET_VERSION} – Ziel ${ZIEL} (${ZIEL_QUELLE})"
log INFO "Installiert: ${ALT_VER} → neu: ${PAKET_VERSION}"
if [[ "$ALT_VER" != "-" ]]; then
  if [[ "$ALT_VER" == "$PAKET_VERSION" ]] && (( ! FORCE )); then
    log INFO "Version ${PAKET_VERSION} ist bereits installiert (Neuinstallation mit --force)"; exit $EXIT_NICHTS
  fi
  HOECHSTE="$(printf '%s\n%s\n' "$ALT_VER" "$PAKET_VERSION" | sort -V | tail -n1)"
  if [[ "$HOECHSTE" == "$ALT_VER" && "$ALT_VER" != "$PAKET_VERSION" ]] && (( ! FORCE )); then
    die "Downgrade ${ALT_VER} → ${PAKET_VERSION} nur mit --force" $EXIT_AUFRUF
  fi
  if [[ "${ALT_VER%%.*}" != "${PAKET_VERSION%%.*}" ]]; then
    log WARN "MAJOR-Wechsel – CHANGELOG.md auf nötige Anpassungen prüfen"
  fi
fi
rueckfrage "${PROJEKT} ${ALT_VER} → ${PAKET_VERSION} in ${ZIEL} installieren?"
(( DRY )) && log INFO "Dry-Run: es wird nichts geändert"

# ---- Dateiliste des Pakets ---------------------------------------------------
mapfile -t DATEIEN < <(cd "$QUELLE" && find . -type f ! -path './.backup/*' -printf '%P\n' | sort)
(( ${#DATEIEN[@]} )) || die "Paket ist leer"

# ---- Sicherung ---------------------------------------------------------------
[[ -d "$ZIEL" ]] || tu mkdir -p "$ZIEL"
[[ -w "$ZIEL" || $DRY -eq 1 ]] || die "Keine Schreibrechte auf $ZIEL (sudo?)"
if [[ "$ALT_VER" != "-" ]]; then
  SICHERUNG="$ZIEL/.backup/$(date +%Y-%m-%d_%H-%M-%S)"   # Lokalzeit
  log INFO "Sicherung: ${SICHERUNG}/"
  tu mkdir -p "$SICHERUNG"
  { [[ -f "$ZIEL/.manifest" ]] && cat "$ZIEL/.manifest"; printf '%s\n' "${DATEIEN[@]}" "${GESCHUETZT[@]}"; } \
    | sort -u | while IFS= read -r f; do
        [[ -n "$f" && -f "$ZIEL/$f" ]] || continue
        log TRACE "sichere $f"
        (( DRY )) || { mkdir -p "$SICHERUNG/$(dirname "$f")"; cp -a "$ZIEL/$f" "$SICHERUNG/$f"; }
      done
  for m in .version .manifest; do [[ -f "$ZIEL/$m" ]] && tu cp -a "$ZIEL/$m" "$SICHERUNG/"; done
  # alte Sicherungen aufräumen
  if (( ! DRY )); then
    ls -1d "$ZIEL"/.backup/*/ 2>/dev/null | sort | head -n -"$SICHERUNGEN_BEHALTEN" | while IFS= read -r alt; do
      log DEBUG "Entferne alte Sicherung $alt"; rm -rf -- "$alt"; done
  fi
fi

# ---- Kopieren ----------------------------------------------------------------
for f in "${DATEIEN[@]}"; do
  if ist_geschuetzt "$f"; then
    if [[ ! -e "$ZIEL/$f" ]]; then
      log INFO "Neu angelegt (geschützt): $f"
    elif cmp -s "$QUELLE/$f" "$ZIEL/$f"; then
      log DEBUG "Geschützt, unverändert: $f"; continue
    else
      log WARN "$f geschützt – nicht überschrieben, neue Vorlage: $f.new"
      tu cp -p "$QUELLE/$f" "$ZIEL/$f.new"; continue
    fi
  fi
  log TRACE "kopiere $f"
  tu mkdir -p "$ZIEL/$(dirname "$f")"
  tu cp -p "$QUELLE/$f" "$ZIEL/$f"
done
log INFO "${#DATEIEN[@]} Dateien verarbeitet"

# ---- Entfallene Dateien entfernen -------------------------------------------
if [[ -f "$ZIEL/.manifest" ]]; then
  while IFS= read -r f; do
    [[ -n "$f" ]] || continue
    ist_geschuetzt "$f" && continue
    printf '%s\n' "${DATEIEN[@]}" | grep -qxF -- "$f" || { log INFO "Entfällt in ${PAKET_VERSION}: $f"; tu rm -f -- "$ZIEL/$f"; }
  done < "$ZIEL/.manifest"
fi

# ---- APP_DIR in .env nachtragen (Migration bestehender Installationen) -------
if [[ -f "$ZIEL/.env" && -z "$(env_wert "$ZIEL/.env" APP_DIR)" ]]; then
  log INFO "APP_DIR=${ZIEL} in .env $( (( DRY )) && echo "würde nachgetragen" || echo "nachgetragen") – künftige Updates finden das Ziel ohne -d"
  (( DRY )) || printf '\n# Installationsordner – Ziel für update.sh (nachgetragen %s)\nAPP_DIR=%s\n' \
    "$(date '+%Y-%m-%d %H:%M')" "$ZIEL" >> "$ZIEL/.env"
fi

# ---- Hinweise für Erstinstallation ------------------------------------------
if [[ ! -e "$ZIEL/.env" && -e "$ZIEL/.env.example" ]]; then
  log WARN ".env fehlt – vor dem Start: cp .env.example .env und anpassen"
  NO_RESTART=1
fi
if [[ "$ART" == docker && ! -e "$ZIEL/docker-compose.override.yml" && -e "$ZIEL/docker-compose.override.example.yml" ]]; then
  log INFO "Lokale Anpassungen (Ports, Volumes, Netzwerke) in docker-compose.override.yml – Vorlage: docker-compose.override.example.yml"
fi

# ---- Abschluss ---------------------------------------------------------------
if (( ! DRY )); then
  printf '%s\n' "$PAKET_VERSION" > "$ZIEL/.version"
  printf '%s\n' "${DATEIEN[@]}" > "$ZIEL/.manifest"
fi
neustart
log INFO "Fertig: ${ALT_VER} → ${PAKET_VERSION}"
exit $EXIT_OK
