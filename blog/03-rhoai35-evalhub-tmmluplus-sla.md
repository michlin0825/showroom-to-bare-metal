---
title: "Where AI Readiness Gates Break on OpenShift AI 3.5: EvalHub TLS, 411-Question Taiwan Law, & Uncached Concurrency"
published: true
description: "Live OpenShift AI 3.5.7 EvalHub Two-CA TLS fix, silent test-null catalog bug, 411-question Taiwan TMMLU+ (FP16 vs INT8 vs 120B thinking), Gold 20K quota wall at 30.15s, C=12 uncached knee, and 15-min thermal soak."
tags: openshift, ai, kubernetes, llm
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/03-cover.png?v=3
---

A green health check and working token limits prove an AI gateway is online, not that its models pass local compliance exams or hold latency under load. Most proofs of concept stop at ten English questions and a five-second burst.

In this walkthrough, we stress-tested EvalHub v1, MLflow 3.14.0, and our **Red Hat OpenShift AI (RHOAI) 3.5.7** gateway on an 8 GB ESXi SNO testbed. Fixing OpenShift's Two-CA TLS split got EvalHub through our gateway — then four gates broke: a catalog key mismatch dropped verdicts to null, W8A8-INT8 held accuracy across **411** Taiwan law questions (p = 0.4583) while 120B reasoning burned **922×** more output tokens, our 20,000 tok/min Gold key blacked out at **30.15 s**, and uncached prompts pinned our 500 ms knee at **C = 12** (267.8 tok/s), holding **2,222 / 2,222** requests over a 15-minute 90°C soak.

*(Part 03 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series — written to stand completely on its own.)*

---

## 1. Four Production Checkpoints & Headline Results

Every server ships different silicon, CPU ratios, and gateway quotas, yet the readiness sign-off discipline stays identical at every scale. We tested four end-to-end checkpoints straight through `https://maas.apps.ai.lab.local/v1` — the external endpoint built in [Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i):

![EvalHub v1, Two-CA OpenShift TLS Trust, 4 x 411 TMMLU+ Quality Gate, MLflow 3.14, and Uncached Capacity Physics on RHOAI 3.5.7](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/00-evalhub-mlflow-twoca-arch.png?v=4)

*Figure 1: End-to-end EvalHub v1, MLflow 3.14.0, and governed MaaS readiness architecture on OpenShift AI 3.5.7, highlighting the OpenShift Two-CA TLS trust seam.*

Here is the complete scorecard from all four live checkpoints before we unpack each failure mode and fix:

| Checkpoint | Target / Setup | Live Measured Result | Engineering Verdict |
| :--- | :--- | :--- | :--- |
| **EvalHub Gate** (n=30/20) | `arc_easy` + `leaderboard_mmlu_pro` | 0.633 < 0.65 (pass=False) · mmlu_pro test=None | Blocking gate works; catalog key bug skips test |
| **Native guidellm** (C=4) | EvalHub `concurrent` job | 27.23 tok/s per-stream · 149.5 ms TTFT (pass=True) | Built-in load provider logs cleanly to MLflow |
| **Taiwan TMMLU+** (4×411) | FP16 vs INT8 vs 120B Off/On | 30.7% vs 29.4% (p=0.46) vs 63.0% / 58.4% | INT8 passes gate; 120B still leaves 37% gap |
| **Gold 20K Quota Wall** (5m) | C=16 on real Gold key | First 429 at 30.15 s · 561 OK / 6,390 429 | Prompt+completion quota cuts off before GPU |
| **Uncached Knee** (n=200) | C=1..24, unique prompts | FP16 safe knee **C=12** (267.8 tok/s, 439–461 ms) | vLLM queue 0.0 ms; 8-vCPU gateway sets ceiling |
| **15-Min Soak** (C=12) | 904.5 s continuous FP16 | 2,222/2,222 OK · 90°C · 270.6–281.7 tok/s | 24–25% SM drop leaves GDDR6 decode flat |

Replacing ten-question probes and five-second cached bursts with full splits (N = 411), 200-request uncached sweeps, and multi-minute runs overturned our earlier assumptions on accuracy, concurrency, and quota headroom.

> **Testbed & Support Continuity**
>
> - Hardware & OS: Minisforum MS-01 on ESXi 8 passing 1× NVIDIA RTX A1000 (8 GB / 50 W) to Single-Node OpenShift (SNO) 4.20.43 (8 vCPU, 52 GB RAM, `platform: none`) — lab-only sizing below Red Hat's 32 CPU / 128 GiB floor.
> - Platform & Alias: Same Post #02 Model-as-a-Service (MaaS) node (`rhods-operator.3.5.7`, `Manual`, CVE-2026-13717 Selector, PG16 `hostssl` + `verify-full` across `maas` and `evalhub`). Alias `nvidia-llama-33-70b` targets `nvidia/nemotron-3.5-super-vl-120b-a12b` on NVIDIA NIM *(NVIDIA Inference Microservices)*.

We also checked each RHOAI 3.5 component's official support tier upfront:

| Component | RHOAI 3.5 Tier | Lab vs. Production |
| :--- | :--- | :--- |
| **EvalHub v1** (`trustyai.opendatahub.io/v1`) | GA | TLS PG16; prod uses HA PostgreSQL. |
| **MLflow 3.14.0** (Embedded) | GA | 10 Gi SQLite PVC; prod uses PG + S3/ODF. |
| **Core MaaS & Gateway API** | GA | Single Envoy/Authorino; prod uses infra nodes + HPA. |
| **External Models (NIM)** | Tech Preview | Hybrid `ExternalModel`; confirm GA before prod. |

With tiers verified, our first step is how EvalHub, MaaS, and MLflow fit together.

---

## 2. EvalHub v1, MLflow 3.14, & Choosing the Right Harness

One clean mental model separates all three components by role:

```text
Engineer / CI ──▶ EvalHub v1 (Orchestrator / Exam Proctor)
                    ├── 1. Sends test questions ──▶ MaaS Gateway (3B / 120B)
                    └── 2. Writes final scores  ──▶ MLflow 3.14 (Passive Audit Ledger)
```

Live traffic hits MaaS directly and never touches EvalHub. EvalHub runs strictly on the offline/CI path, launching ephemeral Kubernetes Job pods that call MaaS and write scores to MLflow. Querying `/api/v1/evaluations/providers` on RHOAI 3.5.7 returns four built-in providers:

| EvalHub Provider | Sign-Off Question | Core Metrics |
| :--- | :--- | :--- |
| **lm_evaluation_harness** (180 tasks) | Accurate enough to promote? | `acc`, `acc_norm`, `exact_match` |
| **lighteval** (28 tasks) | Matches HF leaderboard suites? | `acc`, `acc_norm`, `f1` |
| **garak** (9 suites) | Can jailbreaks bypass safety? | `attack_success_rate` (lower is better) |
| **guidellm** (7 profiles) | Holds latency under load? | `output_tokens_per_second`, `mean_ttft_ms`, `mean_itl_ms` |

Here we exercise `lm_evaluation_harness` and `guidellm` live (`garak` links to Post #07). Querying `lm_evaluation_harness` revealed two catches: RHOAI 3.5.7 ships ArabicMMLU and Simplified Chinese `cmmlu_*` **but zero Traditional Chinese Taiwan TMMLU+ tasks**, and defaults `pass_criteria.threshold` to 0.25 (random guessing on a four-choice exam).

> **Key Takeaway:** Querying EvalHub's provider catalog upfront maps each harness to its sign-off role, spots missing regional datasets early, and catches the 0.25 random-guess default.

Pointing EvalHub at `https://maas.apps.ai.lab.local/v1` — instead of bypassing auth to an internal vLLM Service — surfaced three on-premises traps.

---

## 3. Solving the OpenShift Two-CA TLS Split & Three EvalHub Gate Traps

In hosted cloud workshops using public Let's Encrypt ingress certificates, Linux root stores trust `*.apps.*` Routes automatically. On-premises OpenShift clusters sign internal services and external Routes with two separate CAs, and EvalHub's sidecar loads only one.

### Live Battle Scar #1: The OpenShift Two-CA TLS Split (HTTP 502)

Symptom: Submitting `arc_easy` failed inside `lm-eval` with a misleading proxy error:

```text
RuntimeError: Model endpoint returned HTTP 502: Bad Gateway
  for url: http://localhost:8080/v1/completions
```

Cause: Inspecting the pod's companion `sidecar` container exposed the TLS trust break:

```text
Loaded CA certificate  label=EvalHub  path=/etc/pki/ca-trust/source/anchors/service-ca.crt
Loaded CA certificate  label=MLflow   path=/etc/pki/ca-trust/source/anchors/service-ca.crt
Model CA cert absent in secret mount, using system roots  path=/var/run/secrets/model/ca_cert
```

OpenShift runs **two internal CAs**: `*.svc.cluster.local` endpoints (`mlflow`, `postgres`) use Service CA (`service-ca.crt`), which EvalHub auto-trusts, while `*.apps.*` Routes (`maas.apps.ai.lab.local`) use the Ingress Operator CA (`cm/default-ingress-cert`) or corporate PKI. EvalHub's sidecar looks specifically for key `ca_cert` in `Secret/model-auth`; when missing, verification fails against system roots and surfaces as HTTP 502.

Fix: Extract `cm/default-ingress-cert` and pack it alongside our Gold MaaS API key under `ca_cert`:

```bash
CM=cm/default-ingress-cert; MNS=openshift-config-managed
oc extract "$CM" -n "$MNS" --to=/tmp --confirm
NS=sr-a2-evalhub-maas; GOLD_KEY="<your-gold-maas-api-key>"
A="--from-literal=api-key=$GOLD_KEY"; B="--from-file=ca_cert=/tmp/ca-bundle.crt"
oc create secret generic model-auth -n "$NS" "$A" "$B"
unset GOLD_KEY A
```

### Live Battle Scar #2: Two MLflow Wiring Knobs That Leave Experiments Blank

Symptom: Once TLS succeeded, EvalHub jobs completed cleanly, yet the RHOAI Evaluation runs ledger stayed empty.

Cause: Embedded MLflow serves behind `/mlflow`, so `MLFLOW_TRACKING_URI` on the `EvalHub` CR must include `/mlflow` (`https://mlflow.redhat-ods-applications.svc.cluster.local:8443/mlflow`). In addition, raw REST payloads default to `"experiment": null` unless an explicit `experiment.name` block is passed. Note also that the `EvalHub` CR uses hyphens (`lm-evaluation-harness`) while the REST job API requires underscores (`lm_evaluation_harness`).

Fix: Include both `experiment.name` and a job-level `pass_criteria` override (0.65, replacing Red Hat's 0.25 default) in `09-eval-baseline-job.json`:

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

Submitting `09-eval-baseline-job.json`, `11-eval-truthfulqa-job.json` (n = 50), and `12-eval-guidellm-job.json` (`concurrent`, `rate: 4`, `max_seconds: 20`) through MaaS exposed two more traps that viewing MLflow alone misses:

![Live terminal verification of EvalHub v1 Ready state, Two-CA model-auth Secret, PostgreSQL 16 verify-full TLS, blocking pass False gate, mmlu_pro null test bug, truthfulqa HTTP 429, and guidellm pass True](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/08-evalhub-job-and-twoca-cli.png?v=4)

*Figure 2: Live `eval-tmmluplus-csv.py --verify-evalhub` confirming EvalHub Ready, `Secret/model-auth` (`ca_cert = 2,348 B`), PostgreSQL 16 TLS (`evalhub:true, maas:true`), and all three live EvalHub job verdicts.*

Look closely at the three job outcomes in Figure 2:

1. **Blocking gate works (`llama32-3b-quality-gate`):** On `arc_easy` (n = 30), Llama-3.2-3B scored acc = 0.667 and acc_norm = 0.633 (±0.089). Red Hat's 0.25 default marked it pass = True, while our `pass_criteria` (0.65) flipped the job gate to pass = False (0.633 < 0.65).
2. **Silent catalog key-mismatch bug (`test = None`):** On `leaderboard_mmlu_pro` (n = 20, 0-shot), Llama-3.2-3B scored 35.0% (acc = 0.350), yet EvalHub returned test = None and excluded it from the job score. RHOAI's catalog expects acc_norm for `leaderboard_mmlu_pro` and mc1_acc for `truthfulqa_mc1`, while lm_eval 0.4.8 outputs acc for both (on 3.5.6 and 3.5.7). CI checking only state == completed would silently skip that benchmark.
3. **EvalHub vs. MaaS quota collision (HTTP 429):** Running `truthfulqa_mc1` at n = 50 exceeded Gold's 20,000 tok/min cap and failed with HTTP 429 because lm_eval did not wait out a 60-second Limitador window. Native `guidellm` (`llama32-3b-guidellm-c4`) stayed inside quota, finished at 27.23 tok/s per-stream (36.1 ms mean Inter-Token Latency [ITL], 149.5 ms Time-to-First-Token [TTFT], pass = True), and logged to MLflow.

> **Key Takeaway:** On-premises EvalHub deployments rely on `default-ingress-cert` under `ca_cert`, a `/mlflow` URI subpath, an explicit `experiment.name`, dedicated CI/eval quota headroom, and fail-closed assertions verifying `results.test.pass` is true with zero null benchmark tests.

Next, we ran our full-split regional legal evaluation — closing the quantization accuracy gate from Post #01.

---

## 4. Full 4 × 411 Taiwan TMMLU+ Gate: Quantization, Scale, & Reasoning Tax

Regulated AI in Taiwan operates under the **FSC** *(Financial Supervisory Commission)* Financial AI Guidelines (June 20, 2024) and **Taiwan's Artificial Intelligence Basic Act (effective January 14, 2026)**, alongside **MODA** *(Ministry of Digital Affairs)* and **NSTC** *(National Science and Technology Council)* guidance. Both stress lifecycle validation and supply-chain governance, including non-PRC weights where institutional policy requires them.

Built by iKala and **NYCU** *(National Yang Ming Chiao Tung University)* across 66 subjects, TMMLU+ offers a reproducible zh-TW screening floor alongside TMLU and TAIDE-Bench (never replacing private golden sets). Registering a custom EvalHub provider (`08-evalhub-tmmluplus-provider.json`, threshold 0.60) returned HTTP 201, yet execution failed with `Dataset scripts are no longer supported, but found tmmluplus.py` because Hugging Face `datasets >= 4.0` blocks legacy Python dataset scripts.

Without weakening container security, `eval-tmmluplus-csv.py` streams all 411 official `administrative_law_test.csv` rows through MaaS across four matched arms (temperature = 0.0, identical zh-TW prompt): Local 3B FP16 (`06`, max_tokens = 16), Local 3B W8A8-INT8 (`06b`, exact Post #01 digest, max_tokens = 16), Cloud 120B with `enable_thinking: false` (max_tokens = 16), and Cloud 120B with `enable_thinking: true` (max_tokens = 2500, workers = 12). We classify Nemotron 3.5 Super as non-PRC NVIDIA weights while noting its distillation uses broad synthetic reasoning corpora. We temporarily lifted Gold's quota for the sweeps, then restored `07-external-nim-and-maas-tiers.yaml`.

Running `eval-tmmluplus-csv.py --summary` on `lab_a2_tmmluplus_411.json` produced our matched 4 × 411 scorecard and exact paired McNemar matrix:

![Monochrome terminal output showing full 411-row Taiwan TMMLU+ accuracy across FP16 30.7%, INT8 29.4%, Cloud 120B thinking Off 63.0%, Cloud 120B thinking On 58.4%, exact paired McNemar p-values, and 120B stop vs length split](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/06-tmmluplus-zhtw-3b-vs-120b.png?v=5)

*Figure 3: Full 411-row Taiwan TMMLU+ Administrative Law scorecard across all four matched arms, with exact paired McNemar p-values and 120B reasoning budget split.*

Logging all four runs into embedded MLflow 3.14.0 (via EvalHub's workspace-scoped ServiceAccount, zero RBAC edits) placed the 4 × 411 audit trail beside our EvalHub jobs:

![RHOAI 3.5.7 embedded MLflow 3.14.0 Evaluation runs table showing all four 411-row TMMLU+ runs with accuracy, 95% CI bounds, avg completion tokens, and median latency](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/05-mlflow-experiments-tracking.png?v=2)

*Figure 4: Live RHOAI 3.5.7 embedded MLflow 3.14.0 (`lab-a2-llama32-3b-evals`) displaying all four 411-row TMMLU+ runs (0.3066, 0.2944, 0.6302, 0.5839) alongside our EvalHub jobs.*

Putting all four matched N = 411 arms into one table highlights three clear architectural conclusions:

| Model Arm (N = 411, temp = 0.0) | Accuracy (95% CI) | Avg Out Tok / p50 Lat | Paired McNemar |
| :--- | ---: | ---: | :--- |
| **Local 3B FP16** | 30.7% (126/411, 26.4–35.3%) | 2.0 / 149 ms | Baseline |
| **Local 3B W8A8-INT8** | 29.4% (121/411, 25.2–34.0%) | 2.0 / 116 ms | 1.22 pts lower (p = 0.4583, NS) |
| **Cloud 120B (thinking=False)** | **63.0%** (259/411, 58.2–67.5%) | 2.0 / 284 ms | +32.36 pts vs FP16 (p < 0.0001) |
| **Cloud 120B (thinking=True, cap 2,500)** | 58.4% (240/411, 53.6–63.1%) | **1,843.9 / 33,629 ms** | 4.62 pts lower vs Off (p = 0.0928) |

Three lessons stand out from the full 411-row split:

1. **Ten-question smoke probes overstate accuracy (40% -> 30.7%):** On the first 10 rows, Local 3B scored 40.0% and Cloud 120B scored 70.0%. Expanding to all 411 rows dropped both by 7 to 9.3 points — leaving Local 3B barely above 25% random guessing and Cloud 120B at a 37.0% error rate (152/411 missed), motivating us to test grounded retrieval in Posts #04–#06.
2. **Quantization gate passed (p = 0.4583):** Closing Post #01's loop, W8A8-INT8 ran 22% faster per question (116 ms vs. 149 ms) with a 1.22-point difference (17 FP16-only vs. 12 INT8-only, p = 0.4583) — within noise. (One INT8 row — Q#1, also missed by FP16 — hit an unretried HTTP 429; excluding it leaves N = 410 valid pairs at 30.7% vs. 29.5%, identical p = 0.4583.)
3. **Reasoning-budget paradox (`finish_reason` split):** Enabling thinking burned 757,836 output tokens (922× Off's 822) and ran 118× slower (33,629 ms vs. 284 ms) for 4.62 points lower accuracy. Splitting by `finish_reason` explained why: on the 203 questions (49.4%) converging inside 2,500 tokens (finish_reason = stop), thinking gained **+5.9 points (78.8% vs. 72.9%)**; on the other 208 (50.6%), statutory uncertainty spiraled into truncation (finish_reason = length), dropping accuracy to 38.5% vs. 53.4%.

Net reasoning lift hinges on a workload's split between **multi-step cognitive problems** (math or code, where extra compute converges) versus **missing-reference questions** (statutory facts absent from training weights, where loops burn 922× tokens without inventing missing law).

> **Key Takeaway:** All 411 matched rows proved W8A8-INT8 preserves accuracy (p = 0.4583), proved 120B beats 3B without reasoning (+32.36 pts) yet still misses 37% of local statutes, and showed why reasoning evals benefit from checking `finish_reason` truncation.

Next, we tested how FP16 and W8A8-INT8 hold up under uncached load — and whether our GPU or MaaS quota breaks first.

---

## 5. Uncached Concurrency Knee, Quota Wall, & 15-Min Thermal Soak

A five-second burst repeating one cached prompt hides three traps: vLLM's default Automatic Prefix Caching skips real prefill work, a single wave of C calls collapses p95 into max, and five seconds never triggers a one-minute MaaS quota window or thermal throttling.

We upgraded `bench-concurrency.py` with persistent keep-alive verified TLS per worker (removing handshake tax from TTFT), unique prompts (~91 prompt tokens incl. chat template + `max_tokens = 128`, ~112 avg output, `temperature = 0.1`, `--enforce-eager`; FP16 KV 0.45 GiB / 4,208 tok vs. INT8 3.03 GiB / 28,384 tok), nearest-rank `math.ceil` percentiles (200 requests/level for C >= 4 with repeated knee runs; 50/100 at C = 1/2), and live vLLM `/metrics` (`vllm:request_queue_time_seconds`, `vllm:request_prefill_time_seconds`) plus `nvidia-smi`.

### Uncached FP16 vs. W8A8-INT8 Roofline (C = 1 to 24)

Running unique uncached prompts pinned our safe 500 ms interactive SLA ceiling at **C = 12**, while exposing an unexpected bottleneck inside our 8-vCPU SNO:

![Uncached concurrency SLA sweep chart comparing FP16 C=1 to 24 and W8A8-INT8 C=8, 16, 24 aggregate throughput bars against TTFT p95 curve and 500 ms SLA ceiling](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/07-concurrency-sla-knee-chart.png?v=6)

*Figure 5: Live uncached 200-request concurrency sweep through MaaS Gateway (persistent TLS, unique prompts) pinning the safe FP16 500 ms knee at C = 12 (267.8 tok/s) alongside W8A8-INT8 throughput gains.*

Here are the exact readings from `lab_a2_concurrency_v2.json` (0 HTTP 429s and 0 5xx during the benchmark window):

| Concurrency (max_tokens=128) | FP16 Agg tok/s | FP16 TTFT p50 / p95 (pre / q) | W8A8-INT8 Agg · p95 (pre / q) |
| :--- | ---: | ---: | ---: |
| C = 1 (n=50) | 27.0 | 144.4 / 201.4 ms (60.4 / 0.0) | — |
| C = 2 (n=100) | 51.1 | 187.6 / 209.2 ms (78.6 / 0.0) | — |
| C = 4 (n=200) | 99.3 | 195.2 / 210.6 ms (84.2 / 0.0) | — |
| C = 8 (n=200, 2×) | 188.3 | 205.7 / 265–315 ms (92.3 / 0.0) | 281.1 · 236.4 ms (65.0 / 0.0) |
| **C = 12** (FP16 Safe Knee, 2×) | **267.8** (9.9×) | 214.7 / **439–461 ms** (100.4 / 0.0) | — |
| C = 16 (SLA Breached, 2×) | 339.8 (12.6×) | 224.9 / 654–698 ms (108.4 / 0.0) | **493.6** · 546–611 ms (76.1 / 0.0) |
| C = 24 (Peak) | 450.1 (16.7×) | 248.2 / 1,069.9 ms (123.5 / 0.0) | **636.0** · 946–1,007 ms (89.8 / 0.0) |

Two physical lessons jump off that table:

- **Uncached prompts prevent prefix-cache optimism:** Unique prompts kept vLLM's Automatic Prefix Caching from hiding prefill work — FP16 held under 500 ms through C = 12 (267.8 tok/s, 439–461 ms across 2 × 200 runs) and breached at C = 16 (654–698 ms). Production sizing works best grounded on uncached prompts, treating cache hits as headroom.
- **Gateway/CPU tail hit before the GPU queued:** W8A8-INT8 boosted aggregate throughput 45.3% at C = 16 (493.6 tok/s) and 41.3% at C = 24 (636.0 tok/s) while cutting GPU prefill from 108 ms to 76 ms — yet C = 16 still crossed 500 ms (546–611 ms) with `vllm:request_queue_time_seconds` at 0.0 ms. On our 8-vCPU SNO (sharing Router, Envoy, Authorino, Limitador, and vLLM Python on 8 cores), gateway/CPU tail breached 500 ms before the GPU queued — showing why production isolates gateway components onto infra nodes.

### Five-Minute Gold Quota Wall vs. 15-Minute Thermal Soak

Next, we ran two sustained tests: (A) five minutes at C = 16 against our unmodified Post #02 20,000 tok/min Gold key, and (B) fifteen minutes at our C = 12 knee sampling `nvidia-smi` every 10 s (`lab_a2_quota_collision.json` and `lab_a2_thermal_soak.json`):

![Side-by-side 2-panel chart comparing 5-minute Gold 20K quota collision at C=16 with 6390 HTTP 429 rejections against 15-minute thermal soak at C=12 holding 270.6 to 281.7 tok/s despite 24 to 25 percent SM clock drop at 90C](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/09-quota-collision-and-thermal-soak-chart.png?v=2)

*Figure 6: Sustained bare-metal stress — Panel A shows a shared 20K Gold key hitting HTTP 429 at 30.15 s; Panel B shows 15 minutes at C = 12 holding 270.6–281.7 tok/s at 90°C.*

1. **Panel A — Shared-key quota wall at 30.15 s:** Limitador bills prompt + completion combined (~91 + ~112 = ~203–204 tok/req), so 16 users exhausted Gold's 20,000 tok/min cap in half a minute (106 HTTP 200s totaling 21,575 tokens, then 1,324 HTTP 429s in Minute 1). Across five minutes, **6,390 of 6,951 calls (91.9%) hit HTTP 429** (561 OK, 0 5xx) — proving shared keys need quotas above the GPU knee or per-user tokens.
2. **Panel B — 90°C thermal throttling left decode flat:** After a 90 s cool-down, our 15-minute C = 12 soak started at 67.0°C / 1,507 MHz (0x04 SW Power Cap), hit 90.0°C at 42 s (peak 91°C), and tripped NVML 0x20 (SW Thermal Slowdown), cutting per-minute SM clocks ~24–25% to 1,131–1,164 MHz (1,135 MHz in Min 15; `power.draw` reports `[N/A]` on ESXi). After an initial 12-worker launch wave in Minute 1 (530.2 ms p95 at t = 4.17 s, echoing the 200-req burst), variable reply lengths staggered arrivals so Minutes 2–15 held 242–299 ms p95 (265.1 ms overall). Across **2,222 / 2,222 HTTP 200s** (0 errors, VRAM flat at 7,475 MiB, steady-state KV 23.3–42.0%, mean 34.4%), decode held 270.6–281.7 tok/s — proving decode is GDDR6 memory-bandwidth bound, not SM-clock bound.

### Where Excess Requests Queue Above the Knee

Queuing above C = 12 inside one vLLM pod causes "scheduling regret" (requests trapped behind slow prompts while siblings sit idle). Red Hat's OpenShift AI and llm-d stack splits overload protection into four layers:

1. **Edge quota shedding (Kuadrant / Limitador):** Rejects over-quota tenants fast with HTTP 429.
2. **Centralized flow control (llm-d Endpoint Picker EPP):** Reads `vllm:num_requests_waiting` and `vllm:kv_cache_usage_perc` across replicas, buffers brief bursts by priority band, and sheds excess (HTTP 429/503).
3. **Elastic scale-out (KEDA / Workload Variant Autoscaler):** Adds GPU replicas across the 30–120 s cold-start window.
4. **Bounded client retry or async queue:** Interactive apps cap jittered retries at 2–3 attempts (avoiding Post #02's Authorino CPU storms); batch/eval jobs drain from Kafka or Kueue.

> **Key Takeaway:** Unique prompts pinned our FP16 knee at C = 12 (267.8 tok/s), vLLM's 0.0 ms queue proved gateway tail hit before the GPU, our 5-minute test caught a 30.15 s Gold blackout, and our 15-minute soak held 2,222/2,222 calls flat at 90°C.

---

## 6. Scaling Bridge: From 1× 8 GB Testbed to Multi-GPU Production

Every checkpoint we observed on this single node maps directly onto multi-GPU OpenShift AI 3.5 clusters:

| Scaling Need | Observed on 1× 8 GB Testbed | Multi-GPU Enterprise Pattern |
| :--- | :--- | :--- |
| **Concurrent Users (<= 14B)** | 1 replica hits C = 12 knee (267.8 tok/s); 8-vCPU gateway hits tail first. | Dedicated infra workers for Envoy/Authorino HPA + Data Parallel (DP = 8) behind llm-d EPP & KEDA/WVA. |
| **Larger Models (70B–405B)** | Hybrid routing via `ExternalModel` (120B on NVIDIA NIM). | Tensor Parallel (TP = 4/8 NVLink) on 8-GPU nodes or `LeaderWorkerSet` (LWS) over RDMA. |
| **Long-Context Prefill** | Short chat (~91 in / ~112 out) held 265 ms p95 overall; long prompts saturate faster. | Prefill/Decode (P/D) Disaggregation via llm-d + NIXL *(NVIDIA zero-copy KV transfer)* over RDMA. |
| **FinOps & Batch** | Shared 20K key hit 429 at 30.15 s; `truthfulqa-50` hit 429. | Per-user tokens + dedicated CI/eval quotas + Kueue preemption + DCGM chargeback. |
| **Day-2 Lifecycle & Quality** | 3.5.6 -> 3.5.7 patch, INT8 McNemar (p = 0.46), 120B misses 37% law. | GitOps promotion (Tekton/GitHub Actions + Argo CD) with fail-closed EvalHub gates + RAG (Posts #04–#06). |

> **Production Guardrails Beyond This Benchmark**
>
> - MLflow storage & auth: Single-pod SQLite PVC is lab-only; production uses HA PostgreSQL + S3/ODF with OIDC workspace RBAC.
> - CI/CD boundary: We proved fail-closed EvalHub REST checks directly rather than installing Tekton/Argo CD on 8 vCPU; prod wires these checks into DevSecOps pipelines.
> - Short-chat scope: C = 12 applies to short prompts (~91 in / max 128 out) under `--enforce-eager`; 2K–8K RAG prompts need re-sweeping at target lengths.

### Pre-Go-Live Readiness Checklist

1. **Two-CA trust:** Packing `cm/default-ingress-cert` (or corporate CA) under `ca_cert` in `Secret/model-auth` verifies MaaS TLS cleanly.
2. **Fail-closed EvalHub gates:** Overriding the 0.25 default via `pass_criteria` and failing CI on any `test: null` benchmark catches catalog key mismatches.
3. **Full splits & reasoning budgets:** Full-split McNemar tests (N >= 400) validate quantized weights; checking `finish_reason == "length"` prevents reasoning token blowups.
4. **Uncached sweeps & vLLM metrics:** Persistent TLS, unique prompts, 200+ requests/level, and `vllm:request_queue_time_seconds` separate gateway tail from GPU queuing.
5. **Quota alignment & sustained soaks:** Sizing shared-key quotas on prompt + completion tokens/min above the GPU knee plus 15-minute soaks exposes throttling early.

---

## What's Next & Join the Conversation

Even 40× scaling to 120B left 37.0% of Taiwan's 411 administrative law questions wrong — and reasoning burned 922× more tokens without solving missing statutes. That sets up our **3-part Sovereign Enterprise RAG** arc — starting in **[Post #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)**, where we build a UBI 9 Docling, Milvus 2.5, and Kubeflow Pipelines (KFP v2) ingestion plane to test whether grounded retrieval closes that gap.

When your team runs pre-launch AI readiness gates, which boundary surprised you first — a private-CA TLS break, a shared-key quota blackout, or gateway CPU hitting tail latency before the GPU queued? Let's compare field notes in the comments.

**Series Navigation:** **[<- Previous: Post #02 — Where Token Limits Break: Governing Hybrid AI on OpenShift AI 3.5](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)** · *Part 03 (You are here)* · **[Next: Post #04 — Sovereign zh-TW RAG Platform ->](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Where AI Readiness Gates Break on OpenShift AI 3.5: EvalHub TLS, 411-Question Taiwan Law, & Uncached Concurrency](https://michlin0825.github.io/showroom-to-bare-metal/track-a/03-evalhub-tmmluplus-sla/)
- **Reproducible Code & Manifests:** All YAML manifests (00–07b), EvalHub JSON jobs (08–12), Python harnesses, and raw JSON telemetry (`lab_a2_evalhub_gate.json`, `lab_a2_tmmluplus_411.json`, `lab_a2_concurrency_v2.json`, `lab_a2_quota_collision.json`, `lab_a2_thermal_soak.json`) live in **[`manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**.
