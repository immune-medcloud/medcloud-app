# ---------- Etapa 1: build de la SPA ----------
# El build de la SPA produce ficheros estáticos independientes de la CPU: se
# hace en la arquitectura del runner y solo la etapa final es multi-arch
# (amd64 para AKS, arm64 para los nodos t4g de EKS).
FROM --platform=$BUILDPLATFORM node:22-alpine AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

# ---------- Etapa 2: servir con nginx sin root ----------
# nginx-unprivileged corre como UID 101 y escucha en 8080 (no necesita
# NET_BIND_SERVICE ni root: cumple Pod Security "restricted" en AKS).
FROM nginxinc/nginx-unprivileged:1.27-alpine

LABEL org.opencontainers.image.title="medcloud-web" \
      org.opencontainers.image.description="Frontend de citas médicas (React + nginx)"

# Valor por defecto; se sobreescribe en compose / Deployment / task definition.
ENV API_UPSTREAM=http://medcloud-api:8000 \
    SERVED_BY=local/docker

# La imagen oficial ejecuta envsubst sobre /etc/nginx/templates/*.template
# al arrancar y deja el resultado en /etc/nginx/conf.d/
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /src/dist /usr/share/nginx/html

EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:8080/livez || exit 1
