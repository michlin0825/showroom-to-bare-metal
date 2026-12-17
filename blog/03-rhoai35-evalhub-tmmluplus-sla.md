---
title: "Proving AI Readiness on an 8 GB GPU: EvalHub, Taiwan TMMLU+ (3B vs 120B), & Bare-Metal Concurrency SLAs"
published: true
description: "Live EvalHub v1 + MLflow 3.14, Taiwan TMMLU+ zh-TW (Local 3B 40% vs Cloud 120B 70%), Two-CA 502 & HF 4.0 fixes, plus C=1..24 MaaS concurrency SLA sweep (520.5 tok/s, 19.1x) and 1->16 GPU scaling."
tags: openshift, ai, llm, benchmarks
series: "Showroom to Bare Metal"
---

_Governance without proof is flying blind. Here is how I wired `EvalHub v1` and `MLflow 3.14.0` into our bare-metal OpenShift AI 3.5.6 MaaS gateway, exposed why an `80%` English baseline hides a `40%` local Taiwan `TMMLU+` legal gap (which even a 40× larger `120B` US model only closes to `70%`), and pushed a `50W` RTX A1000 to **520.5 tok/s (`19.1×`)** to pinpoint the exact `C = 16` interactive SLA knee._

---

## 1. The Hook & 30-Second Proof

### The Base Lab & How Part 2 Extends It
In **[Part 1 (Post #02)](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)**, we adapted Modules 1, 3, and 4 of Red Hat's **[`rhpds/redhat-ai-inference`](https://github.com/rhpds/redhat-ai-inference)** workshop onto bare-metal OpenShift 4.20 SNO + RHOAI `3.5.6` — governing **both** our local `8 GB` RTX A1000 (`Llama-3.2-3B-Instruct`) and a cloud-burst `NVIDIA Nemotron 3.5 Super 120B` endpoint behind ONE MaaS Gateway (`https://maas.apps.ai.lab.local`).

Here in **Part 2**, we tackle Modules 2, 5, and 6 (*Evaluate with EvalHub, Validate End-to-End, & Monitor Performance*) — and push two steps beyond the upstream cloud workshop:
* **Sovereign Regional Evaluation:** Alongside upstream `arc_easy` and `truthfulqa_mc1` logged into **`MLflow 3.14.0`**, we add a live **Taiwan `TMMLU+` (`zh-TW` Administrative Law)** showdown pitting our local `3B` GPU against the 40× larger US `120B` cloud model.
* **Bare-Metal Concurrency Physics:** Instead of passive dashboard clicks, we drive a **6-point streaming sweep (`C = 1 -> 24`)** through the full governed MaaS path to expose the exact **`500 ms` TTFT p95 SLA knee** and map it cleanly to `8` and `16+` enterprise GPUs.

Now comes the question every Enterprise Architect and AI Risk Committee asks **before** green-lighting production traffic:
1. **Quality Gate:** Does this model actually pass accuracy, hallucination, and **regional sovereign language (`zh-TW` Taiwan law)** benchmarks — and are those scores logged reproducibly to an audit trail (`MLflow`)?
2. **Capacity Gate:** How many **concurrent streaming users** can a single `50W` `8 GB` GPU sustain through a governed MaaS gateway before Time-To-First-Token (**TTFT p95**) crosses a **`500 ms` interactive SLA** — and how do those exact measurements scale to `8` or `16` enterprise GPUs?

Here is our live Red Hat OpenShift AI `3.5.6` **`EvalHub v1 -> MLflow 3.14.0`** quality gate running on bare metal — immediately exposing why an `80%` English baseline hides a `40%` hallucination drop before we even reach Taiwan law or concurrency testing:

![Red Hat OpenShift AI 3.5.6 embedded MLflow 3.14.0 Evaluation runs screen showing lab-a2-llama32-3b-evals experiment with arc_easy at 0.8 accuracy and truthfulqa_mc1 at 0.4 accuracy](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/05-mlflow-experiments-tracking.png)

_Figure 1: Live Red Hat OpenShift AI 3.5.6 **`Experiments -> lab-a2-llama32-3b-evals -> Evaluation runs`** (embedded `MLflow 3.14.0`) — each `EvalHub` job logs a parent metadata run (`llama32-3b-baseline-maas` / `llama32-3b-truthfulqa-maas`) paired with its child `Eval` metric run showing **`arc_easy (Llama-3.2-3B)` at `acc / overall_score = 0.8`** vs. **`truthfulqa_mc1 (Llama-3.2-3B)` at `0.4`**._

### What You'll Learn in 8 Minutes
* **How `EvalHub v1` + `MLflow 3.14.0` work together** in RHOAI `3.5.6` — including why raw REST jobs need `"experiment": {"name": "..."}` to populate MLflow's `Evaluation runs` UI.
* **Three real-world evaluation Battle Scars:**
  1. **Bare-Metal Two-CA TLS Trap (`HTTP 502`):** Why `EvalHub`'s sidecar trusts `service-ca.crt` internally yet rejects `https://maas.apps.ai.lab.local/v1` until you inject OpenShift's external Ingress CA into `Secret/model-auth` key `ca_cert`.
  2. **HuggingFace `datasets >= 4.0` Ban:** Why `TMMLU+` (`ikala/tmmluplus`) fails inside containerized `lm-eval` (`tmmluplus.py` blocked) and how to build a resilient direct-CSV evaluator with **truncated exponential backoff + random jitter + `Retry-After` awareness**.
  3. **Reasoning-Model Token-Truncation Trap:** How capping a thinking model at `max_tokens=750` silently causes `content: null` and false benchmark ties — and how an uncapped `120B` US model jumped to **`70%`** (`+30%` over Local `3B`) while still missing `30%` of hyper-local Taiwan statutory law!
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

The moment we added those 3 lines to [`09-eval-baseline-job.json`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/09-eval-baseline-job.json) and [`11-eval-truthfulqa-job.json`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/11-eval-truthfulqa-job.json), both runs logged cleanly into **MLflow 3.14.0** (shown in **Figure 1** above) and returned structured pass/fail verdicts straight from EvalHub's REST API:

```json
{
  "test": { "score": 0.7, "threshold": 0.5, "pass": true },
  "metrics": { "acc": 0.8, "acc_norm": 0.7, "acc_stderr": 0.1333 }
}
```

> 💡 **Key Takeaway:** On bare-metal OpenShift, any pod calling an `*.apps.*` Route over HTTPS needs `cm/default-ingress-cert` — not `service-ca.crt`. Packing `ca_cert` into `Secret/model-auth` makes EvalHub trust your governed MaaS Gateway natively.

---

## 4. Battle Scars #2 & #3: Taiwan `TMMLU+` (`zh-TW`), HF `datasets 4.0`, & The Reasoning-Model Trap

Passing English `arc_easy` at **`80%`** is reassuring — until you deploy that model for a Taiwan government agency, bank, or legal/compliance workflow in Traditional Chinese (`zh-TW`).

### Battle Scar #2: Custom EvalHub Provider vs. HuggingFace `datasets >= 4.0`
First, we proved EvalHub's extensibility by registering a custom **`TMMLU+ (Taiwan Traditional Chinese)`** provider ([`08-evalhub-tmmluplus-provider.json`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/08-evalhub-tmmluplus-provider.json)) via `POST /api/v1/evaluations/providers` -> **`HTTP 201 Created`**. Built by iKala & NYCU (`66` Taiwan subjects from school to bar exams), **`TMMLU+`** is the de facto `zh-TW` knowledge benchmark — sitting alongside MediaTek Research's **`TMLU`**, **`MT-Bench-tw`** (multi-turn chat), and NSTC's **`TAIDE-Bench`** (sovereign enterprise office workflows) across the Open TW LLM Leaderboard ecosystem.

When we ran `tmmluplus_administrative_law` inside RHOAI's official `odh-ta-lmes-job-rhel9` container, it failed with a crystal-clear upstream security error:

```text
Evaluation failed: Dataset scripts are no longer supported, but found tmmluplus.py
```

**Mystery solved!** That single error explains *why* Red Hat omits `tmmluplus` from the 188 built-in tasks: HuggingFace `datasets >= 4.0` removed arbitrary Python dataset loader scripts (`tmmluplus.py`) for supply-chain security, and `ikala/tmmluplus` still ships a legacy script alongside its raw CSV files (as of December 2026).

**Clean workaround:** I wrote a lightweight, zero-dependency evaluator ([`eval-tmmluplus-csv.py`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/eval-tmmluplus-csv.py)) that streams the official `ikala/tmmluplus` `administrative_law_test.csv` directly over HTTPS, routes **both** models through our governed MaaS Gateway (`GOLD_KEY`), and hardens every HTTP call with **truncated exponential backoff + random jitter + `Retry-After` awareness** (`2 * (2 ** attempt) + random.uniform(0, 1)`). In production, exponential backoff + jitter prevents thundering-herd retry storms against both `Limitador` (`HTTP 429`) and bursty serverless cloud APIs (`502/503/504`/timeouts).

### Battle Scar #3: The Reasoning-Model Token-Truncation Trap & Sovereign Model Selection
Two subtle lessons emerged during our live `zh-TW` showdown:
1. **Never gag a reasoning model with a tiny `max_tokens`:** Initially testing `nvidia/nemotron-3.5-lightning-30b-a3b` (`30B-A3B` MoE) with `max_tokens=750` caused it to burn all `750` tokens inside `reasoning_content` and return **`content: null`** (`finish_reason: "length"`), making a `30B` model falsely tie `3B` (`40% vs 40%`)! Uncapping reasoning models (`max_tokens=2500`) is mandatory for fair benchmarks.
2. **Sovereign procurement reality in Taiwan:** For Taiwan government, financial, and semiconductor accounts (under MODA / NSTC guidelines), PRC-origin open weights (`Qwen`, `DeepSeek`) often hit strict procurement and compliance restrictions. That's why we paired our local `Llama-3.2-3B` against a **100% US/NVIDIA non-PRC flagship** live on NVIDIA NIM: **`nvidia/nemotron-3.5-super-vl-120b-a12b`** (`120B` total / `12B` active — **40× larger** than our local `3B`) with uncapped `max_tokens=2500`!

---

## 5. The Sovereign Punchline: Local `3B` (`40%`) vs. Cloud `120B` (`70%`) on Taiwan Law

Here is the real, uncapped live terminal run on 10 Taiwan Administrative Law questions (`ikala/tmmluplus`, `zh-TW`) routed through our governed MaaS Gateway — including two full 4-option questions where `120B` cleanly beat `3B`:

![Real live terminal capture showing Local 3B scoring 40 percent versus Cloud NVIDIA Nemotron 3.5 Super 120B scoring 70 percent on Taiwan TMMLU+ Traditional Chinese Administrative Law with two full 4-option question breakdowns](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/06-tmmluplus-zhtw-3b-vs-120b.png?v=2)

_Figure 2: Real live terminal run of [`eval-tmmluplus-csv.py`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/eval-tmmluplus-csv.py) on Taiwan **`TMMLU+` (`administrative_law_test.csv`, `zh-TW`)** — **`Cloud 120B`** (`NVIDIA Nemotron 3.5 Super`) beats **`Local 3B`** on constitutional/civil-law principles (`Q01`, `Q07`, `Q09`), lifting accuracy **`+30%` (`40% -> 70%`)**, yet **still misses 3/10 (`30%`) hyper-local Taiwan statutory & municipal law questions (`Q05`, `Q06`, `Q10`)**! (English gloss — `Q01`: *"Which statutory hierarchy principle is incorrect?"* -> `B. Statutes supersede emergency decrees`; `Q07`: *"Which is NOT a source of administrative law?"* -> `D. Individual court judgments`.)_

Look at the complete **4-row executive quality matrix** across every benchmark we ran:

| Benchmark | Language / Focus | Model (via MaaS Gateway) | Live Score | Architectural Signal |
| :--- | :--- | :--- | :---: | :--- |
| **`arc_easy`** (`EvalHub`) | English Science | Local `Llama-3.2-3B` (`RTX A1000`) | **`80%`** (`PASS`) | Default Western benchmarks create **false confidence**. |
| | | | | |
| **`truthfulqa_mc1`** (`EvalHub`) | English Hallucination | Local `Llama-3.2-3B` (`RTX A1000`) | **`40%`** | Accuracy drops in half under adversarial misconceptions. |
| | | | | |
| **`TMMLU+`** (`zh-TW` CSV) | Taiwan Admin Law | Local `Llama-3.2-3B` (`RTX A1000`) | **`40%`** (`4/10`) | Misses core Taiwan legal hierarchy (`Q01`), sources (`Q07`), & agency law (`Q09`). |
| | | | | |
| **`TMMLU+`** (`zh-TW` CSV) | Taiwan Admin Law | Cloud `NVIDIA Nemotron 3.5 Super 120B` | **`70%`** (`7/10`) | **40× larger US frontier model** gains **`+30%`** — yet **still fails `30%` (`Q05`, `Q06`, `Q10`)** on hyper-local Taiwan court precedents & municipal state-compensation rules! |

> 💡 **Key Takeaway:** **Bigger models help — but scaling parameters alone still leaves a `30%` regulatory accuracy gap.** Bursting from an `8 GB` local `3B` GPU (`40%`) to a **40× larger `120B` US frontier model** lifts Taiwan Administrative Law to **`70%`** (validating hybrid cloud burst!), yet a `30%` error rate is still unacceptable for regulated legal/gov/FSI workloads — proving *quantitatively* why enterprises need **local domain RAG (Lab A3) and targeted fine-tuning**!

---

## 6. Bare-Metal Concurrency SLA Sweep (`C = 1 -> 24`) & Thermal Curve

Quality proved, we next stress-tested **capacity and thermal physics**. On multi-node production clusters, teams typically run cluster-side load generators like **Red Hat's `GuideLLM`** (one of EvalHub's 4 built-in providers) or **NVIDIA's `GenAI-Perf`** — here, to keep our `8 vCPU` SNO free of extra benchmark-pod overhead while ensuring **zero-dependency reproducibility** on standard RHEL 9 (`Python 3.9`), I wrote a lightweight stdlib streaming harness ([`bench-concurrency.py`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/bench-concurrency.py)) capturing those exact same Goodput metrics. It drives `1, 2, 4, 8, 16, and 24` concurrent streaming requests (`max_tokens=128`) straight through **`https://maas.apps.ai.lab.local/v1/chat/completions`** (Authorino + Limitador + Envoy + vLLM in the full hot path!) while polling live `nvidia-smi` after every wave.

**Quick legend before you read the chart and table:**
* **TTFT p95 (Time-To-First-Token):** How long the slowest 5% of users wait before the first word appears — **`<= 500 ms`** is the standard industry interactive chat SLA boundary before lag becomes noticeable.
* **ITL (Inter-Token Latency):** Gap between consecutive tokens once streaming starts (`<= 50 ms` = `>= 20 tok/s`, ~3× faster than human reading speed).
* **vLLM Continuous Batching:** Iteration-level scheduling that packs concurrent users together at every single token step (so one VRAM weight load serves all active streams at once — driving massive aggregate throughput without stalling on slower prompts).

![Bare-metal concurrency SLA sweep chart showing aggregate throughput scaling from 27.2 to 520.5 tokens per second and TTFT p95 crossing the 500ms SLA threshold between C=16 and C=24 on an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/07-concurrency-sla-knee-chart.png)

_Figure 3: Live `C = 1 -> 24` streaming concurrency sweep on `1× NVIDIA RTX A1000 (8 GB / 50W)` routed through `maas-default-gateway` — vLLM continuous batching scales aggregate throughput **`19.1×`** (`27.2 -> 520.5 tok/s`, `~10.4 tok/s/W`) with rock-steady VRAM (`7,475 MiB`), while **TTFT p95 pinpoints the exact `500 ms` interactive SLA knee at `C = 16`** (`417.0 ms`, `82°C`) before breaching at `C = 24` (`603.5 ms`, `84°C`)._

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

### The Secret Sauce: Why One `50W` GPU Scaled `19.1×` (`27.2 -> 520.5 tok/s`)
Wait — if our single-user (`C = 1`) streaming baseline runs at `27.2 tok/s`, how does the **exact same `8 GB` RTX A1000** suddenly pour out **`520.5 tok/s` aggregate** at `C = 24`? Two forces unlock that `19.1×` jump — and a third defines where you must stop:

1. **The GPU Roofline Physics (Per-User vs. Aggregate Throughput):**
   * At **`C = 1`**, generating a single output token forces the GPU to stream **all `~6.4 GB`** of `Llama-3.2-3B (FP16)` weights out of GDDR6 VRAM (`~192 GB/s ÷ 6.4 GB ≈ 30 tok/s` physical ceiling). Over **95% of the Ampere Tensor Cores sit completely idle** waiting on memory reads!
   * At **`C = 24`**, vLLM **Continuous Batching** reads those exact same `6.4 GB` of weights from VRAM **once** and multiplies them against **all 24 active streams in parallel** (converting memory-bound matrix-vector math into compute-rich matrix-matrix math). Individual speed barely dips (**`27.2 -> 22.1 tok/s/user`**, still ~3× human reading speed), while aggregate output skyrockets **`19.1×` to `520.5 tok/s` (`~10.4 tok/s/Watt`)**!
2. **The Exact 4 vLLM Tuning Knobs That Prevented OOM on `8 GB` ([`06-sr-a2-project-and-llama32.yaml`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/manifests/lab-a2/06-sr-a2-project-and-llama32.yaml)):**
   * **`--dtype=half` (FP16):** Holds weights at `~6.4 GB` on native Tensor Cores.
   * **`--enforce-eager`:** Skips CUDA Graph capture, handing **`~0.5–0.8 GB`** of precious VRAM straight back to the KV-cache pool.
   * **`--gpu-memory-utilization=0.88`:** Pre-allocates **`~7.48 GB`** (`7,475 MiB`) upfront for weights + PagedAttention blocks — which is why live VRAM moved only **`+4 MiB` (`7,471 -> 7,475 MiB`)** across `24×` concurrency with zero OOMs!
   * **`--max-model-len=2048` + `cpu: 50m / 4`:** Caps worst-case per-request KV cache (`224 MiB`), while short `~170`-token concurrent streams only occupy **`~19 MiB` each** under PagedAttention — letting 24 concurrent users share our `~1.0 GB` KV pool while `vLLM` bursts up to `4` host cores for tokenization and SSE streaming.
3. **Why `TTFT p95` — not `ITL` — Defines Your SLA Ceiling (and What Happens to Request #25):** Prefill queues first! Between `C = 16` (`417.0 ms`) and `C = 24` (`603.5 ms`), TTFT p95 crosses the `500 ms` interactive threshold while our compact MS-01 chassis climbs from `70°C` to `84°C`. Request #25 doesn't immediately crash vLLM — it sits in vLLM's waiting queue (`vllm:num_requests_waiting`) inflating TTFT until either `Limitador` sheds excess load at the edge with **`HTTP 429`** (triggering client **exponential backoff + jitter**) or `KEDA` scales out another GPU replica. **Verdict: `C = 16` (`372.2 tok/s`) is our safe production interactive cap per RTX A1000.**

> 💡 **Key Takeaway:** Never size an AI cluster from single-user (`C = 1`) tokens/sec — tune vLLM's KV-cache budget so continuous batching unlocks the GPU's true aggregate Roofline, sweep concurrency until **TTFT p95** hits your SLA knee, and enforce that ceiling via `Limitador`!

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
| **5. Sovereign Accuracy Beyond `70%`** | `120B` US model lifted `3B` (`40%`) to `70%` on Taiwan `TMMLU+` — still `30%` error on local statutes. | Add **Enterprise RAG** (vector retrieval over local statutes/SOPs) gated automatically by `EvalHub` + `MLflow` regression checks in CI/CD. | Automated **Data Flywheel**: distill/fine-tune (`LoRA` / `TAIDE`) domain-specific `8B–32B` models hosted sovereignly on-prem at `1/10th` the cost of `120B` cloud burst! |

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

### Next in the Series: Lab A3 — 3-Part Sovereign Enterprise RAG (`zh-TW`) Arc (Now LIVE!)
Our Taiwan `TMMLU+` run just handed us the ultimate cliffhanger: **even a 40× larger `120B` US model lifted local `3B` (`40%`) to `70%`, yet still missed `30%` of hyper-local Taiwan statutory law without grounded local knowledge.**

Continue straight into our **3-part Lab A3 Sovereign Enterprise RAG deep dive** on this exact same `$3K` bare-metal `8 GB` GPU:
- **[Post #04 (`Lab A3 · Part 1`: Platform, AWS Bedrock Reality Check, 5 Bare-Metal Scars, & KFP v2 Burst Sizing)](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k):** 100% Non-PRC `RHOAI 3.5.6` + `Milvus 2.5.27` architecture, `mariadb-dspa` `latin1` byte trace, and `1,800`-company FSC burst sizing math.
- **[Post #05 (`Lab A3 · Part 2`: Taming Real Taiwan PDFs — Docling TableFormer, 0-Byte CPA OCR, & NHIA Clause Superseding)](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402):** Zero pre-slicing across `293` untouched real pages with 5 real 250-DPI PDF red-box ground-truth crops and `bbox.l < 48%` live clause superseding.
- **[Post #06 (`Lab A3 · Part 3`: Data Engineering Beats Parameter Count — Milvus 2.5 ICU Hybrid RAG, 8 GB GPU Prefix Caching, & Closing Taiwan TMMLU+)](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4):** `40% -> 90%` Recall@3 (`0.850` MRR), `Naive 12/12 HTTP 400` vs. `Hero 83.3%`, **`4.80×` `vLLM` prefix caching**, Adaptive `TMMLU+` closure, and **`MLflow 3.14`** experiment proof!

*Full modular manifests (`00`–`11`), `TMMLU+` evaluation harness, and concurrency sweep scripts for Lab A2 are open-sourced on GitHub: **[`showroom-to-bare-metal/manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**.*
