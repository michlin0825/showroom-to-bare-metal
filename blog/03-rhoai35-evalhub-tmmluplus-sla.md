---
title: "Testing AI Readiness Gates on an 8 GB Testbed: EvalHub, Taiwan TMMLU+ (3B vs 120B), & Concurrency SLAs"
published: true
description: "Live EvalHub v1 and MLflow 3.14 on OpenShift AI 3.5.6: Two-CA TLS fixes, Taiwan TMMLU+ N=10 smoke probe (3B 40% vs 120B 70%), and a C = 1 to 24 MaaS concurrency SLA sweep (372.2 tok/s at C=16; 520.5 tok/s peak)."
tags: openshift, ai, kubernetes, llm
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/03-cover.png?v=2
---

A green health check and working token quotas prove an AI gateway is online, not that its models pass local compliance exams or hold chat latency under concurrent load. Before an Enterprise Architect or AI Risk Committee signs off on production traffic, both accuracy and concurrency need hard, reproducible numbers.

In this walkthrough, we wired **EvalHub v1** and **MLflow 3.14.0** into our governed **Red Hat OpenShift AI (RHOAI) 3.5.6** gateway on a constrained 8 GB bare-metal testbed. Our illustrative N = 10 Taiwan legal smoke probe surfaced a **30% error rate** even on a 40× larger 120B cloud model, and a single-run C = 1 to 24 sweep held **372.2 tok/s at C = 16** under our 500 ms p95 TTFT SLA (before peaking at **520.5 tok/s** at C = 24 and breaching SLA at 603.5 ms) to illustrate the concurrency SLA knee methodology that scales directly onto enterprise L40S, H100, and H200 fleets.

*(Part 03 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series — written to stand completely on its own.)*

---

## 1. Two Production Gates: Quality & Concurrency Physics

Default English demos and single-user speed tests create the exact same blind spot: they measure the happy path while hiding the two failure modes that stall enterprise AI rollouts. Production inference belongs on multi-GPU L40S, H100, H200, or B200 clusters rather than an 8 GB workstation card, yet the readiness sign-off discipline is identical at every scale.

On our constrained 8 GB testbed, we built and verified **two quantitative readiness gates** end-to-end before mapping the sizing math to multi-GPU clusters:

1. **Automated Quality Gate:** Run reproducible accuracy and hallucination benchmarks via EvalHub v1, record every run in embedded MLflow 3.14.0, and test beyond English with a live **Taiwan TMMLU+** *(Taiwan's Traditional Chinese exam benchmark)* Administrative Law showdown pitting our local 3B model against a 40× larger 120B US cloud model.
2. **Measured Capacity Gate:** Drive a 6-point concurrent streaming sweep (C = 1 through C = 24) straight through the governed Envoy and Kuadrant **Model-as-a-Service (MaaS)** path to pinpoint where **95th-percentile Time-to-First-Token (TTFT p95)** crosses a 500 ms interactive SLA — and translate that roofline method cleanly to 8-GPU and 16+-GPU fleets.

> **Bare-Metal Testbed at a Glance**
> - **Hardware & OS:** One ~$3K Minisforum MS-01 running Single-Node OpenShift (SNO) 4.20.43 inside Free ESXi 8 (8 vCPU cap, 52 GB RAM, 1× 8 GB / 50 W NVIDIA RTX A1000 via PCIe passthrough, zero cloud LoadBalancer) — chosen to exercise strict VRAM and capacity discipline rather than serve enterprise production traffic.
> - **Platform Stack:** RHOAI 3.5.6 (`eus-3.5`) with KServe, Gateway API, Kuadrant (Authorino + Limitador), EvalHub v1, MLflow 3.14.0, and a shared 5 Gi PostgreSQL 16 pod backed by OpenShift LVMS *(Logical Volume Manager Storage)*.
> - **Governed Endpoint:** Built in [Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i), `https://maas.apps.ai.lab.local/v1` fronts both our local vLLM-served **Llama-3.2-3B-Instruct** and a Gold-tier cloud-burst route to an external 120B NVIDIA NIM model.

> **Key Takeaway:** Production AI readiness depends on verifying **both** gates through the real governed gateway: automated **Quality** (EvalHub + MLflow + regional domain exams) and measured **Capacity** (TTFT p95 SLA knee + thermal stability).

Before submitting our first evaluation job, we needed a clear picture of how OpenShift AI separates test execution from permanent audit storage.

---

## 2. How EvalHub v1 and MLflow 3.14.0 Fit Together

Conceptually, enterprise LLM evaluation splits cleanly into two roles. One service acts as an **exam proctor** that fires standardized test suites against a live model endpoint, while a second acts as an **audit ledger** that permanently records every score, parameter, and model version so risk teams can compare releases over time.

In RHOAI 3.5.6, Red Hat graduated **EvalHub** to GA (`trustyai.opendatahub.io/v1`) and embedded **MLflow 3.14.0** directly inside the OpenShift AI Dashboard:

![EvalHub v1, Two-CA OpenShift TLS Trust, MaaS Gateway, and MLflow 3.14.0 Evaluation Architecture on Bare-Metal RHOAI 3.5.6](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/00-evalhub-mlflow-twoca-arch.png?v=2)

_Figure 1: End-to-end EvalHub v1 and MLflow 3.14.0 evaluation pipeline on bare-metal OpenShift AI 3.5.6 — tracing the OpenShift Two-CA TLS split (`service-ca.crt` vs. `cm/default-ingress-cert` packed into `Secret/model-auth`) across local 3B and external 120B targets._

**Job Trace (Left to Right):** REST POST (OAuth token + `X-Tenant` + `experiment.name`) -> **EvalHub API** (job state in PostgreSQL `evalhub` DB) -> Ephemeral `Job` pod in `sr-a2-evalhub-maas` (eval adapter + TLS `sidecar` reading `Secret/model-auth`) -> Governed **MaaS Gateway** (`maas.apps.ai.lab.local/v1`) -> Local vLLM or Cloud NIM -> **MLflow 3.14.0** (`/mlflow`) -> Per-project **Experiments** view.

| Component | Plain-English Role | Live RHOAI 3.5.6 Footprint |
| :--- | :--- | :--- |
| **EvalHub** *(GA v1)* | **The Exam Proctor.** Exposes a multi-tenant REST API (`X-Tenant: <namespace>`) that launches ephemeral Kubernetes `Job` pods running **232 built-in benchmarks** across `lm_evaluation_harness` (188 EleutherAI tasks), `lighteval` (28 Hugging Face tasks), `garak` red-teaming (9), and `guidellm` load tests (7). | `redhat-ods-applications` (PHASE Ready, 1 replica) |
| **MLflow 3.14.0** | **The Audit Ledger.** Captures every EvalHub job's parameters, dataset metadata, and scores — isolated per OpenShift project workspace inside **Develop & train -> Experiments**. | `redhat-ods-applications` (25m CPU, 10 Gi LVMS PVC for SQLite + artifacts) |
| **Shared PostgreSQL 16** | **Job State Store.** Replaces EvalHub's default in-memory SQLite store with a dedicated `evalhub` database alongside our existing `maas` schema so job history survives pod restarts. | `redhat-ods-applications` (25m CPU, 5 Gi LVMS PVC) |

Before running a single test, we queried `/api/v1/evaluations/providers` live to inspect what actually ships out of the box. Out of 188 built-in `lm_evaluation_harness` tasks, RHOAI includes `ArabicMMLU` and Simplified Chinese `cmmlu_*` — **but zero Traditional Chinese Taiwan TMMLU+ tasks**. Calling EvalHub directly through its native REST API with an `oc login` OAuth token also sidestepped RHEL 9's system Python 3.9 vs. EvalHub SDK Python 3.11+ dependency friction cleanly.

> **Key Takeaway:** Querying `/api/v1/evaluations/providers` before committing to an evaluation design let us catch the missing Taiwan task coverage and verify database persistence upfront, avoiding surprises once governance reviews begin.

With the architecture wired, we pointed EvalHub straight at our governed external MaaS Gateway URL rather than bypassing authentication to the internal vLLM Service — and immediately hit two silent bare-metal traps that cloud sandboxes hide.

---

## 3. Bare-Metal TLS & MLflow Wiring: Solving Two Silent Traps

Testing a model directly through its internal `*.svc.cluster.local` Service skips Envoy, Authorino, Limitador, and external TLS. To make our quality gate reflect production traffic honestly, we pointed EvalHub at the exact same `https://maas.apps.ai.lab.local/v1` endpoint applications call.

### Trap #1: The OpenShift Two-CA TLS Split (HTTP 502)

Submitting our first `arc_easy` baseline job failed almost immediately inside the `lm-eval` adapter container:

```text
RuntimeError: Model endpoint returned HTTP 502: Bad Gateway for url: http://localhost:8080/v1/completions
```

That `localhost:8080` message looks misleading until we inspect the pod's companion **`sidecar`** container logs. EvalHub routes outbound model calls through a local TLS-terminating proxy sidecar, which printed the exact root cause:

```text
Loaded CA certificate  label=EvalHub  path=/etc/pki/ca-trust/source/anchors/service-ca.crt
Loaded CA certificate  label=MLflow   path=/etc/pki/ca-trust/source/anchors/service-ca.crt
Model CA cert absent in secret mount, using system roots  path=/var/run/secrets/model/ca_cert
```

Every OpenShift cluster relies on **two distinct internal Certificate Authorities**. Internal `*.svc.cluster.local` services are signed by `service-ca.crt`, which the EvalHub sidecar trusts automatically. External `*.apps.<cluster-domain>` Routes (`maas.apps.ai.lab.local`), however, are signed by the **Ingress Operator CA (`cm/default-ingress-cert`)**. On cloud sandboxes using Let's Encrypt, system root bundles already trust that chain; on bare metal with OpenShift's self-signed Ingress CA, the TLS handshake fails with HTTP 502 until we pack `default-ingress-cert` alongside our Gold MaaS API key inside `Secret/model-auth` under the key `ca_cert`:

```bash
CM=cm/default-ingress-cert; MNS=openshift-config-managed
oc extract "$CM" -n "$MNS" --to=/tmp --confirm
NS=sr-a2-evalhub-maas; GOLD_KEY="<your-gold-maas-api-key>"
A="--from-literal=api-key=$GOLD_KEY"; B="--from-file=ca_cert=/tmp/ca-bundle.crt"
oc create secret generic model-auth -n "$NS" "$A" "$B"
unset GOLD_KEY A
```

### Trap #2: Two MLflow Wiring Knobs That Keep the Dashboard Blank

With TLS fixed, both `arc_easy` (80%, PASS in 33 seconds) and `truthfulqa_mc1` (40%) finished cleanly — yet MLflow's **Evaluation runs** tab remained completely blank. Two separate wiring details have to align for EvalHub scores to surface in embedded MLflow 3.14.0:

1. **Cluster-Side `/mlflow` Subpath (`04-evalhub.yaml`):** Because RHOAI serves embedded MLflow behind a `/mlflow` static prefix, `MLFLOW_TRACKING_URI` on the `EvalHub` CR must include that trailing subpath (`https://mlflow.redhat-ods-applications.svc.cluster.local:8443/mlflow`) rather than pointing at the bare service port.
2. **Job-Side `experiment.name` (`09-eval-baseline-job.json`):** Querying `/api/v1/evaluations/jobs` showed `"experiment": null` on our first run. Unlike the Python CLI, raw REST payloads only push metrics into MLflow when an explicit `experiment` block is included.

Notice one subtle schema quirk in the working job payload below: the `EvalHub` CR (`spec.providers`) registers providers with **hyphens** (`lm-evaluation-harness`), while the REST job API requires **underscores** (`lm_evaluation_harness`):

```json
{
  "name": "llama32-3b-baseline-maas",
  "experiment": { "name": "lab-a2-llama32-3b-evals" },
  "model": {
    "url": "https://maas.apps.ai.lab.local/v1",
    "name": "publishers/sr-a2-evalhub-maas/models/llama-32-3b-instruct",
    "auth": { "secret_ref": "model-auth" }
  },
  "benchmarks": [{
    "id": "arc_easy",
    "provider_id": "lm_evaluation_harness",
    "parameters": { "num_examples": 10, "tokenizer": "unsloth/Llama-3.2-3B-Instruct" }
  }]
}
```

With both traps resolved, we verified the live control plane, the `/mlflow` URI, and the `model-auth` Secret byte counts directly from the cluster:

![Live terminal verification showing EvalHub CR Ready True with all 4 providers active, MLFLOW_TRACKING_URI with /mlflow prefix, and Secret model-auth containing api-key and ca_cert](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/08-evalhub-job-and-twoca-cli.png?v=2)

_Figure 2: Live bare-metal verification — GA `EvalHub` CR reporting PHASE Ready with all four providers active (`lm-evaluation-harness`, `garak`, `guidellm`, `lighteval`), `MLFLOW_TRACKING_URI` preserving its `/mlflow` subpath, and `Secret/model-auth` carrying both `api-key` (67 B) and the external Ingress CA `ca_cert` (2,348 B) with zero secret echo._

Re-running our two baseline jobs with `experiment.name` populated immediately lit up MLflow 3.14.0 inside the OpenShift AI Dashboard — and exposed why English science scores alone can mislead an AI sign-off committee:

![Red Hat OpenShift AI 3.5.6 embedded MLflow 3.14.0 Evaluation runs screen showing lab-a2-llama32-3b-evals experiment with arc_easy at 0.8 accuracy and truthfulqa_mc1 at 0.4 accuracy](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/05-mlflow-experiments-tracking.png)

_Figure 3: Live Red Hat OpenShift AI 3.5.6 **Experiments -> `lab-a2-llama32-3b-evals` -> Evaluation runs** (embedded MLflow 3.14.0) — showing **`arc_easy`** *(English grade-school science)* on Llama-3.2-3B at **0.8 (80%)** immediately contrasted against **`truthfulqa_mc1`** *(adversarial misconception resistance)* at **0.4 (40%)**._

**Reading the MLflow ledger:**

- **Dashed (`-`) parent rows:** `llama32-3b-baseline-maas` and `llama32-3b-truthfulqa-maas` are normal EvalHub parent job containers rather than failed runs; individual benchmark metrics attach to their child rows directly underneath.
- **Visible `acc_stderr` (±0.133 and ±0.163):** These error bars reflect our deliberate `num_examples: 10` smoke-gate split — fast enough to validate the pipeline and surface failure patterns on one GPU, while production CI/CD release gates expand `num_examples` to full benchmark splits for tight statistical confidence.

> **Key Takeaway:** On bare-metal OpenShift, EvalHub jobs calling `*.apps.*` Routes need `cm/default-ingress-cert` inside `Secret/model-auth` (`ca_cert`), a trailing `/mlflow` prefix on `MLFLOW_TRACKING_URI`, and an explicit `experiment.name` in every REST payload.

If an 80% English science score already dropped by half on English misconceptions, what happens when the same model faces Traditional Chinese legal statutes in Taiwan?

---

## 4. Regional Reality Check: Taiwan TMMLU+ (3B vs. 120B) & Two Eval Traps

Regulated teams in Taiwan operating under **MODA** *(Ministry of Digital Affairs)* and **NSTC** *(National Science and Technology Council)* guidelines face a dual constraint: models must understand Traditional Chinese (zh-TW) statutory law while staying clear of **PRC-origin (People's Republic of China)** weights. Built by iKala and **NYCU** *(National Yang Ming Chiao Tung University)* across 66 local subjects from school tests to national bar exams, **TMMLU+** serves as Taiwan's primary zh-TW knowledge benchmark alongside MediaTek Research's TMLU and NSTC's TAIDE-Bench.

We chose TMMLU+ here strictly as an illustrative, publicly reproducible regional screening floor — not as a universal benchmark every enterprise should adopt. Clearing basic local statutory questions is only the minimum bar under regulatory guidance; real production readiness requires curating a private, use-case-specific golden-answer dataset from internal documents and edge cases so teams never mistake a passing public benchmark for production sign-off.

### Two Live Engineering Traps Before Getting an Honest Score

Before a single valid score printed, two real-world evaluation traps nearly derailed the comparison:

1. **Upstream Hugging Face `datasets >= 4.0` Supply-Chain Block:** Registering a custom TMMLU+ provider in EvalHub (`08-evalhub-tmmluplus-provider.json`) succeeded with HTTP 201 Created, yet executing the job inside RHOAI's official `lm-eval` container failed immediately with `Evaluation failed: Dataset scripts are no longer supported, but found tmmluplus.py`. Hugging Face `datasets >= 4.0` disabled arbitrary Python dataset loader scripts (`tmmluplus.py`) for supply-chain security — explaining why Red Hat omits `tmmluplus` from its 188 built-in tasks. To benchmark cleanly without loosening container security, we wrote a zero-dependency CSV evaluator (`eval-tmmluplus-csv.py`) that streams `administrative_law_test.csv` directly over HTTPS, routes both models through our governed MaaS Gateway, and wraps every call in **truncated exponential backoff with random jitter and `Retry-After` handling** so retries never hammer Limitador.
2. **Reasoning-Model Token Truncation (The False 40% Tie):** Our first test against the 120B cloud reasoning model used `max_tokens=750`. The model burned all 750 tokens inside `reasoning_content` and emitted `content: null` (`finish_reason: "length"`), producing a deceptive **40% vs. 40% tie**. To keep the showdown controlled and fair, we locked `temperature=0.0` and the exact same zh-TW prompt template for both models, using `max_tokens=16` for non-reasoning Local 3B and `max_tokens=2500` for reasoning Cloud 120B so internal chain-of-thought never clipped its final answer.

For our non-PRC frontier challenger, we routed our Gold-tier MaaS alias (`nvidia-llama-33-70b`) transparently to **NVIDIA NIM**'s *(NVIDIA Inference Microservices)* US/NVIDIA Mixture-of-Experts flagship — `nvidia/nemotron-3.5-super-vl-120b-a12b` (120B total / 12B active, **40× larger**) — across the same **illustrative 10-question smoke split (N = 10)**:

![Real live terminal capture showing Local 3B scoring 40 percent versus Cloud NVIDIA Nemotron 3.5 Super 120B scoring 70 percent on Taiwan TMMLU+ Traditional Chinese Administrative Law with two full 4-option question breakdowns](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/06-tmmluplus-zhtw-3b-vs-120b.png?v=3)

_Figure 4: Live `eval-tmmluplus-csv.py` illustrative N = 10 smoke probe on Taiwan **TMMLU+ (`administrative_law_test.csv`, zh-TW)** — **Cloud 120B** scores **7/10 (70%)** vs. **Local 3B** at **4/10 (40%)** (not statistically powered at N = 10), yet even 120B still misses 3/10 hyper-local statutory and municipal law questions (Q05, Q06, Q10)._

| Benchmark | Language / Focus | Model (via MaaS Gateway) | Live Score | Architectural Signal |
| :--- | :--- | :--- | :---: | :--- |
| `arc_easy` *(EvalHub)* | English Science | Local Llama-3.2-3B (RTX A1000) | **80%** (PASS) | Default Western benchmarks create false confidence. |
| `truthfulqa_mc1` *(EvalHub)* | English Hallucination | Local Llama-3.2-3B (RTX A1000) | **40%** | Accuracy drops by half under adversarial misconceptions. |
| TMMLU+ *(zh-TW CSV)* | Taiwan Admin Law | Local Llama-3.2-3B (RTX A1000) | **40%** (4/10) | Misses core ROC *(Republic of China)* legal hierarchy, civil-law sources, and agency structure. |
| TMMLU+ *(zh-TW CSV)* | Taiwan Admin Law | Cloud NVIDIA Nemotron 3.5 Super 120B | **70%** (7/10) | 40× larger model gains **+30 pts**, yet still leaves a **30%** local statutory gap. |

### Reading Inside Figure 4: What the Real Taiwan Law Questions Reveal

Looking past the raw percentages into the actual questions printed in **Figure 4** explains *why* neither small local models nor giant cloud models solve regulated compliance alone:

- **Where 40× parameter scale genuinely paid off (Sample #1 Q01 & Sample #2 Q07):** On **Q01** (ROC statutory hierarchy), the exam asks which legal rule is *false*. Local 3B wrongly flagged *"later law prevails over earlier law"*, whereas Cloud 120B correctly spotted *"statutes prevail over Presidential Emergency Decrees"* — a distinct Republic of China constitutional exception. On **Q07**, asked which item is *not* a formal source of administrative law, Local 3B eliminated local self-government ordinances while Cloud 120B nailed *individual-case court rulings*, reflecting Taiwan's civil-law tradition rather than US common-law precedent.
- **Where even a 120B frontier model hit a 30% wall (Q05, Q06, Q10):** Both models failed **Q05** (a Taiwan Supreme Administrative Court precedent on whether publishing an administrative regulation online without official Government Gazette publication invalidates it), **Q06** (specific civil-servant conduct rules under Taiwan's Administrative Procedure Act), and **Q10** (a municipal tort case under Taiwan's State Compensation Law involving a citizen's finger injured by an elevator door at New Taipei City's Xinzhuang District Office).

**Statistical Honesty Note (N = 10 Smoke Split):** At N = 10, a 4/10 vs. 7/10 gap is not statistically significant (Fisher's exact p ≈ 0.37, mirroring the ±0.13–0.16 stderr visible in Figure 3). We treat this smoke split strictly as a fast qualitative diagnostic surfacing concrete statutory failure modes, while production release gates run full splits alongside private golden-answer datasets for statistical power.

> **Key Takeaway:** Even on an illustrative N = 10 smoke probe (too small for statistical significance on the 4/10 vs. 7/10 delta alone), watching a 120B frontier model miss 3/10 concrete Taiwan statutory and municipal cases illustrates why grounded local RAG — evaluated on full production splits — is indispensable for regulated workflows.

Knowing where a model is accurate is only half the readiness gate. Before inviting concurrent users onto the gateway, we need to find the exact load where interactive chat latency breaks.

---

## 5. Bare-Metal Concurrency Physics (C = 1 -> 24) & Why One 50 W GPU Scaled 19.1×

One of the most expensive mistakes in AI capacity planning is sizing a cluster from single-user (C = 1) speed. A single stream barely exercises a modern GPU's compute cores, while high concurrency eventually hits an invisible latency wall that single-user benchmarks never see.

While multi-node production clusters often run cluster-side load generators like Red Hat's **GuideLLM** or NVIDIA's **GenAI-Perf**, we kept our 8 vCPU testbed clear of extra generator pods by running a zero-dependency Python streaming harness (`bench-concurrency.py`) from the workstation across **C = 1, 2, 4, 8, 16, and 24** concurrent users:

- **Full Governed Path:** Every streaming request traversed Envoy -> Authorino -> Limitador -> vLLM (`https://maas.apps.ai.lab.local/v1/chat/completions`), capturing real gateway overhead alongside GPU inference.
- **Controlled Short-Chat Workload:** Each wave fired C simultaneous streaming calls with a ~20-token prompt, `max_tokens=128`, `temperature=0.1`, and `--max-model-len=2048`. *(Long-context RAG prompts of 2K–4K+ input tokens saturate prefill compute sooner and hit their TTFT knee at lower concurrency.)*
- **Conservative Tail Bound:** Because each wave runs C simultaneous calls, the harness reports the wave's slowest stream (`ttfts[-1]`) as a conservative upper bound on TTFT p95.

Three metrics anchor the sweep below:
- **TTFT p95:** Wait time for the slowest 5% of users before the first token arrives (<= 500 ms is a common interactive chat SLA ceiling).
- **ITL *(Inter-Token Latency)*:** Gap between consecutive streaming tokens (<= 50 ms equals >= 20 tok/s, roughly 3× human reading speed).
- **vLLM Continuous Batching:** Iteration-level scheduling that bundles active users together on every decode step so one VRAM weight read serves all concurrent streams simultaneously.

![Bare-metal concurrency SLA sweep chart showing aggregate throughput scaling from 27.2 to 520.5 tokens per second and TTFT p95 crossing the 500ms SLA threshold between C=16 and C=24 on an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/07-concurrency-sla-knee-chart.png)

_Figure 5: Live C = 1 -> 24 streaming concurrency sweep on 1× NVIDIA RTX A1000 (8 GB / 50 W) through `maas-default-gateway` — aggregate throughput scales **19.1×** (27.2 -> 520.5 tok/s, ~10.4 tok/s/W) at rock-steady VRAM (7,475 MiB), while **TTFT p95 pins the 500 ms interactive SLA knee at C = 16** (417.0 ms, 82°C) before breaching at C = 24 (603.5 ms, 84°C)._

| Concurrency (C) | TTFT p50 | TTFT p95 | SLA Status (< 500 ms p95) | Aggregate (tok/s) | Scaling | Per-User (tok/s) | ITL (ms) | VRAM (MiB) | GPU Temp |
| :-: | :-: | :-: | :--- | :-: | :-: | :-: | :-: | :-: | :-: |
| C = 1 | 157.6 ms | 157.6 ms | Baseline | 27.2 | 1.0× | 27.2 | 35.8 | 7,471 | 70°C |
| C = 2 | 148.9 ms | 148.9 ms | Near-linear | 53.1 | 1.95× | 26.6 | 36.8 | 7,471 | 74°C |
| C = 4 | 241.8 ms | 242.1 ms | Clean headroom | 103.4 | 3.80× | 25.9 | 37.0 | 7,471 | 78°C |
| C = 8 | 222.4 ms | 269.5 ms | Sweet spot | 198.8 | 7.31× | 25.1 | 38.4 | 7,473 | 81°C |
| **C = 16** | 366.1 ms | **417.0 ms** | **Safe interactive SLA knee** | **372.2** | **13.7×** | 23.6 | 40.1 | 7,475 | 82°C |
| **C = 24** | 466.6 ms | **603.5 ms** | **SLA breached** *(batch OK)* | **520.5** | **19.1×** | 22.1 | 41.7 | 7,475 | 84°C |

### Decode vs. Prefill: Two Opposite GPU Roofline Regimes

Why did a 27.2 tok/s single-user card reach **520.5 tok/s** at C = 24 while VRAM moved by only +4 MiB? The answer lies in **GPU Roofline physics** *(whether compute cores or memory bandwidth sets the speed limit)*:

- **Decode is memory-bandwidth bound (why batching scales 19.1×):** At C = 1, generating each token streams all ~6.4 GB of FP16 weights out of GDDR6 (~192 GB/s ÷ 6.4 GB ≈ 30 tok/s), leaving over 95% of Ampere Tensor Cores idle waiting on memory. At C = 24, vLLM Continuous Batching reads those weights **once** and multiplies them across all 24 active streams simultaneously — individual user speed barely dips (27.2 -> 22.1 tok/s/user), while aggregate output jumps **19.1×** (~10.4 tok/s/Watt). Pre-allocating `--gpu-memory-utilization=0.88` with PagedAttention kept VRAM flat (7,471 -> 7,475 MiB) across 24× load.
- **Prefill is compute-bound (why TTFT p95 sets the ceiling):** Even though vLLM batched all 24 streams in parallel to reach 520.5 tok/s, simultaneous prompt prefill contention pushed TTFT p95 across our 500 ms interactive ceiling between C = 16 (417.0 ms) and C = 24 (603.5 ms). In production, three distinct layers protect that knee: upstream **Limitador** caps per-tenant token rates with HTTP 429 before runaway bursts overwhelm the cluster; once active KV-cache or scheduler slots fill and requests begin queuing in `vllm:num_requests_waiting`, **KEDA** *(Kubernetes Event-driven Autoscaling)* scales out another replica; and **llm-d** *(Kubernetes-native distributed LLM router)* steers new prompts away from hot pods.

> **Key Takeaway:** Sizing an AI cluster from single-user (C = 1) speed misses almost the entire GPU story — sweeping concurrency until TTFT p95 hits the SLA knee pinned an exact testbed ceiling (C = 16, 372.2 tok/s on this RTX A1000), illustrating the exact same capacity-planning method we apply per L40S, H100, or H200 node in production.

Those exact roofline curves and Kubernetes control-plane primitives do not stop at a single 8 GB card — they map directly onto multi-GPU enterprise clusters.

---

## 6. Enterprise Scaling Bridge: From 1× 8 GB Bare Metal to 8 & 16+ GPUs

Swapping a 50 W testbed card for enterprise H100 or H200 servers multiplies raw throughput and VRAM, but the architectural control plane stays identical. Every bottleneck we measured on one GPU corresponds to a specific OpenShift AI scaling pattern at 8-GPU and 16+-GPU enterprise scale:

| Production Scaling Need | Proven on 1× 8 GB Testbed | 8-GPU Single-Node Scale | 16+ GPU Multi-Node Scale |
| :--- | :--- | :--- | :--- |
| **1. Scale Concurrent Users (<= 14B)** | 1 replica hits C = 16 knee (372.2 tok/s). | **Data Parallel (DP = 8, TP = 1):** 8 independent vLLM replicas (~8× concurrency, zero NVLink overhead). | KEDA autoscaling on `vllm:num_requests_waiting` behind llm-d prefix-cache-aware routing. |
| **2. Fit Larger Models (70B–120B)** | Cloud burst via `ExternalModel` beyond 8 GB VRAM. | **Tensor Parallel (TP = 4 / TP = 8 over NVLink):** Shard 70B across 4× H100 (FP16) or 2× H100 (FP8). | **`LeaderWorkerSet` (LWS)** *(multi-node atomic GPU pod scheduler)*: TP = 8 intra-node × Pipeline Parallel (PP = 2) inter-node over InfiniBand or **RoCEv2** *(RDMA over Converged Ethernet)* for 405B+ models. |
| **3. Eliminate Prefill Interference** | At C = 24, prefill contention pushed TTFT p95 to 603.5 ms. | **Prefill/Decode (P/D) Disaggregation** *(separating prompt-ingestion GPUs from token-generation GPUs)* via llm-d. | Dedicated Prefill and Decode pools with **NIXL** *(NVIDIA's zero-copy GPU KV-transfer library)* over RDMA, keeping TTFT p95 < 300 ms. |
| **4. Multi-Tenant FinOps** | Limitador quotas + `TelemetryPolicy` *(Kuadrant's Prometheus FinOps CRD labeling `cost_center`)*. | Pair Limitador with **NVIDIA DCGM Exporter** for live tok/s/Watt and $/1M tokens chargeback. | Cluster-wide **Kueue** *(Kubernetes job-queueing controller)* quotas and preemption isolating interactive Gold inference from overnight batch evals. |
| **5. Sovereign Accuracy Beyond 70%** | 120B cloud model reached 70% on Taiwan TMMLU+ (30% gap remains). | **Enterprise RAG** over local statutes and SOPs gated by EvalHub + MLflow in CI/CD. | Automated **Data Flywheel**: distill or fine-tune (LoRA) sovereign 8B–32B models at a fraction of 120B cloud cost. |

> **Key Takeaway:** The same Kubernetes control-plane building blocks — KServe's `LLMInferenceService`, `Gateway`, Limitador, EvalHub, MLflow, and `LeaderWorkerSet` — carry straight from this 50 W lab testbed up to 16+-GPU enterprise clusters, where production deployments plug in enterprise GPUs, RDMA fabrics, and multi-node topology templates.

---

## What's Next & Join the Conversation

Our Taiwan TMMLU+ smoke probe left an unmistakable cliffhanger: even scaling parameters 40× from 3B to 120B still missed 3 of 10 local Taiwan statutory cases. That brings us directly to our **3-part Sovereign Enterprise RAG** arc — starting in **[Post #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)**, where we build a non-PRC-weight Milvus 2.5 and **KFP v2** *(Kubeflow Pipelines)* ingestion plane on our on-premises testbed and size how those same manifests scale out for seasonal regulatory filing bursts.

When your team benchmarks LLMs for production, which metric caught your biggest surprise — a regional accuracy drop or a concurrency TTFT cliff? We'd love to hear your field numbers in the comments.

**Series Navigation:** **[<- Previous: Post #02 — Hybrid MaaS Governance](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)** · *Part 03 (You are here)* · **[Next: Post #04 — Sovereign zh-TW RAG Platform ->](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Testing AI Readiness Gates on an 8 GB Testbed: EvalHub, Taiwan TMMLU+ (3B vs 120B), & Concurrency SLAs](https://michlin0825.github.io/showroom-to-bare-metal/track-a/03-evalhub-tmmluplus-sla/)
- **Reproducible Code & Manifests:** All modular YAML manifests (00–07), EvalHub JSON payloads (08–11), the TMMLU+ CSV evaluator, and the concurrency sweep script live in **[`manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**.
