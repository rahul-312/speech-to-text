FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY speech_engine/format.json speech_engine/languages.json /speech_engine/
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
COPY speech_engine/requirements.txt speech_engine/
RUN pip install --no-cache-dir -r requirements.txt
COPY speech_engine/*.py speech_engine/format.json speech_engine/languages.json speech_engine/
COPY backend/ backend/
COPY --from=web /web/dist frontend/dist
WORKDIR /app/backend
# Debug settings here only let collectstatic run without production secrets.
RUN DEBUG=1 python manage.py collectstatic --noinput
USER nobody
CMD python manage.py migrate --noinput && python manage.py mark_interrupted && exec uvicorn config.asgi:application --ws-max-size 65536 --ws-max-queue 16 --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --workers ${WEB_CONCURRENCY:-1}
