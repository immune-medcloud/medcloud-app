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
# Imagen OFICIAL de nginx, rama estable 1.30, variante "slim" (sin los módulos
# de imagen y XSLT: libxml2, libxslt, libpng, tiff... que no usamos).
# No usamos nginxinc/nginx-unprivileged porque su publicación se quedó atrás
# (1.30.6) y Grype marcaba CVE críticos corregidos en nginx >= 1.30.7.
FROM nginx:1.30-alpine-slim

# 1) Parches de Alpine publicados después de construirse la imagen base.
# 2) Mismos ajustes que nginx-unprivileged para correr como UID 101 y en el
#    puerto 8080 (Pod Security "restricted" en AKS, sin NET_BIND_SERVICE):
#    sin directiva "user", PID y temporales en /tmp, permisos de escritura
#    donde el entrypoint genera la configuración desde las plantillas.
RUN apk upgrade --no-cache \
 && sed -i '/^user /d' /etc/nginx/nginx.conf \
 && sed -i 's,/var/run/nginx.pid,/tmp/nginx.pid,; s,/run/nginx.pid,/tmp/nginx.pid,' /etc/nginx/nginx.conf \
 && sed -i '/^http {/a \    client_body_temp_path /tmp/client_temp;\n    proxy_temp_path /tmp/proxy_temp;\n    fastcgi_temp_path /tmp/fastcgi_temp;\n    uwsgi_temp_path /tmp/uwsgi_temp;\n    scgi_temp_path /tmp/scgi_temp;' /etc/nginx/nginx.conf \
 && rm -f /etc/nginx/conf.d/default.conf \
 && chown -R 101:0 /var/cache/nginx /etc/nginx/conf.d \
 && chmod -R g+w /var/cache/nginx /etc/nginx/conf.d

USER 101

LABEL org.opencontainers.image.title="medcloud-web" \
      org.opencontainers.image.description="Frontend de citas médicas (React + nginx)"

# Valor por defecto; se sobreescribe en compose / Deployment / task definition.
ENV API_UPSTREAM=http://medcloud-api:8000 \
    SERVED_BY=local/docker

# La imagen oficial ejecuta envsubst sobre /etc/nginx/templates/*.template
# al arrancar y deja el resultado en /etc/nginx/conf.d/
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
# Optional HTTPS template (enabled when /etc/nginx/certs/tls.{crt,key} is mounted)
COPY nginx/https.conf.template /etc/nginx/templates-optional/https.conf.template
COPY --chmod=0755 nginx/25-enable-origin-tls.sh /docker-entrypoint.d/25-enable-origin-tls.sh
COPY --from=build /src/dist /usr/share/nginx/html

EXPOSE 8080 8443

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:8080/livez || exit 1
