FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.lock requirements-music.lock ./
ARG TWNN_INSTALL_MUSIC=0
RUN pip install --no-cache-dir -r requirements.lock && \
    if [ "$TWNN_INSTALL_MUSIC" = "1" ]; then pip install --no-cache-dir -r requirements-music.lock; fi
COPY --chown=10001:10001 backend/ backend/
COPY --chown=10001:10001 --from=ui /ui/dist frontend/dist
RUN useradd --system --uid 10001 studio && install -d -o studio -g studio -m 700 /app/data
USER studio
ENV TWNN_DATA=/app/data
EXPOSE 3000
VOLUME ["/app/data"]
CMD ["sh", "-c", "exec uvicorn backend.app:app --host 0.0.0.0 --port \"${PORT:-3000}\""]
