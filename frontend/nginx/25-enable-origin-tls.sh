#!/bin/sh
set -eu

# Enable HTTPS on :8443 only when cert and key are mounted at /etc/nginx/certs
# (medcloud-origin-tls Secret on AKS/EKS). Local docker compose stays HTTP :8080.
if [ -s /etc/nginx/certs/tls.crt ] && [ -s /etc/nginx/certs/tls.key ]; then
  envsubst '${API_UPSTREAM} ${SERVED_BY}' \
    < /etc/nginx/templates-optional/https.conf.template \
    > /etc/nginx/conf.d/https.conf
  echo "25-enable-origin-tls.sh: Origin TLS enabled on :8443"
else
  rm -f /etc/nginx/conf.d/https.conf
  echo "25-enable-origin-tls.sh: No cert at /etc/nginx/certs — HTTP :8080 only"
fi
