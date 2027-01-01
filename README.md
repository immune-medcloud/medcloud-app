# MedCloud · medcloud-app

> [Versión en español](./README.es.md)

Clinical appointment booking application for the IMMUNE Master's in Cloud Architecture & DevOps Capstone. Separate backend (FastAPI) and frontend (React + nginx) containers deployed on managed Kubernetes across two cloud providers in an **active-passive warm standby** architecture:

|                    | Primary (Active)                                                                         | Secondary (DRP — Warm Standby)                         |
| ------------------ | ---------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| Cloud / Region     | Azure · `spaincentral` (Madrid)                                                          | AWS · `eu-south-2` (Aragón)                            |
| Kubernetes         | AKS (`amd64` `Standard_B2s`)                                                             | EKS (`arm64` Graviton `t4g.small`)                     |
| Container Registry | ACR (provisioned by `medcloud-infra`)                                                    | ECR (provisioned by `medcloud-infra`)                  |
| Public Entry       | Standard Load Balancer (`:80` / `:443`)                                                  | Internet-Facing Network Load Balancer (`:80` / `:443`) |
| Database           | Azure PostgreSQL Flexible Server (publisher)                                             | Amazon RDS PostgreSQL (subscriber)                     |
| DB Credentials     | Native Kubernetes Secret `medcloud-db-secret` from `DB_PASSWORD` (ADR-004)               | Same                                                   |
| Origin TLS         | Optional K8s TLS Secret `medcloud-origin-tls` for Cloudflare **Full (strict)** (ADR-005) | Same                                                   |
| Workflow           | `deploy-aks.yml` (auto on `main`)                                                        | `deploy-eks.yml` (manual or chained)                   |

Global routing uses a cloud-neutral DNS control plane (**Cloudflare**, `ADR-005` in `medcloud-infra`): `app.<domain>` points to the Azure Load Balancer during normal operation and is switched to the AWS NLB by `dr-failover.yml` during failover. Cloud infrastructure (clusters, databases, container registries, OIDC identities) lives in [`medcloud-infra`](https://github.com/immune-medcloud/medcloud-infra); this repository contains only the application and its deployment pipelines.

```text
medcloud-app/
├── backend/                 FastAPI API (doctors, patients, appointments, health checks) + Dockerfile (UID 10001)
├── frontend/                React SPA + unprivileged nginx (UID 101)
│   └── nginx/
│       ├── default.conf.template      HTTP :8080 (/api → backend, /healthz, /livez, X-Served-By)
│       ├── https.conf.template        Optional HTTPS :8443 (Cloudflare Origin CA, Full strict)
│       └── 25-enable-origin-tls.sh    Enables HTTPS :8443 only when the TLS Secret is mounted
├── deploy/k8s/
│   ├── base/                Namespace, Deployments, Services, HPA, PDB, NetworkPolicy
│   └── overlays/
│       ├── aks/             Standard LB, SERVED_BY=azure/spaincentral, SEED_DATA=true
│       └── eks/             NLB, SERVED_BY=aws/eu-south-2, SEED_DATA=false, minReplicas=1
├── .github/workflows/
│   ├── ci.yml               Unit tests + frontend build + kustomize validation (PRs & branches)
│   ├── deploy-aks.yml       CI → build amd64 → Grype scan → ACR → AKS → smoke test
│   └── deploy-eks.yml       CI → build multi-arch → Grype scan → ECR → EKS → smoke test
├── scripts/                 levantar-local.command / reiniciar-local.command (macOS helpers)
└── docker-compose.yml       Local development stack with PostgreSQL
```

## Health Endpoints

| Endpoint                              | Consumer                                                        | What It Verifies                                                                                      |
| ------------------------------------- | --------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `/livez` (nginx)                      | Kubernetes probes, Docker `HEALTHCHECK`, cloud LB health probes | nginx is alive. Independent of DB availability so a DB outage does not trigger cascading pod restarts |
| `/healthz` (nginx → API)              | DR runbook, health alerts, synthetic probes                     | Returns `200` only if the API **and** its local PostgreSQL instance respond                           |
| `/health/live`, `/health/ready` (API) | Backend Deployment probes                                       | Process alive / database reachable                                                                    |

Every response includes `X-Served-By` (`azure/spaincentral` or `aws/eu-south-2`) to identify the serving cloud.

## Run Locally

```bash
docker compose up --build        # http://localhost:8080 · Swagger at http://localhost:8000/api/docs
```

On macOS, `scripts/levantar-local.command` starts the stack and runs smoke checks, while `scripts/reiniciar-local.command` resets the local database volume first. Local `docker compose` runs over HTTP `:8080` without requiring TLS certificates.

## Clinic Schedule Rules

30-minute slots from `07:00` to `17:00` (last slot `16:30`), Monday–Friday, in clinic local time (`Europe/Madrid`). Configured via `CLINIC_TIMEZONE`, `SLOT_MINUTES`, `FIRST_SLOT`, `LAST_SLOT`, and `WORK_DAYS` in `deploy/k8s/base/backend.yaml`.

## CI/CD

```text
PR / branch ──► ci.yml (tests, build, kustomize)

push to main ──► deploy-aks.yml ──► CI ─► build amd64 ─► Grype ─► ACR ─► kubectl apply -k ─► rollout ─► /healthz
                      │
                      └─(if EKS_AUTO_DEPLOY=true)─► deploy-eks.yml ──► build amd64+arm64 ─► Grype ─► ECR ─► EKS ─► /healthz
manual ───────────────────────────────────────────► deploy-eks.yml
```

- **Zero static cloud credentials:** Azure and AWS authenticate via OIDC (`ADR-001`). The database password comes from the GitHub Secret `DB_PASSWORD` and is synced into the native Kubernetes Secret `medcloud-db-secret` (`ADR-004`: no Key Vault or Secrets Manager).
- **Dynamic infrastructure discovery:** Pipelines auto-discover ACR, Azure PostgreSQL, and AWS RDS by resource group / identifier, avoiding manual copy-paste of random resource suffixes.
- **Same commit on both clouds:** Image tags use the Git commit SHA. ECR tags are `IMMUTABLE`, and existing tags are reused without rebuilding.
- **SHA-pinned Actions & Grype scanning:** Following the `trivy-action` supply-chain incident (March 2026, CVE-2026-33634), all third-party GitHub Actions are pinned by full commit SHA and container images are scanned with **Grype** (`anchore/scan-action`), failing on fixed critical CVEs (`SCAN_FAIL_ON`).
- **Warm standby checks:** `deploy-eks.yml` verifies that the EKS cluster exists and is `ACTIVE` before building (under Cost Scenario C, EKS is provisioned via OpenTofu only during active sessions).

### Variables & Secrets

`scripts/bootstrap-azure.sh` and `scripts/bootstrap-aws.sh` in `medcloud-infra` automatically populate `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_LOCATION`, `AWS_ROLE_ARN`, `AWS_REGION`, and the `DB_PASSWORD` secret. Optional overrides and TLS secrets:

| Variable / Secret (optional)               | Default / Purpose                                                                                                                                                 |
| ------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `AKS_RESOURCE_GROUP` / `AKS_CLUSTER_NAME`  | `rg-medcloud-azure-primary` / `aks-medcloud-primary`                                                                                                              |
| `ACR_NAME` / `AZ_DB_HOST`                  | Auto-discovered inside the resource group                                                                                                                         |
| `EKS_CLUSTER_NAME` / `RDS_INSTANCE_ID`     | `eks-medcloud-secondary` / `rds-medcloud-secondary`                                                                                                               |
| `AWS_DB_HOST`                              | Auto-discovered from the RDS instance                                                                                                                             |
| `DB_USER` / `DB_NAME`                      | `pgadmin` / `medcloud`                                                                                                                                            |
| `SCAN_FAIL_ON`                             | `critical`                                                                                                                                                        |
| `EKS_AUTO_DEPLOY`                          | Unset (set to `true` to chain standby deploys after every AKS deploy)                                                                                             |
| Secrets `CF_ORIGIN_CERT` / `CF_ORIGIN_KEY` | Optional: when set, creates K8s TLS secret `medcloud-origin-tls` and enables HTTPS `:443 -> :8443` on `medcloud-web` for Cloudflare **Full (strict)** (`ADR-005`) |

### OIDC Trust Scope

Both the Azure Entra ID federated credential and AWS IAM role trust the **`main` branch** of this repository (scoped to immutable numeric org/repo IDs). Therefore, deploy jobs do not set a GitHub `environment` and manual `deploy-eks.yml` runs must target `main`.

### Prerequisites in `medcloud-infra`

1. **Per-cloud registries (`ADR-006`):** Azure ACR (`Basic`) with `AcrPull` for the AKS kubelet identity, and AWS ECR repositories `medcloud-api` and `medcloud-web`.
2. **Logical replication (`db-replication.yml`):** Publishes `doctors`, `patients`, and `appointments`. Fresh environment order: apply OpenTofu stacks → deploy `medcloud-app` on AKS & EKS (creates schema) → run `db-replication.yml` with `action=configure` → `verify`.
3. **EKS HPA note:** The `metrics-server` add-on is required if CPU-based HPA autoscaling is desired on EKS (`dr-failover.yml` scales EKS replicas directly from `1` to `2` during failover).

## AKS ↔ EKS Parity

| Concept           | AKS (Primary)                             | EKS (Standby)                                        |
| ----------------- | ----------------------------------------- | ---------------------------------------------------- |
| CI/CD Identity    | Entra ID Federated Credential             | IAM Role with OIDC Provider                          |
| Cluster Access    | AKS local accounts / RBAC                 | EKS Access Entry for OIDC Role (OpenTofu)            |
| Public Entry      | `Service type=LoadBalancer` → Standard LB | `Service type=LoadBalancer` → NLB                    |
| Node Architecture | `amd64` (`Standard_B2s`)                  | `arm64` (`t4g.small`) → multi-arch images            |
| Initial Seed Data | `SEED_DATA=true`                          | `SEED_DATA=false` (replicated from Azure)            |
| Minimum Replicas  | `2`                                       | `1` (minimum-cost warm standby; scaled to `2` on DR) |
