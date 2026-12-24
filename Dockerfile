FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    DOWNLOAD_ROOT=/downloads \
    LOG_DIR=/logs \
    STATE_DIR=/state

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY config.yaml /app/config.yaml
COPY src /app/src

RUN useradd --create-home --uid 1000 heise \
    && mkdir -p /downloads /logs /state \
    && chown -R heise:heise /downloads /logs /state /app

USER heise

CMD ["python", "-m", "heise_dl"]
