---
title: "Proving AI Readiness on an 8 GB GPU: EvalHub, Taiwan TMMLU+ (3B vs 120B), & Bare-Metal Concurrency SLAs"
published: true
description: "Live EvalHub v1 + MLflow 3.14, Taiwan TMMLU+ zh-TW (Local 3B 40% vs Cloud 120B 70%), Two-CA 502 & HF 4.0 fixes, plus C=1..24 MaaS concurrency SLA sweep (520.5 tok/s, 19.1x) and 1->16 GPU scaling."
tags: openshift, ai, llm, benchmarks
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/03-cover.png
---

Governance without measurement is flying blind. Before an Enterprise Architect or AI Risk Committee green-lights production traffic, two tough questions always land on the table: *does the model actually hold up on local-language compliance exams?*, and *how many concurrent users can one GPU sustain before chat latency breaks?*

In this walkthrough, we wired **EvalHub v1** and **MLflow 3.14.0** into our governed bare-metal **Red Hat OpenShift AI (RHOAI) 3.5.6** gateway. Along the way, we exposed a hidden **30% Taiwan legal error rate** even on a 40× larger 120B cloud model — and pushed a single 50 W RTX A1000 to **520.5 tok/s** (19.1×) to pinpoint its exact interactive SLA ceiling.

*(Part 03 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series — written to stand completely on its own.)*

---

## 1. Two Production Gates: Quality & Concurrency Physics

A green health check and working token limits tell us a platform is online, not that it is ready for regulated users. To earn production sign-off on bare metal, we needed to prove **two quantitative readiness gates** end-to-end on our single 8 GB GPU node:

1. **Automated Quality Gate:** Run reproducible accuracy and hallucination benchmarks via EvalHub v1, log every result into embedded MLflow 3.14.0, and extend beyond English benchmarks with a live **Taiwan TMMLU+ (zh-TW Administrative Law)** showdown comparing our local 3B model (on the 8 GB GPU) against a 40× larger 120B US cloud model.
2. **Measured Capacity Gate:** Drive a 6-point concurrent streaming sweep (C = 1 through C = 24) straight through the governed Envoy/Kuadrant MaaS path to pinpoint where **95th-percentile Time-to-First-Token (TTFT p95)** crosses a 500 ms interactive SLA — and translate those numbers cleanly to 8-GPU and 16+-GPU enterprise clusters.

> **Bare-Metal Testbed & Gateway Context:** Everything here runs on one ~$3K bare-metal **Minisforum MS-01** running Single Node OpenShift (SNO) 4.20.43 inside Free ESXi 8 (8 vCPU cap, 52 GB RAM, 1× 8 GB / 50 W NVIDIA RTX A1000 via PCIe passthrough, no cloud LoadBalancer) with **RHOAI 3.5.6**. Building on [Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i), a single **Model-as-a-Service (MaaS)** Gateway API endpoint (`https://maas.apps.ai.lab.local/v1`) — backed by Envoy, Kuadrant's Authorino (API-key auth) and Limitador (per-tier token quotas), and a shared 5 Gi PostgreSQL pod — fronts both our local vLLM-served **Llama-3.2-3B-Instruct** model and a Gold-tier cloud-burst route to an external 120B cloud model.

Running our very first automated quality gate in RHOAI 3.5.6 immediately surfaced why default English benchmarks create false confidence:

![Red Hat OpenShift AI 3.5.6 embedded MLflow 3.14.0 Evaluation runs screen showing lab-a2-llama32-3b-evals experiment with arc_easy at 0.8 accuracy and truthfulqa_mc1 at 0.4 accuracy](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/05-mlflow-experiments-tracking.png)

_Figure 1: Live Red Hat OpenShift AI 3.5.6 **Experiments -> `lab-a2-llama32-3b-evals` -> Evaluation runs** (embedded MLflow 3.14.0) — showing **`arc_easy`** *(grade-school English science multiple choice)* on Llama-3.2-3B at **0.8 (80%)** immediately contrasted against **`truthfulqa_mc1`** *(adversarial misconception and hallucination resistance)* at **0.4 (40%)**._

> 💡 **Key Takeaway:** Production AI readiness benefits from verifying **both** gates together: automated **Quality** (EvalHub + MLflow + regional domain benchmarks) and measured **Capacity** (TTFT p95 SLA knee + thermals) through the real governed gateway.

---

## 2. How EvalHub v1 and MLflow 3.14.0 Fit Together

Conceptually, automated LLM evaluation separates two jobs: an **exam proctor** that runs standardized tests against a model endpoint, and an **audit ledger** that permanently stores every score, prompt count, and model version so compliance teams can trace regressions over time.

In RHOAI 3.5.6, Red Hat graduated **EvalHub** to GA (`trustyai.opendatahub.io/v1`) and embedded **MLflow 3.14.0** directly inside the Dashboard:

| Component | Plain-English Role | Live RHOAI 3.5.6 Footprint |
| :--- | :--- | :--- |
| **EvalHub** *(GA v1)* | **The Exam Proctor.** Exposes a multi-tenant REST API (`X-Tenant: <namespace>`) that launches ephemeral Kubernetes `Job` pods running **232 built-in benchmarks** across `lm_evaluation_harness` (188 EleutherAI tasks), `lighteval` (28 Hugging Face tasks), `garak` red-teaming (9), and `guidellm` load/SLA tests (7). | `redhat-ods-applications` (`PHASE = Ready`) |
| | | |
| **MLflow 3.14.0** | **The Audit Ledger.** Automatically captures every EvalHub job's parameters, dataset metadata, and scores — isolated per OpenShift project workspace inside **Develop & train -> Experiments**. | `redhat-ods-applications` (25m CPU, 10 Gi local NVMe PVC via OpenShift LVMS) |
| | | |
| **Shared PostgreSQL 16** | **Metadata Store.** Reuses our existing 5 Gi LVMS PostgreSQL pod via a dedicated `evalhub` database. | `redhat-ods-applications` (25m CPU) |

Querying `/api/v1/evaluations/providers` live before running anything revealed a crucial regional gap: out of 188 built-in `lm_evaluation_harness` tasks, RHOAI ships `ArabicMMLU` and Simplified Chinese `cmmlu_*`, **but zero Traditional Chinese Taiwan TMMLU+ tasks**. Calling EvalHub directly via its native REST API with an OAuth token (`oc login`) also bypassed RHEL 9's default Python 3.9 vs. EvalHub SDK Python 3.11+ friction cleanly.

---

## 3. Bare-Metal TLS & MLflow Wiring: The OpenShift Two-CA Trap

Submitting our first `arc_easy` baseline job against `https://maas.apps.ai.lab.local/v1` hit an immediate failure inside the `lm-eval` adapter pod:

```text
RuntimeError: Model endpoint returned HTTP 502: Bad Gateway for url: http://localhost:8080/v1/completions
```

Inspecting the pod's **`sidecar`** container logs explained why a local loopback proxy returned 502:

```text
Loaded CA certificate  label=EvalHub  path=/etc/pki/ca-trust/source/anchors/service-ca.crt
Loaded CA certificate  label=MLflow   path=/etc/pki/ca-trust/source/anchors/service-ca.crt
Model CA cert absent in secret mount, using system roots  path=/var/run/secrets/model/ca_cert
```

Every OpenShift cluster uses **two distinct internal Certificate Authorities (CAs)**. Internal `*.svc.cluster.local` services are signed by **`service-ca.crt`**, which EvalHub trusts automatically. External `*.apps.<cluster-domain>` Routes (`maas.apps.ai.lab.local`), however, are signed by the **Ingress Operator CA (`cm/default-ingress-cert`)**. On cloud sandboxes with Let's Encrypt, system roots trust it automatically; on bare metal with OpenShift's self-signed Ingress CA, the TLS handshake fails until we pack `default-ingress-cert` alongside our Gold MaaS API key inside `Secret/model-auth` under the key **`ca_cert`**:

```bash
set -a; source ~/homelab/ai/maas-keys.env; set +a
CM=cm/default-ingress-cert; MNS=openshift-config-managed
oc extract "$CM" -n "$MNS" --to=/tmp --confirm
NS=sr-a2-evalhub-maas; G="$GOLD_KEY"
A="--from-literal=api-key=$G"; B="--from-file=ca_cert=/tmp/ca-bundle.crt"
oc create secret generic model-auth -n "$NS" "$A" "$B"
unset G A
```

With TLS fixed, both `arc_easy` (80%, PASS in 33 seconds) and `truthfulqa_mc1` (40%) completed — yet the MLflow UI still looked empty. Querying `/api/v1/evaluations/jobs` showed `"experiment": null`: unlike the Python CLI, raw REST payloads only populate MLflow's Evaluation runs tab when `"experiment": {"name": "lab-a2-llama32-3b-evals"}` is explicitly included. Adding that `experiment` field logged every metric cleanly into MLflow (shown in **Figure 1**).

*(To keep single-GPU lab runs fast and stay within cloud API rate budgets, we ran 10-question smoke gates via `num_examples: 10` to validate the pipeline and surface concrete failure modes; in production CI/CD, we would expand `num_examples` to full benchmark splits for statistically tight release gates.)*

> 💡 **Key Takeaway:** On bare-metal OpenShift, pods calling `*.apps.*` Routes over HTTPS require `cm/default-ingress-cert` rather than `service-ca.crt` — packing `ca_cert` into `Secret/model-auth` resolved EvalHub's TLS trust cleanly.

---

## 4. Regional Reality Check: Taiwan TMMLU+ (3B vs. 120B) & Two Evaluation Traps

Scoring 80% on English science questions tells us very little about how a model behaves on Traditional Chinese (zh-TW) law in Taiwan. Built by iKala and NYCU *(National Yang Ming Chiao Tung University)* across 66 local subjects from school to bar exams, **TMMLU+** serves as the primary zh-TW knowledge benchmark alongside MediaTek Research's TMLU and NSTC's *(National Science and Technology Council)* TAIDE-Bench.

Registering a custom TMMLU+ provider in EvalHub returned HTTP 201 Created, yet running it inside RHOAI's official `lm-eval` container hit an upstream supply-chain change:

```text
Evaluation failed: Dataset scripts are no longer supported, but found tmmluplus.py
```

Hugging Face `datasets >= 4.0` disabled arbitrary Python dataset loader scripts (`tmmluplus.py`) for security, explaining why Red Hat omits `tmmluplus` from its 188 built-in tasks. To benchmark cleanly anyway, we built a lightweight zero-dependency CSV evaluator (`eval-tmmluplus-csv.py`) that streams `administrative_law_test.csv` directly over HTTPS, routes both models through our governed MaaS Gateway, and wraps every call in **truncated exponential backoff with random jitter and `Retry-After` handling** so retries never trigger thundering herds against Limitador.

One more subtle trap surfaced mid-test: **reasoning-model token truncation**. When we first tested a reasoning model with `max_tokens=750`, it spent all 750 tokens inside `reasoning_content` and emitted `content: null` (`finish_reason: "length"`), creating a false 40% vs. 40% tie! Raising the cap to `max_tokens=2500` fixed the distortion immediately.

Regulated Taiwan sectors under MODA *(Ministry of Digital Affairs)* and NSTC guidelines often restrict People's Republic of China (PRC-origin) model weights. To stay compliant, we pitted our local Llama-3.2-3B against a 100% US/NVIDIA non-PRC Mixture-of-Experts flagship on **NVIDIA NIM** *(NVIDIA Inference Microservices)* — `nvidia/nemotron-3.5-super-vl-120b-a12b` (120B total / 12B active, **40× larger**) — across the same 10-question smoke-gate split (N = 10).

![Real live terminal capture showing Local 3B scoring 40 percent versus Cloud NVIDIA Nemotron 3.5 Super 120B scoring 70 percent on Taiwan TMMLU+ Traditional Chinese Administrative Law with two full 4-option question breakdowns](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/06-tmmluplus-zhtw-3b-vs-120b.png?v=2)

_Figure 2: Live `eval-tmmluplus-csv.py` run on Taiwan **TMMLU+ (`administrative_law_test.csv`, zh-TW)** — **Cloud 120B** lifts accuracy **+30 pts (40% -> 70%)** over **Local 3B**, yet still misses 3/10 (30%) hyper-local Taiwan statutory and municipal law questions (Q05, Q06, Q10)._

| Benchmark | Language / Focus | Model (via MaaS Gateway) | Live Score | Architectural Signal |
| :--- | :--- | :--- | :---: | :--- |
| **`arc_easy`** (EvalHub) | English Science | Local Llama-3.2-3B (RTX A1000) | **80%** (PASS) | Default Western benchmarks can create false confidence. |
| | | | | |
| **`truthfulqa_mc1`** (EvalHub) | English Hallucination | Local Llama-3.2-3B (RTX A1000) | **40%** | Accuracy drops by half under adversarial misconceptions. |
| | | | | |
| **TMMLU+** (zh-TW CSV) | Taiwan Admin Law | Local Llama-3.2-3B (RTX A1000) | **40%** (4/10) | Misses core Taiwan legal hierarchy (Q01), sources (Q07), & agency law (Q09). |
| | | | | |
| **TMMLU+** (zh-TW CSV) | Taiwan Admin Law | Cloud NVIDIA Nemotron 3.5 Super 120B | **70%** (7/10) | **40× larger model** gains **+30 pts**, yet still leaves a **30%** local statutory gap (Q05, Q06, Q10). |

> 💡 **Key Takeaway:** Scaling parameters 40× (3B -> 120B) delivered a genuine +30-point jump — validating hybrid cloud burst — yet a 30% error rate remains unacceptable for regulated workflows, proving quantitatively why local domain RAG is indispensable.

---

## 5. Bare-Metal Concurrency Physics (C = 1 -> 24) & Why One 50 W GPU Scaled 19.1×

With quality measured, we tested capacity and thermal limits. While multi-node clusters often deploy cluster-side load tools like Red Hat's **GuideLLM** or NVIDIA's **GenAI-Perf**, we used a zero-dependency Python streaming harness (`bench-concurrency.py`) to keep our 8 vCPU node free of extra load-generator pods while exercising the full governed path (Envoy -> Authorino -> Limitador -> vLLM) across 1, 2, 4, 8, 16, and 24 concurrent users. Each wave fires C simultaneous streaming calls with a short chat prompt (~20 input tokens, `max_tokens=128`, `--max-model-len=2048`) and reports the worst-case wave tail as a conservative p95 upper bound — note that long-context RAG prompts (2K–4K+ input tokens) hit the prefill TTFT knee at lower concurrency.

Three metrics anchor the chart below:
- **TTFT p95 (Time-to-First-Token):** Wait time for the slowest 5% of users before the first word appears (<= 500 ms is a common interactive chat SLA target).
- **ITL (Inter-Token Latency):** Gap between consecutive streaming tokens (<= 50 ms equals >= 20 tok/s, roughly 3× human reading speed).
- **vLLM Continuous Batching:** Iteration-level scheduling that bundles active users together on every token step so one VRAM weight read serves all concurrent streams simultaneously.

![Bare-metal concurrency SLA sweep chart showing aggregate throughput scaling from 27.2 to 520.5 tokens per second and TTFT p95 crossing the 500ms SLA threshold between C=16 and C=24 on an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/07-concurrency-sla-knee-chart.png)

_Figure 3: Live C = 1 -> 24 streaming concurrency sweep on 1× NVIDIA RTX A1000 (8 GB / 50 W) through `maas-default-gateway` — aggregate throughput scales **19.1×** (27.2 -> 520.5 tok/s, ~10.4 tok/s/W) at rock-steady VRAM (7,475 MiB), while **TTFT p95 pins the 500 ms interactive SLA knee at C = 16** (417.0 ms, 82°C) before breaching at C = 24 (603.5 ms, 84°C)._

| Concurrency (C) | TTFT p50 | TTFT p95 | ITL (ms) | Per-User (tok/s) | Aggregate (tok/s) | Scaling | VRAM (MiB) | GPU Temp | SLA Status (<500 ms p95) |
| :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :--- |
| **C = 1** | 157.6 ms | 157.6 ms | 35.8 ms | 27.2 | **27.2** | 1.0× | 7,471 | 70°C | ✅ Baseline |
| | | | | | | | | | |
| **C = 2** | 148.9 ms | 148.9 ms | 36.8 ms | 26.6 | **53.1** | 1.95× | 7,471 | 74°C | ✅ Near-linear |
| | | | | | | | | | |
| **C = 4** | 241.8 ms | 242.1 ms | 37.0 ms | 25.9 | **103.4** | 3.80× | 7,471 | 78°C | ✅ Clean headroom |
| | | | | | | | | | |
| **C = 8** | 222.4 ms | 269.5 ms | 38.4 ms | 25.1 | **198.8** | 7.31× | 7,473 | 81°C | ✅ Sweet spot |
| | | | | | | | | | |
| **C = 16** | 366.1 ms | **417.0 ms** | 40.1 ms | 23.6 | **372.2** | **13.7×** | 7,475 | 82°C | 🟢 **Safe Interactive SLA Knee** |
| | | | | | | | | | |
| **C = 24** | 466.6 ms | **603.5 ms** | 41.7 ms | 22.1 | **520.5** | **19.1×** | 7,475 | 84°C | 🔴 **Interactive SLA Breached** *(Batch OK)* |

How did a 27.2 tok/s single-user card reach **520.5 tok/s** at C = 24? That comes down to **GPU Roofline physics** *(whether compute cores or memory bandwidth is the bottleneck)*. At C = 1, generating each token streams all ~6.4 GB of FP16 weights out of GDDR6 (~192 GB/s ÷ 6.4 GB ≈ 30 tok/s), leaving over 95% of Ampere Tensor Cores idle waiting on memory. At C = 24, vLLM **Continuous Batching** reads those weights **once** and multiplies them across all 24 active streams simultaneously — individual speed barely dips (27.2 -> 22.1 tok/s/user), while aggregate output jumps **19.1×** (~10.4 tok/s/Watt).

Meanwhile, pre-allocating `--gpu-memory-utilization=0.88` with **PagedAttention** *(vLLM's virtual-memory KV-cache manager)* kept VRAM within +4 MiB (7,471 -> 7,475 MiB) across 24× load. What finally sets the ceiling is **prefill queuing (TTFT p95)**, which crossed 500 ms between C = 16 (417.0 ms) and C = 24 (603.5 ms). Beyond C = 16, extra requests queue in `vllm:num_requests_waiting` until Limitador sheds excess load (HTTP 429) or KEDA *(Kubernetes Event-driven Autoscaling)* scales out another replica.

> 💡 **Key Takeaway:** Sizing an AI cluster from single-user (C = 1) speed misses almost the entire GPU story — sweeping concurrency until TTFT p95 reaches the SLA knee gave us an exact, defensible capacity cap (C = 16, 372.2 tok/s) per RTX A1000.

---

## 6. Enterprise Scaling Bridge: From 1× 8 GB Bare Metal to 8 & 16+ GPUs

Every finding from a single 50 W card maps directly onto multi-GPU enterprise OpenShift AI topologies:

| Production Scaling Need | Proven on 1× 8 GB GPU | 8-GPU Single-Node Scale | 16+ GPU Multi-Node Scale |
| :--- | :--- | :--- | :--- |
| **1. Scale Concurrent Users (<=14B)** | 1 replica hits C = 16 knee (372 tok/s). | **Data Parallel (DP=8, TP=1):** 8 independent vLLM replicas (~8× concurrency, zero NVLink overhead). | KEDA autoscaling on `vllm:num_requests_waiting` behind **`llm-d`** *(Kubernetes-native distributed LLM router)* prefix-cache-aware routing. |
| | | | |
| **2. Fit Larger Models (70B–120B)** | Burst via `ExternalModel` *(external cloud-model CRD)* beyond 8 GB VRAM. | **Tensor Parallel (TP=4 / TP=8 over NVLink):** Shard 70B across 4× H100 (FP16) or 2× H100 (FP8). | **`LeaderWorkerSet` (LWS)** — scheduling multi-node GPU pods as one atomic unit: TP=8 intra-node × Pipeline Parallel (PP=2) inter-node (InfiniBand / RoCEv2) for 405B+ models. |
| | | | |
| **3. Eliminate Prefill Interference** | At C = 24, prefill queuing pushed TTFT p95 to 603.5 ms. | **Prefill/Decode (P/D) Disaggregation** *(separating prompt-ingestion GPUs from token-generation GPUs)* via `llm-d`. | Dedicated Prefill and Decode pools with NIXL *(NVIDIA's zero-copy GPU KV-transfer library)* over RDMA, keeping TTFT p95 < 300 ms. |
| | | | |
| **4. Multi-Tenant FinOps** | Limitador quotas + `TelemetryPolicy` *(Kuadrant's Prometheus FinOps CRD labeling `cost_center`)*. | Pair Limitador with **NVIDIA DCGM Exporter** for real tok/s/Watt and $/1M tokens chargeback. | Cluster-wide **Kueue** quotas & preemption isolating interactive Gold inference from overnight batch evals. |
| | | | |
| **5. Sovereign Accuracy Beyond 70%** | 120B cloud model reached 70% on Taiwan TMMLU+ (30% gap remains). | **Enterprise RAG** over local statutes/SOPs gated by EvalHub + MLflow in CI/CD. | Automated **Data Flywheel**: distill/fine-tune (LoRA) sovereign 8B–32B models at a fraction of 120B cloud cost. |

> 💡 **Key Takeaway:** The exact same Kubernetes building blocks — KServe's `LLMInferenceService`, `Gateway`, Limitador, EvalHub, MLflow, and `LeaderWorkerSet` — carry straight from a 50 W desk-side node up to a 16-GPU cluster; only the topology template changes.

---

## What's Next & Join the Conversation

Our Taiwan TMMLU+ evaluation left us with an unmistakable cliffhanger: even scaling parameters 40× (3B -> 120B) still left a **30% accuracy gap** on local Taiwan statutory law. That brings us directly to our **3-part Sovereign Enterprise RAG** arc — starting in **[Post #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)**, where we build a 100% non-PRC Milvus 2.5 + KFP v2 *(Kubeflow Pipelines)* ingestion plane on this exact $3K bare-metal node.

When your team benchmarks LLMs for production, which metric caught your biggest surprise — a regional accuracy gap or a concurrency TTFT cliff? We'd love to hear your field numbers in the comments.

**Series Navigation:** **[<- Previous: Post #02 — Hybrid MaaS Governance](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)** · *Part 03 (You are here)* · **[Next: Post #04 — Sovereign zh-TW RAG Platform ->](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)**

### Reproducible Code & Manifests
All modular YAML manifests (00–07), EvalHub JSON payloads (08–11), the TMMLU+ CSV evaluator, and the concurrency sweep script live in **[`manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**.
