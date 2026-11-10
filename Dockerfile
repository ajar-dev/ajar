FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8000

WORKDIR /app
COPY . .
RUN pip install --no-cache-dir ".[server]" \
    && useradd --system --no-create-home --shell /usr/sbin/nologin ajar

USER ajar
EXPOSE 8000
# Runs from /app, so the local ajar/ (next to web/site) is the one imported.
CMD ["python", "-m", "ajar.server"]
