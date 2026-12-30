---
title: "OpenShift AI 3.5 on an 8 GB GPU: 6 Setup Fixes and a 50% Faster INT8 Model"
published: true
description: "Six declarative on-premises OpenShift AI 3.5.6 fixes plus a live FP16 vs. Red Hat W8A8-INT8 benchmark (28.02 to 41.95 tok/s, +2.58 GiB KV cache) through a ClusterIP Gateway API HTTPRoute."
tags: openshift, ai, kubernetes, llm
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/01-cover.png?v=6
---

Red Hat's workshop model wouldn't start on our GPU. It needed 2.14 GiB of cache memory, and we had 0.43. That was the first of six things that broke when we moved a cloud AI workshop onto one $3,000 machine.

In this walkthrough, we rebuilt Red Hat's OpenShift AI 3.5 workshop declaratively on an on-premises Single-Node OpenShift (SNO) 4.20 VM running on ESXi 8 with PCIe GPU passthrough, 8 vCPUs, 8 GB of VRAM, and no cloud load balancer. Across 20 verified-TLS streaming requests through a ClusterIP Gateway API HTTPRoute, tuned FP16 Llama-3.2-3B-Instruct delivered **28.02 tok/s** median decode at 49.3 ms p50 Time-to-First-Token (TTFT), while Red Hat's digest-pinned W8A8-INT8 ModelCar reached **41.95 tok/s** (+49.7%) and added **+2.58 GiB** of KV cache, or +24,176 tokens.

*(Part 01 of our "Showroom to Bare Metal" series — written to stand completely on its own.)*

---

## 1. Why Rebuild a Cloud Workshop on an 8 GB On-Premises Node?

Red Hat's official OpenShift AI (RHOAI) 3.x showcase, `rhpds/redhat-openshift-ai-3-showroom`, runs on a 24 GB AWS NVIDIA A10G node to serve an OCI ModelCar on vLLM via KServe RawDeployment — standard Kubernetes Deployments without Knative Serving. It pairs that serving path with Gen AI Studio Playground, powered by Red Hat's Technology Preview OGX engine with Model Context Protocol (MCP) tools, and lays the Kubernetes Gateway API groundwork for Post #02.

Production clusters run multi-GPU L40S, H100, H200, or B200 servers rather than an 8 GB card, yet hit identical physics once 70B+ models, scheduling budgets, and on-premises ingress without a cloud load balancer enter the picture.

> **Testbed & Sizing Disclosure**
>
> - Hardware: ESXi 8.0 U3e Free passing an 8 GB, 50 W NVIDIA RTX A1000 via PCIe DirectPath to an SNO 4.20 VM running Kubernetes v1.33.13, 8 vCPUs with 7,500m allocatable, 52 GB RAM, `platform: none`, and RHOAI 3.5.6 on the `eus-3.5` Extended Update Support channel.
> - Support Boundary: Intentionally below Red Hat's **32 CPUs / 128 GiB RAM** minimum for OpenShift AI 3.5 SNO — lab-only sizing, not a production footprint.

Once we respected those VRAM and scheduling bounds, this 50 W card delivered responsive interactive chat inside Gen AI Playground:

![RHOAI 3.5.6 Gen AI Playground running Llama-3.2-3B-Instruct at 117 ms TTFT and 1.46 s total on an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/01-playground-50tps-hero.png)

*Figure 1: Live RHOAI 3.5.6 Gen AI Playground serving Llama-3.2-3B-Instruct at 117 ms single-prompt TTFT and 1.46 s wall time on an 8 GB RTX A1000, showing no Max tokens slider.*

Watch one metric trap in Figure 1: the Playground's 70 T/s badge divides *combined* prompt, template, and completion tokens — 102 total — by 1.46 s wall time, whereas completion-only FP16 decode is 28.02 tok/s in Section 5.

> **Key Takeaway:** Running on an 8 vCPU and 8 GB ESXi SNO forced the exact vLLM memory math, scheduling budgets, and Gateway API routing mechanics that carry onto enterprise GPU clusters.

---

## 2. Two Serving Paths onto One GPU

Browser chat enters OpenShift AI's `data-science-gateway` and routes through OGX Playground directly to the predictor on port 8080, while API clients take our ClusterIP Gateway API and attached HTTPRoute to the same KServe vLLM pod and RTX A1000:

![Architecture diagram of Red Hat OpenShift AI 3.5.6 on on-premises ESXi SNO showing interactive OGX Playground and ClusterIP Gateway API HTTPRoute paths onto an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/00-architecture-diagram.png?v=9)

*Figure 2: Lab A1 topology on on-premises OpenShift 4.20 SNO separating the interactive OGX Playground path on top from the ClusterIP Gateway API data plane below.*

Comparing the hosted workshop against our constrained SNO explains why unmodified manifests fail to start:

| Constraint | Upstream Cloud Sandbox | On-Premises ESXi SNO | Platform Impact |
| :--- | :--- | :--- | :--- |
| GPU VRAM | 24 GB NVIDIA A10G | **8 GB (8,188 MiB) RTX A1000** | Default `--max-model-len=20000` fails vLLM pre-flight KV check: 2.14 GiB needed vs. 0.43 GiB free. |
| vCPU Budget | 16–32+ vCPUs multi-node | **8 vCPU**, 7,500m allocatable | Default DataScienceCluster plus idle GitOps saturate 99% of node CPU requests. |
| Storage CSI | Cloud EBS gp3 | LVM Storage (LVMS, `lvms-vg1`) | Local NVMe thin-pool with zero external SAN required. |
| Ingress / LB | AWS ELB / NLB | `platform: none`, no cloud LB | Default Gateway Service hangs indefinitely at LoadBalancer Pending. |

Setup Fix #1 reflects deliberate lab undersizing, while Fixes #2 through #6 stem from cloud defaults assuming spare VRAM and a load-balancer controller. Before applying manifests, we checked live RHOAI 3.5.6 for schema drift.

---

## 3. Shift-Left Schema Check: RHOAI 3.5.6 Drift & Support Tiers

Older RHOAI 3.0 and 3.3 workshops target moved APIs and images. A 10-second check against live **RHOAI 3.5.6** caught six shifts upfront:

| Layer | Older Workshop (3.0 / 3.3) | Live RHOAI 3.5.6 Reality |
| :--- | :--- | :--- |
| Playground Operator | `llamastackoperator: Managed` | Replaced by `ogx: Managed`, using OGXServer v1beta1 and pgvector 0.8.7. |
| HardwareProfile API | `infrastructure.opendatahub.io/v1alpha1` | Graduated to `infrastructure.opendatahub.io/v1`. |
| vLLM Runtime Image | Pinned RHOAI 3.0 v0.9.1.0 SHA | Moved to `registry.redhat.io/rhaii/vllm-cuda-rhel9`, v0.24.0+rhaiv.16. |
| Guardrails Default | FMS Guardrails Orchestrator | Legacy FMS deprecated; NVIDIA NeMo Guardrails is the recommended path. |
| Gateway TLS Secret | Hardcoded `default-gateway-tls` | Fresh SNO ships `router-certs-default` in `openshift-ingress`. |
| Dashboard Labels | Projects -> Models, Started | Renamed to Projects -> Deployments with a green Ready badge. |

Per the official [Red Hat OpenShift AI 3.5 Release Notes](https://docs.redhat.com/en/documentation/red_hat_openshift_ai_self-managed/3.5/html/3.5_release_notes/index), Lab A1 spans three explicit support tiers:

| Component | Support Tier (RHOAI 3.5) | Lab vs. Production Note |
| :--- | :--- | :--- |
| KServe RawDeployment, `eus-3.5`, OCI ModelCar, Gateway API | Generally Available (GA) | Lab A1 builds the Gateway and HTTPRoute layer; llm-d, Kubernetes-native distributed LLM routing via LLMInferenceService, arrives in Post #02. Production mirrors `registry.redhat.io/rhelai1/` ModelCars to internal Quay or Harbor. |
| OGX & Gen AI Studio Playground | Technology Preview | Useful for prototyping and MCP discovery; keep out of strict SLA production paths until GA. |
| Legacy FMS Guardrails Orchestrator | Deprecated | Replaced by NVIDIA NeMo Guardrails, built in Post #07. |

This 6-line pre-flight check became our opening ritual on every cluster:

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

Deploying declaratively onto our 8 vCPU and 8 GB SNO required six setup fixes. We solve compute scheduling and VRAM limits first, then jump straight into the FP16 vs. W8A8-INT8 benchmark.

### Setup Fix #1: 8 vCPU Scheduling Wall & 1-GPU Rollout Deadlock

Symptom: After applying a broad DataScienceCluster, `default-dsc` stayed Ready False while 16 RHOAI pods piled up in Pending:

```text
Warning  FailedScheduling  default-scheduler  0/1 nodes are available: 1 Insufficient cpu.
preemption: 0/1 nodes are available: 1 No preemption victims found for incoming pod.
```

Cause: Node CPU requests hit **7,494m (99%)**, even with 33 GiB RAM free and live CPU below 15%. Kubernetes schedules on declared CPU requests, so default Argo CD, three `rhods-operator` replicas, and unused modules filled our 7,500m budget. During model updates, KServe's default RollingUpdate with `maxSurge: 1` also keeps the old ReplicaSet holding `nvidia.com/gpu: 1` even while crashing, deadlocking the new pod in Pending.

Fix: Rather than hot-patching Deployments that Operator Lifecycle Manager (OLM) reverts, we tuned the OLM Subscription, pinned our ClusterServiceVersion (CSV), trimmed unused modules, and switched single-GPU predictors to Recreate:

- We reclaimed **3,075m** declaratively by disabling default Argo CD on SNO via `optional/00-lean-sno-gitops.yaml` and tuning `rhods-operator` in `01-rhoai-operator.yaml` via `Subscription.spec.config.resources`. Cutting 500m to 100m across 3 replicas freed 1,200m, while `startingCSV: rhods-operator.3.5.6` with Manual approval pins the operator after one initial InstallPlan approval; the full millicore breakdown lives in `manifests/lab-a1/README.md`.
- We enabled only dashboard, kserve, ogx, and trustyai as Managed in `02-rhoai-dsc.yaml`, setting unused modules to Removed.
- We set `requests.cpu: 50m`, `limits.cpu: "4"`, and **`deploymentStrategy: { type: Recreate }`** under `spec.predictor` in our FP16 and INT8 InferenceService manifests: files 05 and 05b. Recreate terminates the old pod before scheduling its replacement, preventing 1-GPU deadlocks with brief restart downtime.

Check: `oc describe node ai-0.ai.lab.local` dropped CPU requests below 50%, `default-dsc` reached Ready True, and `deploy/llama-32-3b-instruct-predictor` reported strategy Recreate.

### Setup Fix #2: Upstream 20,000-Token Rejection & Exact vLLM 0.24.0 KV Math

Symptom: Launching FP16 Llama-3.2-3B-Instruct with the upstream 24 GB workshop flags — `--max-model-len=20000` and `--gpu-memory-utilization=0.95`, without `--enforce-eager` — failed inside 65 seconds. Rather than crashing with a raw CUDA OOM, vLLM 0.24.0+rhaiv.16 halted cleanly inside `_check_enough_kv_cache_memory`:

```text
(EngineCore pid=1415) INFO ... Model loading took 6.04 GiB and 5.545593 seconds
(EngineCore pid=1415) INFO ... Available KV cache memory: 0.43 GiB
(EngineCore pid=1415) ValueError: To serve at least one request with the model's max seq len (20000),
(2.14 GiB KV cache is needed, which is larger than the available KV cache memory (0.43 GiB).
Based on the available memory, the estimated maximum model length is 4048.
```

Cause: GPU memory splits into four buckets: weights, PyTorch and CUDA runtime overhead, the KV cache, and optional CUDA Graph buffers. Llama-3.2-3B-Instruct uses Grouped-Query Attention (GQA) with 28 layers, 8 KV heads, 128 head_dim, K+V tensors, and 2-byte FP16 precision:

- Model weights at 3.21B × 2 bytes: **6.04 GiB** measured live.
- KV cache per token: `2 × 28 × 8 × 128 × 2 bytes = 114,688 bytes`, or **112 KiB/token**.
- Upstream 20,000-token minimum KV reservation: 20,000 × 112 KiB = 2,187.5 MiB, or **2.14 GiB** — far above the 0.43 GiB remaining on an 8,188 MiB card.

Fix: In `05-llama-32-3b-runtime-isvc.yaml`, we pinned the FP16 ModelCar by digest (`@sha256:86547525...`), added `deploymentStrategy: { type: Recreate }`, and set `--max-model-len=2048`, `--gpu-memory-utilization=0.88`, and `--enforce-eager` — skipping CUDA Graph buffers to reclaim ~0.6 GiB despite the lower 0.88 cap. Lab A1 sets `security.opendatahub.io/enable-auth: "false"` strictly as a single-user baseline before Post #02 adds Kuadrant auth:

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

Check: Startup logs confirmed the residual KV budget rose from 0.43 GiB to 0.45 GiB once `--enforce-eager` dropped CUDA Graph buffers:

```text
Model loading took 6.04 GiB and 7.023690 seconds
Available KV cache memory: 0.45 GiB
GPU KV cache size: 4,208 tokens
init engine (profile, create kv cache, warmup model) took 7.59 s
```

At 112 KiB/token, 0.45 GiB — 461 MiB — holds **4,208 KV tokens**, barely 2.05× full 2,048-token requests. Total GPU allocation is 7,473 / 8,188 MiB, or 91.3%: the 88% PyTorch pool plus ~270 MiB of CUDA driver context. Figure 3 maps all three memory layouts against the card's 8.0 GiB wall:

![VRAM allocation chart showing upstream 20K FP16 exceeding the 8.0 GiB RTX A1000 ceiling, tuned 2K FP16 leaving 0.45 GiB KV, and Red Hat W8A8-INT8 freeing +2.58 GiB for 3.03 GiB total KV cache](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/06a-vram-wall-chart.png?v=4)

*Figure 3: Live vLLM 0.24.0 VRAM layout against the 8.0 GiB card ceiling: upstream 20K context breaches pre-flight, while W8A8-INT8 frees +2.58 GiB for 3.03 GiB total KV.*

---

## 5. Solving the 0.45 GiB KV Bottleneck: FP16 vs. Red Hat W8A8-INT8

### Why Run This A/B Test

Truncating FP16 context to 2,048 tokens gets the pod running, yet 6.04 GiB of weights leaves just 0.45 GiB for KV cache. Enterprise teams hit this same wall fitting 70B models onto 80 GB GPUs, where three formats matter on OpenShift AI:

- **FP16 (2 B/param):** Full-precision baseline consuming 6.04 GiB VRAM and streaming ~6.4 GB across GDDR6 per token.
- **W8A8-INT8 (Red Hat llmcompressor):** Cuts weights 43% — not 50%, because embeddings and norm layers stay FP16 — and runs natively on NVIDIA Ampere (SM 8.6) INT8 Tensor Cores.
- **FP8 & W4A16:** Hardware FP8 needs Ada (SM 8.9) or Hopper (SM 9.0) silicon absent on Ampere, while W4A16 — AWQ 4-bit weights unpacked by fused Marlin CUDA kernels — shrinks weights to ~2.0 GiB when VRAM density dominates.

### Controlled Live Results Through Gateway API

**Test Conditions:** RTX A1000 8 GB / 50 W, vLLM 0.24.0+rhaiv.16, `--max-model-len=2048 --gpu-memory-utilization=0.88 --enforce-eager`, concurrency C = 1, temperature 0.0, max_tokens 80, and 58–67-token prompts across 2 warm-up plus 20 measured requests over verified `--cacert` HTTPS via ClusterIP Gateway API. Between runs, we swapped only the digest-pinned ModelCar from FP16 (`@sha256:86547525...`, `--dtype=half`) to Red Hat's W8A8-INT8 image (`@sha256:e03e3372...`), passing `--dtype=auto` so vLLM reads Red Hat's `compressed-tensors` INT8 schema from `config.json`.

![Controlled 20-request Gateway API A/B column chart comparing FP16 against Red Hat W8A8-INT8 on an 8 GB RTX A1000 showing decode rising from 28.02 to 41.95 tok/s and KV cache jumping from 4,208 to 28,384 tokens](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/06b-int8-speed-kv-chart.png?v=1)

*Figure 4: Controlled 20-request Gateway API comparison on the 8 GB RTX A1000 showing W8A8-INT8 lifting decode +49.7% to 41.95 tok/s and KV cache 6.75× to 28,384 tokens.*

The table below summarizes `lab_a1_results.json` at n = 20, C = 1, 58–67 input tokens, and 80 max output tokens:

| Metric | FP16 Baseline | Red Hat W8A8-INT8 | Observed Delta |
| :--- | ---: | ---: | :--- |
| Model Weights | 6.04 GiB | 3.45 GiB | **2.59 GiB smaller** (42.9% less) |
| KV Cache Pool | 0.45 GiB<br>(4,208 tok) | 3.03 GiB<br>(28,384 tok) | **+2.58 GiB / +24,176 tok**<br>(6.75× at 0.88 util) |
| Decode (p50 / p10) | 28.02 / 27.98 tok/s | 41.95 / 41.79 tok/s | **+49.7% faster** (1.50×) |
| TTFT (p50 / p95) | 49.3 / 75.1 ms | 44.8 / 59.3 ms | **9.1% lower p50**<br>(p95 = 2nd-slowest at n = 20) |
| Load & Thermal<br>(observed sample) | 5.5–7.0 s<br>58 -> 90°C | 2.3–2.6 s<br>54 -> 85°C | Single-load & 50 W burst<br>(not controlled) |

Two gains stand out, with one caveat. Cutting weight VRAM by 43% — 2.59 GiB — added **+2.58 GiB (+24,176 tokens)** to the KV cache, enough on paper for the upstream 20,000-token context of 2.14 GiB though we tested at 2,048. That **6.75×** ratio reflects our 0.88 utilization cap and 0.45 GiB FP16 floor; raising utilization to ~0.93 narrows the multiple to ~4× with the same ~2.58 GiB gain. Because single-stream decoding is memory-bandwidth-bound on our 192 GB/s GDDR6 bus, streaming 43% fewer weight bytes lifted decode speed to **41.95 tok/s** (+49.7%).

Quantization still requires an accuracy gate before production promotion. Post #03 tests FP16 vs. W8A8-INT8 across 411 Taiwan administrative law questions — 30.7% vs. 29.4%, with no significant drop detected — though a 3B model scores near 25% guessing, so that exam alone does not clear INT8 for production.

Single-user TTFT also varies across this series — 49.3 ms here vs. 80.3 ms in Post #02 and 144.4 ms in Post #03 — because prompts, gateways, and prefix caching differ, so do not compare those baselines directly.

> **Give Each Model Variant Its Own Connection Secret**
>
> In `05b-llama-32-3b-int8-isvc.yaml`, we define a dedicated `llama-32-3b-instruct-int8` Secret and point `opendatahub.io/connections` at it. RHOAI Connection Secrets store the OCI model URI itself, so reusing the FP16 Secret overwrites `storageUri` on create and silently loads FP16. A full delete-and-recreate of file 05b confirmed fresh startup loaded 3.45 GiB of INT8 weights and 3.03 GiB — 28,384 tokens — of KV cache.

---

## 6. Setup Fixes #3–#6: Playground, Gateway API, & Non-Root SCC

With compute rollouts and VRAM physics solved, four remaining setup fixes completed the declarative stack.

### Setup Fix #3: Playground HTTP 500 Without the TrustyAI CRD

Symptom: Direct `/v1/chat/completions` calls returned HTTP 200, yet sending any prompt in Gen AI studio -> Playground threw `[http_500] HTTP error! status: 500`.

Cause: Inspecting `gen-ai-ui` logs showed that the Playground backend unconditionally queries `nemoguardrails.trustyai.opendatahub.io`, which trimming `trustyai: Removed` deleted.

Fix & Check: Setting `trustyai: Managed` in `02-rhoai-dsc.yaml` registered the CRD in 20 seconds and cleared the HTTP 500.

### Setup Fix #4: Missing Max Tokens Slider in Playground

Symptom: Right after clearing the HTTP 500, the next Playground prompt returned:

```text
[invalid_prompt] max_tokens=4096 cannot be greater than max_model_len=max_total_tokens=2048.
```

Cause: Figure 1 shows no Max tokens slider. Under the hood, `OGXServer/lsd-genai-playground` on `ogx.io/v1beta1` defaults to `VLLM_MAX_TOKENS_1: "4096"`, breaking `input_tokens + max_tokens <= max_model_len`.

Fix & Check: Initialize the Playground once in the RHOAI UI so RHOAI creates `genai-pgvector`, `genai-pgvector-credentials`, and `llama-stack-config`, then apply `06a-ogx-playground.yaml` to cap `VLLM_MAX_TOKENS_1: "1024"` inside our 2,048 context:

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

Symptom: After installing Leader Worker Set on stable-v1.1 — installed upfront for Post #02's multi-node llm-d stack — and Red Hat Connectivity Link (`rhcl-operator`, stable), our Envoy pod for `Gateway/openshift-ai-inference` started, yet the Gateway stayed Programmed False with its LoadBalancer Service stuck Pending.

Cause: On user-provisioned `platform: none` OpenShift clusters without MetalLB, nothing allocates external LoadBalancer IPs.

Fix: Mirroring `data-science-gateway`, `08-llmd-gateway.yaml` builds the Gateway API data plane in three steps, routing to our standard KServe InferenceService before llm-d arrives in Post #02:

1. Pass a ConfigMap via `spec.infrastructure.parametersRef` forcing `spec.type: ClusterIP` on the Envoy Service.
2. Scope attachment via `allowedRoutes.namespaces.from: Selector` and front the Service with a passthrough OpenShift Route on port 443, where OpenShift HAProxy forwards raw TLS by SNI straight to Envoy.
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

Scoping `allowedRoutes` by `kubernetes.io/metadata.name` closes Red Hat Jira RHOAIENG-80360: leaving `from: All` lets any tenant hijack `/v1`. Verified TLS (`--cacert`) terminates at the Gateway, while the intra-cluster Envoy-to-predictor hop runs plain HTTP on port 80.

Check: `Gateway/openshift-ai-inference` flipped to Programmed True, the HTTPRoute reported Accepted True and ResolvedRefs True, and a `--cacert` HTTPS `GET /v1/models` returned HTTP 200 with llama-32-3b-instruct, shown in Figure 6.

### Setup Fix #6: Non-Root PermissionError -> HF_HOME Under restricted-v2 SCC

Symptom: Even when loading from a local ModelCar at `/mnt/models`, vLLM failed with `PermissionError` when Hugging Face libraries wrote cache files under `$HOME/.cache/huggingface`.

Cause: OpenShift admits our GPU predictor under the restricted-v2 Security Context Constraint (SCC) with arbitrary UID 1000860000, absent from `/etc/passwd`, so `$HOME` falls back to read-only `/`.

Fix & Check: Setting `HF_HOME=/tmp/hf_home` on the ServingRuntime cleared the error with zero privilege escalation, paired with `automountServiceAccountToken: false` to keep unused API tokens out of the pod.

> **Key Takeaway:** Encoding Recreate rollouts, KV-cache bounds, digest-pinned ModelCars, ClusterIP Gateway API routing, and `HF_HOME=/tmp/hf_home` into plain Day-0 YAML turned six setup blockers into a repeatable standup.

---

## 7. End-to-End Verification: Active GPU Load & Gateway CLI

All eleven numbered Lab A1 manifests, the benchmark script, and archived Console screenshots for Deployments Ready and MCP discovery live in `manifests/lab-a1/README.md`. Here we verify our two bare-metal proof points: active GPU memory under load and verified-TLS Gateway API routing.

Checking `nvidia-smi` under active 100% GPU-Util in P0 state confirmed 7,479 / 8,188 MiB VRAM with VLLM::EngineCore at 7,470 MiB and 72°C mid-burst under the 50 W cap, climbing to 85°C in INT8 and 90°C in FP16 over sustained runs:

![Live active-load nvidia-smi showing 100% GPU-Util, P0 state, 72C mid-burst, and 7,479 of 8,188 MiB VRAM on NVIDIA RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/04-nvidia-smi-vram-60c.png?v=3)

*Figure 5: Live nvidia-smi captured under active 100% GPU-Util in P0 state at 39% fan, 72°C mid-burst, and 50 W cap, holding 7,479 / 8,188 MiB VRAM.*

Running `09-bench-a1-baseline.py --verify` then proved our Programmed ClusterIP Gateway, Accepted HTTPRoute with ResolvedRefs True, `--cacert` HTTPS 200 `/v1/models` reply, and non-root restricted-v2 SCC compliance with `HF_HOME=/tmp/hf_home`:

![Terminal verification showing ClusterIP Gateway Programmed True, attached HTTPRoute Accepted True, verified-TLS HTTP 200, and restricted-v2 SCC](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/05-llmd-gateway-clusterip.png?v=4)

*Figure 6: Live end-to-end verification of the ClusterIP Gateway, attached HTTPRoute, --cacert HTTPS 200 /v1/models reply, and restricted-v2 SCC with HF_HOME=/tmp/hf_home.*

---

## 8. From 8 GB Testbed Physics to Enterprise Production

Every fix proven on this node carries onto multi-GPU OpenShift AI clusters once four production guardrails close the deliberate lab shortcuts.

> **Production Guardrails Beyond This Benchmark**
>
> - **Ingress, Auth, & End-to-End TLS:** Lab A1 leaves auth off and uses plain HTTP from Gateway to pod; production deploys MetalLB or Cloud NLB fronting Gateway API, enforced by Kuadrant auth and token-limit policies, with in-cluster TLS in Post #02.
> - **Accuracy Gate:** Our W8A8-INT8 benchmark proves serving physics only; production runs task-level evaluations with Red Hat TrustyAI's EvalHub evaluation harness in Post #03 before promoting quantized weights.
> - **Thermal & Concurrency Soak:** Compact 50 W cards reach 85–90°C under load; datacenter GPUs still require concurrency soak testing in Post #03 before publishing SLAs.
> - **Cluster Sizing & Model Mirrors:** Replace our 8 vCPU lab SNO with supported multi-node GPU MachineSets — or at least 32 CPUs and 128 GiB RAM on SNO — mirroring `registry.redhat.io/rhelai1/` ModelCars into internal Quay or Harbor.

### Day-0 Production Checklist

1. **Inspect live schemas first:** Check `oc explain`, `vllm-cuda-runtime-template`, and RHOAI support tiers before applying older manifests.
2. **Pin CSVs, digests, and connections:** Set `startingCSV` with Manual approval, `@sha256:...` digests on `storageUri`, and a separate connection Secret per variant.
3. **Budget KV cache, then quantize for silicon:** Compute 2 × layers × kv_heads × head_dim × bytes; pick W8A8-INT8 on Ampere or FP8 on Ada and Hopper+.
4. **Set Recreate on single-GPU predictors:** Use `deploymentStrategy: { type: Recreate }` in RawDeployment so updates never deadlock on `nvidia.com/gpu: 1`.
5. **Prove the Gateway API end-to-end:** Attach an HTTPRoute and verify a `--cacert` HTTPS 200 reply rather than stopping at Gateway Programmed True.

---

## What's Next & Join the Conversation

We now have a digest-pinned, verified-TLS Gateway API endpoint backed by a quantized local model with ample KV headroom. Next up: **how do we turn this single-user endpoint into a governed, multi-tenant service with per-user token limits and one gateway spanning our local GPU and an external 120B model?**

If you've sized vLLM or Gateway API on edge or on-premises GPUs, which caught your team first — KV-cache sizing, single-GPU rollout deadlocks, or LoadBalancer Pending? Let's compare notes in the comments.

**Series Navigation:** *Part 01 (You are here)* · **[Next: Post #02 — Where Token Limits Break: Governing Hybrid AI on OpenShift AI 3.5 ->](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [OpenShift AI 3.5 on an 8 GB GPU: 6 Setup Fixes and a 50% Faster INT8 Model](https://michlin0825.github.io/showroom-to-bare-metal/track-a/01-rhoai35-rtx-a1000/)
- **Reproducible Code & Manifests:** All modular, secret-free YAML manifests, `09-bench-a1-baseline.py`, and recorded `lab_a1_results.json` telemetry live in **[`manifests/lab-a1/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a1)**.
