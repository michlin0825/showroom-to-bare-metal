# Lab A2 — Hybrid MaaS Governance, EvalHub v1, MLflow 3.14, & Bare-Metal Concurrency SLAs

Modular, declarative, zero-secret manifests and Python evaluation/benchmark harnesses built on [`rhpds/redhat-ai-inference`](https://github.com/rhpds/redhat-ai-inference) and hardened on bare-metal **OpenShift 4.20.43 SNO + Red Hat OpenShift AI 3.5.6 (`eus-3.5`) + 1× NVIDIA RTX A1000 (8 GB / 50 W)**.

- **Part 1 Deep Dive (Live on Dev.to — Governance & Cloud Burst):** [Governing Hybrid AI on OpenShift AI 3.5: MaaS Token Limits, Gateway API, & Cloud-Burst Routing](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i) ([Markdown source](../../blog/02-rhoai35-maas-hybrid-governance.md))
- **Part 2 Deep Dive (Live on Dev.to — EvalHub, Taiwan TMMLU+, & Concurrency SLAs):** [Testing AI Readiness Gates on an 8 GB Testbed: EvalHub, Taiwan TMMLU+ (3B vs 120B), & Concurrency SLAs](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) ([Markdown source](../../blog/03-rhoai35-evalhub-tmmluplus-sla.md))

---

## Live Verified Highlights (RTX A1000 8 GB / 50 W, 8 vCPU Free ESXi 8 SNO)

- **Multi-Tenant × Multi-Model MaaS Enforcement (`https://maas.apps.ai.lab.local`):**
  - **Free tier** (`sandbox-free`, 100 tok/1m, Local 3B only): Call #1 **HTTP 200** (106 tok) -> Call #2 **HTTP 429 Too Many Requests** (Limitador) · External 120B -> **HTTP 403** (Authorino).
  - **Gold tier** (`prod-ai-gold`, 20k Local + 10k Cloud): Local 3B **HTTP 200** (uninterrupted on the same GPU) + External `nvidia/nemotron-3.5-super-vl-120b-a12b` **HTTP 200** (4-second declarative control-plane route swap with 0 pod restarts after `meta/llama-3.3-70b-instruct` returned HTTP 410 Gone; reasoning-model swaps still require token-budget validation per Post #03).
- **Automated Quality Gates (EvalHub v1 -> MLflow 3.14.0 + Taiwan TMMLU+):**
  - `arc_easy`: **80%** (`acc = 0.80`, `acc_norm = 0.70`, `PASS = true`)
  - `truthfulqa_mc1`: **40%** (`acc = 0.40`)
  - Taiwan TMMLU+ (`administrative_law_test.csv`, zh-TW, illustrative N = 10 smoke probe): Local 3B **40% (4/10)** vs. Cloud 120B **70% (7/10)** (not statistically powered)
- **Governed Bare-Metal Concurrency SLA Sweep (C = 1 -> 24, `max_tokens=128`, single live run):**
  - Safe interactive SLA knee (< 500 ms TTFT p95): **C = 16** -> **372.2 tok/s** (13.7×), TTFT p95 = 417.0 ms, 23.6 tok/s/user, 82°C, 7,475 MiB VRAM.
  - Peak throughput: **C = 24** -> **520.5 tok/s** (**19.1×**, ~10.4 tok/s/W), TTFT p95 = 603.5 ms *(SLA breached)*, 84°C.

---

## Manifest & Harness Inventory (Apply in Numeric Order)

| File | Purpose |
| :--- | :--- |
| `00-operators.yaml` | Installs `rhods-operator` (`eus-3.5`), `leader-worker-set` (`stable-v1.1`), & `rhcl-operator` (`stable`, `AUTH_SERVICE_TIMEOUT=2s`) tuned to 25m CPU for 8 vCPU SNO |
| `01-rhoai-dsc.yaml` | Lean 5-component `DataScienceCluster` v2 (`aigateway.modelsAsAService`, `dashboard`, `kserve`, `mlflowoperator`, `trustyai` = `Managed`; all others `Removed`) |
| `02-postgres-and-mlflow.yaml` | Shared PostgreSQL 16 (25m CPU, 5 Gi LVMS PVC) holding both `maas` & `evalhub` DBs (`evalhub-db-init` Job) + MLflow 3.14.0 (25m CPU, 10 Gi LVMS PVC) |
| `03-kuadrant-and-gateways.yaml` | Kuadrant, Authorino + TLS serving-cert + TokenReview RBAC, single bare-metal `Gateway/maas-default-gateway` + `reencrypt` Route (`maas.apps.<your-cluster-domain>`) |
| `04-evalhub.yaml` | GA `EvalHub` (`trustyai.opendatahub.io/v1`) wired to `MLFLOW_TRACKING_URI` (`/mlflow`) + PostgreSQL + proxy/tenant RBAC |
| `05-telemetry-and-gpu-profile.yaml` | `TelemetryPolicy/maas-telemetry` (FinOps `cost_center`/`subscription`/`model` labels) + `HardwareProfile/nvidia-rtx-a1000-8gb` |
| `06-sr-a2-project-and-llama32.yaml` | Project `sr-a2-evalhub-maas` + `LLMInferenceService/llama-32-3b-instruct` (`v1alpha2`, `VLLM_ADDITIONAL_ARGS`, `HF_HOME=/tmp/hf_home`) + `MaaSModelRef` |
| `07-external-nim-and-maas-tiers.yaml` | `Group/maas-gold-users`, `ExternalModel/nvidia-llama-33-70b` (`targetModel: nvidia/nemotron-3.5-super-vl-120b-a12b`), `MaaSModelRef`, Free/Gold `MaaSSubscription`s & `MaaSAuthPolicy`s |
| `08-evalhub-tmmluplus-provider.json` | Custom EvalHub provider registration JSON for Taiwan Traditional Chinese TMMLU+ (`ikala/tmmluplus`) |
| `09-eval-baseline-job.json` | EvalHub REST job for `arc_easy` logging to MLflow experiment `lab-a2-llama32-3b-evals` |
| `10-eval-tmmluplus-job.json` | EvalHub REST job demonstrating HF `datasets >= 4.0` security block on legacy `tmmluplus.py` |
| `11-eval-truthfulqa-job.json` | EvalHub REST job for `truthfulqa_mc1` logging to MLflow experiment `lab-a2-llama32-3b-evals` |
| `eval-tmmluplus-csv.py` | Direct HTTPS CSV Taiwan TMMLU+ evaluator (Local 3B vs. Cloud 120B via MaaS Gateway, `max_tokens=2500` for reasoning 120B, truncated exponential backoff + random jitter + `Retry-After`) |
| `bench-concurrency.py` | Governed MaaS streaming concurrency harness (TTFT p50/p95, ITL, per-user & aggregate tok/s) |
| `demo-maas-enforcement.sh` | Live 6-case multi-tenant MaaS proof runner (Free 200 -> 429, 403, Gold 200 Local + External Cloud Burst, zero key echo) |

---

## Required Secrets (Created Out-of-Band — NEVER Commit to Git!)

1. **External NVIDIA NIM Key (MUST carry IPP security label!):**
   ```bash
   NS=sr-a2-evalhub-maas; S=nvidia-nim-api-key
   oc create secret generic "$S" -n "$NS" --from-literal=api-key="$NGC_API_KEY"
   oc label secret "$S" -n "$NS" inference.llm-d.ai/ipp-managed=true
   ```
2. **EvalHub Model Auth Secret (Gold MaaS Key + OpenShift External Ingress CA `ca_cert`):**
   ```bash
   CM=cm/default-ingress-cert; MNS=openshift-config-managed
   oc extract "$CM" -n "$MNS" --to=/tmp --confirm
   NS=sr-a2-evalhub-maas
   A="--from-literal=api-key=$GOLD_KEY"
   B="--from-file=ca_cert=/tmp/ca-bundle.crt"
   oc create secret generic model-auth -n "$NS" "$A" "$B"
   ```
3. **Bare-Metal `platform: none` Gateway Status Patch (run once after `03-kuadrant-and-gateways.yaml`):**
   ```bash
   INS=openshift-ingress; H=maas.apps.<your-cluster-domain>
   SVC=svc/maas-default-gateway-data-science-gateway-class
   P="{\"status\":{\"loadBalancer\":{\"ingress\":[{\"hostname\":\"$H\"}]}}}"
   oc patch "$SVC" -n "$INS" --subresource=status --type=merge -p "$P"
   ```
