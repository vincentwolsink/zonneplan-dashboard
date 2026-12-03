FROM python:3.13-slim

# pdftotext reads the fixed costs from your annual settlement PDF
RUN apt-get update \
 && apt-get install -y --no-install-recommends poppler-utils \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 1000 app \
 && mkdir /data && chown app:app /data

WORKDIR /app
COPY --chown=app:app zonneplan_api.py settlement.py dashboard.py server.py entrypoint.py template.html ./

USER app
ENV ZONNEPLAN_HOME=/data \
    DASHBOARD_OUTPUT=/data/dashboard.html \
    PYTHONUNBUFFERED=1 \
    TZ=Europe/Amsterdam \
    DASHBOARD_CMD="docker compose run --rm zonneplan"
VOLUME /data
EXPOSE 8080

HEALTHCHECK --interval=1m --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/healthz')" || exit 1

# no arguments: run the web server; with arguments: run the CLI (login, otp, build)
ENTRYPOINT ["python", "entrypoint.py"]
