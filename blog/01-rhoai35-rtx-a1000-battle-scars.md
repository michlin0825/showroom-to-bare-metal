---
title: "Running Red Hat OpenShift AI 3.5 on an 8 GB GPU & Free ESXi 8: 6 Production Battle Scars Cloud Sandboxes Hide"
published: true
description: "Llama-3.2-3B at 70 tok/s (117ms TTFT) with OGX Playground & llm-d ClusterIP Gateway on an 8 GB RTX A1000 — KV-cache math, 8 vCPU OLM tuning, & RHOAI 3.5.6 fixes."
tags: openshift, ai, kubernetes, homelab
series: "Showroom to Bare Metal"
---

_How I got Llama-3.2-3B hitting **70 tok/s (117ms TTFT)** with RHOAI 3.5.6 Gen AI Playground, MCP server discovery, and a bare-metal `llm-d` Gateway on a Minisforum MS-01 — including exact KV-cache math, `8 vCPU` OLM survival tuning, and undocumented RHOAI 3.5.6 pitfalls._

---

## 1. The Hook & 30-Second Proof

### The Base Lab & Why Take It to Bare Metal
This post is built directly on Red Hat's official flagship RHOAI 3.x workshop, **[`rhpds/redhat-openshift-ai-3-showroom`](https://github.com/rhpds/redhat-openshift-ai-3-showroom)**. The original Showroom lab is designed to showcase Red Hat OpenShift AI 3.x's end-to-end Gen AI story in one flow:
* Serving an LLM (`Llama-3.2-3B-Instruct`) from an **OCI ModelCar** on **vLLM** using `HardwareProfile`s and KServe `RawDeployment`,
* Interacting with it inside the new **Gen AI Studio Playground** wired to **Model Context Protocol (MCP)** tool servers, and
* Building the Kubernetes **Gateway API** inference layer (`llm-d` + Red Hat Connectivity Link) for shared Model-as-a-Service.

In Red Hat's hosted cloud sandbox, that workshop runs on an AWS `g5.2xlarge` with a 24 GB NVIDIA A10G, plenty of vCPUs, and automatic cloud LoadBalancers — so everything looks effortless. **Why rebuild it on bare metal?** Because real enterprise edge, factory-floor, and regulated on-prem OpenShift clusters rarely look like a clean cloud sandbox. Stripping away the cloud safety net — running that **exact same RHOAI 3.5.6 stack** on an **8 GB NVIDIA RTX A1000**, an **8 vCPU Free ESXi 8 cap**, and **`platform: none`** with no cloud LoadBalancer — immediately surfaces every hidden sizing, CRD, and ingress assumption before a customer production rollout does.

And once you respect the physics, an 8 GB edge GPU flies:

![RHOAI 3.5.6 Gen AI Playground running Llama-3.2-3B-Instruct at 70 tokens per second and 117ms TTFT on an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/01-playground-50tps-hero.png)

_Figure 1: Live Red Hat OpenShift AI 3.5.6 Gen AI Playground serving `Llama-3.2-3B-Instruct` at **70 T/s**, **117ms TTFT**, and **1.46s total** on an 8 GB RTX A1000 — notice `Settings -> Model` exposes only `Temperature` and `Streaming` (no `Max tokens` slider, which causes Battle Scar #4 below)._

### What You'll Learn in 8 Minutes
* **Exact GQA KV-cache math (`112 KiB/token`)** so you can size `--max-model-len` on any GPU without guessing or hitting CUDA OOM.
* **The `8 vCPU` OLM survival blueprint** to reclaim **`+3.6 vCPU`** on Single Node OpenShift (SNO) without hacking operator deployments.
* **Two undocumented RHOAI 3.5.6 traps:** why the Playground UI throws `HTTP 500` without `TrustyAI` CRDs (even when direct API calls work), and how to patch `OGXServer` `VLLM_MAX_TOKENS_1` when the UI lacks a slider.
* **The bare-metal `platform: none` Gateway API fix:** turning a stuck `LoadBalancer <pending>` `llm-d` Gateway into `PROGRAMMED = True` using `spec.infrastructure.parametersRef` (`ClusterIP`) + a passthrough OpenShift `Route`.

> 💡 **Key Takeaway:** Constrained bare-metal homelabs don't just save cloud bills — they force you to master the exact vLLM memory math, Kubernetes scheduling budgets, and Gateway API mechanics that break in real on-prem enterprise deployments.

---

## 2. The Setup: Cloud Sandbox vs. Constrained Bare Metal

My testbed is a single **Minisforum MS-01** running **ESXi 8.0 U3e Free** with PCIe DirectPath passthrough handing a low-profile **NVIDIA RTX A1000 (8 GB / 50W)** directly to an **OpenShift 4.20 Single Node OpenShift (`v1.33.13`)** VM.

![Architecture diagram of Red Hat OpenShift AI 3.5.6 on bare-metal Minisforum MS-01 SNO with 8 GB RTX A1000, OGX Playground, TrustyAI, MCP, and ClusterIP llm-d Gateway](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/00-architecture-diagram.png)

_Figure 2: End-to-end Lab A1 architecture on constrained bare-metal OpenShift 4.20 SNO — showing both the `data-science-gateway` (OGX Playground + TrustyAI CRD + MCP) and the bare-metal `ClusterIP` `llm-d` Gateway path down to PCIe DirectPath RTX A1000._

Here is the exact hardware gap between Red Hat's upstream `redhat-openshift-ai-3-showroom` sandbox and my bare-metal SNO box:

| Constraint | Upstream Cloud Showroom | My Bare-Metal MS-01 SNO | Engineering Impact |
| :--- | :--- | :--- | :--- |
| **GPU VRAM** | `24 GB` NVIDIA A10G (AWS `g5`) | **`8 GB` (`8188 MiB`) NVIDIA RTX A1000** | Upstream `--max-model-len=20000` OOMs immediately (`~10.0 GiB` needed). |
| | | | |
| **vCPU Budget** | `16–32+` vCPUs multi-node | **`8 vCPU` hard cap** (ESXi 8 Free license; `7500m` allocatable) | Default 10-component DSC + GitOps hits `99%` CPU requests and stalls scheduling. |
| | | | |
| **Storage CSI** | Cloud EBS / gp3 | **LVMS (`lvms-vg1` default SC)** | Fast local NVMe thin-pool; zero external SAN required. |
| | | | |
| **Ingress / LB** | AWS ELB / NLB (`LoadBalancer`) | **`platform: none`** (no cloud LB controller) | Default Istio/Gateway API Service hangs at `LoadBalancer <pending>`. |

> 💡 **Key Takeaway:** Every single constraint on a bare-metal SNO box (`8 GB` VRAM, tight vCPU quotas, `platform: none` ingress) maps 1:1 to real telco, factory-floor, and regulated on-prem OpenShift AI environments.

---

## 3. Shift-Left Before You Apply: Catching Upstream Drift

Before applying a single manifest from [`rhpds/redhat-openshift-ai-3-showroom`](https://github.com/rhpds/redhat-openshift-ai-3-showroom), I interrogated my live **RHOAI 3.5.6 (`eus-3.5`)** API server. That 10-second check caught **six breaking schema and runtime shifts** between RHOAI 3.0/3.3 workshop templates and live RHOAI 3.5.6:

| Layer | Upstream Showroom Repo (`3.0` / `3.3`) | Live RHOAI `3.5.6` (`eus-3.5`) Reality |
| :--- | :--- | :--- |
| **Playground Operator** | `llamastackoperator: Managed` | Replaced by **`ogx: Managed`** (`OGXServer` CR + `pgvector 0.8.7`). |
| | | |
| **HardwareProfile API** | `infrastructure.opendatahub.io/v1alpha1` | Graduated to **`infrastructure.opendatahub.io/v1`**. |
| | | |
| **vLLM Container Image** | Pinned RHOAI `3.0` `v0.9.1.0` digest | Moved to **`registry.redhat.io/rhaii/vllm-cuda-rhel9`** (`v0.24.0`). |
| | | |
| **Guardrails Default** | FMS Guardrails Orchestrator | FMS deprecated; **`NeMo Guardrails`** (`nemoguardrails.trustyai.opendatahub.io`) is default. |
| | | |
| **Gateway TLS Secret** | Hardcoded `default-gateway-tls` | Fresh SNO ships **`router-certs-default`** in `openshift-ingress`. |
| | | |
| **Dashboard UI Labels** | `Projects -> Models` (`Started`) | Renamed to **`Projects -> Deployments`** (green **`Ready`** badge). |

Run this quick 5-line shift-left gate against any live cluster *before* writing or applying a single YAML:

```bash
# Interrogate live RHOAI channels, API versions, & TLS secrets first:
P=rhods-operator; G="defaultChannel:|eus-"
oc get packagemanifest "$P" -o yaml | grep -E "$G"
oc explain hardwareprofile.spec | grep -E "^ +[a-zA-Z]+[[:space:]]+<"
T=vllm-cuda-runtime-template; NS=redhat-ods-applications
oc get template "$T" -n "$NS" -o yaml | grep -E "image:|runtime-version"
oc get secret -n openshift-ingress | grep -E "tls|cert"
```

> 💡 **Key Takeaway:** Never apply version-sensitive AI operator manifests from memory or older workshop branches — 10 seconds of `oc explain` and `oc get template` against your live API server eliminates hours of schema debugging.

---

## 4. The 6 Production Battle Scars

### Battle Scar #1: The `8 vCPU` Free ESXi Wall (`Insufficient cpu` & `RollingUpdate` Deadlock)

**1. The Symptom**
Right after applying a standard `DataScienceCluster`, `default-dsc` stayed `READY: False` forever and 16 RHOAI pods piled up in `Pending`:

```text
Warning  FailedScheduling  default-scheduler  0/1 nodes are available: 1 Insufficient cpu.
preemption: 0/1 nodes are available: 1 No preemption victims found for incoming pod.
```

Checking node allocation showed **`cpu: 7494m (99%)`** — even though **`33 GiB` of RAM was completely free** and real CPU usage was under 15%!

**2. The Root Cause**
Kubernetes schedules strictly on **CPU requests**, not real utilization. On an `8 vCPU` Free ESXi VM (`7500m` allocatable after kube-reserved):
* Default OpenShift GitOps (`openshift-gitops`) alone requests **`~2,375m`** across 8 pods even when idle.
* `rhods-operator` defaults to **`3 replicas × 500m = 1,500m`**.
* Enabling all 10 `DataScienceCluster` components (`workbenches`, `aipipelines`, `modelregistry`, `ray`, `kueue`, etc.) requests another `~3,000m+`.
* Worse, later when `OGXServer` rolled out a new pod revision (`RollingUpdate` with `maxSurge: 1`), Revision 1 (`ContainerCreating`) and Revision 2 (`Pending`) **deadlocked each other** for the last `250m` of CPU!

**3. The Clean Declarative Fix**
Instead of hacking live Deployments, use official OLM `Subscription.spec.config` + a lean 4-component `DataScienceCluster` (reclaiming **`+3.6 vCPU`** cleanly):
* **`00-lean-sno-gitops.yaml`:** Set `DISABLE_DEFAULT_ARGOCD_INSTANCE=true` (or uninstall unused GitOps on pure-AI clones).
* **`01-rhoai-operator.yaml`:** Pin `channel: eus-3.5` and set `spec.config.resources.requests.cpu: 100m`.
* **`02-rhoai-dsc.yaml`:** Set ONLY **`dashboard`, `kserve`, `ogx`, and `trustyai`** to `Managed`, and every unused module (including `workbenches`, freeing `+1,000m`!) to `Removed`.
* **`05-llama-32-3b-runtime-isvc.yaml`:** Give the GPU inference pod `requests.cpu: 50m` and `limits.cpu: "4"` (inference compute runs on the GPU, not the host CPU!).
* **Escape hatch for tight SNO `RollingUpdate` deadlocks:** Scale the stale ReplicaSet to `0` (`oc scale rs <old-rs> --replicas=0 -n my-first-model`) so the new pod schedules immediately.

> 💡 **Key Takeaway:** On constrained SNO clusters, `Insufficient cpu` is almost always a **request-inflation problem**, not a real CPU bottleneck — tune OLM `Subscription.spec.config` and disable unused `DataScienceCluster` modules declaratively before touching hardware.

---

### Battle Scar #2: The Exact KV-Cache Math That Saves an `8 GB` GPU from CUDA OOM

**1. The Symptom**
Upstream Showroom launches `Llama-3.2-3B-Instruct` (FP16) with `--max-model-len=20000` and `--gpu-memory-utilization=0.95`. On an `8 GB` (`8188 MiB`) RTX A1000, vLLM crashes on startup with CUDA OOM before serving a single token.

**2. The Root Cause (Do the Math Before Booting!)**
For `Llama-3.2-3B-Instruct` in FP16 (`2 bytes/param`), the exact VRAM budget breaks down into four pieces:
1. **Model weights:** `3.21B × 2 bytes ≈ 6.0 GiB`
2. **CUDA context + PyTorch runtime overhead:** `~0.8 GiB` _(Baseline before 1 token of KV cache = **`~6.8 GiB`**)_
3. **Grouped-Query Attention (GQA) KV Cache per token** (`28` layers, `8` KV heads, `128` head_dim, `2` for K+V, `2` bytes FP16):
   ```text
   KV per token = 2 x 28 x 8 x 128 x 2 bytes = 114,688 bytes = 112 KiB/token
   ```
4. **CUDA Graph capture buffers:** `~0.8–1.0 GiB` (unless `--enforce-eager` is enabled).

Now compare upstream vs. tuned math:
* **Upstream (`--max-model-len=20000`, CUDA graphs ON):** `6.8 GiB` baseline + `2.14 GiB` KV (`20,000 × 112 KiB`) + `~1.0 GiB` CUDA graphs = **`~10.0 GiB` -> instant OOM on `8188 MiB`!**
* **MS-01 Tuned (`--max-model-len=2048 --enforce-eager --gpu-memory-utilization=0.88`):** `6.8 GiB` baseline + **`224 MiB`** KV (`2,048 × 112 KiB`) + `0` CUDA graphs = **`~7.0–7.5 GiB` -> rock-solid `7471 / 8188 MiB` (`91.2%`)!**

**3. The Clean Declarative Fix**
Pin the live RHOAI 3.5.6 `v0.24.0` image and tuned args in `05-llama-32-3b-runtime-isvc.yaml` (keeping `--chat-template` so MCP tool calling still works!):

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

> 💡 **Key Takeaway:** Always calculate `Weights + CUDA overhead + (max_model_len × KV_per_token)` before booting vLLM — on an 8 GB FP16 card, `--enforce-eager` and `--max-model-len=2048` turn a guaranteed crash into a rock-solid 70 tok/s server.

---

### Battle Scar #3: The Hidden RHOAI 3.5.6 Playground `HTTP 500` (`TrustyAI` / `NemoGuardrails` CRD)

**1. The Symptom**
Direct `/v1/chat/completions` `curl` calls to vLLM returned `HTTP 200` cleanly. Yet the moment I opened **Gen AI studio -> Playground** and sent a message, the UI popped a cryptic banner:

```text
[http_500] HTTP error! status: 500
```

**2. The Root Cause**
Inspecting the `gen-ai-ui` pod logs in `redhat-ods-applications` revealed a subtle architectural split that nobody mentions in quickstarts:
* **Direct OpenAI SDK / `curl` calls** talk straight to vLLM (`:8080`) — zero TrustyAI or guardrails required.
* **The RHOAI 3.5.6 Playground BFF (`gen-ai-ui`)**, however, unconditionally queries the `nemoguardrails.trustyai.opendatahub.io` CRD on chat requests (because Red Hat replaced deprecated FMS with NVIDIA **NeMo Guardrails** as the default guardrails integration inside TrustyAI!). Because I had trimmed `trustyai: Removed` to save CPU, the CRD didn't exist — causing `gen-ai-ui` to throw `HTTP 500`.

**3. The Clean Declarative Fix**
Set `trustyai: Managed` in `02-rhoai-dsc.yaml` and re-apply. Within 20 seconds, `nemoguardrails.trustyai.opendatahub.io` installs cleanly and the `HTTP 500` disappears immediately:

```bash
oc apply -f manifests/lab-a1/02-rhoai-dsc.yaml
oc get crd | grep -iE "nemo|trustyai"
```

> 💡 **Key Takeaway:** In RHOAI 3.5.6, headless API inference works without `TrustyAI`, **but** the Gen AI Studio Playground UI depends on `trustyai: Managed` (`nemoguardrails.trustyai.opendatahub.io`) — never set `trustyai: Removed` if you use Playground.

---

### Battle Scar #4: No `Max tokens` Slider in Playground (`[invalid_prompt] max_tokens=4096`)

**1. The Symptom**
Right after fixing `HTTP 500`, sending my first Playground prompt threw a new error:

```text
[invalid_prompt] max_tokens=4096 cannot be greater than max_model_len=max_total_tokens=2048.
Please request fewer output tokens. (parameter=max_tokens, value=4096)
```

I clicked **`Settings -> Model`** on the right pane (see **Figure 1** above!) to lower `Max tokens` — **and there is no `Max tokens` slider in RHOAI 3.5.6 Playground!** Only `Model`, `Temperature: 0 - 2`, and `Streaming`.

**2. The Root Cause**
Inspecting `ConfigMap/llama-stack-config` and `OGXServer/lsd-genai-playground` revealed that RHOAI's OGX Playground hard-wires `VLLM_MAX_TOKENS_1: "4096"` in the `OGXServer` CR env list. Because vLLM enforces the **Golden Token Budget Rule**:

```text
input_tokens + max_tokens <= max_model_len (2048)
```

requesting `max_tokens=4096` violates the `2048` ceiling immediately.

**3. The Clean Declarative Fix**
Patch `VLLM_MAX_TOKENS_1` to **`"1024"`** (giving a balanced `1024` input + `1024` output ceiling inside `2048`) directly on `OGXServer/lsd-genai-playground` so the operator reconciles cleanly:

```bash
NS=my-first-model; O=lsd-genai-playground
F='walk(if type=="object" and .name=="VLLM_MAX_TOKENS_1"'
F="$F then .value=\"1024\" else . end)"
oc get ogxserver "$O" -n "$NS" -o json | jq "$F" | oc replace -f -
oc rollout status deploy/"$O" -n "$NS" --timeout=180s
```

> 💡 **Key Takeaway:** Whenever you lower vLLM's `--max-model-len` for a smaller GPU, always align downstream client defaults (`OGXServer` `VLLM_MAX_TOKENS_1`) so `input_tokens + max_tokens <= max_model_len`.

---

### Battle Scar #5: Bare-Metal `platform: none` Breaks Default `llm-d` Gateway API (`LoadBalancer <pending>`)

**1. The Symptom**
After installing **Leader Worker Set (`stable-v1.1`)** and **Red Hat Connectivity Link (`rhcl-operator`, `stable`)** and creating `Gateway/openshift-ai-inference`, the Envoy gateway pod started running — yet the `Gateway` stayed stuck at `PROGRAMMED: False` and its backing Service hung forever:

```text
service/openshift-ai-inference-openshift-ai-inference   LoadBalancer   172.30.73.233   <pending>
```

**2. The Root Cause**
By default, OpenShift's Istio-backed Gateway controller provisions a `type: LoadBalancer` Service. On AWS/Azure/GCP, a cloud controller assigns an external ELB/NLB IP within seconds. On bare-metal **`platform: none`** without MetalLB, nothing ever fulfills `LoadBalancer`, so the Gateway controller never marks the Gateway `Programmed`.

Look at how RHOAI 3.5.6 itself solved this for its own `data-science-gateway`: it passes a **`ConfigMap`** via `spec.infrastructure.parametersRef` forcing **`spec.type: ClusterIP`**, and fronts it with a standard OpenShift **`Route`**!

**3. The Clean Declarative Fix**
Adopt RHOAI's exact native bare-metal pattern in `08-llmd-gateway.yaml` (`ConfigMap` -> `Gateway.spec.infrastructure.parametersRef` -> `passthrough` `Route`):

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

Pair it with a `termination: passthrough` OpenShift `Route` pointing to `openshift-ai-inference-openshift-ai-inference:443`, and the Gateway flips straight to **`PROGRAMMED: True`**!

> 💡 **Key Takeaway:** On bare-metal OpenShift (`platform: none`), you don't need MetalLB just to run Kubernetes Gateway API / `llm-d` — reuse RHOAI's own `parametersRef` (`ClusterIP`) + passthrough `Route` pattern.

---

### Battle Scar #6: Zero-Root Security & Upstream `AUTH_SERVICE_TIMEOUT` Hygiene

**1. The Symptom**
Copying community vLLM manifests often breaks under OpenShift's strict `restricted-v2` SCC (`PermissionError: '/.cache/huggingface'`), while default RHCL/Authorino gateways can time out under slow auth handshakes (`RHOAIENG-80360`).

**2. The Root Cause**
Even when you serve weights strictly from a local **OCI ModelCar** (`/mnt/models`) with zero Hugging Face Hub downloads, vLLM still uses Hugging Face's Python `transformers` and `huggingface_hub` libraries internally to parse `config.json`, `tokenizer.json`, and model metadata. Those libraries default to creating cache directories under `$HOME/.cache/huggingface` — which fails under OpenShift's `restricted-v2` SCC because arbitrary non-root UIDs (e.g., `1000860000`) map `$HOME` to a read-only `/` root filesystem. Separately, RHCL's default Authorino timeout is aggressive on constrained control planes.

**3. The Clean Declarative Fix**
Bake all three hardening lines directly into your base manifests from Day 1:
* `HF_HOME: /tmp/hf_home` in `05-llama-32-3b-runtime-isvc.yaml` (writable under `restricted-v2` with zero `anyuid` SCC escalation!).
* `automountServiceAccountToken: false` on the predictor pod spec.
* `AUTH_SERVICE_TIMEOUT: "2s"` in `07-llmd-operators.yaml` + `maas-gateway-access=true` namespace label on `redhat-ods-applications`.

> 💡 **Key Takeaway:** Enterprise AI security is cheapest when baked into Day-0 manifests — running vLLM cleanly under `restricted-v2` with `HF_HOME=/tmp/hf_home` takes two lines of YAML and passes strict InfoSec reviews out of the box.

---

## 5. Clean, Modular Repo Layout (Zero `sed`, Zero Hot-Patching)

Instead of editing monolithic bash scripts with brittle `sed` expressions or hot-patching live pods, every fix above lives in clean, ordered declarative YAML files in [`showroom-to-bare-metal/manifests/lab-a1`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a1):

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

**Why Plain Numbered YAML Instead of Helm?** Upstream Red Hat Showroom workshops wrap these same CRDs inside Helm charts to stamp out 10–25 student namespaces (`user1..user25`). For this series, I deliberately chose **plain, self-contained YAML files (`00`–`08`)** so every exact CRD field, annotation, and resource request is visible line-for-line with zero Go-template indirection (`{{ .Values... }}`) — dramatically easier to learn, audit, and debug, and ready to promote into Kustomize overlays or Argo CD GitOps when scaling across `dev`/`prod` clusters.

**Security & Git Hygiene Note:** Notice there are **zero hardcoded secrets** anywhere in `00`–`08`. Even `04-my-first-model-ns-conn.yaml` points strictly to the public Quay.io ModelCar URI, and any future lab requiring real credentials (vCenter passwords, GitHub PATs, AWS/Azure IDs) injects them strictly from git-ignored `secrets.env` files backed by a pre-commit secret guard hook.

> 💡 **Key Takeaway:** Treat even a 1-node homelab with GitOps-grade declarative hygiene — numbered, self-contained manifests with zero `sed` hacks mean you can rebuild from a fresh snapshot in minutes without drift.

---

## 6. Live Proof & Real Telemetry

Here is the end-to-end live verification across the RHOAI 3.5.6 UI, bare-metal NVIDIA GPU driver pod, and OpenShift Gateway/SCC layer:

![RHOAI 3.5.6 Projects Deployments tab showing llama-32-3b-instruct Ready on NVIDIA RTX A1000 8GB](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/02-rhoai35-deployments-ready.png)

_Figure 3: RHOAI 3.5.6 `Projects -> my-first-model -> Deployments` showing `llama-32-3b-instruct` green **Ready** on `vLLM NVIDIA GPU ServingRuntime for KServe (v0.24.0 Latest)` bound to `HardwareProfile/NVIDIA RTX A1000 8GB`._

![RHOAI 3.5.6 Gen AI Playground MCP tab showing GitHub-MCP-Server discovered](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/03-playground-mcp-settings.png)

_Figure 4: Gen AI Playground `Settings -> MCP` discovering `GitHub-MCP-Server` from `ConfigMap/gen-ai-aa-mcp-servers` alongside the live **70 T/s (117ms TTFT)** response._

![nvidia-smi output showing VLLM::EngineCore using 7471MiB of 8188MiB at 58C on NVIDIA RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/04-nvidia-smi-vram-60c.png)

_Figure 5: Live `nvidia-smi` from inside the NVIDIA GPU Operator driver pod — `VLLM::EngineCore` holding steady at **7471 / 8188 MiB (91.2%)** and a cool **58°C (30% fan)** under CUDA 13.2 / Driver `595.91.07`._

![OpenShift terminal showing ClusterIP Gateway Programmed True, passthrough Route, and restricted-v2 SCC](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/05-llmd-gateway-clusterip.png)

_Figure 6: Live verification of `openshift-ai-inference` (`ClusterIP`, `Programmed: True`, `passthrough` Route on `inference-gateway.apps.ai.lab.local`) and zero-root `openshift.io/scc: restricted-v2` + `HF_HOME: /tmp/hf_home`._

### Observed Telemetry Scorecard

| Metric | Live Measured Value | Context / Notes |
| :--- | :--- | :--- |
| **Playground Throughput** | **`70 tok/s`** (`102` tokens in `1.46s`) | Streaming via `OGXServer` -> `vLLM v0.24.0` (`50–70 tok/s` across runs on `RTX A1000 8GB`) |
| | | |
| **Time to First Token (TTFT)** | **`117 ms`** (`67–117 ms` across runs) | Interactive chat feels instant on a 50W workstation GPU |
| | | |
| **CLI Timed `/v1/chat/completions`** | **`27.8 tok/s`** (`60` tokens in `2.16s`) | Includes ephemeral `oc run` container startup + non-streaming round-trip |
| | | |
| **VRAM Utilization & Thermals** | **`7471 / 8188 MiB (91.2%)` · `58°C`** | `30%` fan; `224 MiB` KV cache at `--max-model-len=2048` |
| | | |
| **Cold Pull vs. Cached Restart** | **`~26 min` cold · `~45s` cached** | First boot pulls ~6 GB OCI ModelCar + ~8 GB vLLM image; restarts hit local CRI-O cache |
| | | |
| **Security Context (SCC)** | **`restricted-v2`** (`uid=1000860000`) | Zero `anyuid`, zero root, `HF_HOME=/tmp/hf_home` |

> 💡 **Key Takeaway:** Never stop at `Pod Running` — verify real tokens/sec, TTFT, exact VRAM headroom via `nvidia-smi`, Gateway `Programmed: True`, and `restricted-v2` SCC enforcement end-to-end.

---

## 7. Homelab to Enterprise Production (The Solutions Architect Lens)

When your GPU hardware is fixed — whether it's an `8 GB` edge card or an `8× H100` enterprise node — you only have **five levers across three buckets** when you hit the VRAM ceiling:

| Bucket | Tuning Lever | VRAM Impact on `RTX A1000 8GB` | Trade-Off |
| :--- | :--- | :--- | :--- |
| **1. Model Weights** *(Biggest!)* | **Weight Quantization** (`W4A16` / `AWQ` / `GPTQ` / `FP8`) | Drops `3B` weights **`6.0 GiB -> ~2.0 GiB`** (`+4.0 GiB` freed -> supports `32K+` context!) | Minimal accuracy loss (`~1–2%`) |
| | | | |
| **2. KV Cache** | **KV Cache Quantization** (`--kv-cache-dtype fp8`) | Cuts KV cache RAM in **half** (`112 -> 56 KiB/token`) | Requires Ada/Hopper (`FP8`) or compute overhead |
| | | | |
| **2. KV Cache** | **Cap Context / Concurrency** (`--max-model-len`, `--max-num-seqs`) | Drops KV cache **`2.14 GiB -> 224 MiB`** (what we used for FP16!) | Shorter max prompt + reply window |
| | | | |
| **3. Runtime** | **Disable CUDA Graphs** (`--enforce-eager`) | Saves **`~0.8–1.0 GiB`** immediately | Slightly lower peak batch throughput |
| | | | |
| **3. Runtime / Model** | **Smaller Model (`1B–2B`) or `--cpu-offload-gb`** | Fits ultra-tight edge cards (`4–6 GB`) | Lower reasoning depth or PCIe latency penalty |

And here is how every homelab workaround in this post translates directly to enterprise production architecture:

| Layer | MS-01 Bare-Metal Homelab Pattern | Enterprise Production Pattern |
| :--- | :--- | :--- |
| **Compute & HA** | `8 vCPU` SNO + lean 4-component DSC + OLM CPU request tuning | Dedicated `infra` + `worker` + `gpu` MachineSets with right-sized LimitRanges & PodDisruptionBudgets |
| | | |
| **GPU & Model Sizing** | FP16 `3B` + `--max-model-len=2048 --enforce-eager` on `8 GB` RTX A1000 | `W4A16` / `FP8` quantized `70B+` via `Red Hat AI Inference Server` + `llm-d` Prefill/Decode disaggregation across `H100`/`L40S` |
| | | |
| **Gateway / Ingress** | `ClusterIP` `parametersRef` Gateway + passthrough OpenShift `Route` | MetalLB (bare-metal BGP/L2) or Cloud NLB/ALB fronted by RHCL/Authorino + Limitador token rate limiting |
| | | |
| **Storage & Model Delivery** | Local LVMS (`lvms-vg1`) + public OCI ModelCar (`quay.io`) | OpenShift Data Foundation (ODF) + internal Quay/Harbor mirrored OCI ModelCars for air-gapped reproducibility |

> 💡 **Key Takeaway:** The exact same Kubernetes scheduling, vLLM KV-cache math, and Gateway API mechanics govern an 8 GB edge box and an 8× H100 enterprise cluster — only the scale knob changes.

---

## 8. Cheat Sheet & Next in the Series

### Bookmark Cheat Sheet (RHOAI 3.5.6 on Constrained Bare Metal)
1. **Shift-left first:** Check `oc explain hardwareprofile.spec`, `oc get template vllm-cuda-runtime-template`, and `oc get secret -n openshift-ingress` before applying any workshop YAML.
2. **Reclaim SNO CPU cleanly:** Tune OLM `Subscription.spec.config.resources.requests.cpu`, disable unused `DataScienceCluster` modules, and set GPU pod CPU requests to `50m` (with `limits.cpu: "4"`).
3. **Never guess VRAM:** Calculate `Weights + 0.8 GiB + (max_model_len × KV_per_token)` — for `Llama-3.2-3B` FP16, KV is `112 KiB/token`.
4. **Keep `trustyai: Managed` for Playground:** Direct SDK calls don't need it, but RHOAI 3.5.6 `gen-ai-ui` throws `HTTP 500` without `nemoguardrails.trustyai.opendatahub.io`.
5. **Respect the token ceiling:** `input_tokens + max_tokens <= max_model_len` — patch `VLLM_MAX_TOKENS_1` on `OGXServer` whenever you lower `--max-model-len`.
6. **Bare-metal Gateway API without MetalLB:** Pass `spec.type: ClusterIP` via `Gateway.spec.infrastructure.parametersRef` + a `termination: passthrough` OpenShift `Route`.

### Next in *Showroom to Bare Metal*
Ready to turn this single `8 GB` GPU into a governed, benchmarked enterprise endpoint? Continue straight into **Lab A2**:
- **[Post #02 (`Lab A2 · Part 1`: Governing Hybrid AI on OpenShift AI 3.5)](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i):** Multi-tenant MaaS token quotas (`Free HTTP 429` vs. `Gold HTTP 200`), bare-metal Gateway API, and hybrid failover from our local `3B` GPU to an external `120B` NVIDIA NIM endpoint.
- **[Post #03 (`Lab A2 · Part 2`: Proving AI Readiness on an 8 GB GPU)](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel):** Automated `EvalHub v1` + `MLflow 3.14.0` quality gates, a live Taiwan `TMMLU+` (`3B` vs. `120B`) showdown, and a `C = 1..24` concurrency SLA sweep hitting **`520.5 tok/s` (`19.1×`)**.

*Full modular manifests (`00`–`08`) for this post are live on GitHub: [`showroom-to-bare-metal/manifests/lab-a1`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a1). Hit a different RHOAI 3.5 or bare-metal Gateway API snag? Drop it in the comments — I'm documenting every lab in this series live.*

> 💡 **Key Takeaway:** Master the failure modes once on constrained bare metal, automate the fixes into clean modular YAML, and you'll walk into every enterprise OpenShift AI deployment with calm, tested answers.
