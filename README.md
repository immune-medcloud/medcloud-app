# MedCloud · medcloud-app

Aplicación de citas médicas del Capstone del Máster en Cloud Architecture & DevOps (IMMUNE).
Backend (FastAPI) y frontend (React + nginx) en contenedores separados, desplegados en
Kubernetes gestionado en dos nubes con un esquema **activo-pasivo**:

| | Primario | Secundario (DRP, standby en caliente) |
|---|---|---|
| Nube / región | Azure · Spain Central | AWS · eu-south-2 |
| Kubernetes | AKS | EKS (nodos t4g, Graviton/arm64) |
| Registro de imágenes | ACR | ECR |
| Entrada pública | Standard Load Balancer | Network Load Balancer |
| Base de datos | PostgreSQL Flexible Server (publicador) | RDS PostgreSQL (suscriptor) |
| Secreto de la BD | Key Vault | Secrets Manager |
| Workflow | `deploy-aks.yml` (automático en `main`) | `deploy-eks.yml` (manual o encadenado) |

Route 53 apunta al balanceador de Azure mientras su health check (`/healthz`) responda, y
conmuta al NLB de AWS si falla.

```
medcloud-app/
├── backend/                 API FastAPI (citas, agenda, health checks) + Dockerfile (UID 10001)
├── frontend/                SPA React + nginx-unprivileged (UID 101)
│   └── nginx/default.conf.template   /api → backend, /healthz, /livez, X-Served-By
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

| Endpoint | Quién lo usa | Qué comprueba |
|---|---|---|
| `/livez` (nginx) | Probes de Kubernetes, `HEALTHCHECK` de Docker, health probe de los balanceadores | nginx está vivo. No depende de la BD, para no reiniciar pods en cascada si la BD cae |
| `/healthz` (nginx → API) | **Route 53** y pruebas sintéticas | 200 solo si la API responde **y** su PostgreSQL local responde |
| `/health/live`, `/health/ready` (API) | Probes del Deployment de la API | Proceso vivo / conexión a la BD |

Todas las respuestas llevan `X-Served-By` (`azure/spaincentral` o `aws/eu-south-2`) para saber qué nube atendió.

## Ejecutar en local

```bash
docker compose up --build        # http://localhost:8080 · Swagger en http://localhost:8000/api/docs
```

En macOS también puedes hacer doble clic en `scripts/levantar-local.command`, que levanta todo y
ejecuta las pruebas de humo. `scripts/reiniciar-local.command` borra antes la base de datos local.

## Reglas de agenda

Turnos de 30 min, de 07:00 a 17:00 (último turno 16:30), de lunes a viernes, en hora de la
clínica (`Europe/Madrid`).
Se configuran con `CLINIC_TIMEZONE`, `SLOT_MINUTES`, `FIRST_SLOT`, `LAST_SLOT` y `WORK_DAYS`
(ConfigMap en `deploy/k8s/base/backend.yaml`).

## CI/CD

```
PR / rama ──► ci.yml (tests, build, kustomize)

push a main ──► deploy-aks.yml ──► CI ─► build amd64 ─► Grype ─► ACR ─► kubectl apply -k ─► rollout ─► /healthz
                      │
                      └─(si EKS_AUTO_DEPLOY=true)─► deploy-eks.yml ─► build amd64+arm64 ─► Grype ─► ECR ─► EKS ─► /healthz
manual ───────────────────────────────────────────► deploy-eks.yml
```

- **Sin secretos de larga duración**: Azure y AWS se autentican con OIDC. La contraseña de la BD
  la lee el propio pipeline de Key Vault / Secrets Manager y la vuelca en el Secret `medcloud-db`.
- **Mismo commit en las dos nubes**: la etiqueta de imagen es el SHA del commit. En ECR las
  etiquetas son inmutables y, si el commit ya está publicado, no se reconstruye.
- **Actions fijadas por SHA**: tras el ataque a la cadena de suministro de `trivy-action`
  (marzo de 2026, CVE-2026-33634) todas las actions de terceros se referencian por commit y
  el escaneo de imágenes se hace con Grype (`anchore/scan-action`). Falla si hay
  vulnerabilidades críticas con parche disponible (`SCAN_FAIL_ON` para cambiar el umbral).
- **Standby**: `deploy-eks.yml` comprueba primero que el clúster EKS existe y está `ACTIVE`
  (en el escenario de costes C se crea con Terraform solo en las sesiones de trabajo).

### Variables del repositorio

*Settings → Secrets and variables → Actions → Variables*. Ninguna es secreta.

**Azure (primario)**

| Variable | Ejemplo | Obligatoria |
|---|---|---|
| `AZURE_CLIENT_ID` | client ID de la identidad con credencial federada | sí |
| `AZURE_TENANT_ID` | ID del tenant | sí |
| `AZURE_SUBSCRIPTION_ID` | ID de la suscripción | sí |
| `ACR_NAME` | `acrmedcloud` (sin `.azurecr.io`) | sí |
| `AKS_RESOURCE_GROUP` | `rg-medcloud` | sí |
| `AKS_CLUSTER_NAME` | `aks-medcloud` | sí |
| `AZ_DB_HOST` | `psql-medcloud.postgres.database.azure.com` | sí |
| `AZ_DB_USER` | `medcloud` (por defecto) | no |
| `AZ_KEY_VAULT_NAME` | `kv-medcloud`. Si no se define, el Secret `medcloud-db` debe existir ya | recomendada |
| `AZ_DB_PASSWORD_SECRET` | nombre del secreto en Key Vault (`db-password` por defecto) | no |
| `AZ_REGION` | `spaincentral` (por defecto) | no |

**AWS (DRP)**

| Variable | Ejemplo | Obligatoria |
|---|---|---|
| `AWS_ROLE_ARN` | `arn:aws:iam::123456789012:role/medcloud-github-deploy` | sí |
| `AWS_REGION` | `eu-south-2` | sí |
| `EKS_CLUSTER_NAME` | `eks-medcloud` | sí |
| `AWS_DB_HOST` | endpoint de RDS | sí |
| `AWS_DB_USER` | `medcloud` (por defecto) | no |
| `AWS_DB_SECRET_ID` | nombre o ARN del secreto. Admite texto plano o el JSON de RDS | recomendada |
| `EKS_AUTO_DEPLOY` | `true` para desplegar el standby tras cada despliegue en AKS | no |

**Comunes**: `DB_NAME` (`medcloud` por defecto) y `SCAN_FAIL_ON` (`critical` por defecto).

Crea además los **environments** `azure-prod` y `aws-drp` (*Settings → Environments*). Se
les pueden añadir revisores obligatorios para aprobar cada despliegue.

### Requisitos en Azure (una vez)

1. **Identidad para GitHub** (app registration o identidad administrada) con una credencial
   federada:
   - Issuer `https://token.actions.githubusercontent.com`
   - Subject `repo:immune-medcloud/medcloud-app:environment:azure-prod`
   - Audience `api://AzureADTokenExchange`
2. **Roles de esa identidad**:
   - `AcrPush` en el ACR.
   - `Azure Kubernetes Service Cluster User Role` en el AKS, más permisos dentro del clúster: `Azure Kubernetes Service RBAC Writer` sobre el namespace `medcloud` si el clúster usa Azure RBAC, o un RoleBinding si usa RBAC de Kubernetes.
   - `Key Vault Secrets User` en el Key Vault.
3. **ACR conectado al AKS** para que los nodos puedan descargar las imágenes:
   `az aks update -g <rg> -n <aks> --attach-acr <acr>`.
4. **Firewall de PostgreSQL**: debe permitir la IP de salida del AKS.

### Requisitos en AWS (una vez)

1. **Proveedor OIDC** `token.actions.githubusercontent.com` en IAM.
2. **Rol** `medcloud-github-deploy` con la condición de confianza
   `token.actions.githubusercontent.com:sub = repo:immune-medcloud/medcloud-app:environment:aws-drp`
   y `aud = sts.amazonaws.com`.
3. **Permisos del rol**:
   - ECR: push, más `ecr:CreateRepository` y `ecr:DescribeImages`.
   - `eks:DescribeCluster`.
   - `secretsmanager:GetSecretValue` sobre el secreto de la BD.
4. **Acceso del rol al clúster** mediante una access entry de EKS con la política
   `AmazonEKSClusterAdminPolicy` (o `AmazonEKSEditPolicy` limitada al namespace `medcloud`).
   Si el clúster se recrea con Terraform, la access entry debe formar parte del módulo.
5. **Nodos**: el node group necesita `AmazonEC2ContainerRegistryReadOnly` (lo trae por defecto)
   y el add-on **metrics-server** para que funcione el HPA.
6. **Red**: el security group de RDS debe permitir el puerto 5432 desde los nodos de EKS.

## Equivalencias AKS ↔ EKS

| Concepto | AKS | EKS |
|---|---|---|
| Identidad del pipeline | Credencial federada en Entra ID | Rol IAM con proveedor OIDC |
| Acceso al clúster | Azure RBAC / kubelogin | Access entries |
| Entrada pública | `Service type=LoadBalancer` → Standard LB | `Service type=LoadBalancer` → NLB |
| Arquitectura de nodos | amd64 (B2s) | arm64 (t4g) → imágenes multi-arch |
| Datos iniciales | `SEED_DATA=true` | `SEED_DATA=false` (llegan por replicación) |
| Réplicas mínimas | 2 | 1 (standby en caliente al mínimo coste) |
