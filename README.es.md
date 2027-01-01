# MedCloud · medcloud-app

> [English version](./README.md)

Aplicación de citas médicas del Capstone del Máster en Cloud Architecture & DevOps (IMMUNE). Backend (FastAPI) y frontend (React + nginx) en contenedores separados, desplegados en Kubernetes gestionado en dos nubes con un esquema **activo-pasivo**:

|                      | Primario                                                                | Secundario (DRP, standby en caliente)  |
| -------------------- | ----------------------------------------------------------------------- | -------------------------------------- |
| Nube / región        | Azure · Spain Central                                                   | AWS · eu-south-2                       |
| Kubernetes           | AKS                                                                     | EKS (nodos t4g, Graviton/arm64)        |
| Registro de imágenes | ACR (lo crea medcloud-infra)                                            | ECR (lo crea medcloud-infra)           |
| Entrada pública      | Standard Load Balancer                                                  | Network Load Balancer                  |
| Base de datos        | PostgreSQL Flexible Server (publicador)                                 | RDS PostgreSQL (suscriptor)            |
| Secreto de la BD     | Secret de Kubernetes `medcloud-db-secret` desde `DB_PASSWORD` (ADR-004) | ídem                                   |
| Workflow             | `deploy-aks.yml` (automático en `main`)                                 | `deploy-eks.yml` (manual o encadenado) |

El DNS es neutral (Cloudflare, ADR-005 de `medcloud-infra`): el registro `app.<dominio>` apunta al balanceador de Azure y, en un failover, `dr-failover.yml` lo cambia al NLB de AWS. La infraestructura (clústeres, bases de datos, registros, identidades OIDC) vive en [`medcloud-infra`](https://github.com/immune-medcloud/medcloud-infra); este repo solo contiene la aplicación y su despliegue.

```text
medcloud-app/
├── backend/                 API FastAPI (citas, agenda, health checks) + Dockerfile (UID 10001)
├── frontend/                SPA React + nginx-unprivileged (UID 101)
│   └── nginx/
│       ├── default.conf.template      HTTP :8080 (/api → backend, /healthz, /livez, X-Served-By)
│       ├── https.conf.template        HTTPS :8443 opcional (Cloudflare Origin CA, Full strict)
│       └── 25-enable-origin-tls.sh    activa HTTPS :8443 solo si el Secret TLS está montado
├── deploy/k8s/
│   ├── base/                Namespace, Deployments, Services, HPA, PDB, NetworkPolicy
│   └── overlays/
│       ├── aks/             Standard LB, SERVED_BY=azure/spaincentral, SEED_DATA=true
│       └── eks/             NLB, SERVED_BY=aws/eu-south-2, SEED_DATA=false, 1 réplica mínima
├── .github/workflows/
│   ├── ci.yml               tests + build + validación de manifiestos (PR y ramas)
│   ├── deploy-aks.yml       CI → build → escaneo → ACR → AKS → smoke test
│   └── deploy-eks.yml       CI → build multi-arch → escaneo → ECR → EKS → smoke test
├── scripts/                 levantar-local.command / reiniciar-local.command (macOS)
└── docker-compose.yml       entorno local con PostgreSQL
```

## Endpoints de salud

| Endpoint                              | Quién lo usa                                                                     | Qué comprueba                                                                        |
| ------------------------------------- | -------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| `/livez` (nginx)                      | Probes de Kubernetes, `HEALTHCHECK` de Docker, health probe de los balanceadores | nginx está vivo. No depende de la BD, para no reiniciar pods en cascada si la BD cae |
| `/healthz` (nginx → API)              | Runbook de DR, alertas de salud y pruebas sintéticas                             | 200 solo si la API responde **y** su PostgreSQL local responde                       |
| `/health/live`, `/health/ready` (API) | Probes del Deployment de la API                                                  | Proceso vivo / conexión a la BD                                                      |

Todas las respuestas llevan `X-Served-By` (`azure/spaincentral` o `aws/eu-south-2`) para saber qué nube atendió.

## Ejecutar en local

```bash
docker compose up --build        # http://localhost:8080 · Swagger en http://localhost:8000/api/docs
```

En macOS también puedes hacer doble clic en `scripts/levantar-local.command`, que levanta todo y ejecuta las pruebas de humo. `scripts/reiniciar-local.command` borra antes la base de datos local.

## Reglas de agenda

Turnos de 30 min, de 07:00 a 17:00 (último turno 16:30), de lunes a viernes, en hora de la clínica (`Europe/Madrid`). Se configuran con `CLINIC_TIMEZONE`, `SLOT_MINUTES`, `FIRST_SLOT`, `LAST_SLOT` y `WORK_DAYS` (ConfigMap en `deploy/k8s/base/backend.yaml`).

## CI/CD

```text
PR / rama ──► ci.yml (tests, build, kustomize)

push a main ──► deploy-aks.yml ──► CI ─► build amd64 ─► Grype ─► ACR ─► kubectl apply -k ─► rollout ─► /healthz
                      │
                      └─(si EKS_AUTO_DEPLOY=true)─► deploy-eks.yml ──► build amd64+arm64 ─► Grype ─► ECR ─► EKS ─► /healthz
manual ───────────────────────────────────────────► deploy-eks.yml
```

- **Sin credenciales de nube**: Azure y AWS se autentican con OIDC (ADR-001). La contraseña de la BD viene del secreto `DB_PASSWORD` de GitHub y el pipeline la vuelca en el Secret nativo `medcloud-db-secret` (ADR-004: sin Key Vault ni Secrets Manager).
- **Descubrimiento de la infraestructura**: el pipeline encuentra el ACR, el PostgreSQL y el RDS por su resource group / identificador, así que no hay que copiar nombres con sufijos aleatorios.
- **Mismo commit en las dos nubes**: la etiqueta de imagen es el SHA del commit. En ECR las etiquetas son inmutables y, si el commit ya está publicado, no se reconstruye.
- **Actions fijadas por SHA**: tras el ataque a la cadena de suministro de `trivy-action` (marzo de 2026, CVE-2026-33634) todas las actions de terceros se referencian por commit y el escaneo de imágenes se hace con Grype (`anchore/scan-action`). Falla si hay vulnerabilidades críticas con parche disponible (`SCAN_FAIL_ON` para cambiar el umbral).
- **Standby**: `deploy-eks.yml` comprueba primero que el clúster EKS existe y está `ACTIVE` (en el escenario de costes C se crea con Terraform solo en las sesiones de trabajo).

### Variables y secretos

No hay que crear nada a mano: los scripts `bootstrap-azure.sh` y `bootstrap-aws.sh` de `medcloud-infra` ya cargan en este repo `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_LOCATION`, `AWS_ROLE_ARN`, `AWS_REGION` y el secreto `DB_PASSWORD`. El resto tiene valores por defecto alineados con el OpenTofu:

| Variable (opcional)                         | Por defecto                                                                                                                                                 |
| ------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `AKS_RESOURCE_GROUP` / `AKS_CLUSTER_NAME`   | `rg-medcloud-azure-primary` / `aks-medcloud-primary`                                                                                                        |
| `ACR_NAME` / `AZ_DB_HOST`                   | se descubren en el resource group                                                                                                                           |
| `EKS_CLUSTER_NAME` / `RDS_INSTANCE_ID`      | `eks-medcloud-secondary` / `rds-medcloud-secondary`                                                                                                         |
| `AWS_DB_HOST`                               | se descubre a partir del RDS                                                                                                                                |
| `DB_USER` / `DB_NAME`                       | `pgadmin` / `medcloud`                                                                                                                                      |
| `SCAN_FAIL_ON`                              | `critical`                                                                                                                                                  |
| `EKS_AUTO_DEPLOY`                           | sin definir (pon `true` para desplegar el standby tras cada despliegue en AKS)                                                                              |
| Secretos `CF_ORIGIN_CERT` / `CF_ORIGIN_KEY` | opcionales: si existen, crean el Secret `medcloud-origin-tls` y activan HTTPS `:443 -> :8443` en `medcloud-web` para Cloudflare **Full (strict)** (ADR-005) |

### Identidades OIDC

La credencial federada de Azure y el rol IAM de AWS confían en la **rama `main`** de este repo (sujeto con IDs numéricos de organización y repositorio). Por eso los jobs de despliegue no usan `environment` y `deploy-eks.yml` debe lanzarse desde `main`. Si se quiere aprobación manual por despliegue, hay que añadir en los bootstrap los sujetos `environment:<nombre>` y volver a poner `environment` en los jobs.

### Requisitos en medcloud-infra

1. **Registros de imágenes** (ADR-006): un ACR Basic con `AcrPull` para la identidad kubelet del AKS y los repositorios ECR `medcloud-api` y `medcloud-web`. Para que OpenTofu pueda dar `AcrPull`, el bootstrap de Azure concede a la identidad de GitHub `Role Based Access Control Administrator` restringido por condición ABAC a ese único rol.
2. **Replicación** (`db-replication.yml`): publica las tablas de la aplicación (`doctors`, `patients`, `appointments`). Orden en un entorno nuevo: aplicar la infraestructura → desplegar la app en AKS y en EKS (crean el esquema) → lanzar `db-replication` con `configure`. Si la base de datos tiene la tabla `appointments` provisional de versiones anteriores, la API no arranca y lo indica en el log: hay que lanzar `db-replication` con `reset-legacy`.
3. **EKS**: el add-on `metrics-server` es necesario para que funcione el HPA.

## Equivalencias AKS ↔ EKS

| Concepto               | AKS                                       | EKS                                        |
| ---------------------- | ----------------------------------------- | ------------------------------------------ |
| Identidad del pipeline | Credencial federada en Entra ID           | Rol IAM con proveedor OIDC                 |
| Acceso al clúster      | Credenciales del AKS (cuentas locales)    | Access entry del rol OIDC (OpenTofu)       |
| Entrada pública        | `Service type=LoadBalancer` → Standard LB | `Service type=LoadBalancer` → NLB          |
| Arquitectura de nodos  | amd64 (B2s)                               | arm64 (t4g) → imágenes multi-arch          |
| Datos iniciales        | `SEED_DATA=true`                          | `SEED_DATA=false` (llegan por replicación) |
| Réplicas mínimas       | 2                                         | 1 (standby en caliente al mínimo coste)    |
