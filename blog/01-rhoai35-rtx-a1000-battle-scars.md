---
title: "Running Red Hat OpenShift AI 3.5 on an 8 GB Testbed: 6 On-Premises Sizing and Routing Realities"
published: true
description: "Llama-3.2-3B FP16 (28.02 tok/s, 49.3 ms p50 TTFT) vs. Red Hat W8A8-INT8 (41.95 tok/s, 6.75x KV cache) through a verified-TLS ClusterIP llm-d HTTPRoute on an 8 GB RTX A1000."
tags: openshift, ai, kubernetes, llm
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/01-cover.png?v=4
---

Managed cloud AI workshops remove Day-0 friction by pairing small 3B demo models with 24 GB GPUs, generous vCPU pools, and automatic cloud load balancers. When teams move to fixed on-premises GPU clusters, those sizing, scheduling, and ingress decisions move straight onto the platform team's plate.

In this walkthrough, we rebuilt Red Hat's OpenShift AI 3.5 workshop declaratively on an on-premises Single-Node OpenShift (SNO) 4.20 VM running on ESXi 8 with PCIe GPU passthrough, 8 vCPUs, 8 GB of VRAM, and no cloud load balancer. Across 20 verified-TLS streaming requests through a live ClusterIP Gateway API `HTTPRoute`, tuned FP16 Llama-3.2-3B-Instruct delivered **28.02 tok/s** median decode (49.3 ms p50 Time-to-First-Token, TTFT) inside 7,473 / 8,188 MiB, while Red Hat's digest-pinned W8A8-INT8 ModelCar jumped to **41.95 tok/s** (+49.7%) and expanded KV-cache headroom **6.75×** (4,208 to 28,384 tokens).

*(Part 01 of our "Showroom to Bare Metal" series — written to stand completely on its own.)*

---

## 1. Why Rebuild a Cloud Workshop on an 8 GB On-Premises Node?

Our starting point was Red Hat's official OpenShift AI (RHOAI) 3.x showcase (`rhpds/redhat-openshift-ai-3-showroom`). In Red Hat's hosted AWS sandbox (a 24 GB NVIDIA A10G node), that workshop highlights three core capabilities cleanly:

- Serving an LLM from an OCI ModelCar (a container image packaging model weights inside an enterprise registry) on vLLM via KServe RawDeployment.
- Interacting with the model inside RHOAI's Gen AI Studio Playground — powered by OGX (Red Hat's RHOAI 3.5 rename of Llama Stack, Technology Preview) — connected to external tools over Model Context Protocol (MCP).
- Routing inference through the Kubernetes Gateway API (llm-d and Red Hat Connectivity Link) to prepare for multi-tenant Model-as-a-Service (MaaS).

Production enterprise clusters run on multi-GPU L40S, H100, H200, or B200 servers rather than an 8 GB workstation card. Even at datacenter scale, teams hit identical physics once 70B+ models, strict Kubernetes scheduling budgets, and on-premises ingress without a cloud load balancer enter the picture.

> **Testbed & Support Context at a Glance**
>
> - Hardware: Minisforum MS-01 on ESXi 8.0 U3e Free passing a low-profile NVIDIA RTX A1000 (8 GB / 50 W) via PCIe DirectPath to an on-premises SNO 4.20 VM (Kubernetes v1.33.13, 8 vCPU / 7,500m allocatable, 52 GB RAM, `platform: none`, RHOAI 3.5.6 on `eus-3.5`).
> - Series Naming Note: "Showroom to Bare Metal" is the series title; throughout this post we refer to the actual testbed accurately as our on-premises SNO on ESXi with GPU passthrough.

Once we respected those VRAM and scheduling bounds, even this 50 W single-user card delivered responsive interactive chat inside Gen AI Playground:

![RHOAI 3.5.6 Gen AI Playground running Llama-3.2-3B-Instruct at 117 ms TTFT and 1.46 s total on an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/01-playground-50tps-hero.png)

*Figure 1: Live RHOAI 3.5.6 Gen AI Playground serving Llama-3.2-3B-Instruct at 117 ms single-prompt TTFT and 1.46 s wall time on an 8 GB RTX A1000, showing no Max tokens slider.*

Notice one metric trap right inside Figure 1: the Playground's 70 T/s badge divides *combined* prompt, template, and completion tokens (T: 102) by wall time (1.46 s), whereas true completion-only decode is **28.02 tok/s** in FP16 — unpacked in Section 6 alongside our 20-request benchmark.

> **Key Takeaway:** Constraining our on-premises ESXi SNO to 8 vCPUs and 8 GB VRAM surfaced the exact vLLM memory math, scheduling budgets, and Gateway API routing mechanics that carry onto enterprise GPU clusters.

---

## 2. Two Serving Paths onto One GPU (Cloud Sandbox vs. On-Prem SNO)

Interactive browser chat enters through OpenShift AI's `data-science-gateway` and OGX Playground (calling the predictor internally on port 8080), while OpenAI-compatible API clients traverse our ClusterIP llm-d Gateway and attached HTTPRoute down to the same KServe vLLM pod and PCIe-passthrough RTX A1000:

![Architecture diagram of Red Hat OpenShift AI 3.5.6 on on-premises ESXi SNO showing interactive OGX Playground and ClusterIP llm-d Gateway HTTPRoute paths onto an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/00-architecture-diagram.png?v=6)

*Figure 2: Lab A1 topology on on-premises OpenShift 4.20 SNO — separating the interactive OGX Playground control path (top) from the verified-TLS ClusterIP Gateway API data plane (bottom).*

Comparing the hosted workshop sandbox against our constrained SNO explains upfront why unmodified workshop manifests fail to start:

| Constraint | Upstream Cloud Sandbox | On-Premises ESXi SNO | Platform Impact |
| :--- | :--- | :--- | :--- |
| GPU VRAM | 24 GB NVIDIA A10G | **8 GB (8,188 MiB) RTX A1000** | Default `--max-model-len=20000` fails vLLM's pre-flight KV check (2.14 GiB needed vs. 0.43 GiB free). |
| vCPU Budget | 16–32+ vCPUs multi-node | **8 vCPU** (7,500m allocatable) | Default DataScienceCluster (DSC) + idle GitOps hit 99% CPU requests and stall scheduling. |
| Storage CSI | Cloud EBS (gp3) | LVM Storage (LVMS, `lvms-vg1`) | Local NVMe thin-pool with zero external SAN required. |
| Ingress / LB | AWS ELB / NLB | `platform: none` (no cloud LB) | Default Gateway Service hangs indefinitely at LoadBalancer Pending. |

What stands out across those rows is that none of these failures are bugs — each stems from cloud defaults assuming spare VRAM, spare cores, and a cloud load-balancer controller. Before applying any manifests, we also checked the live RHOAI 3.5.6 API server for schema drift.

---

## 3. Shift-Left Schema Check: Catching RHOAI 3.5.6 Drift & Support Tiers

Older RHOAI 3.0 and 3.3 workshop branches target APIs and images that have since moved. A 10-second read-only inspection against live **RHOAI 3.5.6** caught six shifts before applying a single manifest:

| Layer | Older Workshop (3.0 / 3.3) | Live RHOAI 3.5.6 Reality |
| :--- | :--- | :--- |
| Playground Operator | `llamastackoperator: Managed` | Replaced by `ogx: Managed` (`OGXServer` v1beta1 + pgvector 0.8.7). |
| HardwareProfile API | `infrastructure.opendatahub.io/v1alpha1` | Graduated to `infrastructure.opendatahub.io/v1`. |
| vLLM Runtime Image | Pinned RHOAI 3.0 v0.9.1.0 SHA | Moved to `registry.redhat.io/rhaii/vllm-cuda-rhel9` (v0.24.0+rhaiv.16). |
| Guardrails Default | FMS Guardrails Orchestrator | Legacy FMS deprecated; NVIDIA NeMo Guardrails is the recommended path. |
| Gateway TLS Secret | Hardcoded `default-gateway-tls` | Fresh SNO ships `router-certs-default` in `openshift-ingress`. |
| Dashboard Labels | Projects -> Models (Started) | Renamed to Projects -> Deployments (green Ready badge). |

Catching those shifts upfront avoided silent schema errors before our first apply. Every walkthrough also needs explicit support tiers to separate production paths from pilot tools. Per the official [Red Hat OpenShift AI 3.5 Release Notes](https://docs.redhat.com/en/documentation/red_hat_openshift_ai_self-managed/3.5/html/3.5_release_notes/index), Lab A1 spans three tiers:

| Component | Support Tier (RHOAI 3.5) | Lab vs. Production Note |
| :--- | :--- | :--- |
| KServe RawDeployment, `eus-3.5`, OCI ModelCar, core llm-d | Generally Available (GA) | Lab pulls digest-pinned images from Red Hat's public `modelcar-catalog`; regulated clusters mirror validated `registry.redhat.io/rhelai1/` images into internal Quay or Harbor. |
| OGX & Gen AI Studio Playground (`OGXServer`) | Technology Preview | Ideal for rapid prototyping and MCP discovery; keep out of strict SLA production paths until GA. |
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

> **Key Takeaway:** Checking live CRDs, templates, and official support tiers first prevents hours of chasing renamed operators and clarifies which pieces are GA versus Technology Preview.

---

## 4. Six On-Premises Surprises (And How We Solved Each Declaratively)

Deploying the stack declaratively onto our 8 vCPU / 8 GB GPU SNO surfaced six real platform behaviors. Each follows a uniform Symptom -> Cause -> Fix -> Check cadence.

### Live Battle Scar #1: 8 vCPU Scheduling Wall & 1-GPU Rollout Deadlock

Symptom: After applying a broad DataScienceCluster, `default-dsc` stayed Ready False while 16 RHOAI pods piled up in Pending:

```text
Warning  FailedScheduling  default-scheduler  0/1 nodes are available: 1 Insufficient cpu.
preemption: 0/1 nodes are available: 1 No preemption victims found for incoming pod.
```

Cause: Node CPU requests sat at **7,494m (99%)**, even though 33 GiB of RAM sat free and live CPU load hovered below 15%. Kubernetes schedules strictly on declared CPU requests — on an 8 vCPU VM (7,500m allocatable), the default Argo CD instance (~1,875m), its operator (~500m), three `rhods-operator` replicas (1,500m), and unused DSC modules consumed the full budget. A second trap surfaced during model updates: on a single-GPU node (with no MIG or time-slicing), KServe's default RollingUpdate (`maxSurge: 1`) keeps the old ReplicaSet at Desired 1 holding `nvidia.com/gpu: 1` even while crashing, deadlocking the new pod in Pending.

Fix: Rather than hot-patching Deployments that Operator Lifecycle Manager (OLM) reverts, we applied declarative OLM tuning, pinned our operator version explicitly, and trimmed unused DSC modules:

- Moved `optional/00-lean-sno-gitops.yaml` into an SNO-only folder (multi-node clusters keep GitOps on dedicated infra nodes) to disable the idle default Argo CD instance (+1,875m), and pinned `rhods-operator` in `01-rhoai-operator.yaml` to `startingCSV: rhods-operator.3.5.6` with `installPlanApproval: Manual` and a 100m CPU request (+1,200m across 3 replicas) — reclaiming **3,075m** declaratively (or 3,575m when also removing the idle `openshift-gitops-operator` on a lab SNO). A fresh cluster with Manual approval requires approving the generated `InstallPlan` once via `oc patch installplan`.
- Enabled only four modules (`dashboard`, `kserve`, `ogx`, `trustyai`) as Managed in `02-rhoai-dsc.yaml`, setting the rest (including `workbenches`, saving another 1,000m) to Removed.
- Set our GPU predictor to `requests.cpu: 50m` and `limits.cpu: "4"` in `05-llama-32-3b-runtime-isvc.yaml`, and enforced the **1 GPU = 1 active ReplicaSet** rule during swaps by scaling stale ReplicaSets to 0 (`oc scale rs <old-rs> -n my-first-model --replicas=0`) or setting `serving.kserve.io/stop: "true"` on Model #1 before starting Model #2.

Check: `oc describe node ai-0.ai.lab.local` dropped CPU requests well below 50%, and `default-dsc` reached Ready True.

### Live Battle Scar #2: Upstream 20,000-Token Rejection & Exact vLLM 0.24.0 KV Math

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

Fix: In `05-llama-32-3b-runtime-isvc.yaml`, we pinned the FP16 OCI ModelCar by immutable digest (`@sha256:86547525...`), set `--max-model-len=2048`, `--gpu-memory-utilization=0.88`, and `--enforce-eager` (disabling CUDA Graph capture), and kept the Llama 3.2 tool-calling template. Lab A1 sets `security.opendatahub.io/enable-auth: "false"` strictly as a single-user baseline — Post #02 locks this endpoint behind Kuadrant/Authorino auth and token quotas:

```yaml
# Excerpt from manifests/lab-a1/05-llama-32-3b-runtime-isvc.yaml
metadata:
  annotations:
    security.opendatahub.io/enable-auth: "false"  # Single-user baseline; auth in Post #02
spec:
  predictor:
    automountServiceAccountToken: false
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

Check: Live vLLM 0.24.0+rhaiv.16 startup logs confirmed exact alignment with our Post #03 concurrency baseline:

```text
Model loading took 6.04 GiB and 7.023690 seconds
Available KV cache memory: 0.45 GiB
GPU KV cache size: 4,208 tokens
init engine (profile, create kv cache, warmup model) took 7.59 s
```

At 112 KiB/token, 0.45 GiB (461 MiB) holds **4,208 KV tokens** — enough for 2.05× full 2,048-token concurrent requests (and higher concurrency on shorter prompts, stress-tested in Post #03), while total GPU VRAM settled cleanly at 7,473 / 8,188 MiB (91.3%).

### Live Battle Scar #3: Playground HTTP 500 Without the TrustyAI CRD

Symptom: Direct `/v1/chat/completions` API calls returned HTTP 200 cleanly, yet opening Gen AI studio -> Playground and sending any prompt immediately threw `[http_500] HTTP error! status: 500`.

Cause: Inspecting `gen-ai-ui` logs in `redhat-ods-applications` exposed an unintuitive coupling: direct API calls hit vLLM with zero guardrails dependency, whereas the RHOAI 3.5.6 Playground backend unconditionally queries `nemoguardrails.trustyai.opendatahub.io` during chat requests. Trimming `trustyai: Removed` to save CPU deleted that CRD.

Fix & Check: Setting `trustyai: Managed` in `02-rhoai-dsc.yaml` registered the CRD within 20 seconds and cleared the Playground HTTP 500 immediately.

### Live Battle Scar #4: Missing Max Tokens Slider in Playground (OGXServer Cap)

Symptom: One second after clearing the HTTP 500, our next Playground prompt returned:

```text
[invalid_prompt] max_tokens=4096 cannot be greater than max_model_len=max_total_tokens=2048.
```

Cause: As Figure 1's right panel shows, RHOAI 3.5.6 Playground exposes Temperature and Streaming with no Max tokens slider. Under the hood, `OGXServer/lsd-genai-playground` (ogx.io/v1beta1, serverVersion 1.2.5.4+rhaiv.0) defaults to `VLLM_MAX_TOKENS_1: "4096"`, violating vLLM's rule that `input_tokens + max_tokens <= max_model_len`.

Fix & Check: We captured the live CR into declarative `06a-ogx-playground.yaml` with `VLLM_MAX_TOKENS_1: "1024"` (giving a balanced 1,024 input + 1,024 output split inside 2,048 ctx) and verified Playground chat streaming immediately:

```yaml
# Excerpt from manifests/lab-a1/06a-ogx-playground.yaml
apiVersion: ogx.io/v1beta1
kind: OGXServer
metadata: { name: lsd-genai-playground, namespace: my-first-model }
spec:
  distribution: { name: rh-dev }
  workload:
    overrides:
      env:
        - { name: VLLM_MAX_TOKENS_1, value: "1024" }
        # ... pgvector Secret ref & offline HF env vars in full file
```

### Live Battle Scar #5: LoadBalancer Pending on On-Prem SNO -> ClusterIP Gateway + HTTPRoute

Symptom: After installing Leader Worker Set (stable-v1.1) and Red Hat Connectivity Link (`rhcl-operator`, stable), our Envoy pod for `Gateway/openshift-ai-inference` started cleanly — yet the Gateway stayed stuck at Programmed False because its default LoadBalancer Service hung at Pending with no cloud load balancer.

Cause: On user-provisioned `platform: none` OpenShift clusters without MetalLB, nothing allocates external LoadBalancer IPs.

Fix: Mirroring RHOAI's own `data-science-gateway`, `08-llmd-gateway.yaml` passes a ConfigMap via `spec.infrastructure.parametersRef` forcing `spec.type: ClusterIP`, restricts route attachment via `allowedRoutes.namespaces.from: Selector` (preventing cross-namespace route hijacking per Red Hat Jira RHOAIENG-80360; clusters adopting Red Hat's `maas-gateway-access: "true"` selector pair it with `oc label ns redhat-ods-applications maas-gateway-access=true` per RHOAIENG-83207), fronts it with a passthrough Route, and binds our predictor with a live `HTTPRoute`:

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

Check: `Gateway/openshift-ai-inference` flipped to Programmed True, `HTTPRoute/llama-32-3b-gateway-route` reported Accepted True and ResolvedRefs True, and a verified-TLS `GET /v1/models` using the cluster's `default-ingress-cert` CA returned HTTP 200 with `llama-32-3b-instruct` (shown live in Figure 7).

### Live Battle Scar #6: Three Distinct Hardening Controls (HF_HOME, SA Tokens, & Authorino Timeout)

Three separate platform hardening controls often get conflated during early OpenShift AI bring-ups, so we keep each explicitly decoupled in our manifests:

- Non-Root Cache Path Under OpenShift Security Context Constraints (SCCs): OpenShift 4.20 introduces `restricted-v3` (`UserNamespaceLevel: RequirePodLevel`, requiring `hostUsers: false`) as its strictest built-in SCC alongside `restricted-v2`. Because our GPU predictor uses the NVIDIA device plugin without user-namespace isolation, OpenShift admits it under **restricted-v2** (`runAsUser: 1000860000`), mapping `$HOME` to read-only `/`. Even when loading strictly from `/mnt/models`, Hugging Face helpers attempt to write `$HOME/.cache/huggingface` and crash with `PermissionError` unless `HF_HOME=/tmp/hf_home` is set on the `ServingRuntime`.
- Zero Unused API Tokens: Setting `automountServiceAccountToken: false` on the predictor (`05-llama-32-3b-runtime-isvc.yaml`) keeps unnecessary Kubernetes API credentials out of the model container.
- Authorino Timeout Under Tight CPU: Setting `AUTH_SERVICE_TIMEOUT: "2s"` on `rhcl-operator` (`07-llmd-operators.yaml`) prevents Authorino's default 200 ms cache-miss timeout (Red Hat Jira RHOAIENG-71638) from emitting spurious HTTP 500/503 replies under 8 vCPU contention.

> **Key Takeaway:** Encoding KV-cache bounds, pinned operator/ModelCar digests, ClusterIP `HTTPRoute` wiring, and `HF_HOME=/tmp/hf_home` into plain Day-0 YAML turned six fragile pitfalls into a repeatable standup.

---

## 5. Modular Declarative Layout (Why Plain YAML Instead of Helm?)

Instead of burying CRD fields inside workshop Helm templates built to stamp out 25 student namespaces, Lab A1 uses numbered, secret-free YAML files plus one verified-TLS benchmark script:

```text
manifests/lab-a1/
├── optional/00-lean-sno-gitops.yaml # SNO-only: disables Argo CD (+1,875m)
├── 01-rhoai-operator.yaml           # Pins rhods-operator.3.5.6 + Manual
├── 02-rhoai-dsc.yaml                # Lean DSC (dashboard/kserve/ogx/trustyai)
├── 03-gpu-hardwareprofile.yaml      # HardwareProfile v1 (1x nvidia.com/gpu)
├── 04-my-first-model-ns-conn.yaml   # Namespace + OCI ModelCar Secret
├── 05-llama-32-3b-runtime-isvc.yaml # Digest-pinned FP16 ModelCar + HF_HOME
├── 05b-llama-32-3b-int8-isvc.yaml   # Optional A/B: Red Hat W8A8-INT8 ModelCar
├── 06-mcp-servers.yaml + 06a-ogx-playground.yaml
├── 07-llmd-operators.yaml           # LWS stable-v1.1 + RHCL (timeout 2s)
├── 08-llmd-gateway.yaml             # ClusterIP Gateway + Route + HTTPRoute
└── 09-bench-a1-baseline.py + lab_a1_results.json
```

Plain numbered manifests keep every CRD version, digest, and annotation auditable line-by-line and promotable into Kustomize or Argo CD.

---

## 6. Live A/B Proof: FP16 vs. Red Hat W8A8-INT8 on Fixed 8 GB VRAM

### Why Run This A/B Test (And What Each Quantization Format Means)

Cutting FP16 context from 20,000 down to 2,048 tokens got Llama-3.2-3B-Instruct online, but look at the residual headroom vLLM reported: only **0.45 GiB (4,208 tokens)** of KV cache — barely **2.05×** concurrent full-context requests. Every enterprise GPU team hits this exact wall at larger scale (such as fitting a 70B model onto an 80 GB GPU): when hardware is fixed, can shrinking the model weights themselves unlock real KV-cache concurrency and faster decoding without changing a single GPU?

Before looking at numbers, it helps to separate three quantization formats on Red Hat OpenShift AI:

- **FP16 (16-bit floating point, 2 bytes/parameter):** Our unquantized baseline. Full precision, but weights alone consume 6.04 GiB, squeezing the KV cache and forcing the GPU to stream ~6.4 GB across GDDR6 memory for every single generated token.
- **W8A8-INT8 (8-bit integer weights + 8-bit activations, Red Hat llmcompressor):** Cuts weight storage roughly in half (~1 byte/parameter) and executes natively on NVIDIA Ampere (SM 8.6) INT8 Tensor Cores — freeing multi-GiB headroom straight into the KV cache while slashing memory-bandwidth traffic per token.
- **FP8 vs. W4A16 (Where the other two fit):** Hardware FP8 (8-bit float) requires Ada Lovelace (SM 8.9) or Hopper (SM 9.0) Tensor Cores, which our Ampere RTX A1000 lacks. W4A16 (4-bit weights, 16-bit activations via Marlin/AWQ) shrinks weights even further (~2.0 GiB) when extreme VRAM density matters most.

### Controlled Live Results (20 Verified-TLS Runs via llm-d Gateway)

Holding the GPU, vLLM 0.24.0+rhaiv.16, `--max-model-len=2048 --gpu-memory-utilization=0.88 --enforce-eager`, 20 measured streaming requests (2 warm-up plus 2 passes across 10 varied technical prompts over persistent `--cacert` HTTPS), and OCI ModelCar delivery constant, we swapped only the digest-pinned weight image from FP16 (`@sha256:86547525...`, `--dtype=half`) to Red Hat's `llama-3.2-3b-instruct-quantized.w8a8` (`@sha256:e03e3372...`, `--dtype=auto` for compressed-tensors):

![VRAM budget and 20-run FP16 vs. Red Hat W8A8-INT8 A/B chart on an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/06-kv-cache-and-vram-math-chart.png?v=6)

*Figure 3: Live vLLM 0.24.0 VRAM allocation (Panel A) and 20-request verified-TLS Gateway A/B results (Panel B) comparing FP16 against Red Hat W8A8-INT8 on the 8 GB RTX A1000.*

The side-by-side telemetry table below reconciles every metric recorded in `lab_a1_results.json`:

| Metric (n = 20, Verified TLS Gateway) | FP16 Baseline | Red Hat W8A8-INT8 | Measured Lift |
| :--- | :--- | :--- | :--- |
| Model Weights & Load Time | 6.04 GiB (7.02 s) | 3.45 GiB (2.64 s) | **42.9% smaller · 2.66× faster load** |
| Available KV Cache Pool | 0.45 GiB (4,208 tok) | 3.03 GiB (28,384 tok) | **6.75× KV cache** (2.05× to 13.86× slots) |
| Decode Throughput (p50 / p10) | 28.02 / 27.98 tok/s | 41.95 / 41.79 tok/s | **+49.7% faster decode (1.50×)** |
| TTFT Latency (p50 / p95) | 49.3 / 75.1 ms | 44.8 / 59.3 ms | 9.1% lower p50 · 21.0% lower p95 |
| GPU Temp (Idle -> Peak Load) | 58°C -> 90°C (7,473 MiB) | 54°C -> 85°C (7,479 MiB) | 5°C cooler peak at 100% GPU-Util |

Two findings jump off that table. First, freeing 2.59 GiB of weight VRAM expanded the KV cache **6.75×** (28,384 tokens) — enough for Red Hat's W8A8-INT8 ModelCar to even fit the upstream 20,000-token context (2.14 GiB) inside an 8 GB card. Second, because single-stream decoding is bandwidth-bound on our 192 GB/s GDDR6 bus, cutting weight bytes pushed decode speed cleanly past FP16's ~30 tok/s roofline to **41.95 tok/s** (+49.7%) while running 5°C cooler across the burst.

Note the scope boundary: Lab A1 measures serving physics (VRAM, KV capacity, TTFT, decode tok/s, thermals) rather than task accuracy — Post #03 runs domain accuracy evals via EvalHub before clearing any model or quantization build for production.

---

## 7. Live Verification Across Console, GPU Load, & Gateway Control Plane

We verified every layer end-to-end across the RHOAI 3.5.6 Console, zero-secret MCP discovery, active-load `nvidia-smi`, and our live ClusterIP `HTTPRoute`.

First, the RHOAI 3.5.6 Projects -> Deployments view confirmed `llama-32-3b-instruct` Ready on vLLM NVIDIA GPU ServingRuntime for KServe (v0.24.0 Latest) bound to `HardwareProfile/gpu-profile`:

![RHOAI 3.5.6 Projects Deployments tab showing llama-32-3b-instruct Ready on NVIDIA RTX A1000 8GB](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/02-rhoai35-deployments-ready.png)

*Figure 4: RHOAI 3.5.6 Projects -> my-first-model -> Deployments confirming llama-32-3b-instruct Ready on vLLM v0.24.0 bound to the RTX A1000 HardwareProfile.*

Opening Settings -> MCP inside Gen AI Playground confirmed zero-secret discovery of our declarative `GitHub-MCP-Server` ConfigMap (calling remote GitHub tools needs a personal access token; Post #08 builds a zero-internet PostgreSQL MCP server):

![RHOAI 3.5.6 Gen AI Playground MCP tab showing GitHub-MCP-Server discovered](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/03-playground-mcp-settings.png)

*Figure 5: Gen AI Playground Settings -> MCP discovering GitHub-MCP-Server declaratively from ConfigMap gen-ai-aa-mcp-servers alongside interactive streaming.*

Checking `nvidia-smi` inside the GPU Operator driver pod **during active inference load** (P0 state, 100% GPU-Util) validated both 7,479 / 8,188 MiB VRAM allocation (VLLM::EngineCore at 7,470 MiB) and real thermal rise under the 50 W cap — 72°C mid-burst in Figure 6, reaching 85°C (INT8) and 90°C (FP16) across sustained 20-request runs (versus 54–58°C at idle P8):

![Live active-load nvidia-smi showing 100% GPU-Util, P0 state, 72C mid-burst, and 7,479 of 8,188 MiB VRAM on NVIDIA RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/04-nvidia-smi-vram-60c.png?v=3)

*Figure 6: Live nvidia-smi captured under active 100% GPU-Util (P0, 39% fan, 72°C mid-burst, 50 W cap) holding 7,479 / 8,188 MiB (VLLM::EngineCore 7,470 MiB).*

Finally, running `09-bench-a1-baseline.py --verify` confirmed our ClusterIP llm-d Gateway (Programmed True), attached HTTPRoute (Accepted True, ResolvedRefs True), live verified-TLS `GET /v1/models` returning HTTP 200 (llama-32-3b-instruct), and non-root restricted-v2 SCC compliance (`HF_HOME=/tmp/hf_home`, alongside OCP 4.20's built-in restricted-v3):

![Terminal verification showing ClusterIP Gateway Programmed True, attached HTTPRoute Accepted True, verified-TLS HTTP 200, and restricted-v2 SCC](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/05-llmd-gateway-clusterip.png?v=4)

*Figure 7: Live end-to-end verification of the ClusterIP Gateway, attached HTTPRoute, --cacert HTTPS 200 /v1/models reply, and restricted-v2 SCC (HF_HOME=/tmp/hf_home).*

---

## 8. From 8 GB Testbed Physics to Enterprise Production

Every constraint we solved on this single node maps directly onto multi-GPU enterprise OpenShift AI deployments:

| Layer | 8 GB ESXi SNO Pattern | Enterprise Production Pattern |
| :--- | :--- | :--- |
| Compute & Rollouts | 8 vCPU SNO, lean 4-module DSC, Manual CSV pin, 1 GPU = 1 RS | Dedicated infra, worker, and GPU MachineSets with LimitRanges, PDBs, and Recreate on single-GPU edge nodes |
| GPU & Quantization | FP16 (28.02 tok/s, 4,208 KV tok) vs. W8A8-INT8 (41.95 tok/s, 28,384 KV tok) | W8A8-INT8 (Ampere) or FP8 / W4A16 (Hopper/Blackwell) 70B+ via Red Hat AI Inference Server + llm-d disaggregation |
| Gateway / Ingress | ClusterIP `parametersRef` Gateway + passthrough Route + `HTTPRoute` | MetalLB (BGP/L2) or Cloud NLB fronted by RHCL/Authorino + Limitador token quotas |
| Storage & ModelCar | LVMS (`lvms-vg1`) + digest-pinned public `modelcar-catalog` | OpenShift Data Foundation (ODF) + internal Quay/Harbor mirrored `registry.redhat.io/rhelai1/` ModelCars |

> **Production Guardrails Beyond This Benchmark**
>
> - **Authentication & Quotas:** Lab A1 leaves auth disabled for single-user baselines; production endpoints require Kuadrant/Authorino auth and Limitador token limits (Post #02).
> - **Accuracy Gating:** Our W8A8-INT8 A/B measured serving physics; production rollouts run task-level accuracy evals (Post #03) before promoting quantized weights.
> - **Thermal & Concurrency Soak:** Compact 50 W cards reach 85–90°C under sustained load; datacenter GPUs still require concurrency soak testing (Post #03) before publishing SLAs.

### Day-0 Production Checklist

1. **Inspect live schemas first:** Check `oc explain`, `vllm-cuda-runtime-template`, and RHOAI support tiers before applying older 3.x manifests.
2. **Pin CSVs and ModelCar digests:** Set `startingCSV` with Manual approval on Subscriptions and `@sha256:...` digests on `storageUri`.
3. **Budget KV cache, then quantize for silicon:** Compute 2 × layers × kv_heads × head_dim × bytes upfront; pick W8A8-INT8 on Ampere or FP8 on Ada/Hopper+.
4. **Respect 1 GPU = 1 active ReplicaSet:** Clear stale ReplicaSets or use Recreate on single-GPU nodes so RollingUpdate never deadlocks on `nvidia.com/gpu: 1`.
5. **Prove the data plane end-to-end:** Attach an HTTPRoute and verify a `--cacert` HTTPS 200 reply rather than stopping at Gateway Programmed True.

---

## What's Next & Join the Conversation

We now have a digest-pinned, verified-TLS endpoint running at **28.02 tok/s** (FP16) and **41.95 tok/s** (Red Hat W8A8-INT8) through our on-premises llm-d Gateway — raising the next enterprise question: **how do we lock this endpoint behind multi-tenant auth, per-tier token limits, and hybrid routing to an external 120B model?**

If you've sized vLLM or Gateway API on edge or on-premises GPUs, which caught your team first — KV-cache sizing, single-GPU rollout deadlocks, or LoadBalancer Pending? Let's compare notes in the comments.

**Series Navigation:** *Part 01 (You are here)* · **[Next: Post #02 — Governing Hybrid AI with MaaS & Gateway API ->](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Running Red Hat OpenShift AI 3.5 on an 8 GB Testbed: 6 On-Premises Sizing and Routing Realities](https://michlin0825.github.io/showroom-to-bare-metal/track-a/01-rhoai35-rtx-a1000/)
- **Reproducible Code & Manifests:** All modular, secret-free YAML manifests, `09-bench-a1-baseline.py`, and committed `lab_a1_results.json` telemetry live in **[`manifests/lab-a1/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a1)**.
