---
title: "OpenShift AI 3.5 on an 8 GB GPU: 6 Setup Fixes and a 50% Faster INT8 Model"
published: true
description: "Six declarative on-premises OpenShift AI 3.5.6 fixes plus a live FP16 vs. Red Hat W8A8-INT8 benchmark (28.02 to 41.95 tok/s, +2.58 GiB KV cache) through a ClusterIP Gateway API HTTPRoute."
tags: openshift, ai, kubernetes, llm
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/01-cover.png?v=6
---

Red Hat's workshop model wouldn't start on our GPU. It needed 2.14 GiB of cache memory, and we had 0.43. That was the first of six things that broke when we moved a cloud AI workshop onto one $3,000 machine.

In this walkthrough, we rebuilt Red Hat's OpenShift AI 3.5 workshop declaratively on an on-premises Single-Node OpenShift (SNO) 4.20 VM running on ESXi 8 with PCIe GPU passthrough, 8 vCPUs, 8 GB of VRAM, and no cloud load balancer. Across 20 verified-TLS streaming requests through a ClusterIP Gateway API HTTPRoute, tuned FP16 Llama-3.2-3B-Instruct delivered **28.02 tok/s** median decode (49.3 ms p50 Time-to-First-Token, TTFT), while Red Hat's digest-pinned W8A8-INT8 ModelCar reached **41.95 tok/s** (+49.7%) and added **+2.58 GiB** of KV cache (+24,176 tokens).

*(Part 01 of our "Showroom to Bare Metal" series — written to stand completely on its own.)*

---

## 1. Why Rebuild a Cloud Workshop on an 8 GB On-Premises Node?

Our starting point was Red Hat's official OpenShift AI (RHOAI) 3.x showcase (`rhpds/redhat-openshift-ai-3-showroom`). In Red Hat's hosted AWS sandbox (a 24 GB NVIDIA A10G node), that workshop highlights three core capabilities cleanly:

- Serving an LLM from an OCI ModelCar (containerized model weights in a registry) on vLLM via KServe RawDeployment.
- Chatting inside RHOAI's Gen AI Studio Playground — powered by OGX (Red Hat's RHOAI 3.5 rename of Llama Stack, Technology Preview) — connected to tools over Model Context Protocol (MCP).
- Preparing the Kubernetes Gateway API layer (via Red Hat Connectivity Link and OpenShift Ingress) for multi-tenant Model-as-a-Service (MaaS) in Post #02.

Production clusters run on multi-GPU L40S, H100, H200, or B200 servers rather than an 8 GB card, yet hit identical physics once 70B+ models, scheduling budgets, and on-premises ingress without a cloud load balancer enter the picture.

> **Testbed & Sizing Disclosure**
>
> - Hardware: Minisforum MS-01 on ESXi 8.0 U3e Free passing a low-profile NVIDIA RTX A1000 (8 GB / 50 W) via PCIe DirectPath to an on-premises SNO 4.20 VM (Kubernetes v1.33.13, 8 vCPU / 7,500m allocatable, 52 GB RAM, `platform: none`, RHOAI 3.5.6 on `eus-3.5`).
> - Support Boundary: Below Red Hat's documented single-node OpenShift minimum (**32 CPUs / 128 GiB RAM**) for OpenShift AI 3.5 — lab-only sizing, not a supported production footprint.

Once we respected those VRAM and scheduling bounds, even this 50 W card delivered responsive interactive chat inside Gen AI Playground:

![RHOAI 3.5.6 Gen AI Playground running Llama-3.2-3B-Instruct at 117 ms TTFT and 1.46 s total on an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/01-playground-50tps-hero.png)

*Figure 1: Live RHOAI 3.5.6 Gen AI Playground serving Llama-3.2-3B-Instruct at 117 ms single-prompt TTFT and 1.46 s wall time on an 8 GB RTX A1000, showing no Max tokens slider.*

Watch one metric trap in Figure 1: the Playground's 70 T/s badge divides *combined* prompt, template, and completion tokens (T: 102) by wall time (1.46 s), whereas true completion-only decode is 28.02 tok/s in FP16 (Section 5).

> **Key Takeaway:** Running on an 8 vCPU / 8 GB ESXi SNO forced the exact vLLM memory math, scheduling budgets, and Gateway API routing mechanics that carry onto enterprise GPU clusters.

---

## 2. Two Serving Paths onto One GPU (Cloud Sandbox vs. On-Prem SNO)

Interactive browser chat enters through OpenShift AI's `data-science-gateway`, hits the `gen-ai-ui` backend, and routes through OGX Playground directly to the predictor on port 8080. OpenAI-compatible API clients take the bottom path through our ClusterIP Gateway API and attached HTTPRoute down to the same KServe vLLM pod and PCIe-passthrough RTX A1000:

![Architecture diagram of Red Hat OpenShift AI 3.5.6 on on-premises ESXi SNO showing interactive OGX Playground and ClusterIP Gateway API HTTPRoute paths onto an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/00-architecture-diagram.png?v=9)

*Figure 2: Lab A1 topology on on-premises OpenShift 4.20 SNO — separating the interactive OGX Playground path (top) from the ClusterIP Gateway API data plane (bottom).*

Comparing the hosted workshop sandbox against our constrained SNO explains upfront why unmodified workshop manifests fail to start:

| Constraint | Upstream Cloud Sandbox | On-Premises ESXi SNO | Platform Impact |
| :--- | :--- | :--- | :--- |
| GPU VRAM | 24 GB NVIDIA A10G | **8 GB (8,188 MiB) RTX A1000** | Default `--max-model-len=20000` fails vLLM's pre-flight KV check (2.14 GiB needed vs. 0.43 GiB free). |
| vCPU Budget | 16–32+ vCPUs multi-node | **8 vCPU** (7,500m allocatable) | Intentionally below Red Hat's 32 CPU floor; default DataScienceCluster (DSC) + idle GitOps hit 99% CPU requests. |
| Storage CSI | Cloud EBS (gp3) | LVM Storage (LVMS, `lvms-vg1`) | Local NVMe thin-pool with zero external SAN required. |
| Ingress / LB | AWS ELB / NLB | `platform: none` (no cloud LB) | Default Gateway Service hangs indefinitely at LoadBalancer Pending. |

Two forces show up in that table: Setup Fix #1 reflects deliberate lab undersizing below Red Hat's 32 CPU / 128 GiB SNO floor, while the rest stem from cloud defaults assuming spare VRAM and a load-balancer controller. Before applying manifests, we checked live RHOAI 3.5.6 for schema drift.

---

## 3. Shift-Left Schema Check: RHOAI 3.5.6 Drift & Support Tiers

Older RHOAI 3.0 and 3.3 workshops target APIs and images that have moved. A 10-second check against live **RHOAI 3.5.6** caught six shifts upfront:

| Layer | Older Workshop (3.0 / 3.3) | Live RHOAI 3.5.6 Reality |
| :--- | :--- | :--- |
| Playground Operator | `llamastackoperator: Managed` | Replaced by `ogx: Managed` (`OGXServer` v1beta1 + pgvector 0.8.7). |
| HardwareProfile API | `infrastructure.opendatahub.io/v1alpha1` | Graduated to `infrastructure.opendatahub.io/v1`. |
| vLLM Runtime Image | Pinned RHOAI 3.0 v0.9.1.0 SHA | Moved to `registry.redhat.io/rhaii/vllm-cuda-rhel9` (v0.24.0+rhaiv.16). |
| Guardrails Default | FMS Guardrails Orchestrator | Legacy FMS deprecated; NVIDIA NeMo Guardrails is the recommended path. |
| Gateway TLS Secret | Hardcoded `default-gateway-tls` | Fresh SNO ships `router-certs-default` in `openshift-ingress`. |
| Dashboard Labels | Projects -> Models (Started) | Renamed to Projects -> Deployments (green Ready badge). |

Catching those shifts upfront avoided silent schema errors before our first apply. Per the official [Red Hat OpenShift AI 3.5 Release Notes](https://docs.redhat.com/en/documentation/red_hat_openshift_ai_self-managed/3.5/html/3.5_release_notes/index), Lab A1 also spans three explicit support tiers:

| Component | Support Tier (RHOAI 3.5) | Lab vs. Production Note |
| :--- | :--- | :--- |
| KServe RawDeployment, `eus-3.5`, OCI ModelCar, Gateway API | Generally Available (GA) | Lab A1 prepares the Gateway API foundation (`Gateway` + `HTTPRoute`); llm-d (`LLMInferenceService`) arrives in Post #02. Regulated clusters mirror `registry.redhat.io/rhelai1/` ModelCars into internal Quay or Harbor. |
| OGX & Gen AI Studio Playground (`OGXServer`) | Technology Preview | Useful for prototyping and MCP discovery; keep out of strict SLA production paths until GA. |
| Legacy FMS Guardrails Orchestrator | Deprecated | Replaced by NVIDIA NeMo Guardrails (`nemoguardrails.trustyai.opendatahub.io`), built in Post #07. |

This 6-line pre-flight check became our standard opening ritual on every cluster:

```bash
P=rhods-operator; G="defaultChannel:|eus-"
oc get packagemanifest "$P" -o yaml | grep -E "$G"
oc explain hardwareprofile.spec | grep -E "^ +[a-zA-Z]+[[:space:]]+<"
T=vllm-cuda-runtime-template; NS=redhat-ods-applications
oc get template "$T" -n "$NS" -o yaml | grep -E "image:|runtime-version"
oc get secret -n openshift-ingress | grep -E "tls|cert"
```

> **Key Takeaway:** Checking live CRDs, templates, and official support tiers first prevents chasing renamed operators and separates GA serving primitives from Technology Preview tooling.

---

## 4. Setup Fixes #1–#2: Compute Rollouts & 8 GB VRAM Physics

Deploying declaratively onto our 8 vCPU / 8 GB SNO required six setup fixes (Symptom -> Cause -> Fix -> Check). We solve compute scheduling and VRAM limits first, then jump straight into the FP16 vs. W8A8-INT8 benchmark.

### Setup Fix #1: 8 vCPU Scheduling Wall & 1-GPU Rollout Deadlock

Symptom: After applying a broad DataScienceCluster, `default-dsc` stayed Ready False while 16 RHOAI pods piled up in Pending:

```text
Warning  FailedScheduling  default-scheduler  0/1 nodes are available: 1 Insufficient cpu.
preemption: 0/1 nodes are available: 1 No preemption victims found for incoming pod.
```

Cause: Node CPU requests sat at **7,494m (99%)**, even with 33 GiB RAM free and live CPU below 15%. Kubernetes schedules on declared CPU requests — on an 8 vCPU VM (7,500m allocatable), default Argo CD (~1,875m), its operator (~500m), three `rhods-operator` replicas (1,500m), and unused DSC modules filled the budget. During model updates, KServe's default RollingUpdate (`maxSurge: 1`) also keeps the old ReplicaSet holding `nvidia.com/gpu: 1` even while crashing, deadlocking the new pod in Pending.

Fix: Rather than hot-patching Deployments that Operator Lifecycle Manager (OLM) reverts, we applied declarative OLM tuning, pinned our operator CSV, trimmed unused DSC modules, and switched single-GPU predictors to Recreate:

- Placed `optional/00-lean-sno-gitops.yaml` in an SNO-only folder (multi-node clusters keep GitOps on infra nodes) to disable default Argo CD (+1,875m). We also pinned `rhods-operator` in `01-rhoai-operator.yaml` to `startingCSV: rhods-operator.3.5.6` with Manual approval and a 100m CPU request (+1,200m across 3 replicas), reclaiming **3,075m** declaratively (3,575m when removing the idle GitOps operator on a lab SNO). A fresh cluster with Manual approval requires approving the generated `InstallPlan` once.
- Enabled only four modules (dashboard, kserve, ogx, trustyai) as Managed in `02-rhoai-dsc.yaml`, setting the rest (including workbenches, +1,000m) to Removed.
- Set `requests.cpu: 50m`, `limits.cpu: "4"`, and **`deploymentStrategy: { type: Recreate }`** under `spec.predictor` in `05` and `05b`. In RawDeployment mode, Recreate terminates the old pod before scheduling its replacement — preventing 1-GPU deadlocks declaratively (with brief restart downtime).

Check: `oc describe node ai-0.ai.lab.local` dropped CPU requests well below 50%, `default-dsc` reached Ready True, and `deploy/llama-32-3b-instruct-predictor` reported strategy `Recreate`.

### Setup Fix #2: Upstream 20,000-Token Rejection & Exact vLLM 0.24.0 KV Math

Symptom: Launching FP16 Llama-3.2-3B-Instruct with the upstream 24 GB workshop flags (`--max-model-len=20000 --gpu-memory-utilization=0.95`, without `--enforce-eager`) failed during EngineCore startup inside 65 seconds. Rather than crashing blindly with a raw CUDA OOM, vLLM 0.24.0+rhaiv.16 halted cleanly inside `_check_enough_kv_cache_memory`:

```text
(EngineCore pid=1415) INFO ... Model loading took 6.04 GiB and 5.545593 seconds
(EngineCore pid=1415) INFO ... Available KV cache memory: 0.43 GiB
(EngineCore pid=1415) ValueError: To serve at least one request with the model's max seq len (20000),
(2.14 GiB KV cache is needed, which is larger than the available KV cache memory (0.43 GiB).
Based on the available memory, the estimated maximum model length is 4048.
```

Cause: Fitting an LLM onto fixed GPU memory comes down to four buckets: weights, PyTorch/CUDA runtime overhead, the KV cache, and optional CUDA Graph buffers. For Llama-3.2-3B-Instruct's Grouped-Query Attention (GQA) architecture (28 layers, 8 KV heads, 128 head_dim, K+V, FP16):

- Model weights (3.21B × 2 bytes): **6.04 GiB** measured live.
- KV cache per token: `2 × 28 × 8 × 128 × 2 bytes = 114,688 bytes` (**112 KiB/token**).
- Upstream 20,000-token minimum KV reservation: 20,000 × 112 KiB = 2,187.5 MiB (**2.14 GiB**) — well above the 0.43 GiB left after weights and runtime/CUDA Graph headroom on an 8,188 MiB card.

Fix: In `05-llama-32-3b-runtime-isvc.yaml`, we pinned the FP16 OCI ModelCar by immutable digest (`@sha256:86547525...`), added `deploymentStrategy: { type: Recreate }`, set `--max-model-len=2048`, `--gpu-memory-utilization=0.88`, and `--enforce-eager`, and kept the Llama 3.2 tool-calling template. Lab A1 sets `security.opendatahub.io/enable-auth: "false"` strictly as a single-user baseline — Post #02 locks this endpoint behind Kuadrant/Authorino auth and token quotas:

```yaml
# Excerpt from manifests/lab-a1/05-llama-32-3b-runtime-isvc.yaml
metadata:
  annotations:
    security.opendatahub.io/enable-auth: "false"  # Single-user baseline; auth in Post #02
spec:
  predictor:
    automountServiceAccountToken: false
    deploymentStrategy: { type: Recreate }
    model:
      storageUri: oci://quay.io/redhat-ai-services/modelcar-catalog@sha256:86547525f5ec2f1641215b7ee4bb1a591952ff7098b75461dfaae0477c46fbc4
      args:
        - --dtype=half
        - --max-model-len=2048
        - --gpu-memory-utilization=0.88
        - --enforce-eager
        - --enable-auto-tool-choice
        - --tool-call-parser=llama3_json
        - --chat-template=/opt/app-root/template/tool_chat_template_llama3.2_json.jinja
```

Check: Live vLLM 0.24.0+rhaiv.16 startup logs confirmed the exact residual KV budget:

```text
Model loading took 6.04 GiB and 7.023690 seconds
Available KV cache memory: 0.45 GiB
GPU KV cache size: 4,208 tokens
init engine (profile, create kv cache, warmup model) took 7.59 s
```

At 112 KiB/token, 0.45 GiB (461 MiB) holds **4,208 KV tokens** — barely 2.05× full 2,048-token concurrent requests inside 7,473 / 8,188 MiB (91.3%). Figure 3 maps all three memory layouts against the card's physical 8.0 GiB wall:

![VRAM allocation chart showing upstream 20K FP16 exceeding the 8.0 GiB RTX A1000 ceiling, tuned 2K FP16 leaving 0.45 GiB KV, and Red Hat W8A8-INT8 freeing +2.58 GiB for 3.03 GiB total KV cache](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/06a-vram-wall-chart.png?v=4)

*Figure 3: Live vLLM 0.24.0 VRAM layout against the 8.0 GiB card ceiling — upstream 20K context breaches pre-flight, while W8A8-INT8 frees +2.58 GiB (3.03 GiB total KV).*

---

## 5. Solving the 0.45 GiB KV Bottleneck: FP16 vs. Red Hat W8A8-INT8

### Why Run This A/B Test (And What Each Quantization Format Means)

Truncating FP16 context to 2,048 tokens gets the pod running, yet 6.04 GiB of weights leaves only 0.45 GiB for KV cache. Enterprise GPU teams hit this same wall at larger scale (fitting a 70B model onto an 80 GB GPU): when hardware is fixed, **can shrinking weights unlock real KV headroom and faster decoding?**

Three quantization formats matter on Red Hat OpenShift AI:

- **FP16 (16-bit float, 2 B/param):** Full-precision baseline, but 6.04 GiB of weights squeeze KV cache and stream ~6.4 GB across GDDR6 per token.
- **W8A8-INT8 (8-bit weights + activations, Red Hat llmcompressor):** Cuts weight storage by 43% (~1 B/param on quantized layers) and runs natively on NVIDIA Ampere (SM 8.6) INT8 Tensor Cores — freeing VRAM for KV cache while cutting memory traffic per token.
- **FP8 vs. W4A16:** Hardware FP8 needs Ada (SM 8.9) or Hopper (SM 9.0) Tensor Cores absent on Ampere. W4A16 (4-bit weights, 16-bit activations via Marlin/AWQ) shrinks weights further (~2.0 GiB) when extreme VRAM density matters most.

### Controlled Live Results Through Gateway API

**Test Conditions:** Single-GPU RTX A1000 (8 GB / 50 W), vLLM 0.24.0+rhaiv.16, `--max-model-len=2048 --gpu-memory-utilization=0.88 --enforce-eager`, sequential concurrency (C = 1), temperature 0.0, max_tokens 80, 58–67-token prompts (2 warm-up + 2 passes across 10 technical prompts = 20 measured requests) over persistent `--cacert` HTTPS through our ClusterIP Gateway API. Between runs, we swapped only the digest-pinned weight image from FP16 (`@sha256:86547525...`, `--dtype=half`) to Red Hat's W8A8-INT8 build (`@sha256:e03e3372...`, `--dtype=auto` for compressed-tensors).

![Controlled 20-request Gateway API A/B column chart comparing FP16 against Red Hat W8A8-INT8 on an 8 GB RTX A1000 showing decode rising from 28.02 to 41.95 tok/s and KV cache jumping from 4,208 to 28,384 tokens](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/06b-int8-speed-kv-chart.png?v=1)

*Figure 4: Controlled 20-request Gateway API comparison on the 8 GB RTX A1000 showing W8A8-INT8 lifting decode +49.7% (41.95 tok/s) and KV cache 6.75× (28,384 tokens).*

The table below summarizes the main metrics from `lab_a1_results.json` (n = 20, C = 1, 58–67 input tokens, 80 max output tokens):

| Metric | FP16 Baseline | Red Hat W8A8-INT8 | Observed Delta |
| :--- | ---: | ---: | :--- |
| Model Weights | 6.04 GiB | 3.45 GiB | **2.59 GiB smaller** (42.9% less) |
| KV Cache Pool | 0.45 GiB<br>(4,208 tok) | 3.03 GiB<br>(28,384 tok) | **+2.58 GiB / +24,176 tok**<br>(6.75× at 0.88 util) |
| Decode (p50 / p10) | 28.02 / 27.98 tok/s | 41.95 / 41.79 tok/s | **+49.7% faster** (1.50×) |
| TTFT (p50 / p95) | 49.3 / 75.1 ms | 44.8 / 59.3 ms | **9.1% lower p50**<br>(p95 = 2nd-slowest at n = 20) |
| Load & Thermal<br>(observed sample) | 5.5–7.0 s<br>58 -> 90°C | 2.3–2.6 s<br>54 -> 85°C | Single-load & 50 W burst<br>(not controlled) |

Two gains stand out, with one condition. First, cutting weight VRAM by 43% (2.59 GiB) added **+2.58 GiB (+24,176 tokens)** to the KV cache — enough KV cache on paper for the upstream 20,000-token context (2.14 GiB), though we tested at 2,048. The **6.75×** ratio is specific to `--gpu-memory-utilization=0.88`, because FP16 starts from a tiny 0.45 GiB floor; raising utilization to ~0.93 narrows the multiple to roughly 4× while keeping the same ~2.58 GiB gain. Second, single-stream decoding is mostly memory-bandwidth-bound on our 192 GB/s GDDR6 bus: every output token reads all model weights, so cutting weight bytes by 43% pushed decode speed to **41.95 tok/s** (+49.7%).

The enterprise condition is equally important: more aggressive quantization (INT8 or 4-bit) only wins in production when output quality stays inside the business's accuracy threshold. Post #03 tests FP16 vs. W8A8-INT8 across 411 Taiwan administrative law questions (30.7% vs. 29.4%, no significant drop detected, though 3B scores near 25% guessing so that exam alone does not clear INT8 for production).

Across this series, single-user TTFT varies (49.3 ms here vs. 80.3 ms in Post #02 and 144.4 ms in Post #03) because each test used different prompts, gateway layers, and prefix caching — so do not compare those baselines directly.

> **Give Each Model Variant Its Own Connection Secret**
>
> In `05b-llama-32-3b-int8-isvc.yaml`, we define a dedicated `llama-32-3b-instruct-int8` Secret and point `opendatahub.io/connections` at it. Reusing the FP16 connection causes the RHOAI 3.5 controller to overwrite `storageUri` on a fresh create and silently load FP16. We verified a full delete-and-recreate of `05b` live on the cluster, confirming fresh startup loaded 3.45 GiB of INT8 weights and 3.03 GiB (28,384 tokens) of KV cache.

---

## 6. Setup Fixes #3–#6: Playground, Gateway API, & Non-Root SCC

With compute rollouts and VRAM physics solved, four remaining setup fixes completed the declarative stack.

### Setup Fix #3: Playground HTTP 500 Without the TrustyAI CRD

Symptom: Direct `/v1/chat/completions` API calls returned HTTP 200 cleanly, yet opening Gen AI studio -> Playground and sending any prompt immediately threw `[http_500] HTTP error! status: 500`.

Cause: Inspecting `gen-ai-ui` logs in `redhat-ods-applications` exposed a hidden coupling: direct API calls hit vLLM alone, while the Playground backend unconditionally queries `nemoguardrails.trustyai.opendatahub.io`. Trimming `trustyai: Removed` deleted that CRD.

Fix & Check: Setting `trustyai: Managed` in `02-rhoai-dsc.yaml` registered the CRD in 20 seconds and cleared the HTTP 500.

### Setup Fix #4: Missing Max Tokens Slider in Playground (OGXServer Cap)

Symptom: Right after clearing the HTTP 500, the next Playground prompt returned:

```text
[invalid_prompt] max_tokens=4096 cannot be greater than max_model_len=max_total_tokens=2048.
```

Cause: Figure 1 shows Temperature and Streaming with no Max tokens slider. Under the hood, `OGXServer/lsd-genai-playground` (ogx.io/v1beta1, serverVersion 1.2.5.4+rhaiv.0) defaults to `VLLM_MAX_TOKENS_1: "4096"`, breaking `input_tokens + max_tokens <= max_model_len`.

Fix & Check: Create the Playground once in the RHOAI UI first (provisioning `genai-pgvector`, `genai-pgvector-credentials`, and `llama-stack-config`), then apply `06a-ogx-playground.yaml` to lock `VLLM_MAX_TOKENS_1: "1024"` (1,024 input + 1,024 output inside 2,048 ctx):

```yaml
# Excerpt from manifests/lab-a1/06a-ogx-playground.yaml (apply after UI Playground init)
apiVersion: ogx.io/v1beta1
kind: OGXServer
metadata: { name: lsd-genai-playground, namespace: my-first-model }
spec:
  distribution: { name: rh-dev }
  workload:
    overrides:
      env:
        - { name: VLLM_MAX_TOKENS_1, value: "1024" }
        # ... pgvector Secret ref & RHOAI auto-generated in-cluster HTTP env vars
```

### Setup Fix #5: LoadBalancer Pending -> ClusterIP Gateway API + HTTPRoute

Symptom: After installing Leader Worker Set (stable-v1.1) and Red Hat Connectivity Link (`rhcl-operator`, stable), our Envoy pod for `Gateway/openshift-ai-inference` started cleanly — yet the Gateway stayed stuck at Programmed False because its default LoadBalancer Service hung at Pending with no cloud load balancer.

Cause: On user-provisioned `platform: none` OpenShift clusters without MetalLB, nothing allocates external LoadBalancer IPs.

Fix: Mirroring RHOAI's own `data-science-gateway`, `08-llmd-gateway.yaml` prepares the Gateway API data plane in three steps (Lab A1 routes straight to a standard KServe InferenceService; llm-d with `LLMInferenceService` arrives in Post #02):

1. Pass a ConfigMap via `spec.infrastructure.parametersRef` forcing `spec.type: ClusterIP` on the Envoy Service.
2. Restrict route attachment via `allowedRoutes.namespaces.from: Selector` and front the Service with a passthrough OpenShift Route on port 443.
3. Attach `HTTPRoute/llama-32-3b-gateway-route` targeting `llama-32-3b-instruct-predictor` on port 80.

```yaml
# Excerpt from manifests/lab-a1/08-llmd-gateway.yaml (full file adds GatewayClass + Route)
kind: Gateway
metadata: { name: openshift-ai-inference, namespace: openshift-ingress }
spec:
  gatewayClassName: openshift-ai-inference
  infrastructure:
    parametersRef: { group: "", kind: ConfigMap, name: openshift-ai-inference-config }
  listeners:
    - name: https
      port: 443
      protocol: HTTPS
      hostname: inference-gateway.apps.ai.lab.local
      tls: { mode: Terminate, certificateRefs: [{ kind: Secret, name: router-certs-default }] }
      allowedRoutes:
        namespaces: { from: Selector, selector: { matchExpressions: [{ key: kubernetes.io/metadata.name, operator: In, values: [openshift-ingress, redhat-ods-applications, my-first-model] }] } }
---
kind: HTTPRoute # my-first-model -> llama-32-3b-instruct-predictor:80 (/v1)
spec:
  parentRefs: [{ name: openshift-ai-inference, namespace: openshift-ingress, sectionName: https }]
  rules: [{ matches: [{ path: { type: PathPrefix, value: /v1 } }], backendRefs: [{ name: llama-32-3b-instruct-predictor, port: 80 }] }]
```

Note two operational details. Scoping `allowedRoutes` by `kubernetes.io/metadata.name` prevents cross-namespace route hijacking (Red Hat Jira RHOAIENG-80360; clusters using Red Hat's `maas-gateway-access: "true"` label pair it with `oc label ns redhat-ods-applications maas-gateway-access=true` per RHOAIENG-83207). Also, verified TLS (`--cacert`) terminates at the Gateway; the final intra-cluster hop from Envoy to the predictor runs plain HTTP on port 80.

Check: `Gateway/openshift-ai-inference` flipped to Programmed True, the HTTPRoute reported Accepted True and ResolvedRefs True, and a `--cacert` HTTPS `GET /v1/models` returned HTTP 200 with llama-32-3b-instruct (Figure 8).

### Setup Fix #6: Non-Root PermissionError -> HF_HOME Under restricted-v2 SCC

Symptom: Even when loading strictly from a local ModelCar (`/mnt/models`), vLLM failed with `PermissionError` when Hugging Face libraries wrote cache files under `$HOME/.cache/huggingface`.

Cause: OpenShift 4.20 adds `restricted-v3` (`UserNamespaceLevel: RequirePodLevel`, requiring `hostUsers: false`) as its strictest built-in Security Context Constraint (SCC) alongside `restricted-v2`. Because our GPU predictor uses the NVIDIA device plugin without user-namespace isolation, OpenShift admits it under **restricted-v2** (`runAsUser: 1000860000`), mapping `$HOME` to read-only `/`.

Fix & Check: Setting `HF_HOME=/tmp/hf_home` on the `ServingRuntime` cleared the error with zero privilege escalation, paired with `automountServiceAccountToken: false` to keep unused API tokens out of the pod.

> **Key Takeaway:** Encoding Recreate rollouts, KV-cache bounds, digest-pinned ModelCars, ClusterIP Gateway API routing, and `HF_HOME=/tmp/hf_home` into plain Day-0 YAML turned six setup blockers into a repeatable standup.

---

## 7. Modular Declarative Layout & End-to-End Verification

Instead of burying CRD fields inside workshop Helm templates built to stamp out 25 student namespaces, Lab A1 uses numbered, secret-free YAML files plus one verified-TLS benchmark script:

```text
manifests/lab-a1/
├── optional/00-lean-sno-gitops.yaml # SNO-only: disables Argo CD (+1,875m)
├── 01-rhoai-operator.yaml           # Pins rhods-operator.3.5.6 + Manual
├── 02-rhoai-dsc.yaml                # Lean DSC (dashboard/kserve/ogx/trustyai)
├── 03-gpu-hardwareprofile.yaml      # HardwareProfile v1 (1x nvidia.com/gpu)
├── 04-my-first-model-ns-conn.yaml   # Namespace + digest-pinned FP16 Secret
├── 05-llama-32-3b-runtime-isvc.yaml # Digest-pinned FP16 + Recreate + HF_HOME
├── 05b-llama-32-3b-int8-isvc.yaml   # Optional A/B: INT8 Secret + Recreate ISVC
├── 06-mcp-servers.yaml + 06a-ogx-playground.yaml
├── 07-llmd-operators.yaml           # LWS stable-v1.1 + RHCL stable
├── 08-llmd-gateway.yaml             # ClusterIP Gateway + Route + HTTPRoute
└── 09-bench-a1-baseline.py + lab_a1_results.json
```

We verified every layer across the RHOAI 3.5.6 Console, MCP discovery, active-load `nvidia-smi`, and our live ClusterIP Gateway API HTTPRoute.

First, RHOAI 3.5.6 Projects -> Deployments confirmed `llama-32-3b-instruct` Ready on vLLM NVIDIA GPU ServingRuntime (v0.24.0 Latest) bound to `HardwareProfile/gpu-profile`:

![RHOAI 3.5.6 Projects Deployments tab showing llama-32-3b-instruct Ready on NVIDIA RTX A1000 8GB](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/02-rhoai35-deployments-ready.png)

*Figure 5: RHOAI 3.5.6 Projects -> my-first-model -> Deployments confirming llama-32-3b-instruct Ready on vLLM v0.24.0 bound to the RTX A1000 HardwareProfile.*

Opening Settings -> MCP inside Gen AI Playground confirmed zero-secret discovery of our declarative `GitHub-MCP-Server` ConfigMap (calling remote GitHub tools needs a personal access token; Post #08 builds a zero-internet PostgreSQL MCP server):

![RHOAI 3.5.6 Gen AI Playground MCP tab showing GitHub-MCP-Server discovered](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/03-playground-mcp-settings.png)

*Figure 6: Gen AI Playground Settings -> MCP discovering GitHub-MCP-Server declaratively from ConfigMap gen-ai-aa-mcp-servers alongside interactive streaming.*

Checking `nvidia-smi` inside the GPU Operator driver pod **during active load** (P0, 100% GPU-Util) validated 7,479 / 8,188 MiB VRAM (VLLM::EngineCore 7,470 MiB) and real thermal rise under the 50 W cap — 72°C mid-burst in Figure 7, climbing to 85°C (INT8) and 90°C (FP16) over sustained bursts (vs. 54–58°C idle P8):

![Live active-load nvidia-smi showing 100% GPU-Util, P0 state, 72C mid-burst, and 7,479 of 8,188 MiB VRAM on NVIDIA RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/04-nvidia-smi-vram-60c.png?v=3)

*Figure 7: Live nvidia-smi captured under active 100% GPU-Util (P0, 39% fan, 72°C mid-burst, 50 W cap) holding 7,479 / 8,188 MiB (VLLM::EngineCore 7,470 MiB).*

Finally, running `09-bench-a1-baseline.py --verify` confirmed our ClusterIP Gateway (Programmed True), attached HTTPRoute (Accepted True, ResolvedRefs True), and `--cacert` HTTPS `GET /v1/models` reply returning HTTP 200 for llama-32-3b-instruct. It also verified non-root restricted-v2 SCC compliance with `HF_HOME=/tmp/hf_home` alongside OpenShift 4.20's built-in restricted-v3 (Figure 8):

![Terminal verification showing ClusterIP Gateway Programmed True, attached HTTPRoute Accepted True, verified-TLS HTTP 200, and restricted-v2 SCC](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/05-llmd-gateway-clusterip.png?v=4)

*Figure 8: Live end-to-end verification of the ClusterIP Gateway, attached HTTPRoute, --cacert HTTPS 200 /v1/models reply, and restricted-v2 SCC (HF_HOME=/tmp/hf_home).*

---

## 8. From 8 GB Testbed Physics to Enterprise Production

Every pattern we validated on this single node maps directly onto multi-GPU enterprise OpenShift AI deployments:

| Layer | 8 GB ESXi SNO Pattern | Enterprise Production Pattern |
| :--- | :--- | :--- |
| Compute & Rollouts | 8 vCPU lab SNO, lean 4-module DSC, Manual CSV pin, Recreate strategy | Supported multi-node infra/worker/GPU MachineSets (or >=32 CPU / 128 GiB SNO) with LimitRanges and PDBs |
| GPU & Quantization | FP16 vs. Red Hat W8A8-INT8 (+2.58 GiB KV, +49.7% decode) | W8A8-INT8 (Ampere) or FP8 / W4A16 (Hopper/Blackwell) 70B+ via Red Hat AI Inference Server + llm-d |
| Gateway / Ingress | ClusterIP `parametersRef` Gateway API + passthrough Route + HTTPRoute | MetalLB (BGP/L2) or Cloud NLB fronted by Kuadrant/Authorino + Limitador + `LLMInferenceService` |
| Storage & ModelCar | LVMS (`lvms-vg1`) + digest-pinned `modelcar-catalog` | OpenShift Data Foundation (ODF) + internal Quay/Harbor mirrored `registry.redhat.io/rhelai1/` ModelCars |

> **Production Guardrails Beyond This Benchmark**
>
> - **Auth & End-to-End TLS:** Lab A1 leaves auth off and uses plain HTTP from Gateway to pod; production adds Kuadrant/Authorino auth, Limitador quotas, and in-cluster TLS (Post #02).
> - **Accuracy Gate:** Our W8A8-INT8 benchmark proves serving physics only; production runs task-level accuracy evals using the EvalHub method in Post #03 before promoting quantized weights.
> - **Thermal & Concurrency Soak:** Compact 50 W cards reach 85–90°C under sustained load; datacenter GPUs still require soak testing (Post #03) before publishing SLAs.

### Day-0 Production Checklist

1. **Inspect live schemas first:** Check `oc explain`, `vllm-cuda-runtime-template`, and RHOAI support tiers before applying older manifests.
2. **Pin CSVs, digests, and connections:** Set `startingCSV` + Manual approval, `@sha256:...` digests on `storageUri`, and a separate connection Secret per model variant.
3. **Budget KV cache, then quantize for silicon:** Compute 2 × layers × kv_heads × head_dim × bytes; match quantization to hardware (W8A8-INT8 on Ampere; FP8 on Ada/Hopper+).
4. **Set `Recreate` on single-GPU predictors:** Use `deploymentStrategy: { type: Recreate }` in RawDeployment so updates never deadlock on `nvidia.com/gpu: 1`.
5. **Prove the Gateway API end-to-end:** Attach an HTTPRoute and verify a `--cacert` HTTPS 200 reply rather than stopping at Gateway Programmed True.

---

## What's Next & Join the Conversation

We now have a digest-pinned, verified-TLS Gateway API endpoint running at **28.02 tok/s** (FP16) and **41.95 tok/s** (Red Hat W8A8-INT8, +2.58 GiB KV cache). That raises the next enterprise question: **how do we turn this single-user endpoint into a governed, multi-tenant service, with per-user token limits and one gateway for both our local model and an external 120B model?**

If you've sized vLLM or Gateway API on edge or on-premises GPUs, which caught your team first — KV-cache sizing, single-GPU rollout deadlocks, or LoadBalancer Pending? Let's compare notes in the comments.

**Series Navigation:** *Part 01 (You are here)* · **[Next: Post #02 — Where Token Limits Break: Governing Hybrid AI on OpenShift AI 3.5 ->](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [OpenShift AI 3.5 on an 8 GB GPU: 6 Setup Fixes and a 50% Faster INT8 Model](https://michlin0825.github.io/showroom-to-bare-metal/track-a/01-rhoai35-rtx-a1000/)
- **Reproducible Code & Manifests:** All modular, secret-free YAML manifests, `09-bench-a1-baseline.py`, and recorded `lab_a1_results.json` telemetry live in **[`manifests/lab-a1/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a1)**.
