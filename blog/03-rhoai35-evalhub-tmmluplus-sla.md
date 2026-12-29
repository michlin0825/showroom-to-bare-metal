---
title: "Where AI Readiness Gates Fail on OpenShift AI 3.5"
published: true
description: "Live OpenShift AI 3.5.7 EvalHub silent null-verdict bug, Two-CA TLS fix, 411-question Taiwan law eval (3B FP16/INT8 vs 120B thinking), 30.15s Gold 20K quota wall, steady-state vs start-up burst concurrency (C=12..24), and 15-min soak."
tags: openshift, ai, kubernetes, llm
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/03-cover.png?v=6
---

A green health check and working token limits prove an AI gateway is online, not that models pass compliance exams or hold latency under load. Most proofs of concept stop at ten English questions and a five-second burst.

In this walkthrough, we ran five readiness gates through our Red Hat OpenShift AI (RHOAI) 3.5.7 gateway on an 8 GB ESXi testbed and surfaced four hard surprises. An EvalHub catalog mismatch dropped verdicts to **null**, and our 20,000 tok/min Gold key blacked out in **30.15 s**. A 120B cloud model cleared our 60% Taiwan law gate at **63.0%** yet still missed **37%** (while local 3B and thinking mode failed outright), and synchronized launch waves broke 500 ms at every level even though steady-state traffic held under 500 ms through C = 24.

*(Part 03 of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series — written to stand completely on its own.)*

---

## 1. Five Readiness Gates & Headline Results

Every server ships different silicon, CPU ratios, and gateway quotas, yet readiness sign-off stays identical at every scale. Figure 1 shows how EvalHub, the two CAs, the MaaS gateway ([Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)), and MLflow connect:

![EvalHub v1, Two-CA OpenShift TLS Trust, 411-question TMMLU+ Quality Gate, and MLflow 3.14 wired into MaaS on RHOAI 3.5.7](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/00-evalhub-mlflow-twoca-arch.png?v=7)

*Figure 1: End-to-end EvalHub v1, MLflow 3.14.0, and governed MaaS readiness architecture on OpenShift AI 3.5.7, highlighting the OpenShift Two-CA TLS trust seam.*

Running five live readiness gates across that setup exposed four hard surprises while one sustained soak held flat:

| Gate | What Happened | Why It Matters |
| :--- | :--- | :--- |
| **EvalHub Gate** | `arc_easy` failed 0.65 (0.633); `leaderboard_mmlu_pro` returned `test: null`; `guidellm` hit 27.23 tok/s per-stream | A safety gate that silently skips a benchmark on a catalog mismatch is a release hazard. |
| **Taiwan Law (411 Qs)** | 3B failed (30.7% FP16 / 29.4% INT8); 120B cleared 60% (63.0% Off) vs 38.9% strict (On) | Clearing a 60% gate still left 37% wrong; near-guessing 3B can't clear INT8 and reasoning burned 922× tokens. |
| **Gold 20K Quota Wall** | C = 16 on unmodified Gold hit HTTP 429 at 30.15 s (91.9% shed over 5 min) | Prompt+completion quotas cut off traffic long before the GPU saturates. |
| **Steady vs. Burst Load** | Launch bursts hit 600–1,112 ms; steady state held 243–413 ms through C = 24 (481 tok/s, 77% KV) | Short 200-req sweeps mistake launch waves for server limits; report both numbers. |
| **15-Min Thermal Soak** | 2,222/2,222 OK at C = 12 (quota lifted, ~30K tok/min); SM dropped 23–25% at 90°C, decode stayed 270.6–281.7 tok/s | Thermal clock drop left decode flat, consistent with memory-bandwidth limits. |

Replacing ten-question probes and short bursts with full splits, 4-minute sustained sweeps with live pod CPU, and multi-minute soaks overturned our initial assumptions.

> **Testbed & Support Continuity**
>
> - Hardware & OS: Minisforum MS-01 on ESXi 8 passing 1× NVIDIA RTX A1000 (8 GB / 50 W) to Single-Node OpenShift (SNO) 4.20.43 (8 vCPU, 52 GB RAM, `platform: none`) — lab-only sizing below Red Hat's 32 CPU / 128 GiB floor.
> - Platform & Alias: Same Post #02 Model-as-a-Service (MaaS) node (`rhods-operator.3.5.7`, `Manual`, CVE-2026-13717 Selector, PG16 `hostssl` + `verify-full` across `maas` and `evalhub`). Alias `nvidia-llama-33-70b` targets `nvidia/nemotron-3.5-super-vl-120b-a12b` on NVIDIA NIM *(NVIDIA Inference Microservices)*.

We also verified each RHOAI 3.5 component's official support tier upfront:

| Component | RHOAI 3.5 Tier | Lab vs. Production |
| :--- | :--- | :--- |
| **EvalHub v1 API** (`trustyai.opendatahub.io/v1`) | GA *(pass_criteria & dashboard eval UI: Tech Preview)* | TLS PG16; prod uses HA PostgreSQL. |
| **MLflow 3.14.0** (`mlflowoperator`) | Managed component since 3.4 | 10 Gi SQLite PVC; prod uses PG + S3/ODF. |
| **Core MaaS & Gateway API** | GA | Single Envoy/Authorino; prod uses infra nodes + HPA. |
| **External Models, WVA, & P/D Disaggregation** | Tech Preview | Confirm GA tiers before regulated production rollout. |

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

Here we exercise `lm_evaluation_harness` and `guidellm` live (`garak` links to Post #07). Querying `lm_evaluation_harness` revealed two catches: RHOAI 3.5.7 ships ArabicMMLU and Simplified Chinese `cmmlu_*` but zero Traditional Chinese Taiwan TMMLU+ tasks, and defaults `pass_criteria.threshold` to 0.25 (random guessing on a four-choice exam).

> **Key Takeaway:** Querying EvalHub's provider catalog maps each harness to its sign-off role, spots missing regional datasets early, and catches the 0.25 random-guess default.

Pointing EvalHub at `https://maas.apps.ai.lab.local/v1` — instead of bypassing auth to an internal Service — exposed three on-premises traps.

---

## 3. OpenShift Two-CA TLS Split & Three EvalHub Gate Traps

In cloud workshops using public Let's Encrypt ingress certificates, Linux trusts `*.apps.*` Routes automatically. On-premises OpenShift signs internal services and external Routes with two separate CAs, and EvalHub's sidecar loads only one.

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

OpenShift runs two internal CAs: `*.svc.cluster.local` endpoints (`mlflow`, `postgres`) use Service CA (`service-ca.crt`), which EvalHub auto-trusts, while `*.apps.*` Routes (`maas.apps.ai.lab.local`) use the Ingress Operator CA (`cm/default-ingress-cert`) or corporate PKI. EvalHub's sidecar looks specifically for key `ca_cert` in `Secret/model-auth`; when missing, verification fails against system roots and surfaces as HTTP 502.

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

Cause: Embedded MLflow serves behind `/mlflow`, so `MLFLOW_TRACKING_URI` on the `EvalHub` CR must include `/mlflow` (`https://mlflow.redhat-ods-applications.svc.cluster.local:8443/mlflow`). In addition, raw REST payloads default to `"experiment": null` unless an explicit `experiment.name` block is passed.

Fix: Include both `experiment.name` and a job-level `pass_criteria` override (0.65, replacing Red Hat's 0.25 default) in `09-eval-baseline-job.json`. Also use underscores (`lm_evaluation_harness`) in REST payloads — passing the CR's hyphenated name (`lm-evaluation-harness`) rejects the job as an unknown provider:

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

> **Key Takeaway:** On-premises EvalHub needs `default-ingress-cert` under `ca_cert`, `/mlflow` in the URI, an explicit `experiment.name`, dedicated CI quota headroom, and fail-closed checks for `test: null`.

Next, we ran our full-split regional legal evaluation.

---

## 4. 411-Question Taiwan Law Evaluation: INT8 & Reasoning Cost

Regulated AI in Taiwan operates under the FSC *(Financial Supervisory Commission)* Financial AI Guidelines (June 20, 2024) and Taiwan's Artificial Intelligence Basic Act (effective January 14, 2026), alongside MODA *(Ministry of Digital Affairs)* and NSTC *(National Science and Technology Council)* guidance on lifecycle validation and risk governance. Separately, many Taiwanese enterprises enforce internal supply-chain policies preferring non-PRC model weights.

Built by iKala and NYCU *(National Yang Ming Chiao Tung University)* across 66 subjects, TMMLU+ offers a reproducible zh-TW screening floor alongside TMLU and TAIDE-Bench (never replacing private golden sets). Registering a custom EvalHub provider (`08-evalhub-tmmluplus-provider.json`, threshold 0.60) returned HTTP 201, yet execution failed with `Dataset scripts are no longer supported, but found tmmluplus.py` because Hugging Face `datasets >= 4.0` blocks legacy Python scripts.

Without weakening container security, `eval-tmmluplus-csv.py` streams all 411 official `administrative_law_test.csv` rows through MaaS at temperature = 0.0 across four matched arms:

- **Local 3B FP16:** `06-sr-a2-project-and-llama32.yaml`, max_tokens = 16
- **Local 3B W8A8-INT8:** `06b-llama32-int8-eval.yaml` (Post #01 digest), max_tokens = 16
- **Cloud 120B (thinking Off):** `enable_thinking: false`, max_tokens = 16
- **Cloud 120B (thinking On):** `enable_thinking: true`, max_tokens = 2500, 12 workers

Nemotron 3.5 Super satisfies the non-PRC policy as a general-purpose model (distilled from broad synthetic corpora, not fine-tuned on Taiwan law). We temporarily lifted Gold's 20K tok/min cap so 411 back-to-back calls would not trip Limitador, then restored `07-external-nim-and-maas-tiers.yaml`.

Running `eval-tmmluplus-csv.py --summary` on `lab_a2_tmmluplus_411.json` produced our matched 4 × 411 scorecard and exact paired McNemar matrix:

![Monochrome terminal output showing full 411-row Taiwan TMMLU+ accuracy across FP16 30.7%, INT8 29.4%, Cloud 120B thinking Off 63.0%, Cloud 120B thinking On 58.4%, exact paired McNemar p-values, and 120B stop vs length split](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/06-tmmluplus-zhtw-3b-vs-120b.png?v=5)

*Figure 3: Full 411-row Taiwan TMMLU+ scorecard across four arms with McNemar tests and 120B split (58.4% fallback; 38.9% when cut-off answers count as wrong).*

Logging all four runs into embedded MLflow 3.14.0 (via EvalHub's workspace-scoped ServiceAccount, zero RBAC edits) placed the 4 × 411 audit trail beside our EvalHub jobs:

![RHOAI 3.5.7 embedded MLflow 3.14.0 Evaluation runs table showing all four 411-row TMMLU+ runs with accuracy, 95% CI bounds, avg completion tokens, and median latency](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/05-mlflow-experiments-tracking.png?v=2)

*Figure 4: Live RHOAI 3.5.7 MLflow 3.14.0 (`lab-a2-llama32-3b-evals`) displaying all four 411-row runs alongside EvalHub jobs (120B thinking shows 58.4% fallback; 38.9% when cut-offs count as wrong).*

Putting all four matched N = 411 arms into one table highlights three clear architectural conclusions:

| Model Arm (N = 411, temp = 0.0) | Accuracy (95% CI) | Avg Out Tok / p50 Lat | Paired Comparison |
| :--- | ---: | ---: | :--- |
| Local 3B FP16 | 30.7% (126/411, 26.4–35.3%) | 2.0 / 149 ms | Baseline |
| Local 3B W8A8-INT8 | 29.4% (121/411, 25.2–34.0%) | 2.0 / 116 ms | 1.22 pts lower (95% CI -3.8 to +1.3, p = 0.4583) |
| **Cloud 120B (thinking=False)** | **63.0% (259/411, 58.2–67.5%)** | **2.0 / 284 ms** | **+32.36 pts vs FP16 (p < 0.0001)** |
| Cloud 120B (thinking=True, cap 2,500) | 58.4% fallback / 38.9% strict | 1,843.9 / 33,629 ms | 208/411 truncated at max_tokens |

Three lessons stand out from the full 411-row split:

1. **Ten-question probes inflate accuracy (40% -> 30.7%):** Expanding from 10 rows (40.0% / 70.0%) to 411 dropped both arms 7–9.3 points — leaving 3B near guessing and 120B at 37.0% wrong (152/411 missed), motivating grounded retrieval in Posts #04–#06.
2. **INT8 showed no detected drop, but this exam cannot clear it:** W8A8-INT8 ran 22% faster (116 vs. 149 ms) with no significant drop (1.22 pts lower, paired 95% CI -3.8 to +1.3, p = 0.4583; 17 FP16-only vs. 12 INT8-only, N = 410 valid pairs after 1 unretried HTTP 429 on Q#1 also missed by FP16). Yet INT8 changed answers on 57 of 411 questions, and 3B scores close to 25% guessing here — clearing INT8 for prod requires a domain benchmark with real FP16 headroom.
3. **Reasoning cut-offs & strict parsing:** Thinking burned 757,836 output tokens (922× Off's 822) and ran 118× slower (33,629 vs. 284 ms), hitting `max_tokens = 2500` without a final answer on 208 of 411 questions (50.6%). Fallback regex scraped a letter from unfinished reasoning on all 208 cut-offs (80/208 = 38.5%, giving 58.4% in MLflow); a strict parser scoring cut-offs as `"no answer"` drops accuracy to **38.9% (160/411)**. On the 203 finished rows (`finish_reason = stop`), thinking scored 78.8% vs. 72.9% (+5.9 pts), though post-hoc filtering likely selects simpler items.

> **Key Takeaway:** Full 411-row testing exposed 10-row inflation, showed why a near-guessing exam cannot clear INT8, left 120B with a 37% error rate, and dropped strict-parsed reasoning to 38.9% at 922× token cost.

Next, we tested concurrency — and caught a classic benchmarking trap in how load tests start.

---

## 5. Concurrency Reality Check: Steady State vs. Start-Up Bursts

Short concurrency sweeps hide two traps: repeated prompts let vLLM's Automatic Prefix Caching skip prefill work, and firing all `C` workers at the exact same millisecond lets the opening launch wave alone dominate `p95`.

Our first `bench-concurrency.py --mode sweep` run (200 unique ~91-token prompts, `max_tokens = 128`, persistent verified TLS, `--enforce-eager`; full table in `lab_a2_concurrency_v2.json`) looked like a C = 12 knee. FP16 held under 500 ms at C = 12 (439–461 ms) and breached at C = 16 (654–698 ms; INT8 reached 493.6 tok/s yet still hit 546–611 ms). Then the math gave it away: `5%` of `200` is `10` requests, so from `C = 12` up, **the single `t = 0` launch wave alone filled the entire `p95` tail**, and vLLM's average queue metric (`0.0 ms`) could mask that opening burst.

### Four-Minute Sustained Sweeps + Live Pod CPU (C = 12..24)

With Gold's quota lifted, we ran four 4-minute sustained runs (C = 12, 16, 20, 24; 90 s cool-down; 3,339/3,339 HTTP 200) while sampling `oc adm top pods -A` every 20 s (`lab_a2_steady_c12..24.json`, `lab_a2_steady_cpu.log`). Separating Minute 1 (Burst) from Minutes 2–4 (Steady State) flipped the verdict:

![FP16 sustained 4-minute concurrency chart comparing red dashed start-up burst p95 600 to 1112 ms above 500 ms SLA against green solid steady-state p95 259 to 397 ms below 500 ms through 24 users with throughput and Peak KV below each tick](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/07-concurrency-sla-knee-chart.png?v=9)

*Figure 5: FP16 4-minute sustained concurrency comparing start-up burst p95 (Minute 1) against steady-state p95 (Minutes 2–4) and steady throughput.*

Here are the exact steady-state, burst, Peak KV, and live pod CPU readings:

| FP16 Level (4 Min/Level) | Burst p95 (Min 1) | Steady p95 (Min 2–4) | Steady tok/s · Peak KV · Peak CPU |
| :--- | ---: | ---: | :--- |
| C = 12 (610 OK) | 622.3 ms | 243–284 ms (259.5 avg) | 281.8 tok/s · 38% · 1.70 cores |
| C = 16 (771 OK) | 599.9 ms | 262–291 ms (274.9 avg) | 354.8 tok/s · 49% · 1.87 cores |
| C = 20 (909 OK) | 800.4 ms | 388–413 ms (397.4 avg) | 418.9 tok/s · 72% · 2.07 cores |
| **C = 24 (1,049 OK)** | **1,112.3 ms** | **320–334 ms (324.4 avg)** | **481.1 tok/s · 77% · 2.15 cores** |

Three findings jump off those live readings:

- **Steady state held under 500 ms through C = 24:** Once variable output lengths staggered arrivals in Minutes 2–4, this 8 GB GPU delivered 481.1 tok/s (~52,400 total tok/min, 17.8× single-user decode) at 320–334 ms TTFT p95. All three steady minutes at C = 20 ran slower than C = 24 (388–413 ms); we ran each level once and cannot explain that gap.
- **Synchronized bursts breached 500 ms everywhere (600–1,112 ms):** When 12–24 users hit Send in the same millisecond, TTFT p95 jumps to 600–1,112 ms. Reporting both metrics prevents under-sizing steady capacity or missing burst spikes.
- **Live pod CPU ruled out gateway saturation in steady state — Peak KV is the rising wall:** At C = 24, 20-second `oc adm top pods` samples peaked at 2.15 of 8 vCPUs (`llama-32-3b`: 1,102m, `authorino`: 866m, `maas-default-gateway`: 136m, `router-default`: 42m, `limitador`: 4m). Coarse 20 s polling cannot rule out a first-second launch spike. Instead, FP16's Peak KV cache climbed 38% -> 49% -> 72% -> 77% of 4,208 slots — right where W8A8-INT8 (+24,176 KV slots) pays off once cleared on a domain benchmark.

> **Key Takeaway:** Separating launch bursts (600–1,112 ms) from steady state showed our 8 GB GPU held under 500 ms through C = 24 (324 ms avg p95, 481 tok/s, 77% Peak KV, 2.15 cores).

---

## 6. Sustained Stress: The 30-Second Quota Wall & 15-Minute Soak

Two multi-minute runs tested sustained stress: five minutes at C = 16 on our unmodified 20K Gold key (`lab_a2_quota_collision.json`) and fifteen minutes at C = 12 with Gold lifted to 500K (`lab_a2_thermal_soak.json`).

### Shared-Key Quota Wall at 30.15 Seconds

Limitador bills prompt + completion combined (~203–204 tok/req). At C = 16, traffic drained Gold's 20,000 tok/min cap in half a minute — admitting 106 HTTP 200s (21,575 tokens) before rejecting 1,324 calls in Minute 1. Over five minutes, **6,390 of 6,951 calls (91.9%) hit HTTP 429** (561 OK, 0 5xx). Because C = 12 burned ~30,000 tok/min (1.5× Gold) and C = 24 burned ~52,400 tok/min (2.6×), shared keys need quotas sized above target throughput or per-user tokens (Figure 6):

![Five-minute unmodified Gold 20,000 tok/min quota wall chart at 16 users showing HTTP 429 starting at 30.15 seconds and shedding 6,390 of 6,951 requests across Minutes 1 through 5](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/09a-quota-collision-chart.png?v=2)

*Figure 6: Five-minute unmodified Gold 20,000 tok/min quota wall at C = 16, hitting HTTP 429 at 30.15 s and shedding 91.9% of calls.*

### 15-Minute Thermal Soak at C = 12 (Quota Lifted)

After a 90-second cool-down, we ran 15 minutes at C = 12 sampling `nvidia-smi` every 10 s (2,222/2,222 HTTP 200, 0 errors, VRAM flat at 7,475 MiB):

- **Thermal clock drop:** The GPU rose from 67°C (1,507 MHz, 0x04 SW Power Cap) to 90°C in 42 s (peak 91°C), tripping 0x20 SW Thermal Slowdown and cutting per-minute SM clocks 23–25% (1,131–1,164 MHz; 1,135 MHz in Min 15; `power.draw` reports `[N/A]` on ESXi).
- **Steady latency:** After Minute 1's launch wave (530.2 ms at t = 4.17 s), Minutes 2–15 held 242–299 ms TTFT p95 (265.1 ms overall, steady-state KV 23.3–42.0%, mean 34.4%).
- **Flat decode:** Throughput held 270.6–281.7 tok/s (~30,000 tok/min) despite the SM drop — consistent with GDDR6 memory-bandwidth-bound decode (memory clock was not logged).

Figure 7 plots the SM clock drop above per-minute decode across all fifteen minutes:

![Stacked 15-minute thermal soak chart at 12 users showing GPU SM clock dropping 23 to 25 percent from 1,507 MHz to 1,135 MHz after hitting 90C while decode throughput stays flat between 270.6 and 281.7 tok/s](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a2/09b-thermal-soak-chart.png?v=3)

*Figure 7: Fifteen-minute C = 12 soak (quota lifted) showing SM clocks down 23–25% at 90°C while decode holds 270.6–281.7 tok/s.*

### Where Excess Requests Queue Above Capacity

Queuing excess bursts inside a single vLLM pod traps requests behind slow prompts while siblings sit idle. On multi-replica OpenShift AI clusters, overload protection moves outward in layers: Kuadrant/Limitador (GA) sheds over-quota callers at the edge with HTTP 429, while llm-d Endpoint Picker (EPP) buffers brief bursts across replicas using live `vllm:num_requests_waiting` and KV metrics. Workload Variant Autoscaler / KEDA (Tech Preview) then scales GPU replicas across 30–120 s cold starts, and clients cap retries at 2–3 jittered attempts (or drain batch work from Kafka/Kueue).

> **Key Takeaway:** Gold's 20K shared key blacked out in 30.15 s long before the GPU saturated, while our 15-minute 90°C soak held 2,222/2,222 requests flat despite a 23–25% SM clock drop.

---

## 7. Scaling Bridge & Pre-Go-Live Checklist

Every checkpoint we observed on this single node maps directly onto multi-GPU OpenShift AI 3.5 clusters:

| Scaling Need | Observed on 1× 8 GB Testbed | Multi-GPU Enterprise Pattern |
| :--- | :--- | :--- |
| **Concurrent Users (<= 14B)** | Steady state held to C = 24 (481 tok/s, 77% KV, 2.15 cores); launch waves > 500 ms. | Data Parallel (DP = 8) behind llm-d EPP + WVA/KEDA (Tech Preview) + infra-node Envoy/Authorino HPA. |
| **Larger Models (70B–405B)** | Hybrid routing via `ExternalModel` (Tech Preview, 120B on NIM). | Tensor Parallel (TP = 4/8 NVLink) on 8-GPU nodes or `LeaderWorkerSet` (LWS) over RDMA. |
| **Long-Context Prefill** | Short chat (~91 in / ~112 out) hit 77% Peak KV at C = 24; long prompts fill KV faster. | Prefill/Decode Disaggregation via llm-d + NIXL (Tech Preview). |
| **FinOps & Batch** | 20K key hit 429 at 30.15 s (C=12 uses ~30K/m, C=24 ~52K/m); `truthfulqa-50` hit 429. | Per-user tokens + dedicated CI/eval quotas + Kueue preemption + DCGM chargeback. |
| **Day-2 Lifecycle & Quality** | 3.5.6 -> 3.5.7 patch, INT8 near-guess caveat, 120B misses 37% law. | GitOps promotion (Tekton/GitHub Actions + Argo CD) with fail-closed EvalHub gates + RAG (Posts #04–#06). |

> **Production Guardrails Beyond This Benchmark**
>
> - MLflow storage & auth: Single-pod SQLite PVC is lab-only; production uses HA PostgreSQL + S3/ODF with OIDC workspace RBAC.
> - CI/CD boundary: We proved fail-closed EvalHub REST checks directly rather than installing Tekton/Argo CD on 8 vCPU; prod wires these checks into DevSecOps pipelines.
> - Short-chat scope: Steady-state C = 24 applies to short prompts (~91 in / max 128 out) under `--enforce-eager`; 2K–8K RAG prompts need re-sweeping at target lengths.

### Pre-Go-Live Readiness Checklist

1. **Two-CA trust:** Packing `cm/default-ingress-cert` (or corporate CA) under `ca_cert` in `Secret/model-auth` verifies MaaS TLS cleanly.
2. **Fail-closed EvalHub gates:** Overriding the 0.25 default via `pass_criteria` (Tech Preview) and failing CI on any `test: null` benchmark catches catalog key mismatches.
3. **Domain headroom & reasoning budgets:** Validating quantized weights where FP16 has real headroom (not near guessing) and scoring `finish_reason == "length"` as empty prevents silent quality drops and token blowups.
4. **Steady-state + burst + pod CPU:** Multi-minute sweeps reporting steady-state p95 separately from burst p95 — plus `oc adm top pods` and KV usage — avoid mistaking launch waves for server limits.
5. **Quota alignment & sustained soaks:** Sizing shared-key quotas on combined prompt + completion tokens/min above target throughput (~30K–52K/min here) plus 15-minute soaks exposes throttling early.

---

## What's Next & Join the Conversation

Even 40× scaling to 120B cleared our 60% screening mark yet still left 37.0% of Taiwan's 411 administrative law questions wrong — and reasoning burned 922× more tokens without raising the score. That sets up our 3-part Sovereign Enterprise RAG arc — starting in **[Post #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)**, where we build a UBI 9 Docling, Milvus 2.5, and Kubeflow Pipelines (KFP v2) ingestion plane and test what happens on private filings when retrieval succeeds versus when search misses.

When your team runs pre-launch AI readiness checks, which trap caught you first — a silent null verdict in CI, a shared-key quota blackout, or a start-up burst skewing your concurrency knee? Let's compare field notes in the comments.

**Series Navigation:** **[<- Previous: Post #02 — Where Token Limits Break: Governing Hybrid AI on OpenShift AI 3.5](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)** · *Part 03 (You are here)* · **[Next: Post #04 — Six Silent Bugs That Corrupt Your RAG Index ->](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Where AI Readiness Gates Fail on OpenShift AI 3.5](https://michlin0825.github.io/showroom-to-bare-metal/track-a/03-evalhub-tmmluplus-sla/)
- **Reproducible Code & Manifests:** All YAML manifests (00–07b), EvalHub JSON jobs (08–12), Python harnesses, live pod CPU trace (`lab_a2_steady_cpu.log`), and raw JSON telemetry (`lab_a2_evalhub_gate.json`, `lab_a2_tmmluplus_411.json`, `lab_a2_concurrency_v2.json`, `lab_a2_steady_c12..24.json`, `lab_a2_quota_collision.json`, `lab_a2_thermal_soak.json`) live in **[`manifests/lab-a2/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a2)**.
