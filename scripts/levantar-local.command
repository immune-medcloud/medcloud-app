#!/bin/bash
# Levanta MedCloud en local con Docker Desktop y hace una prueba de humo.
cd "$(dirname "$0")/.." || exit 1
export PATH="/usr/local/bin:/opt/homebrew/bin:/Applications/Docker.app/Contents/Resources/bin:$PATH"
LOG="$(pwd)/levantar-local.log"
exec > >(tee "$LOG") 2>&1

echo "== MedCloud: entorno local =="
if ! docker info >/dev/null 2>&1; then
  echo "ERROR: Docker Desktop no responde. Ábrelo y vuelve a ejecutar este script."; exit 1
fi
for p in 8080 8000; do
  if lsof -nP -iTCP:$p -sTCP:LISTEN >/dev/null 2>&1; then
    echo "AVISO: el puerto $p ya está en uso:"; lsof -nP -iTCP:$p -sTCP:LISTEN | head -3
  fi
done

echo; echo ">> Construyendo y arrancando contenedores..."
docker compose up -d --build || { echo "ERROR en docker compose up"; exit 1; }

echo; echo ">> Esperando a que frontend y backend estén sanos..."
for i in $(seq 1 40); do
  curl -sf http://localhost:8080/api/info >/dev/null 2>&1 && break
  sleep 3
done
docker compose ps

echo; echo ">> Pruebas de humo"
ok=0; fail=0
check() { if [ "$2" = "$3" ]; then echo "  OK   $1 ($2)"; ok=$((ok+1)); else echo "  FAIL $1 (esperado $3, obtenido $2)"; fail=$((fail+1)); fi; }
check "frontend /healthz"       "$(curl -s -o /dev/null -w '%{http_code}' localhost:8080/healthz)" 200
check "backend /health/ready"   "$(curl -s -o /dev/null -w '%{http_code}' localhost:8000/health/ready)" 200
check "proxy /api/info"         "$(curl -s -o /dev/null -w '%{http_code}' localhost:8080/api/info)" 200
check "listar médicos"          "$(curl -s -o /dev/null -w '%{http_code}' localhost:8080/api/doctors)" 200
DOC=$(curl -s localhost:8080/api/doctors | python3 -c 'import sys,json;print(json.load(sys.stdin)[0]["id"])' 2>/dev/null)
DNI="T$(date +%s)"
PAT=$(curl -s -XPOST localhost:8080/api/patients -H 'content-type: application/json' \
  -d "{\"full_name\":\"Paciente Prueba\",\"document_id\":\"$DNI\",\"email\":\"prueba@example.com\"}" \
  | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])' 2>/dev/null)
check "crear paciente" "$([ -n "$PAT" ] && echo 201 || echo error)" 201
WHEN=$(DOC=$DOC python3 - <<'PY'
import json, os, urllib.request as u, datetime as d
day = d.date.today()
for _ in range(60):
    day += d.timedelta(days=1)
    r = json.load(u.urlopen(f"http://localhost:8080/api/doctors/{os.environ['DOC']}/availability?day={day}"))
    free = [s["start"] for s in r["slots"] if s["available"]]
    if free:
        print(free[0]); break
PY
)
echo "  (turno libre elegido: $WHEN)"
SAT=$(python3 -c 'import datetime as d
t=d.date.today()+d.timedelta(days=1)
while t.weekday()!=5: t+=d.timedelta(days=1)
print(t)')
post_code() { curl -s -o /dev/null -w '%{http_code}' -XPOST localhost:8080/api/appointments -H 'content-type: application/json' -d "{\"patient_id\":$PAT,\"doctor_id\":$DOC,\"scheduled_at\":\"$1\"}"; }
check "agenda: sábado rechazado" "$(post_code "${SAT}T09:00:00")" 422
check "agenda: 17:00 rechazado"  "$(post_code "${WHEN%T*}T17:00:00")" 422
check "agenda: 06:30 rechazado"  "$(post_code "${WHEN%T*}T06:30:00")" 422
check "agenda: 09:15 rechazado"  "$(post_code "${WHEN%T*}T09:15:00")" 422
BODY="{\"patient_id\":$PAT,\"doctor_id\":$DOC,\"scheduled_at\":\"$WHEN\"}"
check "crear cita"              "$(curl -s -o /dev/null -w '%{http_code}' -XPOST localhost:8080/api/appointments -H 'content-type: application/json' -d "$BODY")" 201
check "rechazar cita duplicada" "$(curl -s -o /dev/null -w '%{http_code}' -XPOST localhost:8080/api/appointments -H 'content-type: application/json' -d "$BODY")" 409

echo; echo "== Resultado: $ok OK, $fail FAIL =="
echo "Web:     http://localhost:8080"
echo "Swagger: http://localhost:8000/api/docs"
echo "Para parar: docker compose down   (añade -v para borrar la base de datos)"
open http://localhost:8080
