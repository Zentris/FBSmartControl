FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Europe/Berlin \
    FBSMART_DATA=/data \
    FBSMART_PORT=9999

# tzdata: Lokalzeit in Logs, Ereignissen und Anzeige (TZ)
RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY app ./app

# Datenordner (Einstellungen, Ereignisse, Sitzungsschlüssel); im Betrieb als Volume eingebunden
RUN mkdir -p /data && chmod 777 /data
VOLUME /data
EXPOSE 9999

HEALTHCHECK --interval=60s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9999/healthz', timeout=4)"

CMD ["python", "-m", "app"]
