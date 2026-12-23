# MiTube — imagen de producción / production image
FROM python:3.12-slim

# FFmpeg fijado desde la imagen: elimina el "en mi máquina sí funciona"
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server ./server
COPY static ./static
COPY seed.py import_media.py import_listas.py make_samples.py ./

# Usuario sin privilegios + directorios de datos
RUN useradd -r -m mitube \
    && mkdir -p /data copias media/video media/audio media/covers \
    && chown -R mitube:mitube /app/media /app/copias /data

# El código queda como propiedad de root: el proceso solo escribe en /data, media/ y copias/
USER mitube

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MITUBE_DB=/data/portal.db

EXPOSE 9000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:9000/api/health', timeout=4)"]

# Crea el admin si no existe (idempotente) y arranca el servidor.
# --no-proxy-headers: la IP real la resuelve la app con MITUBE_PROXIES_CONFIABLES
CMD ["sh", "-c", "python seed.py && exec python -m uvicorn server.main:app --host 0.0.0.0 --port 9000 --no-proxy-headers --no-server-header"]
