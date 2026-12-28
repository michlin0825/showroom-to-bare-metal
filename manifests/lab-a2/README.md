# Lab A2 — Hybrid MaaS Governance, EvalHub v1, MLflow 3.14, & Bare-Metal Concurrency SLAs

Modular, declarative, zero-secret manifests and Python evaluation/benchmark harnesses built on [`rhpds/redhat-ai-inference`](https://github.com/rhpds/redhat-ai-inference) and hardened on on-premises **OpenShift 4.20.43 SNO + Red Hat OpenShift AI 3.5.7 (`eus-3.5`) + 1× NVIDIA RTX A1000 (8 GB / 50 W)**.

- **Part 1 Deep Dive (Live on Dev.to — Governance & Hybrid Routing):** [Governing Hybrid AI on OpenShift AI 3.5: MaaS Token Limits, Gateway API, & Hybrid Routing](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i) ([Markdown source](../../blog/02-rhoai35-maas-hybrid-governance.md))
- **Part 2 Deep Dive (Live on Dev.to — EvalHub, Taiwan TMMLU+, & Concurrency SLAs):** [Testing AI Readiness Gates on an 8 GB Testbed: EvalHub, Taiwan TMMLU+ (3B vs 120B), & Concurrency SLAs](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) ([Markdown source](../../blog/03-rhoai35-evalhub-tmmluplus-sla.md))

---

## Live Verified Highlights (RTX A1000 8 GB / 50 W, 8 vCPU Free ESXi 8 SNO)

- **Multi-Tenant × Multi-Model MaaS Enforcement (`https://maas.apps.ai.lab.local`, verified `--cacert` TLS, `lab_a2_results.json`):**
  - **Streaming Token Cap & Early-Disconnect Gap:** Completed local 3B streaming (`stream: true`, zero `stream_options`) enforced HTTP 200 (107 tok) -> HTTP 429 (66.8 ms) even with `--enable-force-include-usage` disabled (proving RHOAI's `stream-usage-enforcer` gateway plugin is Layer 1, with the vLLM flag as Layer 2). Closing the TCP socket after 20 SSE chunks bypassed Limitador **10/10 times** (`200=10, 429=0`); layering a live Kuadrant `RateLimitPolicy` (`5 req/1m`, `Enforced=True`) capped the loop to `5×200 / 5×429` (limiting blast radius, though aborted streams still leave unbilled tokens).
  - **Access Control & External 120B Reasoning Output:** Free -> 120B **HTTP 403**, forged key **HTTP 403**; Gold -> `nvidia/nemotron-3.5-super-vl-120b-a12b` **HTTP 200** (`finish_reason = stop`, 259 total tok = 28 prompt + 190 reasoning + 41 visible text).
  - **Three-Way Latency Test & Pod CPU Attribution (n = 15 Gold, `max_tokens = 40`, separate-process 4-worker Free flood):** Arm 1 Solo **80.3 ms** p50 (`106.5 ms` Call #1/max) -> Arm 2 Edge-Only Flood (`0` Free `200`s, `649` × `429`, `0` 5xx) **98.1 ms** p50 (**+17.8 ms**, ruling out the GPU; `oc adm top pod` during flood showed **Authorino surging `4m -> 2,777m`**, Envoy `2m -> 102m`, Router `1m -> 81m`, Limitador `1m -> 6m`) -> Arm 3 Window-Reset Flood (`4` Free `200`s at exact `t = 0.09 s`, then `605` × `429`, `0` 5xx) **101.2 ms** p50 (`165.8 ms` on Call #1, +59–68 ms over Arm 1/2 Call #1, returning to `96.5 ms` by Call #3).
  - **Gateway & DB Hardening:** `allowedRoutes.namespaces.from: Selector` (**CVE-2026-13717** / `RHOAIENG-80360`, live unlabeled-namespace `NotAllowedByListeners` proof), `AUTH_SERVICE_TIMEOUT=2s` (`RHOAIENG-71638`), `Manual` CSV pinning (`3.5.7`), pinned `postgresql-16@sha256:7ca67079...` with `hostnossl reject` (`PGSSLMODE=disable` rejected live) and OpenShift Service CA `sslmode=verify-full` (`pg_stat_ssl = 2|2`).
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
| `00-operators.yaml` | Pinned `Manual` `startingCSV` subscriptions for `rhods-operator.3.5.7` (`eus-3.5`), `leader-worker-set.v1.1.1`, & `rhcl-operator.v1.4.3` (`AUTH_SERVICE_TIMEOUT=2s`, `RHOAIENG-71638`) |
| `01-rhoai-dsc.yaml` | Lean 5-component `DataScienceCluster` v2 (`aigateway.modelsAsAService`, `dashboard`, `kserve`, `mlflowoperator`, `trustyai` = `Managed`; all others `Removed`) |
| `02-postgres-and-mlflow.yaml` | Digest-pinned PostgreSQL 16 (5 Gi LVMS PVC, `Recreate`, OpenShift Service CA `ssl = on`, `pg_hba.conf` `hostnossl reject`, `sslmode=verify-full`) + MLflow 3.14.0 (10 Gi PVC) |
| `03-kuadrant-and-gateways.yaml` | Kuadrant, Authorino + TLS serving-cert + TokenReview RBAC, single on-prem `Gateway/maas-default-gateway` (`allowedRoutes: Selector`, CVE-2026-13717 / `RHOAIENG-80360`) + `reencrypt` Route |
| `04-evalhub.yaml` | GA `EvalHub` (`trustyai.opendatahub.io/v1`) wired to `MLFLOW_TRACKING_URI` (`/mlflow`) + PostgreSQL + proxy/tenant RBAC |
| `05-telemetry-and-gpu-profile.yaml` | `TelemetryPolicy/maas-telemetry` (FinOps `cost_center`/`subscription`/`model` labels) + `HardwareProfile/nvidia-rtx-a1000-8gb` |
| `06-sr-a2-project-and-llama32.yaml` | Project `sr-a2-evalhub-maas` + digest-pinned `LLMInferenceService/llama-32-3b-instruct` (`v1alpha2`, `--enable-force-include-usage`, `HF_HOME=/tmp/hf_home`) + `MaaSModelRef` |
| `07-external-nim-and-maas-tiers.yaml` | `Group/maas-gold-users`, `ExternalModel/nvidia-llama-33-70b` (`targetModel: nvidia/nemotron-3.5-super-vl-120b-a12b`), `MaaSModelRef`, Free/Gold `MaaSSubscription`s & `MaaSAuthPolicy`s |
| `07b-free-early-abort-rlp.yaml` | Optional per-user Kuadrant `RateLimitPolicy` (`5 req/1m` on Free only) proving early-disconnect blast-radius reduction (`10/10 -> 5/10` HTTP 200) |
| `08-evalhub-tmmluplus-provider.json` | Custom EvalHub provider registration JSON for Taiwan Traditional Chinese TMMLU+ (`ikala/tmmluplus`) |
| `09-eval-baseline-job.json` | EvalHub REST job for `arc_easy` logging to MLflow experiment `lab-a2-llama32-3b-evals` |
| `10-eval-tmmluplus-job.json` | EvalHub REST job demonstrating HF `datasets >= 4.0` security block on legacy `tmmluplus.py` |
| `11-eval-truthfulqa-job.json` | EvalHub REST job for `truthfulqa_mc1` logging to MLflow experiment `lab-a2-llama32-3b-evals` |
| `bench-noisy-neighbor.py` | Verified-TLS early-disconnect (10×20), streaming cap, external 120B, & 3-arm separate-process TTFT isolation suite + `--verify` / `--summary` (`lab_a2_results.json`) |
| `lab_a2_results.json` | Raw timestamped live JSON telemetry from `bench-noisy-neighbor.py` on our ESXi SNO lab (10/10 early-abort gap, 3-arm TTFT isolation: 80.3 / 98.1 / 101.2 ms) |
| `lab_a2_evidence_extras.json` | Recorded live cluster evidence for CVE-2026-13717 negative test, PostgreSQL `hostssl` reject, `stream-usage-enforcer` flag-off A/B, `RateLimitPolicy` 5/10 abort test, and 33 s flood `oc adm top pod` CPU trace (`authorino` 4m -> 2,777m) |
| `eval-tmmluplus-csv.py` | Verified-TLS direct HTTPS CSV Taiwan TMMLU+ evaluator via MaaS Gateway |
| `bench-concurrency.py` | Verified-TLS governed MaaS streaming concurrency harness (TTFT p50/p95, ITL, per-user & aggregate tok/s) |
| `demo-maas-enforcement.sh` | Verified-TLS (`--cacert`) 6-case multi-tenant MaaS proof runner (Free 200 -> 429, 403, Gold 200 Local + non-empty External 120B, zero key echo) |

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
3. **Namespace Label (`RHOAIENG-80360`) & Bare-Metal `platform: none` Gateway Status Patch (run once after `03-kuadrant-and-gateways.yaml`):**
   ```bash
   oc label ns redhat-ai-gateway-infra maas-gateway-access=true --overwrite
   INS=openshift-ingress; H=maas.apps.<your-cluster-domain>
   SVC=svc/maas-default-gateway-data-science-gateway-class
   P="{\"status\":{\"loadBalancer\":{\"ingress\":[{\"hostname\":\"$H\"}]}}}"
   oc patch "$SVC" -n "$INS" --subresource=status --type=merge -p "$P"
   ```
