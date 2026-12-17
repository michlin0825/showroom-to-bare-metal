---
title: "Running Red Hat OpenShift AI 3.5 on an 8 GB GPU: 6 Production Battle Scars Cloud Sandboxes Hide"
published: true
description: "Llama-3.2-3B at 70 tok/s (117 ms TTFT) with OGX Playground & llm-d ClusterIP Gateway on an 8 GB RTX A1000 — KV-cache math, 8 vCPU OLM tuning, & RHOAI 3.5.6 fixes."
tags: openshift, ai, kubernetes, homelab
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/01-cover.png?v=2
---

Cloud AI workshops almost always run on roomy 24 GB GPUs, dozens of vCPUs, and automatic cloud load balancers — hiding the exact sizing and ingress traps that bite real on-premises clusters. We rebuilt Red Hat's flagship OpenShift AI 3.5 workshop on a single bare-metal **Minisforum MS-01** capped at **8 vCPUs** and **8 GB of VRAM**, with **no cloud load balancer**. Once we respected the hardware physics and resolved six real platform surprises, `Llama-3.2-3B-Instruct` flew at **70 tokens/sec** with **117 ms Time-to-First-Token (`TTFT`)**.

---

## 1. Why Take a Cloud AI Workshop to Bare Metal?

Our starting point was Red Hat's official Red Hat OpenShift AI (`RHOAI`) 3.x showcase (`rhpds/redhat-openshift-ai-3-showroom`). In Red Hat's hosted AWS sandbox (`g5.2xlarge` with a 24 GB NVIDIA A10G), that lab demonstrates three modern pillars effortlessly:

- Serving an LLM from an **OCI ModelCar** *(a container image that packages model weights directly inside an enterprise registry)* on **vLLM** *(a high-throughput GPU inference engine)* via KServe `RawDeployment`.
- Chatting with the model inside RHOAI's **Gen AI Studio Playground**, connected to external tools over **MCP** *(Model Context Protocol, an open standard for LLM tool integration)*.
- Exposing models through the Kubernetes **Gateway API** (`llm-d` + Red Hat Connectivity Link) to prepare for multi-tenant Model-as-a-Service.

Real enterprise edge, factory-floor, and regulated on-premises OpenShift clusters rarely resemble a generous cloud sandbox. Stripping away the cloud safety net — moving that exact **RHOAI 3.5.6** stack onto an **8 GB NVIDIA RTX A1000**, an **8 vCPU Free ESXi 8 cap**, and **`platform: none`** *(bare-metal OpenShift with no cloud load-balancer controller)* — immediately surfaced every hidden memory, scheduling, and routing assumption before it could hit a customer rollout.

Once we worked through those constraints, a 50-watt workstation GPU delivered surprisingly snappy interactive chat:

![RHOAI 3.5.6 Gen AI Playground running Llama-3.2-3B-Instruct at 70 tokens per second and 117ms TTFT on an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/01-playground-50tps-hero.png)

_Figure 1: Live Red Hat OpenShift AI 3.5.6 Gen AI Playground serving `Llama-3.2-3B-Instruct` at **70 T/s**, **117 ms TTFT**, and **1.46 s total** on an 8 GB RTX A1000 — notice `Settings -> Model` exposes only `Temperature` and `Streaming`, with no `Max tokens` slider._

> 💡 **Key Takeaway:** Our constrained bare-metal lab did more than save cloud bills — it helped us master the exact vLLM memory math, Kubernetes scheduling budgets, and Gateway API mechanics that show up in real on-premises deployments.

---

## 2. The Hardware Gap: Cloud Sandbox vs. Single-Node Bare Metal

Our testbed is a single **Minisforum MS-01** running **ESXi 8.0 U3e Free**. PCIe DirectPath passthrough hands a low-profile **NVIDIA RTX A1000 (8 GB / 50 W)** directly to a **Single Node OpenShift (`SNO`) 4.20** VM running Kubernetes `v1.33.13`.

![Architecture diagram of Red Hat OpenShift AI 3.5.6 on bare-metal Minisforum MS-01 SNO with 8 GB RTX A1000, OGX Playground, TrustyAI, MCP, and ClusterIP llm-d Gateway](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/00-architecture-diagram.png)

_Figure 2: End-to-end Lab A1 architecture on constrained bare-metal OpenShift 4.20 SNO — showing both the `data-science-gateway` (Gen AI Playground via `OGXServer`, TrustyAI CRD, and MCP) and the bare-metal `ClusterIP` `llm-d` Gateway path down to PCIe DirectPath RTX A1000._

Comparing the upstream cloud sandbox against our bare-metal node immediately explains why unmodified workshop manifests fail:

| Constraint | Upstream Cloud Showroom | Our Bare-Metal MS-01 SNO | Engineering Impact |
| :--- | :--- | :--- | :--- |
| **GPU VRAM** | `24 GB` NVIDIA A10G (AWS `g5`) | **`8 GB` (`8,188 MiB`) NVIDIA RTX A1000** | Upstream `--max-model-len=20000` triggers CUDA OOM immediately (`~10.0 GiB` needed). |
| | | | |
| **vCPU Budget** | `16–32+` vCPUs multi-node | **`8 vCPU` hard cap** (`7,500m` allocatable) | Default 10-component `DataScienceCluster` (`DSC`) + idle GitOps hit `99%` CPU requests and stall scheduling. |
| | | | |
| **Storage CSI** | Cloud EBS / gp3 | **LVMS** *(Logical Volume Manager Storage, `lvms-vg1`)* | Fast local NVMe thin-pool with zero external SAN required. |
| | | | |
| **Ingress / LB** | AWS ELB / NLB (`LoadBalancer`) | **`platform: none`** (no cloud LB controller) | Default Istio/Gateway API Service hangs indefinitely at `LoadBalancer <pending>`. |

> 💡 **Key Takeaway:** Every constraint on a bare-metal SNO box (`8 GB` VRAM, tight vCPU quotas, and `platform: none` ingress) mirrors real telco, edge, and regulated on-premises OpenShift AI environments.

---

## 3. Inspecting Live Schemas First: Catching RHOAI 3.5.6 Drift

Before applying a single manifest from older RHOAI 3.0/3.3 workshop templates, we ran a 10-second check against our live **RHOAI 3.5.6 (`eus-3.5`)** API server. That quick habit caught **six breaking schema and runtime shifts** upfront:

| Layer | Older Workshop Repo (`3.0` / `3.3`) | Live RHOAI `3.5.6` (`eus-3.5`) Reality |
| :--- | :--- | :--- |
| **Playground Operator** | `llamastackoperator: Managed` | Replaced by **`ogx: Managed`** (`OGXServer` CR + `pgvector 0.8.7`). |
| | | |
| **HardwareProfile API** | `infrastructure.opendatahub.io/v1alpha1` | Graduated to **`infrastructure.opendatahub.io/v1`**. |
| | | |
| **vLLM Container Image** | Pinned RHOAI `3.0` `v0.9.1.0` digest | Moved to **`registry.redhat.io/rhaii/vllm-cuda-rhel9`** (`v0.24.0`). |
| | | |
| **Guardrails Default** | FMS Guardrails Orchestrator | Legacy FMS *(Foundation Model Stack)* deprecated; **`NeMo Guardrails`** (`nemoguardrails.trustyai.opendatahub.io`) is the default. |
| | | |
| **Gateway TLS Secret** | Hardcoded `default-gateway-tls` | Fresh SNO ships **`router-certs-default`** in `openshift-ingress`. |
| | | |
| **Dashboard UI Labels** | `Projects -> Models` (`Started`) | Renamed to **`Projects -> Deployments`** (green **`Ready`** badge). |

This 6-line pre-flight check became our standard starting ritual on every lab cluster:

```bash
P=rhods-operator; G="defaultChannel:|eus-"
oc get packagemanifest "$P" -o yaml | grep -E "$G"
oc explain hardwareprofile.spec | grep -E "^ +[a-zA-Z]+[[:space:]]+<"
T=vllm-cuda-runtime-template; NS=redhat-ods-applications
oc get template "$T" -n "$NS" -o yaml | grep -E "image:|runtime-version"
oc get secret -n openshift-ingress | grep -E "tls|cert"
```

> 💡 **Key Takeaway:** Spending 10 seconds with `oc explain` and `oc get template` against the live API server saved us hours of debugging version drift from older workshop branches.

---

## 4. Six Bare-Metal Surprises (And How We Solved Each Declaratively)

Once we started deploying the stack piece by piece on our 8 vCPU / 8 GB GPU node, six real platform realities surfaced in quick succession.

### 1. The `8 vCPU` Scheduling Wall & `RollingUpdate` Deadlock

Right after applying a standard `DataScienceCluster`, `default-dsc` stayed `READY: False` while 16 RHOAI pods piled up in `Pending`:

```text
Warning  FailedScheduling  default-scheduler  0/1 nodes are available: 1 Insufficient cpu.
preemption: 0/1 nodes are available: 1 No preemption victims found for incoming pod.
```

Node CPU requests sat at **`7,494m` (`99%`)**, even though **33 GiB of RAM sat free** and actual CPU utilization hovered below 15%. Kubernetes schedules strictly on declared CPU requests, not live load — and on an 8 vCPU VM (`7,500m` allocatable), idle OpenShift GitOps (`~2,375m`), 3 replicas of `rhods-operator` (`1,500m`), and 10 default DSC modules (`~3,000m+`) consumed the entire budget before a single model pod could start. Later, during an `OGXServer` rollout (`maxSurge: 1`), Revision 1 and Revision 2 even deadlocked each other fighting for the final `250m`.

Rather than editing live Deployments that OLM *(Operator Lifecycle Manager)* immediately reverts, we used official OLM `Subscription.spec.config` tuning plus a lean 4-component `DataScienceCluster` — cleanly reclaiming **`+3.6 vCPU`**:
- Disabled idle default Argo CD (`00-lean-sno-gitops.yaml`) and pinned `rhods-operator` to `eus-3.5` with `100m` CPU request (`01-rhoai-operator.yaml`).
- Kept only **`dashboard`, `kserve`, `ogx`, and `trustyai`** as `Managed` in `02-rhoai-dsc.yaml`, setting unused modules like `workbenches` (`+1,000m`) to `Removed`.
- Set our GPU inference pod to `requests.cpu: 50m` and `limits.cpu: "4"` (`05-llama-32-3b-runtime-isvc.yaml`), since model compute runs on the GPU rather than host cores.
- For tight SNO rollout deadlocks, scaling the stale ReplicaSet to `0` (`oc scale rs <old-rs> --replicas=0`) immediately unblocked the replacement pod.

### 2. The Exact KV-Cache Math That Saved Our `8 GB` GPU from CUDA OOM

Conceptually, fitting an LLM onto a small GPU comes down to four memory buckets: the model weights, PyTorch's CUDA runtime overhead, the **KV cache** *(working memory that stores conversation tokens during generation)*, and optional CUDA Graph capture buffers.

The upstream workshop launches `Llama-3.2-3B-Instruct` in FP16 with `--max-model-len=20000` and `--gpu-memory-utilization=0.95`. On our `8,188 MiB` RTX A1000, vLLM crashed immediately with CUDA OOM. Working out the exact Grouped-Query Attention (`GQA`) memory budget showed why:

1. **Model weights (`3.21B × 2 bytes`):** `~6.0 GiB`
2. **CUDA context & PyTorch overhead:** `~0.8 GiB` (`~6.8 GiB` baseline before a single token)
3. **KV cache per token** (`28` layers, `8` KV heads, `128` `head_dim`, K+V, FP16):
   ```text
   KV per token = 2 x 28 x 8 x 128 x 2 bytes = 114,688 bytes = 112 KiB/token
   ```
4. **CUDA Graph buffers:** `~0.8–1.0 GiB` unless disabled with `--enforce-eager`

At `--max-model-len=20000`, the upstream flags demanded `6.8 + 2.14 + 1.0 ≈ 10.0 GiB` — guaranteed OOM. Setting `--max-model-len=2048`, `--enforce-eager`, and `--gpu-memory-utilization=0.88` shrank the KV budget to **`224 MiB`** and dropped CUDA Graph overhead to zero, landing right at **`7,471 / 8,188 MiB` (`91.2%`)** while keeping `--chat-template` intact for MCP tool calling:

```yaml
      args:
        - --dtype=half
        - --max-model-len=2048
        - --gpu-memory-utilization=0.88
        - --enforce-eager
        - --enable-auto-tool-choice
        - --tool-call-parser=llama3_json
        - --chat-template=/opt/app-root/template/tool_chat_template_llama3.2_json.jinja
```

### 3. The Hidden Playground `HTTP 500` (`TrustyAI` CRD Dependency)

Direct `/v1/chat/completions` `curl` calls returned `HTTP 200` cleanly. Yet the moment we opened **Gen AI studio -> Playground** and sent a prompt, the UI threw `[http_500] HTTP error! status: 500`.

Checking `gen-ai-ui` logs in `redhat-ods-applications` revealed a subtle architectural split. Direct API calls speak straight to vLLM, requiring zero guardrails CRDs. The RHOAI `3.5.6` Playground backend (`gen-ai-ui`), however, unconditionally queries `nemoguardrails.trustyai.opendatahub.io` on chat requests — and because we had trimmed `trustyai: Removed` to save CPU, that CRD did not exist. Setting `trustyai: Managed` in `02-rhoai-dsc.yaml` installed the CRD within 20 seconds and resolved the `HTTP 500` immediately.

### 4. Missing `Max tokens` Slider in Playground (`max_tokens=4096`)

One second after clearing the `HTTP 500`, our next Playground prompt returned:

```text
[invalid_prompt] max_tokens=4096 cannot be greater than max_model_len=max_total_tokens=2048.
```

Looking at **Figure 1**'s right pane, RHOAI `3.5.6` Playground exposes only `Temperature` and `Streaming` — no `Max tokens` slider. Under the hood, `OGXServer/lsd-genai-playground` defaults to `VLLM_MAX_TOKENS_1: "4096"`, violating vLLM's core rule that `input_tokens + max_tokens <= max_model_len (2048)`. Patching `VLLM_MAX_TOKENS_1` to **`"1024"`** directly on the `OGXServer` CR gave us a clean `1024` input + `1024` output balance and let the operator reconcile cleanly:

```bash
NS=my-first-model; O=lsd-genai-playground
F='walk(if type=="object" and .name=="VLLM_MAX_TOKENS_1"'
F="$F then .value=\"1024\" else . end)"
oc get ogxserver "$O" -n "$NS" -o json | jq "$F" | oc replace -f -
oc rollout status deploy/"$O" -n "$NS" --timeout=180s
```

### 5. Making Kubernetes Gateway API (`llm-d`) Work Without a Cloud Load Balancer

After installing Leader Worker Set (`stable-v1.1`) and Red Hat Connectivity Link (`RHCL`, `rhcl-operator`, `stable`), our Envoy pod for `Gateway/openshift-ai-inference` started cleanly — yet the `Gateway` stayed stuck at `PROGRAMMED: False` because its default `type: LoadBalancer` Service hung at `<pending>` on `platform: none`.

Inspecting how RHOAI `3.5.6` wires its own `data-science-gateway` showed the exact native bare-metal pattern: pass a `ConfigMap` via `spec.infrastructure.parametersRef` forcing **`spec.type: ClusterIP`**, and front it with a `termination: passthrough` OpenShift `Route` (`08-llmd-gateway.yaml`):

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: openshift-ai-inference-config
  namespace: openshift-ingress
data:
  service: |
    spec:
      type: ClusterIP
---
apiVersion: gateway.networking.k8s.io/v1
kind: Gateway
metadata:
  name: openshift-ai-inference
  namespace: openshift-ingress
spec:
  gatewayClassName: openshift-ai-inference
  infrastructure:
    parametersRef:
      group: ""
      kind: ConfigMap
      name: openshift-ai-inference-config
  listeners:
    - name: https
      port: 443
      protocol: HTTPS
      hostname: inference-gateway.apps.ai.lab.local
      tls:
        mode: Terminate
        certificateRefs:
          - kind: Secret
            name: router-certs-default
```

With `ClusterIP` assigned via `parametersRef`, the Gateway flipped straight to **`PROGRAMMED: True`**, and the matching passthrough Route pointed at port `443` exposed it externally — zero MetalLB required.

### 6. Passing OpenShift's Strictest Non-Root Security (`restricted-v2` SCC)

Even when serving weights strictly from a local OCI ModelCar (`/mnt/models`), vLLM's internal Hugging Face libraries attempt to create cache folders under `$HOME/.cache/huggingface`. Under OpenShift's strictest default non-root security profile (**`restricted-v2` SCC**, *Security Context Constraint*), arbitrary UIDs map `$HOME` to a read-only `/` filesystem and crash with `PermissionError`.

Adding `HF_HOME: /tmp/hf_home` and `automountServiceAccountToken: false` in `05-llama-32-3b-runtime-isvc.yaml` kept vLLM 100% compliant under `restricted-v2` with zero privilege escalation. Alongside that, setting `AUTH_SERVICE_TIMEOUT: "2s"` in `07-llmd-operators.yaml` and labeling `redhat-ods-applications` with `maas-gateway-access=true` prevented control-plane auth timeouts under tight 8 vCPU load.

> 💡 **Key Takeaway:** In our experience, baking KV-cache math, `restricted-v2` cache paths (`HF_HOME=/tmp/hf_home`), and bare-metal `ClusterIP` Gateway configs into Day-0 declarative YAML turned six fragile pitfalls into a clean, repeatable standup.

---

## 5. Modular Declarative Layout (Why Plain YAML Instead of Helm?)

Rather than relying on monolithic bash scripts or brittle `sed` patches, we organized all nine manifests into ordered, self-contained YAML files (`00`–`08`):

```text
manifests/lab-a1/
├── 00-lean-sno-gitops.yaml          # Disables idle default Argo CD on 8 vCPU SNO
├── 01-rhoai-operator.yaml           # Pins rhods-operator to eus-3.5 (3.5.6) + 100m CPU req
├── 02-rhoai-dsc.yaml                # 4-component lean DSC (dashboard, kserve, ogx, trustyai)
├── 03-gpu-hardwareprofile.yaml      # HardwareProfile v1 (1x nvidia.com/gpu)
├── 04-my-first-model-ns-conn.yaml   # Namespace + public OCI ModelCar Secret
├── 05-llama-32-3b-runtime-isvc.yaml # vLLM v0.24.0 + 8 GB tuned args + HF_HOME=/tmp/hf_home
├── 06-mcp-servers.yaml              # ConfigMap/gen-ai-aa-mcp-servers (GitHub-MCP-Server)
├── 07-llmd-operators.yaml           # LWS stable-v1.1 + RHCL stable (AUTH_SERVICE_TIMEOUT=2s)
└── 08-llmd-gateway.yaml             # Bare-metal ClusterIP parametersRef Gateway + passthrough Route
```

Upstream Red Hat Showroom workshops wrap these CRDs inside Helm charts to stamp out dozens of student namespaces (`user1..user25`). For this series, we deliberately chose **plain numbered YAML files** so every exact CRD field, annotation, and CPU request stays readable line-by-line with zero template indirection — much easier to learn, audit, and promote into Kustomize or Argo CD GitOps later. Every manifest stays completely secret-free, with future credentials loaded strictly from git-ignored env files.

> 💡 **Key Takeaway:** Treating even a 1-node homelab with GitOps-grade declarative hygiene let us rebuild cleanly from snapshots in minutes without drift.

---

## 6. Live Telemetry & End-to-End Verification

Seeing `Pod Running` is only half the story. We verified the full stack across the RHOAI `3.5.6` UI, MCP server discovery, `nvidia-smi` inside the GPU driver pod, and OpenShift Gateway/SCC status:

![RHOAI 3.5.6 Projects Deployments tab showing llama-32-3b-instruct Ready on NVIDIA RTX A1000 8GB](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/02-rhoai35-deployments-ready.png)

_Figure 3: RHOAI 3.5.6 `Projects -> my-first-model -> Deployments` showing `llama-32-3b-instruct` green **Ready** on `vLLM NVIDIA GPU ServingRuntime for KServe (v0.24.0 Latest)` bound to `HardwareProfile/NVIDIA RTX A1000 8GB`._

![RHOAI 3.5.6 Gen AI Playground MCP tab showing GitHub-MCP-Server discovered](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/03-playground-mcp-settings.png)

_Figure 4: Gen AI Playground `Settings -> MCP` discovering `GitHub-MCP-Server` from `ConfigMap/gen-ai-aa-mcp-servers` alongside the live **70 T/s (117 ms TTFT)** response._

![nvidia-smi output showing VLLM::EngineCore using 7471MiB of 8188MiB at 58C on NVIDIA RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/04-nvidia-smi-vram-60c.png)

_Figure 5: Live `nvidia-smi` from inside the NVIDIA GPU Operator driver pod — `VLLM::EngineCore` holding steady at **7,471 / 8,188 MiB (91.2%)** and a cool **58°C (30% fan)** under CUDA 13.2 / Driver `595.91.07`._

![OpenShift terminal showing ClusterIP Gateway Programmed True, passthrough Route, and restricted-v2 SCC](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/05-llmd-gateway-clusterip.png)

_Figure 6: Live verification of `openshift-ai-inference` (`ClusterIP`, `Programmed: True`, `passthrough` Route on `inference-gateway.apps.ai.lab.local`) and zero-root `openshift.io/scc: restricted-v2` + `HF_HOME: /tmp/hf_home`._

| Metric | Live Measured Value | Context / Notes |
| :--- | :--- | :--- |
| **Playground Throughput** | **`70 tok/s`** (`102` tokens in `1.46s`) | Streaming via `OGXServer` -> `vLLM v0.24.0` (`50–70 tok/s` across runs) |
| | | |
| **Time to First Token (`TTFT`)** | **`117 ms`** (`67–117 ms` across runs) | Interactive chat feels instant on a 50 W workstation GPU |
| | | |
| **CLI Timed `/v1/chat/completions`** | **`27.8 tok/s`** (`60` tokens in `2.16s`) | Includes ephemeral `oc run` container startup + non-streaming round-trip |
| | | |
| **VRAM & Thermals** | **`7,471 / 8,188 MiB (91.2%)` · `58°C`** | `30%` fan; `224 MiB` KV cache at `--max-model-len=2048` |
| | | |
| **Cold Pull vs. Cached Restart** | **`~26 min` cold · `~45s` cached** | First boot pulls ~6 GB OCI ModelCar + ~8 GB vLLM image |
| | | |
| **Security Context (`SCC`)** | **`restricted-v2`** (`uid=1000860000`) | Zero `anyuid`, zero root, `HF_HOME=/tmp/hf_home` |

---

## 7. From Homelab Physics to Enterprise Production

When GPU hardware is fixed — whether it is an `8 GB` edge card or an `8× H100` node — five tuning levers across three buckets govern VRAM headroom:

| Bucket | Tuning Lever | VRAM Impact on `RTX A1000 8GB` | Trade-Off |
| :--- | :--- | :--- | :--- |
| **1. Model Weights** | **Weight Quantization** (`W4A16` / `AWQ` / `GPTQ` 4-bit; or `FP8` 8-bit) | Drops `3B` weights **`6.0 GiB -> ~2.0 GiB`** (4-bit) or **`~3.0 GiB`** (`FP8`) | Minimal accuracy loss (`~1–2%`) |
| | | | |
| **2. KV Cache** | **KV Cache Quantization** (`--kv-cache-dtype fp8`) | Cuts KV cache VRAM in **half** (`112 -> 56 KiB/token`) | Requires Ada/Hopper (`FP8`) or extra compute |
| | | | |
| **2. KV Cache** | **Cap Context / Concurrency** (`--max-model-len`, `--max-num-seqs`) | Drops KV cache **`2.14 GiB -> 224 MiB`** (our FP16 choice) | Shorter max prompt + reply window |
| | | | |
| **3. Runtime** | **Disable CUDA Graphs** (`--enforce-eager`) | Saves **`~0.8–1.0 GiB`** immediately | Slightly lower peak batch throughput |
| | | | |
| **3. Runtime / Model** | **Smaller Model (`1B–2B`) or `--cpu-offload-gb`** | Fits ultra-tight edge cards (`4–6 GB`) | Lower reasoning depth or PCIe latency penalty |

Every workaround we used on this single node also maps cleanly onto a full enterprise OpenShift AI cluster:

| Layer | MS-01 Bare-Metal Homelab Pattern | Enterprise Production Pattern |
| :--- | :--- | :--- |
| **Compute & HA** | `8 vCPU` SNO + lean 4-component DSC + OLM CPU request tuning | Dedicated `infra`, `worker`, and `gpu` MachineSets with LimitRanges & PodDisruptionBudgets |
| | | |
| **GPU & Model Sizing** | FP16 `3B` + `--max-model-len=2048 --enforce-eager` on `8 GB` RTX A1000 | `W4A16` / `FP8` quantized `70B+` via `Red Hat AI Inference Server` + `llm-d` Prefill/Decode disaggregation |
| | | |
| **Gateway / Ingress** | `ClusterIP` `parametersRef` Gateway + passthrough OpenShift `Route` | MetalLB (bare-metal BGP/L2) or Cloud NLB/ALB fronted by RHCL/Authorino + Limitador |
| | | |
| **Storage & Model Delivery** | Local LVMS (`lvms-vg1`) + public OCI ModelCar (`quay.io`) | OpenShift Data Foundation (`ODF`) + internal Quay/Harbor mirrored OCI ModelCars |

> 💡 **Key Takeaway:** The exact same Kubernetes scheduling, vLLM KV-cache math, and Gateway API mechanics govern an 8 GB edge box and an 8× H100 cluster — only the scale knob changes.

---

## What's Next & Join the Conversation

We now have a clean, single-model inference node running at 70 tok/s on bare metal — which immediately raises the next enterprise question: **how do we turn one unprotected model into a governed, multi-tenant platform with token rate limits and cloud-burst failover?**

If you've run OpenShift AI or vLLM on constrained edge or bare-metal GPUs, what was the trickiest memory or Gateway API surprise your team hit? We'd love to compare notes in the comments.

**Series Navigation:** *Part 01 (You are here)* · **[Next: Post #02 — Governing Hybrid AI with MaaS & Gateway API ->](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)**

### Reproducible Code & Manifests
All modular, zero-`sed`, secret-free YAML manifests (`00`–`08`) live in **[`manifests/lab-a1/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a1)**.
