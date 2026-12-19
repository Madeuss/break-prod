# One image for the producer and the consumers; the compose service picks the module.
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY common common
COPY producer producer
COPY consumer consumer

# Run as an unprivileged user; /markers holds the kill markers (a volume in compose).
RUN useradd --uid 10001 --no-create-home app && mkdir /markers && chown app /markers
USER app
