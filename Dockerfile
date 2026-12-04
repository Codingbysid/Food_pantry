FROM python:3.11-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY . /app
RUN chmod +x /app/start.sh \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin pantry \
    && chown -R pantry:pantry /app

USER pantry

EXPOSE 8080

CMD ["/app/start.sh"]
