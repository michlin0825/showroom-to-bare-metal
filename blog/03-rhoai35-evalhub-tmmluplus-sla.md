---
title: "Where AI Readiness Gates Fail on OpenShift AI 3.5"
published: true
description: "Live OpenShift AI 3.5.7 EvalHub silent null-verdict bug, Two-CA TLS fix, 411-question Taiwan law eval (3B FP16/INT8 vs 120B thinking), 30.15s Gold 20K quota wall, steady-state vs start-up burst concurrency (C=12..24), and 15-min soak."
tags: openshift, ai, kubernetes, llm
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/03-cover.png?v=6
---

A green health check proves an AI gateway is online, not that models pass compliance exams or hold latency under load. Most proofs of concept stop at ten English questions and a five-second burst.

We ran five readiness gates through our Red Hat OpenShift AI (RHOAI) 3.5.7 gateway on an 8 GB ESXi testbed and hit four hard surprises. An EvalHub catalog mismatch dropped verdicts to **null**, and our Gold key blacked out in **30.15 s**. A 120B cloud model cleared our Taiwan law exam at **63.0%** while local 3B and thinking mode failed, and launch bursts broke our **500 ms** Time-to-First-Token p95 cap even as steady-state traffic held through 24 concurrent streams, C = 24.

*(Part 03 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series — written to stand completely on its own.)*

---

## 1. Five Readiness Gates & Headline Results

Hardware and quotas vary across servers, yet readiness sign-off stays identical at every scale. Figure 1 maps EvalHub, the two CAs, the MaaS gateway from [Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i), and MLflow:

![EvalHub v1, Two-CA OpenShift TLS Trust, 411-question TMMLU+ Quality Gate, and MLflow 3.14 wired into MaaS on RHOAI 3.5.7](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/00-evalhub-mlflow-twoca-arch.png?v=7)

*Figure 1: End-to-end EvalHub v1, MLflow 3.14.0, and governed MaaS readiness architecture on OpenShift AI 3.5.7, highlighting the Two-CA TLS trust seam.*

Running five live readiness gates exposed four surprises while one sustained soak held flat:

| Gate | What Happened | Why It Matters |
| :--- | :--- | :--- |
| **EvalHub Gate** | `arc_easy` missed 0.65 at 0.633; `leaderboard_mmlu_pro` returned `test: null`; `guidellm` hit 27.23 tok/s | Silently skipping a benchmark on a catalog mismatch is a release hazard. |
| **Taiwan Law, 411 Qs** | 3B failed at 30.7% FP16 and 29.4% INT8; 120B cleared 60% with thinking off at 63.0% but fell to 38.9% with thinking on under strict scoring | Clearing 60% still left 37% wrong. A 3B model near 25% random guessing has too little headroom to sign off INT8. |
| **Gold 20K Quota Wall** | C = 16 on unmodified Gold hit HTTP 429 at 30.15 s, shedding 91.9% over 5 min | Combined token quotas cut off traffic long before the GPU saturates. |
| **Steady vs. Burst Load** | Bursts hit 600–1,112 ms; steady state held 243–413 ms through 24 concurrent streams, C = 24, at 481 tok/s and 77% KV-cache fill | Short 200-req sweeps mistake launch waves for server limits; report both. |
| **15-Min Thermal Soak** | 2,222/2,222 OK at C = 12, quota lifted, ~30K tok/min; SM clock dropped 23–25% at 90°C while decode held 270.6–281.7 tok/s | Thermal clock drop left decode flat, matching memory-bandwidth limits. |

Full splits, 4-minute sweeps with live pod CPU, and multi-minute soaks overturned our initial assumptions.

> **Testbed & Support Continuity**
>
> - Hardware & OS: Minisforum MS-01 on ESXi 8 passing 1× RTX A1000 8 GB / 50 W GPU to Single-Node OpenShift (SNO) 4.20.43 with 8 vCPU, 52 GB RAM, and `platform: none` — below Red Hat's 32 CPU / 128 GiB floor.
> - Platform & Alias: Same Post #02 Model-as-a-Service (MaaS) node running pinned `rhods-operator` 3.5.7 with manual OLM upgrades, a CVE-2026-13717 Gateway namespace-selector lock, and verified-TLS PostgreSQL 16. Inherited route alias `nvidia-llama-33-70b` points to 120B Nemotron on NVIDIA NIM, NVIDIA Inference Microservices.

We verified each RHOAI 3.5 component's support tier upfront:

| Component | RHOAI 3.5 Tier | Lab vs. Production |
| :--- | :--- | :--- |
| **EvalHub v1 API** (`trustyai.opendatahub.io/v1`) | GA; `pass_criteria` & eval UI are Tech Preview | TLS PG16; prod uses HA PostgreSQL. |
| **MLflow 3.14.0** (`mlflowoperator`) | Managed since 3.4 | 10 Gi SQLite PVC; prod uses PG + S3/ODF. |
| **Core MaaS & Gateway API** | GA | Single Envoy/Authorino; prod uses infra nodes + HPA. |
| **External Models, Workload Variant Autoscaler / WVA, & Prefill/Decode Disaggregation** | Tech Preview | Confirm GA tiers before regulated rollout. |

First, let's separate how EvalHub, MaaS, and MLflow share the path.

---

## 2. EvalHub v1, MLflow 3.14, & Choosing the Right Harness

One clean mental model separates all three components by role:

```text
Engineer / CI ──▶ EvalHub v1 (Orchestrator / Exam Proctor)
                    ├── 1. Sends test questions ──▶ MaaS Gateway (3B / 120B)
                    └── 2. Writes final scores  ──▶ MLflow 3.14 (Passive Audit Ledger)
```

Live traffic calls MaaS directly. EvalHub runs strictly offline in CI, launching ephemeral Job pods that test MaaS and log scores to MLflow. Querying `/api/v1/evaluations/providers` on RHOAI 3.5.7 returns four built-in providers:

| EvalHub Provider | Sign-Off Question | Core Metrics |
| :--- | :--- | :--- |
| **lm_evaluation_harness** (180 tasks) | Accurate enough to promote? | `acc`, `acc_norm`, `exact_match` |
| **lighteval** (28 tasks) | Matches HF leaderboard suites? | `acc`, `acc_norm`, `f1` |
| **garak** (9 suites) | Can jailbreaks bypass safety? | `attack_success_rate`, lower is better |
| **guidellm** (7 profiles) | Holds latency under load? | `output_tokens_per_second`, `mean_ttft_ms`, `mean_itl_ms` |

Here we run `lm_evaluation_harness` and `guidellm` live; `garak` links to Post #07. Querying `lm_evaluation_harness` exposed two catches: RHOAI 3.5.7 ships ArabicMMLU and Simplified Chinese `cmmlu_*` but zero Traditional Chinese Taiwan TMMLU+ tasks, and defaults `pass_criteria.threshold` to 0.25 — random guessing on four choices.

> **Key Takeaway:** Querying EvalHub's provider catalog maps each harness to its sign-off role, spots missing regional datasets early, and catches the 0.25 random-guess default.

Routing EvalHub through `https://maas.apps.ai.lab.local/v1` exposed three on-premises traps.

---

## 3. OpenShift Two-CA TLS Split & Three EvalHub Gate Traps

Cloud workshops using public Let's Encrypt ingress trust `*.apps.*` Routes automatically. On-premises OpenShift signs internal services and external Routes with two separate CAs, and EvalHub's sidecar loads only one.

### Live Battle Scar #1: The OpenShift Two-CA TLS Split (HTTP 502)

Symptom: Submitting `arc_easy` failed inside lm-eval with a misleading proxy error:

```text
RuntimeError: Model endpoint returned HTTP 502: Bad Gateway
  for url: http://localhost:8080/v1/completions
```

Cause: EvalHub routes lm-eval over plain HTTP to a local auth/TLS proxy sidecar on `localhost:8080`, which opens outbound HTTPS to MaaS. Checking that sidecar container exposed the TLS break:

```text
Loaded CA certificate  label=EvalHub  path=/etc/pki/ca-trust/source/anchors/service-ca.crt
Loaded CA certificate  label=MLflow   path=/etc/pki/ca-trust/source/anchors/service-ca.crt
Model CA cert absent in secret mount, using system roots  path=/var/run/secrets/model/ca_cert
```

Internal `*.svc.cluster.local` endpoints such as `mlflow` and `postgres` use OpenShift Service CA via `service-ca.crt`, which EvalHub auto-trusts. External `*.apps.*` Routes use the Ingress Operator CA from `cm/default-ingress-cert` or corporate PKI. Without key `ca_cert` in `Secret/model-auth`, verification fails against system roots and surfaces as HTTP 502.

Fix: Extract `cm/default-ingress-cert` and pack it with our Gold MaaS key under `ca_cert`:

```bash
CM=cm/default-ingress-cert; MNS=openshift-config-managed
oc extract "$CM" -n "$MNS" --to=/tmp --confirm
NS=sr-a2-evalhub-maas; GOLD_KEY="<your-gold-maas-api-key>"
A="--from-literal=api-key=$GOLD_KEY"; B="--from-file=ca_cert=/tmp/ca-bundle.crt"
oc create secret generic model-auth -n "$NS" "$A" "$B"
unset GOLD_KEY A
```

### Live Battle Scar #2: Two MLflow Wiring Knobs That Leave Experiments Blank

Symptom: EvalHub jobs succeeded after the TLS fix, yet RHOAI's Evaluation runs ledger stayed empty.

Cause: Embedded MLflow serves behind `/mlflow`, so `MLFLOW_TRACKING_URI` on the `EvalHub` CR requires `/mlflow`: `https://mlflow.redhat-ods-applications.svc.cluster.local:8443/mlflow`. Raw REST payloads also default to `"experiment": null` without an explicit `experiment.name` block.

Fix: Set both `experiment.name` and a 0.65 `pass_criteria` threshold in `09-eval-baseline-job.json`. Use underscores in `lm_evaluation_harness` for REST payloads; the CR's hyphenated name is rejected as unknown:

```json
{
  "name": "llama32-3b-quality-gate",
  "experiment": { "name": "lab-a2-llama32-3b-evals" },
  "pass_criteria": { "threshold": 0.65 },
  "model": {
    "url": "https://maas.apps.ai.lab.local/v1",
    "name": "publishers/sr-a2-evalhub-maas/models/llama-32-3b-instruct",
    "auth": { "secret_ref": "model-auth" }
  },
  "benchmarks": [
    { "id": "arc_easy", "provider_id": "lm_evaluation_harness",
      "parameters": { "num_examples": 30, "tokenizer": "unsloth/Llama-3.2-3B-Instruct" } },
    { "id": "leaderboard_mmlu_pro", "provider_id": "lm_evaluation_harness",
      "parameters": { "num_examples": 20, "num_fewshot": 0, "tokenizer": "unsloth/Llama-3.2-3B-Instruct" } }
  ]
}
```

### Live Battle Scar #3: Silent Null-Test Catalog Mismatches & EvalHub HTTP 429

Submitting `09-eval-baseline-job.json`, `11-eval-truthfulqa-job.json` at n = 50, and `12-eval-guidellm-job.json` — a GuideLLM concurrent profile at `rate: 4` parallel streams for 20 s — exposed two traps MLflow alone hides:

![Live terminal verification of EvalHub v1 Ready state, Two-CA model-auth Secret, PostgreSQL 16 verify-full TLS, blocking pass False gate, mmlu_pro null test bug, truthfulqa HTTP 429, and guidellm pass True](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/08-evalhub-job-and-twoca-cli.png?v=4)

*Figure 2: Live `eval-tmmluplus-csv.py --verify-evalhub` confirming EvalHub Ready, `Secret/model-auth` with 2,348-byte `ca_cert`, PostgreSQL 16 TLS across `evalhub` and `maas`, and all three job verdicts.*

Inspect the three job outcomes in Figure 2:

1. **Blocking gate works on `llama32-3b-quality-gate`:** On `arc_easy` at n = 30, Llama-3.2-3B scored `acc` = 0.667, while `acc_norm` — byte-length-normalized accuracy — scored 0.633 with ±0.089 stderr. Red Hat's 0.25 default marked pass = True; our 0.65 `pass_criteria` flipped the gate to pass = False.
2. **Silent catalog key-mismatch bug:** On `leaderboard_mmlu_pro` at n = 20, 0-shot, Llama-3.2-3B scored 35.0%, yet EvalHub queried key `acc_norm`, missed `lm_eval`'s `acc: 0.350` output, and emitted pass/fail verdict `test: null`. The same mismatch hits `truthfulqa_mc1`, where RHOAI expects `mc1_acc` while `lm_eval` 0.4.8 emits `acc`. CI checking only `state == completed` silently skips both benchmarks.
3. **EvalHub vs. MaaS quota collision:** Running `truthfulqa_mc1` at n = 50 sends one few-shot prompt per answer choice — hundreds of calls exceeding 20,000 tok/min — and failed with HTTP 429 because `lm_eval` did not wait out Limitador's 60-second window. Native `guidellm` job `llama32-3b-guidellm-c4` finished inside quota at 27.23 tok/s per stream, 36.1 ms mean Inter-Token Latency, and 149.5 ms TTFT, logging pass = True to MLflow.

> **Key Takeaway:** On-premises EvalHub needs `default-ingress-cert` under `ca_cert`, `/mlflow` in the URI, an explicit `experiment.name`, dedicated CI quota headroom, and fail-closed checks for `test: null`.

Next, we ran our full-split regional legal evaluation.

---

## 4. 411-Question Taiwan Law Evaluation: INT8 & Reasoning Cost

Regulated AI in Taiwan follows the Financial Supervisory Commission (FSC) Financial AI Guidelines from June 2024 and the Artificial Intelligence Basic Act effective January 2026. Separately, many Taiwanese enterprises enforce internal supply-chain policies preferring non-PRC model weights.

Built by iKala and National Yang Ming Chiao Tung University (NYCU) across 66 subjects, TMMLU+ provides a reproducible zh-TW screening floor without replacing private golden sets. Registering custom EvalHub provider `08-evalhub-tmmluplus-provider.json` at threshold 0.60 returned HTTP 201, yet execution failed with `Dataset scripts are no longer supported, but found tmmluplus.py` because Hugging Face `datasets >= 4.0` blocks legacy Python scripts.

Rather than downgrading datasets or enabling untrusted scripts in EvalHub's image, `eval-tmmluplus-csv.py` streams all 411 official `administrative_law_test.csv` rows through MaaS at temperature = 0.0 across four matched arms:

- **Local 3B FP16:** `06-sr-a2-project-and-llama32.yaml`, max_tokens = 16
- **Local 3B W8A8-INT8:** `06b-llama32-int8-eval.yaml`, pinned Red Hat quantized model digest from Post #01, max_tokens = 16
- **Cloud 120B, thinking Off:** `enable_thinking: false`, max_tokens = 16
- **Cloud 120B, thinking On:** `enable_thinking: true`, max_tokens = 2500, 12 workers

Nemotron 3.5 Super meets the non-PRC policy as a general-purpose model not fine-tuned on Taiwan law. We temporarily lifted Gold's 20K tok/min cap for all 411 calls, restored `07-external-nim-and-maas-tiers.yaml`, and logged `lab_a2_tmmluplus_411.json` into embedded MLflow 3.14.0 via EvalHub's workspace-scoped ServiceAccount with zero RBAC edits:

![RHOAI 3.5.7 embedded MLflow 3.14.0 Evaluation runs table showing all four 411-row TMMLU+ runs with accuracy, 95% CI bounds, avg completion tokens, and median latency](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/05-mlflow-experiments-tracking.png?v=2)

*Figure 3: Live RHOAI 3.5.7 MLflow 3.14.0 experiment `lab-a2-llama32-3b-evals` showing all four 411-row runs beside EvalHub jobs; 120B thinking displays 58.4% fallback versus 38.9% strict.*

Comparing all four matched N = 411 arms side by side highlights three clear conclusions:

| Model Arm (N = 411, temp = 0.0) | Accuracy (95% CI) | Avg Out Tok / p50 Lat | Paired Comparison |
| :--- | ---: | ---: | :--- |
| Local 3B FP16 | 30.7% (126/411, 26.4–35.3%) | 2.0 / 149 ms | Baseline |
| Local 3B W8A8-INT8 | 29.4% (121/411, 25.2–34.0%) | 2.0 / 116 ms | 1.22 pts lower; 95% CI -3.8 to +1.3, p = 0.4583 |
| **Cloud 120B, thinking=False** | **63.0% (259/411, 58.2–67.5%)** | **2.0 / 284 ms** | **+32.36 pts vs FP16, p < 0.0001** |
| Cloud 120B, thinking=True, cap 2,500 | 58.4% fallback / 38.9% strict | 1,843.9 / 33,629 ms | 208/411 truncated at max_tokens |

Three lessons stand out from the full split:

1. **Ten-question probes inflate accuracy:** Expanding from 10 rows at 40.0% and 70.0% to 411 dropped both arms 7–9.3 points, leaving 3B near random guessing and 120B at 37.0% wrong, 152 missed — motivating grounded retrieval in Posts #04–#06.
2. **INT8 showed no detected drop, but this exam cannot clear it:** W8A8-INT8 ran 22% faster at 116 vs. 149 ms with no significant drop: 1.22 points lower, p = 0.4583, across 17 FP16-only and 12 INT8-only wins. Yet INT8 changed answers on 57 of 411 questions: 29 right-or-wrong flips above, plus 28 wrong-to-other-wrong flips including one unretried HTTP 429 on question 1 also missed by FP16. Near 25% guessing, clearing INT8 requires a domain benchmark with real FP16 headroom.
3. **Reasoning cut-offs & strict parsing:** Thinking burned 757,836 output tokens — 922× Off's 822 — and ran 118× slower at 33,629 vs. 284 ms, truncating 208 of 411 answers at `max_tokens = 2500`. Fallback regex scraped a letter from cut-offs to reach 58.4% in MLflow, whereas strict scoring marks cut-offs wrong and drops accuracy to **38.9%**, 160 of 411. On the 203 finished rows, thinking scored 78.8% versus thinking-Off's 72.9% on those exact 203 questions — a subset biased toward simpler items.

Next, we tested concurrency and caught a classic load-test start-up trap.

---

## 5. Concurrency Reality Check: Steady State vs. Start-Up Bursts

Short sweeps hide two traps: repeated prompts let vLLM Automatic Prefix Caching skip prefill work, and launching all C workers together lets the opening wave alone dominate p95.

Our first 200-request sweep in `bench-concurrency.py` — unique ~91-token prompts, `max_tokens = 128`, verified TLS, and `--enforce-eager` to skip CUDA Graphs and save VRAM — looked like a C = 12 knee in `lab_a2_concurrency_v2.json`. Then the math exposed it: 5% of 200 is 10 requests, so **the launch wave filled the p95** from C = 12 upward. Meanwhile, vLLM's `vllm:request_queue_time_seconds` mean stayed 0.0 ms across all 200 calls because requests entered the running batch without piling up in vLLM's waiting queue, masking gateway serialization and batched-prefill burst latency.

### Four-Minute Sustained Sweeps + Live Pod CPU (C = 12..24)

With Gold's quota lifted, we ran four 4-minute runs at C = 12, 16, 20, and 24 — 3,339/3,339 HTTP 200, 90 s cool-downs — sampling `oc adm top pods -A` every 20 s in `lab_a2_steady_c12..24.json` and `lab_a2_steady_cpu.log`. Splitting Minute 1 Burst from Minutes 2–4 Steady State flipped the verdict:

![FP16 sustained 4-minute concurrency chart comparing red dashed start-up burst p95 600 to 1112 ms above 500 ms SLA against green solid steady-state p95 259 to 397 ms below 500 ms through 24 users with throughput and Peak KV below each tick](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/07-concurrency-sla-knee-chart.png?v=10)

*Figure 4: FP16 4-minute sustained concurrency comparing Minute 1 burst p95 against Minutes 2–4 steady-state p95 and steady throughput.*

Here are the steady-state, burst, Peak KV, and live pod CPU readings:

| FP16 Level (4 Min/Level) | Burst p95 (Min 1) | Steady p95 (Min 2–4) | Steady tok/s · Peak KV · Peak CPU |
| :--- | ---: | ---: | :--- |
| C = 12 (610 OK) | 622.3 ms | 243–284 ms (259.5 avg) | 281.8 tok/s · 38% · 1.70 cores |
| C = 16 (771 OK) | 599.9 ms | 262–291 ms (274.9 avg) | 354.8 tok/s · 49% · 1.87 cores |
| C = 20 (909 OK) | 800.4 ms | 388–413 ms (397.4 avg) | 418.9 tok/s · 72% · 2.07 cores |
| **C = 24 (1,049 OK)** | **1,112.3 ms** | **320–334 ms (324.4 avg)** | **481.1 tok/s · 77% · 2.15 cores** |

Three findings stand out from those readings:

- **Steady state held under 500 ms through C = 24:** Once variable completions staggered arrivals in Minutes 2–4, this 8 GB GPU delivered 481.1 decode tok/s — about 52,400 combined prompt-plus-completion tok/min, 17.8× single-user decode — at 320–334 ms TTFT p95. C = 20 ran slower than C = 24 at 388–413 ms; single runs per level cannot explain that gap.
- **Synchronized bursts breached 500 ms everywhere:** When 12–24 users hit Send simultaneously, TTFT p95 jumps to 600–1,112 ms, so report both metrics.
- **Live pod CPU ruled out gateway saturation — Peak KV is the rising wall:** At C = 24, 20 s `oc adm top pods` samples peaked at 2.15 of 8 vCPUs: `llama-32-3b` 1,102m, `authorino` 866m, `maas-default-gateway` 136m, `router-default` 42m, and `limitador` 4m. Coarse polling cannot rule out a first-second launch spike. Instead, FP16's Peak KV climbed to 77% of 4,208 KV token slots — right where W8A8-INT8's 43% smaller weights free VRAM for 24,176 more token slots.

Next, we tested multi-minute quota exhaustion and thermal stability.

---

## 6. Sustained Stress: The 30-Second Quota Wall & 15-Minute Soak

Two multi-minute runs tested sustained load: five minutes at C = 16 on unmodified 20K Gold in `lab_a2_quota_collision.json`, and fifteen minutes at C = 12 with Gold lifted to 500K in `lab_a2_thermal_soak.json`.

### Shared-Key Quota Wall at 30.15 Seconds

Limitador bills prompt plus completion combined at ~203–204 tok/req. At C = 16, traffic drained Gold's 20,000 tok/min cap in 30.15 s — admitting 106 HTTP 200s totaling 21,575 tokens, overshooting 20K as in-flight completions finished billing, before rejecting 1,324 calls in Minute 1. Over five minutes, **6,390 of 6,951 calls, 91.9%, hit HTTP 429** with 561 OK and zero 5xx. Because C = 12 burns ~30,000 combined tok/min and C = 24 burns ~52,400, size shared keys above target load or issue per-user tokens, as shown in Figure 5:

![Five-minute unmodified Gold 20,000 tok/min quota wall chart at 16 users showing HTTP 429 starting at 30.15 seconds and shedding 6,390 of 6,951 requests across Minutes 1 through 5](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/09a-quota-collision-chart.png?v=2)

*Figure 5: Five-minute unmodified Gold 20,000 tok/min quota wall at C = 16, hitting HTTP 429 at 30.15 s and shedding 91.9% of calls.*

### 15-Minute Thermal Soak at C = 12 (Quota Lifted)

After a 90 s cool-down, we ran 15 minutes at C = 12 sampling `nvidia-smi` every 10 s: 2,222/2,222 HTTP 200, zero errors, and VRAM flat at 7,475 MiB.

- **Thermal clock drop:** GPU temperature jumped from 67°C at 1,507 MHz under 0x04 SW Power Cap to 90°C in 42 s, peaking at 91°C, tripping 0x20 SW Thermal Slowdown and cutting SM clocks 23–25% to 1,131–1,164 MHz; `power.draw` reports `[N/A]` on ESXi.
- **Steady latency:** After Minute 1's 530.2 ms launch wave at t = 4.17 s, Minutes 2–15 held 242–299 ms TTFT p95 — 265.1 ms overall — with steady KV at 23.3–42.0%, mean 34.4%.
- **Flat decode:** Throughput held 270.6–281.7 decode tok/s — about 30,000 combined tok/min — despite the SM drop, consistent with GDDR6 memory-bandwidth-bound decode; memory clock was not logged.

Figure 6 plots SM clocks above per-minute decode across all fifteen minutes:

![Stacked 15-minute thermal soak chart at 12 users showing GPU SM clock dropping 23 to 25 percent from 1,507 MHz to 1,135 MHz after hitting 90C while decode throughput stays flat between 270.6 and 281.7 tok/s](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/09b-thermal-soak-chart.png?v=3)

*Figure 6: Fifteen-minute C = 12 soak with quota lifted showing SM clocks down 23–25% at 90°C while decode holds 270.6–281.7 tok/s.*

### Where Excess Requests Queue Above Capacity

Queuing excess bursts inside one vLLM pod traps callers behind slow prompts while siblings sit idle. Multi-replica OpenShift AI clusters push overload control outward: Kuadrant/Limitador sheds over-quota calls with HTTP 429, llm-d Endpoint Picker balances brief bursts across replicas via live queue metrics, and Workload Variant Autoscaler or KEDA scales pods while clients cap retries.

> **Key Takeaway:** Gold's 20K shared key blacked out in 30.15 s long before the GPU saturated, while our 15-minute 90°C soak held 2,222/2,222 requests flat despite a 23–25% SM clock drop.

---

## 7. Scaling Bridge & Pre-Go-Live Checklist

Every single-node checkpoint maps directly onto multi-GPU OpenShift AI 3.5 clusters:

| Scaling Need | Observed on 1× 8 GB Testbed | Multi-GPU Enterprise Pattern |
| :--- | :--- | :--- |
| **Concurrent Users (<= 14B)** | Steady held to C = 24 at 481 tok/s, 77% KV, 2.15 cores; bursts > 500 ms. | Data Parallel DP = 8 behind llm-d Endpoint Picker + WVA/KEDA Tech Preview + Envoy/Authorino HPA. |
| **Larger Models (70B–405B)** | Hybrid routing via `ExternalModel` Tech Preview to 120B on NIM. | Tensor Parallel TP = 4/8 NVLink or `LeaderWorkerSet` over RDMA. |
| **Long-Context Prefill** | Short chat of ~91 in / ~112 out hit 77% KV at C = 24; long prompts fill faster. | Prefill/Decode Disaggregation via llm-d plus NIXL GPU-to-GPU KV transfer, Tech Preview. |
| **FinOps & Batch** | 20K key hit 429 at 30.15 s while C=12–24 burned ~30K–52K/m; `truthfulqa-50` hit 429. | Per-user tokens + dedicated CI quotas + Kueue preemption + DCGM chargeback. |
| **Day-2 Lifecycle & Quality** | RHOAI 3.5.6 to 3.5.7 operator patch, INT8 near-guess caveat, 120B misses 37% law. | GitOps via Tekton or GitHub Actions + Argo CD with fail-closed EvalHub gates + RAG. |

> **Production Guardrails Beyond This Benchmark**
>
> - MLflow storage & auth: SQLite PVC is lab-only; production uses HA PostgreSQL + S3/ODF with OIDC workspace RBAC.
> - CI/CD boundary: We proved fail-closed EvalHub REST checks directly on 8 vCPU; prod wires them into Tekton or Argo CD.
> - Short-chat scope: Steady C = 24 applies to ~91-token prompts and max 128 output under `--enforce-eager`; re-sweep 2K–8K RAG lengths.

### Pre-Go-Live Readiness Checklist

1. **Two-CA trust:** Pack `cm/default-ingress-cert` under `ca_cert` in `Secret/model-auth` for verified MaaS TLS.
2. **Fail-closed EvalHub gates:** Override the 0.25 default via `pass_criteria` and fail CI on any `test: null`.
3. **Domain headroom & strict reasoning:** Clear INT8 where FP16 has headroom, and score truncated reasoning outputs wrong.
4. **Burst vs. steady sweeps:** Report burst and steady p95 separately across multi-minute sweeps with pod CPU and KV fill.
5. **Aligned quotas & soaks:** Size shared keys on combined tok/min above target load, then run a 15-minute soak.

---

## What's Next & Join the Conversation

Even a 120B cloud model left **37.0%** of Taiwan's 411 administrative law questions wrong, and reasoning burned **922×** more tokens while dropping strict accuracy. That launches our 3-part Sovereign Enterprise RAG arc in **[Post #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)**, where we build a UBI 9 Docling, Milvus 2.5, and Kubeflow Pipelines (KFP v2) ingestion plane and test private filings when retrieval succeeds versus when search misses.

Which pre-launch AI readiness trap hit your team first — a silent null verdict in CI, a shared-key quota blackout, or a start-up burst skewing concurrency? Let's compare field notes in the comments.

**Series Navigation:** **[<- Previous: Post #02 — Where Token Limits Break: Governing Hybrid AI on OpenShift AI 3.5](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)** · *Part 03 (You are here)* · **[Next: Post #04 — Six Silent Bugs That Corrupt Your RAG Index ->](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Where AI Readiness Gates Fail on OpenShift AI 3.5](https://michlin0825.github.io/showroom-to-bare-metal/track-a/03-evalhub-tmmluplus-sla/)
- **Reproducible Code & Manifests:** All YAML manifests, EvalHub JSON jobs, Python harnesses, live pod CPU trace (`lab_a2_steady_cpu.log`), and raw JSON telemetry (`lab_a2_evalhub_gate.json`, `lab_a2_tmmluplus_411.json`, `lab_a2_concurrency_v2.json`, `lab_a2_steady_c12..24.json`, `lab_a2_quota_collision.json`, `lab_a2_thermal_soak.json`) live in **[`manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**.
