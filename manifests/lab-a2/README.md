# Lab A2 — Hybrid MaaS Governance, EvalHub v1, MLflow 3.14, & Bare-Metal Concurrency SLAs

Modular, declarative, zero-secret manifests and Python evaluation/benchmark harnesses built on [`rhpds/redhat-ai-inference`](https://github.com/rhpds/redhat-ai-inference) and hardened on on-premises **OpenShift 4.20.43 SNO + Red Hat OpenShift AI 3.5.7 (`eus-3.5`) + 1× NVIDIA RTX A1000 (8 GB / 50 W)**.

- **Part 1 Deep Dive (Live on Dev.to — Governance & Hybrid Routing):** [Where Token Limits Break: Governing Hybrid AI on OpenShift AI 3.5](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i) ([Markdown source](../../blog/02-rhoai35-maas-hybrid-governance.md))
- **Part 2 Deep Dive (Live on Dev.to — EvalHub, 411-Question Taiwan Law, & Steady-State vs. Burst Concurrency):** [Testing AI Readiness Beyond the Demo on OpenShift AI 3.5](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) ([Markdown source](../../blog/03-rhoai35-evalhub-tmmluplus-sla.md))

---

## Live Verified Highlights (RTX A1000 8 GB / 50 W, 8 vCPU Free ESXi 8 SNO)

- **Multi-Tenant × Multi-Model MaaS Enforcement (`https://maas.apps.ai.lab.local`, verified `--cacert` TLS, `lab_a2_results.json`):**
  - **Streaming Token Cap & Early-Disconnect Gap:** Completed local 3B streaming (`stream: true`, zero `stream_options`) enforced HTTP 200 (107 tok) -> HTTP 429 (66.8 ms) even with `--enable-force-include-usage` disabled (proving RHOAI's `stream-usage-enforcer` gateway plugin is Layer 1, with the vLLM flag as Layer 2). Closing the TCP socket after 20 SSE chunks bypassed Limitador **10/10 times** (`200=10, 429=0`); layering a live Kuadrant `RateLimitPolicy` (`5 req/1m`, `Enforced=True`) capped the loop to `5×200 / 5×429` (limiting blast radius, though aborted streams still leave unbilled tokens).
  - **Access Control & External 120B Reasoning Output:** Free -> 120B **HTTP 403**, forged key **HTTP 403**; Gold -> `nvidia/nemotron-3.5-super-vl-120b-a12b` **HTTP 200** (`finish_reason = stop`, 259 total tok = 28 prompt + 190 reasoning + 41 visible text).
  - **Three-Way Latency Test & Pod CPU Attribution (n = 15 Gold, `max_tokens = 40`, separate-process 4-worker Free flood):** Arm 1 Solo **80.3 ms** p50 (`106.5 ms` Call #1/max) -> Arm 2 Edge-Only Flood (`0` Free `200`s, `649` × `429`, `0` 5xx) **98.1 ms** p50 (**+17.8 ms**, ruling out the GPU; `oc adm top pod` during flood showed **Authorino surging `4m -> 2,777m`**, Envoy `2m -> 102m`, Router `1m -> 81m`, Limitador `1m -> 6m`) -> Arm 3 Window-Reset Flood (`4` Free `200`s at exact `t = 0.09 s`, then `605` × `429`, `0` 5xx) **101.2 ms** p50 (`165.8 ms` on Call #1, +59–68 ms over Arm 1/2 Call #1, returning to `96.5 ms` by Call #3).
  - **Gateway & DB Hardening:** `allowedRoutes.namespaces.from: Selector` (**CVE-2026-13717** / `RHOAIENG-80360`, live unlabeled-namespace `NotAllowedByListeners` proof), `AUTH_SERVICE_TIMEOUT=2s` (`RHOAIENG-71638`), `Manual` CSV pinning (`3.5.7`), pinned `postgresql-16@sha256:7ca67079...` with `hostnossl reject` (`PGSSLMODE=disable` rejected live) and OpenShift Service CA `sslmode=verify-full` (`pg_stat_ssl = 2|2`).
- **Automated Quality Gates (EvalHub v1 -> MLflow 3.14.0 + 4 × 411 Taiwan TMMLU+, `lab_a2_evalhub_gate.json` & `lab_a2_tmmluplus_411.json`):**
  - **Live EvalHub Blocking Gate (`llama32-3b-quality-gate`):** `arc_easy` (n = 30) scored `acc = 0.667`, `acc_norm = 0.633` -> our `pass_criteria.threshold = 0.65` correctly returned `pass = False` (overriding Red Hat's 0.25 default); `leaderboard_mmlu_pro` (n = 20, 0-shot) scored `acc = 0.350` with `test = None` (catalog expects `acc_norm`, `lm_eval 0.4.8` outputs `acc`). `truthfulqa_mc1` (n = 50) failed with `HTTP 429` against Gold's 20,000 tok/min quota; native `guidellm` (`concurrent`, `rate: 4`) passed at **27.23 tok/s per-stream** (`149.5 ms` mean TTFT).
  - **Full Matched 4 × 411 Taiwan TMMLU+ (`administrative_law_test.csv`, `temp = 0.0`, verified TLS, logged to MLflow 3.14.0):** Local 3B FP16 **30.7%** (`126/411`, `149 ms`), Local 3B W8A8-INT8 **29.4%** (`121/411`, `116 ms`, `-1.22 pts`, paired 95% CI `-3.8 to +1.3`, `p = 0.4583`, `57/411` changed answers; near-guessing exam does not clear INT8 for prod), Cloud 120B `thinking=False` **63.0%** (`259/411`, `284 ms`, `+32.36 pts`), Cloud 120B `thinking=True` (cap `2,500`) **58.4%** fallback / **38.9% (`160/411`)** strict parser (`208/411` truncated at `max_tokens`, `1,843.9` out tok = `922×`, `33,629 ms` p50).
- **Steady-State vs. Burst Concurrency, Quota Wall, & 15-Min Thermal Soak (`lab_a2_steady_c12..24.json`, `lab_a2_steady_cpu.log`, `lab_a2_concurrency_v2.json`, `lab_a2_quota_collision.json`, `lab_a2_thermal_soak.json`):**
  - **4-Min Sustained FP16 Runs (`C = 12, 16, 20, 24`, `3,339 / 3,339` HTTP 200, unique ~91-tok prompts, quota lifted):** Start-up launch waves (Minute 1) breached `500 ms` at every level (`622 -> 600 -> 800 -> 1,112 ms`), while **steady-state traffic (Minutes 2–4) held under `500 ms` through `C = 24`** (`259.5 -> 274.9 -> 397.4 -> 324.4 ms` avg p95; **`481.1 tok/s`**, `~52.4K tok/min`, `77%` KV peak, peak CPU **`2.15` cores** across `vLLM 1,102m` + `Authorino 866m` + `Envoy 136m` + `Router 42m` + `Limitador 4m`).
  - **5-Min Gold 20K Quota Wall (`C = 16`):** First `HTTP 429` at **30.15 s**; **561 OK / 6,390 × 429** (`91.9%` shed, `0` 5xx) across 5 minutes.
  - **15-Min Thermal Soak (`C = 12`, `904.5 s`, FP16, quota lifted, `~30K tok/min` = `1.5×` Gold):** **2,222 / 2,222 HTTP 200** (`0` errors), hit `90°C` at `42 s` (peak `91°C`, `0x20` SW Thermal Slowdown, per-minute SM clocks cut `23–25%` `1,507 -> 1,131–1,164 MHz`, `1,135 MHz` in Min 15, steady-state KV `23.3–42.0%`), yet decode held flat **270.6–281.7 tok/s** (`TTFT p95 = 265.1 ms` overall, Min 2–15 `242–299 ms` after Min 1 launch wave `530.2 ms`).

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
| `06-sr-a2-project-and-llama32.yaml` | Project `sr-a2-evalhub-maas` + digest-pinned FP16 `LLMInferenceService/llama-32-3b-instruct` (`v1alpha2`, `--enable-force-include-usage`, `HF_HOME=/tmp/hf_home`) + `MaaSModelRef` |
| `06b-llama32-int8-eval.yaml` | Digest-pinned Red Hat W8A8-INT8 variant (`@sha256:e03e3372...`, `3.03 GiB` KV cache) for matched 411-row McNemar accuracy & concurrency A/B |
| `07-external-nim-and-maas-tiers.yaml` | `Group/maas-gold-users`, `ExternalModel/nvidia-llama-33-70b` (`targetModel: nvidia/nemotron-3.5-super-vl-120b-a12b`), `MaaSModelRef`, Free/Gold `MaaSSubscription`s & `MaaSAuthPolicy`s |
| `07b-free-early-abort-rlp.yaml` | Optional per-user Kuadrant `RateLimitPolicy` (`5 req/1m` on Free only) proving early-disconnect blast-radius reduction (`10/10 -> 5/10` HTTP 200) |
| `08-evalhub-tmmluplus-provider.json` | Custom EvalHub provider registration JSON (`threshold: 0.60`) for Taiwan Traditional Chinese TMMLU+ (`ikala/tmmluplus`) |
| `09-eval-baseline-job.json` | Blocking EvalHub REST job (`arc_easy` n=30 + `leaderboard_mmlu_pro` n=20, `pass_criteria.threshold = 0.65`) logging to MLflow `lab-a2-llama32-3b-evals` |
| `10-eval-tmmluplus-job.json` | EvalHub REST job demonstrating HF `datasets >= 4.0` security block on legacy `tmmluplus.py` |
| `11-eval-truthfulqa-job.json` | EvalHub REST job for `truthfulqa_mc1` (n = 50) exposing live `HTTP 429` against Gold's 20,000 tok/min quota |
| `12-eval-guidellm-job.json` | Native EvalHub `guidellm` (`concurrent`, `rate: 4`, `max_seconds: 20`) performance evaluation job |
| `bench-noisy-neighbor.py` | Verified-TLS early-disconnect (10×20), streaming cap, external 120B, & 3-arm separate-process TTFT isolation suite + `--verify` / `--summary` (`lab_a2_results.json`) |
| `lab_a2_results.json` | Raw timestamped live JSON telemetry from `bench-noisy-neighbor.py` on our ESXi SNO lab (10/10 early-abort gap, 3-arm TTFT isolation: 80.3 / 98.1 / 101.2 ms) |
| `lab_a2_evidence_extras.json` | Recorded live cluster evidence for CVE-2026-13717 negative test, PostgreSQL `hostssl` reject, `stream-usage-enforcer` flag-off A/B, `RateLimitPolicy` 5/10 abort test, and 33 s flood `oc adm top pod` CPU trace (`authorino` 4m -> 2,777m) |
| `eval-tmmluplus-csv.py` | Verified-TLS 4-arm × 411-row Taiwan TMMLU+ evaluator (`--arm`, `--workers`, `--log-mlflow`, `--verify-evalhub`, `--summary`) with Wilson 95% CI & exact paired McNemar tests |
| `bench-concurrency.py` | Verified-TLS persistent keep-alive uncached MaaS sweep (`--mode sweep\|quota-collision\|thermal-soak`), nearest-rank `math.ceil` p95/p99, live vLLM `/metrics`, & `nvidia-smi` telemetry |
| `lab_a2_evalhub_gate.json` | Raw live EvalHub REST JSON for `llama32-3b-quality-gate` (`pass=False`, `mmlu_pro test=None`), `truthfulqa-50` (`HTTP 429`), and `guidellm-c4` (`27.23 tok/s`) |
| `lab_a2_tmmluplus_411.json` | Full 4 × 411-row Taiwan TMMLU+ raw per-question JSON results (FP16, W8A8-INT8, 120B Off, 120B On + `finish_reason` split) |
| `lab_a2_concurrency_v2.json` | Short `n = 200` uncached sweep JSON (FP16 C=1..24 + W8A8-INT8 C=8, 16, 24) illustrating start-up wave skew at C >= 12 |
| `lab_a2_steady_c12..24.json` | 4-minute sustained FP16 runs (`C = 12, 16, 20, 24`, `3,339` OK) separating Minute 1 burst (`600–1,112 ms`) from steady state (`259–397 ms`, `481 tok/s`, `77%` KV) |
| `lab_a2_steady_cpu.log` | Live `oc adm top pods -A` CPU trace sampled every 20 s during `C = 12..24` (`2.15` peak total cores at `C = 24`) |
| `lab_a2_quota_collision.json` | Raw 5-minute unmodified Gold 20K quota collision JSON (`C = 16`, first 429 at `30.15 s`, `561` OK / `6,390` × 429) |
| `lab_a2_thermal_soak.json` | Raw 15-minute thermal soak JSON (`C = 12`, `2,222 / 2,222` OK, `90°C`, `1,507 -> 1,131–1,164 MHz`, `270.6–281.7 tok/s`) |
| `demo-maas-enforcement.sh` | Verified-TLS (`--cacert`) 6-case multi-tenant MaaS proof runner (Free 200 -> 429, 403, Gold 200 Local + non-empty External 120B, zero key echo) |

---

## MaaS Control-Plane Component Map

| Component | Role | Namespace |
| :--- | :--- | :--- |
| **MaaS Gateway** (`maas-default-gateway`) | Shared Envoy front door at `https://maas.apps.<your-cluster-domain>` for local and external models. | `openshift-ingress` |
| **Authorino** | Validates Bearer keys (`sk-oai-...`), resolves tiers, and rejects forged keys or disallowed models with HTTP 403. | `kuadrant-system` |
| **Limitador** | Reads prompt and completion token totals and rejects over-quota traffic at Envoy with HTTP 429. | `kuadrant-system` |
| **Inference Payload Processing (IPP)** | Runs `stream-usage-enforcer`, resolves ExternalModel CRDs, and injects cluster-owned provider API keys on egress. | `openshift-ingress` |
| **TelemetryPolicy** | Attaches `cost_center`, `subscription`, `model`, and `user` labels to Prometheus metrics for showback. | `openshift-ingress` |
| **PostgreSQL 16** | Persists `maas-api` key hashes and expirations in the `maas` DB (plus the separate `evalhub` DB for Post #03) over Service CA `hostssl` TLS. | `redhat-ods-applications` |

---

## PostgreSQL 16 Service CA TLS & `hostnossl` Setup (`02-postgres-and-mlflow.yaml`)

1. Annotate `Service/postgres` with `service.beta.openshift.io/serving-cert-secret-name: postgres-tls` so OpenShift's Service CA signs a cert for `postgres.redhat-ods-applications.svc`.
2. Run a `restricted-v2`-safe `initContainer` (`copy-tls-cert`) that copies `tls.crt` and `tls.key` into `emptyDir` with `chmod 600`, paired with `strategy: Recreate` for `ReadWriteOnce` PVC rollouts (cert rotation requires a pod restart or reloader).
3. Mount `tls.conf` (`ssl = on`, `hba_file = '/etc/pg-hba/pg_hba.conf'`) at `/opt/app-root/src/postgresql-cfg` and mount `pg_hba.conf` separately at `/etc/pg-hba` because `rhel9/postgresql-16` parses every `*.conf` in `postgresql-cfg` as `postgresql.conf`. Inside `pg_hba.conf`, `hostnossl` rejects plaintext TCP, `hostssl` enforces TLS, and `local` Unix sockets stay open for readiness probes.
4. Point `maas-db-config` at `postgres.redhat-ods-applications.svc` with `?sslmode=verify-full&sslrootcert=/var/run/secrets/kubernetes.io/serviceaccount/service-ca.crt`.

---

## Archived Reference Screenshots (`assets/a2/`)

The following verified captures remain archived in `assets/a2/` for reference after tightening Post #02 (7 to 5) and Post #03 (7 to 6):

- `assets/a2/01b-maas-governance-admin.png` — Admin MaaS governance dashboard showing `maas-free-subscription` (priority 0, 1 model) and `maas-gold-subscription` (priority 10, 2 models) Ready.
- `assets/a2/02-maas-api-keys-tiers.png` — Gen AI studio API keys view listing active 30-day `tenant-gold-key` and `tenant-free-key` credentials.
- `assets/a2/03-maas-429-vs-200-hybrid-proof.png` — Monochrome CLI scorecard generated from `lab_a2_results.json` (data summarized inline in Post #02 Section 7).
- `assets/a2/06-tmmluplus-zhtw-3b-vs-120b.png` — Monochrome CLI scorecard of the matched 4 × 411 Taiwan TMMLU+ benchmark and paired McNemar matrix (tabulated inline in Post #03 Section 4).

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
