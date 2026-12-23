#!/bin/bash
# Borra la base de datos local (volumen de PostgreSQL) y vuelve a levantar todo.
# Úsalo cuando cambia el esquema de la BD, como en la actualización de la agenda.
cd "$(dirname "$0")/.." || exit 1
export PATH="/usr/local/bin:/opt/homebrew/bin:/Applications/Docker.app/Contents/Resources/bin:$PATH"
echo ">> Parando contenedores y borrando la base de datos local..."
docker compose down -v
exec ./scripts/levantar-local.command
