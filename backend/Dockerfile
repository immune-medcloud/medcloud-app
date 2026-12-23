# ---------- Etapa 1: dependencias ----------
FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY requirements.txt .
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install -r requirements.txt

# ---------- Etapa 2: runtime ----------
FROM python:3.12-slim

LABEL org.opencontainers.image.title="medcloud-api" \
      org.opencontainers.image.description="API de citas médicas (FastAPI)"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PORT=8000 \
    WEB_CONCURRENCY=1

# Usuario sin privilegios con UID numérico (lo exige runAsNonRoot en AKS)
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --no-create-home app

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --chown=10001:10001 app ./app

USER 10001
EXPOSE 8000

# HEALTHCHECK lo usan docker/compose y ECS (si se declara en la task def).
# En Kubernetes se ignora: allí mandan las probes del Deployment.
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health/live',timeout=2)" || exit 1

# exec form + sh -c para expandir variables; 'exec' deja a uvicorn como PID 1
# y recibe SIGTERM (draining correcto en rolling updates de ECS y AKS).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers ${WEB_CONCURRENCY} --proxy-headers --forwarded-allow-ips='*'"]
