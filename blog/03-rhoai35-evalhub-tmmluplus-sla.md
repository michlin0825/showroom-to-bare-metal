---
title: "Proving AI Readiness on an 8 GB GPU: EvalHub, Taiwan TMMLU+ (3B vs 120B), & Bare-Metal Concurrency SLAs"
published: true
description: "Live EvalHub v1 + MLflow 3.14, Taiwan TMMLU+ zh-TW (Local 3B 40% vs Cloud 120B 50%), Two-CA 502 & HF 4.0 fixes, plus C=1..24 MaaS concurrency SLA sweep (520.5 tok/s, 19.1x) and 1->16 GPU scaling."
tags: openshift, ai, llm, benchmarks
series: "Showroom to Bare Metal"
---

_Governance without proof is flying blind. Here is how I wired `EvalHub v1` and `MLflow 3.14.0` into our bare-metal OpenShift AI 3.5.6 MaaS gateway, exposed why English `80%` benchmarks hide a `40%` vs. `50%` Taiwan `TMMLU+` legal gap even against a 40× larger `120B` cloud model, and pushed a `50W` RTX A1000 to **520.5 tok/s (`19.1×`)** to pinpoint the exact `C = 16` interactive SLA knee._

---

## 1. The Hook & 30-Second Proof

In **[Part 1 (Post #02)](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)**, we locked down a hybrid bare-metal Model-as-a-Service (MaaS) gateway (`https://maas.apps.ai.lab.local`) governing **both** a local `Llama-3.2-3B-Instruct` GPU (`8 GB` NVIDIA RTX A1000) and a cloud-burst `NVIDIA Nemotron 3.5 Super 120B` endpoint behind `Authorino` + `Limitador` token quotas.

Now comes the question every Enterprise Architect and AI Risk Committee asks **before** green-lighting production traffic:
1. **Quality Gate:** Does this model actually pass accuracy, hallucination, and **regional sovereign language (`zh-TW` Taiwan law)** benchmarks — and are those scores logged reproducibly to an audit trail (`MLflow`)?
2. **Capacity Gate:** How many **concurrent streaming users** can a single `50W` `8 GB` GPU sustain through a governed MaaS gateway before Time-To-First-Token (**TTFT p95**) crosses a **`500 ms` interactive SLA** — and how do those exact measurements scale to `8` or `16` enterprise GPUs?

Here is the live 6-point concurrency sweep measured end-to-end through our governed bare-metal MaaS gateway:

![Bare-metal concurrency SLA sweep chart showing aggregate throughput scaling from 27.2 to 520.5 tokens per second and TTFT p95 crossing the 500ms SLA threshold between C=16 and C=24 on an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/07-concurrency-sla-knee-chart.png)

_Figure 1: Live `C = 1 -> 24` streaming concurrency sweep on `1× NVIDIA RTX A1000 (8 GB / 50W)` routed through `maas-default-gateway` — vLLM continuous batching scales aggregate throughput **`19.1×`** (`27.2 -> 520.5 tok/s`, `~10.4 tok/s/W`) with rock-steady VRAM (`7,475 MiB`), while **TTFT p95 pinpoints the exact `500 ms` interactive SLA knee at `C = 16`** (`417.0 ms`, `82°C`) before breaching at `C = 24` (`603.5 ms`, `84°C`)._

### What You'll Learn in 8 Minutes
* **How `EvalHub v1` + `MLflow 3.14.0` work together** in RHOAI `3.5.6` — including why raw REST jobs need `"experiment": {"name": "..."}` to populate MLflow's `Evaluation runs` UI.
* **Three real-world evaluation Battle Scars:**
  1. **Bare-Metal Two-CA TLS Trap (`HTTP 502`):** Why `EvalHub`'s sidecar trusts `service-ca.crt` internally yet rejects `https://maas.apps.ai.lab.local/v1` until you inject OpenShift's external Ingress CA into `Secret/model-auth` key `ca_cert`.
  2. **HuggingFace `datasets >= 4.0` Ban:** Why `TMMLU+` (`ikala/tmmluplus`) fails inside containerized `lm-eval` (`tmmluplus.py` blocked) and how to build a resilient direct-CSV evaluator with **truncated exponential backoff + random jitter + `Retry-After` awareness**.
  3. **Reasoning-Model Token-Truncation Trap:** How capping a thinking model at `max_tokens=750` silently causes `content: null` and false benchmark ties — and how an uncapped `120B` US model still proved a massive **sovereign AI punchline (`40%` vs `50%`)**.
* **A concrete `1 GPU -> 8 GPUs -> 16+ GPUs` Enterprise Scaling Blueprint** mapping our bare-metal `C = 16` knee directly to Tensor Parallelism, `llm-d` Prefill/Decode Disaggregation, and Multi-Node `LeaderWorkerSet`.

> 💡 **Key Takeaway:** Production AI readiness requires **both** gates: automated **Quality (`EvalHub` + `MLflow` + local domain evals)** *and* measured **Capacity (`TTFT p95` SLA knee + thermals)** through the real governed gateway.

---

## 2. Plain-English Orientation: `EvalHub v1` + `MLflow 3.14.0`

Built on Modules 02, 05, and 06 of [`rhpds/redhat-ai-inference`](https://github.com/rhpds/redhat-ai-inference), RHOAI `3.5.6` graduates **EvalHub** from `v1alpha1` to GA **`trustyai.opendatahub.io/v1`**. Here is what each piece does for first-time readers:

| Component | Plain-English Role | Live RHOAI `3.5.6` Footprint |
| :--- | :--- | :--- |
| **`EvalHub` (`trustyai.opendatahub.io/v1`)** | **The Automated Exam Proctor.** Exposes a multi-tenant REST API (`X-Tenant: <namespace>`) that spins up ephemeral Kubernetes `Job` pods running **232 built-in benchmarks** across 4 engines: `lm_evaluation_harness` (`188`), `lighteval` (`28`), `garak` red-teaming (`9`), and `guidellm` (`7`). | `redhat-ods-applications` (`PHASE = Ready`) |
| | | |
| **`MLflow 3.14.0` (`HTTPRoute/mlflow`)** | **The Audit Ledger.** Automatically receives every `EvalHub` job's parameters, HuggingFace dataset metadata, and accuracy metrics — isolated per OpenShift project workspace (`sr-a2-evalhub-maas`) and embedded directly in **Develop & train -> Experiments**. | `redhat-ods-applications` (`25m` CPU, `10 Gi` LVMS PVC) |
| | | |
| **Shared `PostgreSQL 16`** | **Persistent Metadata Store.** Shares the same `5 Gi` LVMS PostgreSQL pod from Part 1, holding a dedicated `evalhub` database initialized via an idempotent `evalhub-db-init` Job. | `redhat-ods-applications` (`25m` CPU) |

### Shift-Left Discovery: RHOAI `3.5.6` Ships `232` Tasks — Zero `TMMLU+`
Before running anything, I queried `/api/v1/evaluations/providers` live on `EvalHub`:
* Out of `188` `lm_evaluation_harness` benchmarks, Red Hat includes `ArabicMMLU` and Simplified Chinese `cmmlu_*` — **but zero Traditional Chinese Taiwan `TMMLU+` (`tmmluplus`) tasks.**
* Also, our RHEL-9 workstation ran `Python 3.9.25` (while `eval-hub-sdk` requires `>= 3.11`), and cert-based `kubeadmin` kubeconfigs return no OAuth token from `oc whoami -t`. Authenticating via `oc login --kubeconfig=/tmp/admin.kc` and driving `EvalHub` cleanly via its native REST API bypassed both constraints with zero extra packages.

> 💡 **Key Takeaway:** Always inspect live `/api/v1/evaluations/providers` first — it tells you immediately which benchmarks are turnkey out-of-the-box and which regional/compliance domains require a custom provider.

---

## 3. Battle Scar #1: Bare-Metal Two-CA TLS (`HTTP 502`) & MLflow Experiment Wiring

When I submitted our first baseline job ([`09-eval-baseline-job.json`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/09-eval-baseline-job.json) — `arc_easy`, `10` examples) against `https://maas.apps.ai.lab.local/v1`, the `lm-eval` adapter pod failed immediately:

```text
RuntimeError: Model endpoint returned HTTP 502: Bad Gateway for url: http://localhost:8080/v1/completions
```

Wait — why did a **local** `localhost:8080` call return `502 Bad Gateway`? Inspecting the pod's **`sidecar`** container logs told the entire story in one line:

```text
Loaded CA certificate  label=EvalHub  path=/etc/pki/ca-trust/source/anchors/service-ca.crt
Loaded CA certificate  label=MLflow   path=/etc/pki/ca-trust/source/anchors/service-ca.crt
Model CA cert absent in secret mount, using system roots  path=/var/run/secrets/model/ca_cert
```

**Classic OpenShift Two-CA TLS split!** Every OpenShift cluster runs **two completely separate internal CAs**:
1. **`service-ca.crt`** — signs internal `*.svc.cluster.local` certificates (trusted automatically by EvalHub's sidecar for EvalHub & MLflow).
2. **Ingress Operator CA (`cm/default-ingress-cert` in `openshift-config-managed`)** — signs external `*.apps.<cluster-domain>` Routes (`https://maas.apps.ai.lab.local/v1`). On a cloud sandbox with Let's Encrypt, system roots trust it automatically; on bare metal with OpenShift's self-signed Ingress CA, the sidecar's TLS handshake fails and returns `HTTP 502` to the adapter!

### The Clean 6-Line Bare-Metal Fix
Extract OpenShift's live Ingress CA and pack it right alongside your Gold MaaS API key inside `Secret/model-auth` under the exact key **`ca_cert`** (never echoing the raw key):

```bash
set -a; source ~/homelab/ai/maas-keys.env; set +a
CM=cm/default-ingress-cert; MNS=openshift-config-managed
oc extract "$CM" -n "$MNS" --to=/tmp --confirm
NS=sr-a2-evalhub-maas; G="$GOLD_KEY"
A="--from-literal=api-key=$G"; B="--from-file=ca_cert=/tmp/ca-bundle.crt"
oc create secret generic model-auth -n "$NS" "$A" "$B"
unset G A
```

### Bonus Gotcha: Why MLflow Stayed Empty Until We Added `"experiment"`
After `ca_cert` fixed the `502`, both `arc_easy` (`acc: 0.80`, `acc_norm: 0.70`, `PASS = true` in **33 seconds**) and `truthfulqa_mc1` (`acc: 0.40`) completed cleanly — yet **Develop & train -> Experiments** showed empty! Querying `/api/v1/evaluations/jobs` revealed `"experiment": null`: unlike the Python CLI (which injects an experiment name behind the scenes), raw REST POSTs only log into MLflow when you include `"experiment": {"name": "lab-a2-llama32-3b-evals"}`.

The moment we added those 3 lines to [`09-eval-baseline-job.json`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/09-eval-baseline-job.json) and [`11-eval-truthfulqa-job.json`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/11-eval-truthfulqa-job.json), **both runs lit up live inside OpenShift AI's embedded MLflow 3.14.0 UI:**

![Red Hat OpenShift AI 3.5.6 embedded MLflow 3.14.0 Evaluation runs screen showing lab-a2-llama32-3b-evals experiment with arc_easy at 0.8 accuracy and truthfulqa_mc1 at 0.4 accuracy](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/05-mlflow-experiments-tracking.png)

_Figure 2: Live Red Hat OpenShift AI 3.5.6 **`Experiments -> lab-a2-llama32-3b-evals -> Evaluation runs`** (embedded `MLflow 3.14.0`) — each EvalHub job logs a parent metadata run (`llama32-3b-baseline-maas` / `llama32-3b-truthfulqa-maas`) paired with its child `Eval` metric run showing **`arc_easy (Llama-3.2-3B)` at `acc / overall_score = 0.8`** vs. **`truthfulqa_mc1 (Llama-3.2-3B)` at `0.4`**._

> 💡 **Key Takeaway:** On bare-metal OpenShift, any pod calling an `*.apps.*` Route over HTTPS needs `cm/default-ingress-cert` — not `service-ca.crt`. Packing `ca_cert` into `Secret/model-auth` makes EvalHub trust your governed MaaS Gateway natively.

---

## 4. Battle Scars #2 & #3: Taiwan `TMMLU+` (`zh-TW`), HF `datasets 4.0`, & The Reasoning-Model Trap

Passing English `arc_easy` at **`80%`** is reassuring — until you deploy that model for a Taiwan government agency, bank, or legal/compliance workflow in Traditional Chinese (`zh-TW`).

### Battle Scar #2: Custom EvalHub Provider vs. HuggingFace `datasets >= 4.0`
First, we proved EvalHub's extensibility by registering a custom **`TMMLU+ (Taiwan Traditional Chinese)`** provider ([`08-evalhub-tmmluplus-provider.json`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/08-evalhub-tmmluplus-provider.json)) via `POST /api/v1/evaluations/providers` -> **`HTTP 201 Created`**.

When we ran `tmmluplus_administrative_law` inside RHOAI's official `odh-ta-lmes-job-rhel9` container, it failed with a crystal-clear upstream security error:

```text
Evaluation failed: Dataset scripts are no longer supported, but found tmmluplus.py
```

**Mystery solved!** That single error explains *why* Red Hat omits `tmmluplus` from the 188 built-in tasks: HuggingFace `datasets >= 4.0` removed arbitrary Python dataset loader scripts (`tmmluplus.py`) for supply-chain security, and `ikala/tmmluplus` still ships a legacy script alongside its raw CSV files.

**Clean workaround:** I wrote a lightweight, zero-dependency evaluator ([`eval-tmmluplus-csv.py`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/eval-tmmluplus-csv.py)) that streams the official `ikala/tmmluplus` `administrative_law_test.csv` directly over HTTPS, routes **both** models through our governed MaaS Gateway (`GOLD_KEY`), and hardens every HTTP call with **truncated exponential backoff + random jitter + `Retry-After` awareness** (`2 * (2 ** attempt) + random.uniform(0, 1)`). In production, exponential backoff + jitter prevents thundering-herd retry storms against both `Limitador` (`HTTP 429`) and bursty serverless cloud APIs (`502/503/504`/timeouts).

### Battle Scar #3: The Reasoning-Model Token-Truncation Trap & Sovereign Model Selection
Two subtle lessons emerged during our live `zh-TW` showdown:
1. **Never gag a reasoning model with a tiny `max_tokens`:** Initially testing `nvidia/nemotron-3.5-lightning-30b-a3b` (`30B-A3B` MoE) with `max_tokens=750` caused it to burn all `750` tokens inside `reasoning_content` and return **`content: null`** (`finish_reason: "length"`), making a `30B` model falsely tie `3B` (`40% vs 40%`)! Uncapping reasoning models (`max_tokens=2500`) is mandatory for fair benchmarks.
2. **Sovereign procurement reality in Taiwan:** For Taiwan government, financial, and semiconductor accounts (under MODA / NSTC guidelines), PRC-origin open weights (`Qwen`, `DeepSeek`) often hit strict procurement and compliance restrictions. That's why we paired our local `Llama-3.2-3B` against a **100% US/NVIDIA non-PRC flagship** live on NVIDIA NIM: **`nvidia/nemotron-3.5-super-vl-120b-a12b`** (`120B` total / `12B` active — **40× larger** than our local `3B`) with uncapped `max_tokens=2500`!

---

## 5. The Sovereign Punchline: Local `3B` (`40%`) vs. Cloud `120B` (`50%`) on Taiwan Law

Here is the verbatim, uncapped head-to-head run on 10 real Taiwan Administrative Law questions (`ikala/tmmluplus`, `zh-TW`) routed through our governed MaaS Gateway — including two full 4-option questions where `120B` cleanly beat `3B`:

![Verbatim terminal scorecard showing Local 3B scoring 40 percent versus Cloud NVIDIA Nemotron 3.5 Super 120B scoring 50 percent on Taiwan TMMLU+ Traditional Chinese Administrative Law with two full 4-option question breakdowns](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/06-tmmluplus-zhtw-3b-vs-120b.png)

_Figure 3: Verbatim live Taiwan **`TMMLU+` (`administrative_law_test.csv`, `zh-TW`)** showdown — **`Cloud 120B`** (`NVIDIA Nemotron 3.5 Super`) beats **`Local 3B`** on constitutional/civil-law principles (`Q01` & `Q07`), lifting accuracy from **`40% -> 50%`**, yet **still misses 5/10 hyper-local Taiwan statutory questions**._

Look at the complete **4-row executive quality matrix** across every benchmark we ran tonight:

| Benchmark | Language / Focus | Model (via MaaS Gateway) | Live Score | Architectural Signal |
| :--- | :--- | :--- | :---: | :--- |
| **`arc_easy`** (`EvalHub`) | English Science | Local `Llama-3.2-3B` (`RTX A1000`) | **`80%`** (`PASS`) | Default Western benchmarks create **false confidence**. |
| | | | | |
| **`truthfulqa_mc1`** (`EvalHub`) | English Hallucination | Local `Llama-3.2-3B` (`RTX A1000`) | **`40%`** | Accuracy drops in half under adversarial misconceptions. |
| | | | | |
| **`TMMLU+`** (`zh-TW` CSV) | Taiwan Admin Law | Local `Llama-3.2-3B` (`RTX A1000`) | **`40%`** (`4/10`) | Misses core Taiwan legal hierarchy (`Q01`) & legal sources (`Q07`). |
| | | | | |
| **`TMMLU+`** (`zh-TW` CSV) | Taiwan Admin Law | Cloud `NVIDIA Nemotron 3.5 Super 120B` | **`50%`** (`5/10`) | **40× larger US frontier model** nails `Q01` & `Q07` — yet **still fails 5/10** local statutory & municipal law questions! |

> 💡 **Key Takeaway:** **Scaling parameters alone does not buy regional regulatory compliance.** Even bursting from an `8 GB` local `3B` GPU to a **40× larger `120B` US frontier model** only lifts Taiwan Administrative Law from `40% -> 50%`. That proves *quantitatively* why regulated enterprises need **local domain RAG (Lab A3) and targeted fine-tuning**, not just bigger cloud API bills!

---

## 6. Bare-Metal Concurrency SLA Sweep (`C = 1 -> 24`) & Thermal Curve

Quality proved, we next stress-tested **capacity and thermal physics** using [`bench-concurrency.py`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/bench-concurrency.py) sending `1, 2, 4, 8, 16, and 24` concurrent streaming requests (`max_tokens=128`) straight through **`https://maas.apps.ai.lab.local/v1/chat/completions`** (Authorino + Limitador + Envoy + vLLM in the full hot path!) while polling live `nvidia-smi` after every wave:

| Concurrency (`C`) | TTFT p50 | TTFT p95 | ITL (ms) | Per-User (`tok/s`) | Aggregate (`tok/s`) | Scaling | VRAM (`MiB`) | GPU Temp | SLA Status (`<500 ms` p95) |
| :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :--- |
| **`C = 1`** | `157.6 ms` | `157.6 ms` | `35.8 ms` | `27.2` | **`27.2`** | `1.0×` | `7,471` | `70°C` | ✅ Baseline |
| | | | | | | | | | |
| **`C = 2`** | `148.9 ms` | `148.9 ms` | `36.8 ms` | `26.6` | **`53.1`** | `1.95×` | `7,471` | `74°C` | ✅ Near-linear |
| | | | | | | | | | |
| **`C = 4`** | `241.8 ms` | `242.1 ms` | `37.0 ms` | `25.9` | **`103.4`** | `3.80×` | `7,471` | `78°C` | ✅ Clean headroom |
| | | | | | | | | | |
| **`C = 8`** | `222.4 ms` | `269.5 ms` | `38.4 ms` | `25.1` | **`198.8`** | `7.31×` | `7,473` | `81°C` | ✅ Sweet spot |
| | | | | | | | | | |
| **`C = 16`** | `366.1 ms` | **`417.0 ms`** | `40.1 ms` | `23.6` | **`372.2`** | **`13.7×`** | `7,475` | `82°C` | 🟢 **Safe Interactive SLA Knee** |
| | | | | | | | | | |
| **`C = 24`** | `466.6 ms` | **`603.5 ms`** | `41.7 ms` | `22.1` | **`520.5`** | **`19.1×`** | `7,475` | `84°C` | 🔴 **Interactive SLA Breached** *(Batch OK)* |

### Three Physics Takeaways Every Capacity Planner Should Notice
1. **Why VRAM barely budged (`7,471 -> 7,475 MiB`, `+4 MiB` across `24×` load!):** Because vLLM pre-allocates its entire PagedAttention KV-cache pool (`--gpu-memory-utilization=0.88`) at startup — zero dynamic allocation spikes, zero OOM crashes even at `C = 24`.
2. **Decode stayed silky-smooth (`27.2 -> 22.1 tok/s/user`, `ITL` `35.8 -> 41.7 ms`):** Even with 24 concurrent streams, every user still reads ~3× faster than human reading speed (`~7 tok/s`), proving vLLM continuous batching converts memory-bandwidth-bound decode into massive **`19.1×` aggregate throughput (`520.5 tok/s` = `~10.4 tok/s/W` on a `50W` low-profile card!)**.
3. **Why `TTFT p95` — not `ITL` — defines your SLA ceiling:** Prefill queues first! Between `C = 16` (`417.0 ms`) and `C = 24` (`603.5 ms`), TTFT p95 crosses the `500 ms` interactive threshold — and our compact MS-01 chassis climbed from `70°C` to `84°C` (right near passive/blower thermal-throttle territory). **Verdict: `C = 16` (`372.2 tok/s`) is our safe production interactive cap per RTX A1000.**

> 💡 **Key Takeaway:** Never size an AI cluster from single-user (`C = 1`) tokens/sec — run a multi-concurrency sweep until **TTFT p95** crosses your SLA line, and enforce that exact ceiling via `Limitador`!

---

## 7. Enterprise Scaling Bridge: From `1× 8 GB` Bare Metal to `8` & `16+` GPUs

Everything we proved on `1× RTX A1000 (8 GB)` translates **1:1** to enterprise OpenShift AI clusters (`8× L40S / H100 / H200` and multi-node `16+ GPU` pools) using five clear scaling rules:

| Production Scaling Need | What We Proved on `1× 8 GB` GPU | `8-GPU` Single-Node Enterprise Scale | `16+ GPU` Multi-Node Cluster Scale |
| :--- | :--- | :--- | :--- |
| **1. Scale Concurrent Users (Small/Med Models `<=14B`)** | `1` replica hits `C = 16` SLA knee (`372 tok/s`). | **Data Parallel (`DP=8`, `TP=1`):** `8` independent vLLM replicas -> `~8×` concurrency (`~128+` users, zero NVLink overhead). | Horizontal autoscaling (`KEDA` on `vllm:num_requests_waiting`) behind **`llm-d` prefix-cache-aware** EPP routing. |
| | | | |
| **2. Fit Larger Models (`70B–120B` FP16/FP8)** | Burst via `ExternalModel` when weights exceed `8 GB` VRAM. | **Tensor Parallel (`TP=4` or `TP=8` over NVLink):** Shard `70B` across `4× H100` (FP16) or `2× H100` (FP8) inside 1 `LLMInferenceService`. | **`LeaderWorkerSet` (`LWS`):** `TP=8` intra-node (NVLink) × `PP=2` inter-node (InfiniBand / RoCEv2) for `405B–550B` frontier models. |
| | | | |
| **3. Eliminate Prefill-vs-Decode Interference** | At `C = 24`, prefill queuing pushed `TTFT p95` to `603.5 ms` while `ITL` stayed `41.7 ms`. | **Prefill/Decode (`P/D`) Disaggregation** via `llm-d` (`v3-5-6-kserve-config-llm-single-node-pd-template-nvidia-cuda`): dedicate GPUs to bursty prefill vs steady decode! | Dedicated **Prefill pool** + **Decode pool** with KV-cache transfer (`NIXL` / RDMA) keeping `TTFT p95 < 300 ms` at huge batch sizes. |
| | | | |
| **4. Multi-Tenant FinOps & Rate Limits** | `Limitador` (`100` vs `20k` tok/m) + `TelemetryPolicy` (`cost_center`). | Pair `Limitador` token quotas with **NVIDIA DCGM Exporter** (`DCGM_FI_DEV_GPU_UTIL`, `POWER_USAGE`, `GPU_TEMP`) for real `tok/s/Watt` & `$/1M tokens` chargeback. | Cluster-wide **Quota + Priority Preemption** (`Kueue`) separating interactive Gold inference from overnight `EvalHub` / fine-tuning batch jobs. |
| | | | |
| **5. Sovereign Accuracy Beyond `50%`** | `120B` US model still only scored `50%` on Taiwan `TMMLU+` law. | Add **Enterprise RAG** (vector retrieval over local statutes/SOPs) gated automatically by `EvalHub` + `MLflow` regression checks in CI/CD. | Automated **Data Flywheel**: distill/fine-tune (`LoRA` / `TAIDE`) domain-specific `8B–32B` models hosted sovereignly on-prem at `1/10th` the cost of `120B` cloud burst! |

> 💡 **Key Takeaway:** The exact same Kubernetes CRDs (`LLMInferenceService`, `Gateway`, `Limitador`, `TelemetryPolicy`, `EvalHub`, `MLflow`, `LeaderWorkerSet`) run unchanged from a `50W` desk-side SNO box up to a `16-GPU` NVLink/RDMA OpenShift AI cluster — only the topology template changes.

---

## 8. Cheat Sheet & Next in the Series

### Copy-Paste Lab A2 Evaluation & Benchmark Cheat Sheet
All manifests, JSON payloads, and Python harnesses live in **[`manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**:

```bash
# 1. Submit EvalHub arc_easy job logged to MLflow (with Ingress ca_cert):
TOK=$(oc --kubeconfig=/tmp/admin.kc whoami -t)
H="Authorization: Bearer $TOK"; X="X-Tenant: sr-a2-evalhub-maas"
CT="Content-Type: application/json"
E=https://evalhub-redhat-ods-applications.apps.ai.lab.local
D=./manifests/lab-a2
U="$E/api/v1/evaluations/jobs"; F9="$D/09-eval-baseline-job.json"
curl -sk -H "$H" -H "$X" -H "$CT" -d @"$F9" "$U" | jq '.resource.id'

# 2. Run Taiwan TMMLU+ (zh-TW) Local 3B vs Cloud 120B showdown:
set -a; source ~/homelab/ai/maas-keys.env; set +a
python3 "$D/eval-tmmluplus-csv.py" 10

# 3. Run 6-point governed MaaS concurrency SLA sweep:
for C in 1 2 4 8 16 24; do python3 "$D/bench-concurrency.py" "$C"; done
```

### Next in the Series: Lab A3 (Post #04)
Our Taiwan `TMMLU+` run just handed us the ultimate cliffhanger: **even a 40× larger `120B` US model only hit `50%` on local statutory law without grounded local knowledge.**

In **Post #04 (`Lab A3 — Sovereign Enterprise RAG (zh-TW) on OpenShift AI 3.5`)**, we close that exact accuracy gap — ingesting Traditional Chinese documents with **Docling**, storing embeddings in **pgvector**, grounding our local `8 GB` GPU with real retrieval, and proving the before-vs-after accuracy jump right inside **`EvalHub` + `MLflow`**!
