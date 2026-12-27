---
title: "Running Red Hat OpenShift AI 3.5 on an 8 GB Testbed: 6 Bare-Metal Battle Scars Cloud Sandboxes Hide"
published: true
description: "Llama-3.2-3B at ~27-28 output tok/s (117 ms TTFT) with OGX Playground and llm-d ClusterIP Gateway on an 8 GB RTX A1000 — KV-cache math, 8 vCPU OLM tuning, and RHOAI 3.5.6 fixes."
tags: openshift, ai, kubernetes, llm
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/01-cover.png?v=3
---

Cloud AI workshops give small 3B demo models generous headroom — a 24 GB GPU, dozens of vCPUs, and an automatic cloud load balancer. That safety net hides the exact memory sizing, scheduling, and ingress traps that surface when enterprise teams pack larger models onto finite on-premises GPU clusters.

In this walkthrough, we rebuilt Red Hat's flagship OpenShift AI 3.5 workshop declaratively on a constrained bare-metal OpenShift testbed — an ESXi 8 VM with PCIe GPU passthrough, 8 vCPUs, 8 GB of GPU memory, and no cloud load balancer. After working through the exact KV-cache physics and solving six real platform surprises, Llama-3.2-3B-Instruct delivered **~27–28 output tokens/sec** (matching the RTX A1000's ~30 tok/s GDDR6 memory-bandwidth ceiling) with **117 ms Time-to-First-Token (TTFT)** inside **7,471 / 8,188 MiB** of VRAM.

*(Part 01 of our "Showroom to Bare Metal" series — written to stand completely on its own.)*

---

## 1. Why Take a Cloud AI Workshop to Bare Metal?

Our starting point was Red Hat's official **Red Hat OpenShift AI (RHOAI) 3.x** showcase (`rhpds/redhat-openshift-ai-3-showroom`). In Red Hat's hosted AWS sandbox (a 24 GB NVIDIA A10G node), that workshop demonstrates three modern pillars effortlessly:

- Serving an LLM from an **OCI ModelCar** *(a container image that packages model weights directly inside an enterprise registry)* on vLLM via KServe RawDeployment.
- Chatting with the model inside RHOAI's **Gen AI Studio Playground** *(powered by **OGX**, Red Hat's RHOAI 3.5 rename of Llama Stack — Technology Preview in 3.5)* connected to external tools over **MCP** *(Model Context Protocol, an open standard for LLM tool integration)*.
- Exposing models through the Kubernetes Gateway API (llm-d and Red Hat Connectivity Link) to prepare for multi-tenant **Model-as-a-Service (MaaS)**.

Production enterprise clusters run on multi-GPU L40S, H100, H200, or B200 servers rather than an 8 GB workstation card. Even at datacenter scale, teams still hit finite VRAM ceilings once 70B+ models and multi-tenant quotas enter the picture, alongside strict bare-metal ingress rules where no cloud load-balancer controller exists.

> **Testbed & Context at a Glance**
> - **Hardware Discipline:** Every live run below used a budget-constrained Minisforum MS-01 running ESXi 8.0 U3e Free, passing a low-profile **NVIDIA RTX A1000 (8 GB / 50 W)** via PCIe DirectPath to a **Single-Node OpenShift (SNO) 4.20** VM (Kubernetes v1.33.13, 8 vCPU hard cap / 7,500m allocatable, 52 GB RAM, `platform: none` bare-metal user-provisioned install, RHOAI 3.5.6 on `eus-3.5`).
> - **Why Constrain the Lab:** Tightening VRAM and CPU intentionally forces the exact KV-cache budgeting, Kubernetes scheduling quotas, and bare-metal Gateway API mechanics that carry straight onto enterprise GPU clusters.
> - **Support Tiers (RHOAI 3.5):** Per the official [Red Hat OpenShift AI 3.5 Release Notes](https://docs.redhat.com/en/documentation/red_hat_openshift_ai_self-managed/3.5/html/3.5_release_notes/index), KServe RawDeployment, `eus-3.5`, and core llm-d serving are **GA**, **OGX / Gen AI Studio Playground** (OGXServer + pgvector) is **Technology Preview**, and legacy **Foundation Model Stack (FMS)** Guardrails Orchestrator is **Deprecated** in favor of NVIDIA NeMo Guardrails.

Once we respected those VRAM and scheduling bounds, even this 50 W single-user testbed GPU delivered clean interactive inference:

![RHOAI 3.5.6 Gen AI Playground running Llama-3.2-3B-Instruct at 117 ms TTFT and 1.46 s total on an 8 GB RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/01-playground-50tps-hero.png)

_Figure 1: Live RHOAI 3.5.6 Gen AI Playground serving Llama-3.2-3B-Instruct at **117 ms TTFT** and **1.46 s total** on an 8 GB RTX A1000, with no Max tokens slider._

Notice one subtle metric quirk in the UI screenshot above: the Playground's **70 T/s** badge divides combined prompt and output tokens (`T: 102`) by wall time, whereas true single-stream output decode is **~27–28 tok/s** (unpacked in Section 6).

> **Series Roadmap (8 Parts — Showroom to Bare Metal)**
> - **Parts 1–3 (Platform, MaaS, & Readiness):** Bare-metal RHOAI 3.5 setup (this post), governed hybrid cloud-burst MaaS routing, and EvalHub quality + concurrency SLA gates.
> - **Parts 4–6 (Sovereign zh-TW RAG):** Two-plane ingestion and burst sizing, real Taiwan PDF layout and amendment taming, and Milvus 2.5 ICU hybrid retrieval on 8 GB VRAM.
> - **Parts 7–8 (Security & Agents):** Zero-extra-VRAM NVIDIA NeMo Guardrails for Taiwan PDPA (Personal Data Protection Act) and stateful LangGraph + MCP agent tracing in MLflow 3.14.

> **Key Takeaway:** Our constrained bare-metal lab did more than save cloud bills — it surfaced the exact vLLM memory math, Kubernetes scheduling budgets, and Gateway API mechanics that show up in real on-premises deployments.

---

## 2. The Hardware Gap: Cloud Sandbox vs. Single-Node Bare Metal

Putting the complete request path on one page shows how both ingress planes — OpenShift AI's `data-science-gateway` for the Playground UI and the bare-metal ClusterIP llm-d Gateway for API clients — converge onto the single PCIe-passthrough RTX A1000:

![Architecture diagram of Red Hat OpenShift AI 3.5.6 on bare-metal Minisforum MS-01 SNO with 8 GB RTX A1000, OGX Playground, TrustyAI, MCP, and ClusterIP llm-d Gateway](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/00-architecture-diagram.png?v=4)

_Figure 2: End-to-end Lab A1 architecture on bare-metal OpenShift 4.20 SNO — showing `data-science-gateway` (Playground, TrustyAI, MCP) and the ClusterIP llm-d Gateway path down to the RTX A1000._

Comparing the upstream cloud sandbox against our bare-metal node immediately explains why unmodified workshop manifests fail:

| Constraint | Upstream Cloud Showroom | Our Bare-Metal MS-01 SNO | Engineering Impact |
| :--- | :--- | :--- | :--- |
| **GPU VRAM** | 24 GB NVIDIA A10G (AWS g5) | **8 GB (8,188 MiB) NVIDIA RTX A1000** | Upstream `--max-model-len=20000` triggers CUDA OOM immediately (~10.0 GiB needed). |
| **vCPU Budget** | 16–32+ vCPUs multi-node | **8 vCPU hard cap** (7,500m allocatable) | Default multi-component DataScienceCluster (DSC) + idle GitOps hit 99% CPU requests and stall scheduling. |
| **Storage CSI** | Cloud EBS / gp3 | **LVMS** *(Logical Volume Manager Storage, `lvms-vg1`)* | Fast local NVMe thin-pool with zero external SAN required. |
| **Ingress / LB** | AWS ELB / NLB (LoadBalancer) | **`platform: none`** (no cloud LB controller) | Default Istio/Gateway API Service hangs indefinitely at LoadBalancer Pending. |

> **Key Takeaway:** While regulated on-premises OpenShift AI clusters run on multi-node enterprise GPU servers (L40S, H100, H200, B200) rather than an 8 GB SNO box, every engineering discipline forced here — finite VRAM budgeting, strict scheduling quotas, and bare-metal ingress without a cloud load balancer — mirrors real enterprise bare-metal operations.

---

## 3. Inspecting Live Schemas First: Catching RHOAI 3.5.6 Drift

Before applying a single manifest from older RHOAI 3.0 or 3.3 workshop templates, we ran a 10-second check against our live **RHOAI 3.5.6 (`eus-3.5`)** API server. That quick habit caught **six breaking schema and runtime shifts** upfront:

| Layer | Older Workshop Repo (3.0 / 3.3) | Live RHOAI 3.5.6 (`eus-3.5`) Reality |
| :--- | :--- | :--- |
| **Playground Operator** | `llamastackoperator: Managed` | Replaced by **`ogx: Managed`** (`OGXServer` CR + pgvector 0.8.7; Technology Preview). |
| **HardwareProfile API** | `infrastructure.opendatahub.io/v1alpha1` | Graduated to **`infrastructure.opendatahub.io/v1`**. |
| **vLLM Container Image** | Pinned RHOAI 3.0 v0.9.1.0 digest | Moved to **`registry.redhat.io/rhaii/vllm-cuda-rhel9`** (v0.24.0). |
| **Guardrails Default** | FMS Guardrails Orchestrator | Legacy FMS deprecated; **NeMo Guardrails** (`nemoguardrails.trustyai.opendatahub.io`) is the recommended path. |
| **Gateway TLS Secret** | Hardcoded `default-gateway-tls` | Fresh SNO ships **`router-certs-default`** in `openshift-ingress`. |
| **Dashboard UI Labels** | Projects -> Models (Started) | Renamed to **Projects -> Deployments** (green **Ready** badge). |

This 6-line pre-flight check became our standard starting ritual on every lab cluster:

```bash
P=rhods-operator; G="defaultChannel:|eus-"
oc get packagemanifest "$P" -o yaml | grep -E "$G"
oc explain hardwareprofile.spec | grep -E "^ +[a-zA-Z]+[[:space:]]+<"
T=vllm-cuda-runtime-template; NS=redhat-ods-applications
oc get template "$T" -n "$NS" -o yaml | grep -E "image:|runtime-version"
oc get secret -n openshift-ingress | grep -E "tls|cert"
```

> **Key Takeaway:** Spending 10 seconds with `oc explain` and `oc get template` against the live API server saved us hours of debugging version drift from older workshop branches.

---

## 4. Six Bare-Metal Surprises (And How We Solved Each Declaratively)

Once we started deploying the stack piece by piece on our 8 vCPU / 8 GB GPU node, six real platform realities surfaced in quick succession.

### 1. 8 vCPU Scheduling Wall -> Lean 4-Component DSC & OLM Tuning

Right after applying a broad DataScienceCluster, `default-dsc` stayed `READY: False` while 16 RHOAI pods piled up in Pending:

```text
Warning  FailedScheduling  default-scheduler  0/1 nodes are available: 1 Insufficient cpu.
preemption: 0/1 nodes are available: 1 No preemption victims found for incoming pod.
```

Node CPU requests sat at **7,494m (99%)**, even though **33 GiB of RAM sat free** and live CPU utilization hovered below 15%. Kubernetes schedules strictly on declared CPU requests, not live load — and on an 8 vCPU VM (7,500m allocatable), idle OpenShift GitOps (~2,375m across the default Argo CD instance and its operator), 3 replicas of `rhods-operator` (1,500m), and unused DSC modules consumed the entire budget before a single model pod could start. Later, during an OGXServer rollout (`maxSurge: 1`), Revision 1 and Revision 2 deadlocked each other fighting for the final 250m.

Rather than editing live Deployments that **Operator Lifecycle Manager (OLM)** immediately reverts, we paired OLM `Subscription.spec.config` tuning with a lean 4-of-13 component DataScienceCluster, cleanly reclaiming **+3.6 vCPU** (3,575m) on our non-GitOps SNO testbed (multi-node production clusters keep GitOps intact on dedicated infra nodes):

- Disabled default Argo CD (`00-lean-sno-gitops.yaml`, +1,875m), removed the idle `openshift-gitops-operator` on this lab clone (+500m), and pinned `rhods-operator` to `eus-3.5` with a 100m CPU request (`01-rhoai-operator.yaml`, +1,200m across 3 replicas -> 3,575m total).
- Kept only **`dashboard`, `kserve`, `ogx`, and `trustyai`** as `Managed` in `02-rhoai-dsc.yaml`, setting the other 9 of 13 DSC component keys — including `workbenches` (avoiding another 1,000m of notebook overhead) — to `Removed`.
- Set our GPU inference pod to `requests.cpu: 50m` and `limits.cpu: "4"` (`05-llama-32-3b-runtime-isvc.yaml`), since model compute runs on the GPU rather than host cores.
- For tight SNO rollout deadlocks, scaling the stale ReplicaSet to 0 (`oc scale rs <old-rs> --replicas=0`) immediately unblocked the replacement pod.

### 2. 10 GiB CUDA OOM Default -> Exact KV-Cache Math for 8 GB VRAM

Conceptually, fitting an LLM onto a small GPU comes down to four memory buckets: model weights, PyTorch's CUDA runtime overhead, the **KV cache**, and optional CUDA Graph capture buffers.

The upstream workshop launches Llama-3.2-3B-Instruct in FP16 with `--max-model-len=20000` and `--gpu-memory-utilization=0.95`. On our 8,188 MiB RTX A1000, vLLM crashed immediately with CUDA OOM. Working out the exact Grouped-Query Attention (GQA) memory budget showed why:

1. **Model weights (3.21B × 2 bytes):** ~6.0 GiB
2. **CUDA context & PyTorch overhead:** ~0.8 GiB (~6.8 GiB baseline before a single token)
3. **KV cache per token** (28 layers, 8 KV heads, 128 `head_dim`, K+V, FP16): `2 x 28 x 8 x 128 x 2 bytes = 114,688 bytes` (**112 KiB/token**)
4. **CUDA Graph buffers:** ~0.8–1.0 GiB unless disabled with `--enforce-eager`

At `--max-model-len=20000`, the upstream flags demanded 6.8 + 2.14 + 1.0 ≈ **10.0 GiB** — guaranteed OOM. Setting `--max-model-len=2048`, `--enforce-eager`, and `--gpu-memory-utilization=0.88` shrank the minimum per-sequence KV reservation by 89.8% (from 2,187.5 MiB down to **224 MiB**) and eliminated CUDA Graph buffers. Because `--gpu-memory-utilization=0.88` tells vLLM to pre-allocate the remaining safe KV pool up to ~7,205 MiB plus CUDA driver and context overhead, the live process settled cleanly at **7,462 MiB** (`VLLM::EngineCore`) inside **7,471 / 8,188 MiB (91.2%)** total VRAM while keeping `--chat-template` intact for MCP tool calling:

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

![KV-Cache and 8 GB GPU VRAM Budget Chart contrasting the ~10.0 GiB OOM default against the 7,471 of 8,188 MiB tuned fit on an NVIDIA RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/06-kv-cache-and-vram-math-chart.png?v=4)

_Figure 3: Exact 8 GB GPU VRAM budget in binary GiB/MiB — upstream 20,000-token defaults hit CUDA OOM (~10.0 GiB), while 2,048 tokens with eager execution hold steady at **7,471 / 8,188 MiB (91.2%)**._

### 3. Silent Playground HTTP 500 -> Enabling the TrustyAI CRD

Direct `/v1/chat/completions` `curl` calls returned HTTP 200 cleanly. Yet the moment we opened **Gen AI studio -> Playground** and sent a prompt, the UI threw `[http_500] HTTP error! status: 500`.

Checking `gen-ai-ui` logs in `redhat-ods-applications` revealed a subtle architectural split. Direct API calls speak straight to vLLM, requiring zero guardrails CRDs. The RHOAI 3.5.6 Playground backend (`gen-ai-ui`), however, unconditionally queries `nemoguardrails.trustyai.opendatahub.io` on chat requests — and because we had trimmed `trustyai: Removed` to save CPU, that CRD did not exist. Setting `trustyai: Managed` in `02-rhoai-dsc.yaml` installed the CRD within 20 seconds and resolved the HTTP 500 immediately.

### 4. Missing Max Tokens Slider -> Patching OGXServer to 1,024

One second after clearing the HTTP 500, our next Playground prompt returned:

```text
[invalid_prompt] max_tokens=4096 cannot be greater than max_model_len=max_total_tokens=2048.
```

Looking at **Figure 1**'s right pane, RHOAI 3.5.6 Playground exposes only Temperature and Streaming — no Max tokens slider. Under the hood, `OGXServer/lsd-genai-playground` defaults to `VLLM_MAX_TOKENS_1: "4096"`, violating vLLM's core rule that `input_tokens + max_tokens <= max_model_len` (2,048). Patching `VLLM_MAX_TOKENS_1` to `"1024"` directly on the `OGXServer` CR gave us a clean 1,024 input + 1,024 output balance and let the operator reconcile cleanly:

```bash
NS=my-first-model; O=lsd-genai-playground
F='walk(if type=="object" and .name=="VLLM_MAX_TOKENS_1"'
F="$F then .value=\"1024\" else . end)"
oc get ogxserver "$O" -n "$NS" -o json | jq "$F" | oc replace -f -
oc rollout status deploy/"$O" -n "$NS" --timeout=180s
```

### 5. LoadBalancer Pending on Bare Metal -> ClusterIP Gateway API + Passthrough Route

After installing **Leader Worker Set (LWS)** on channel `stable-v1.1` and **Red Hat Connectivity Link (RHCL)** via `rhcl-operator` (`stable`), our Envoy pod for `Gateway/openshift-ai-inference` started cleanly — yet the Gateway stayed stuck at Programmed False because its default `type: LoadBalancer` Service hung at Pending on our bare-metal (`platform: none`) cluster with no cloud load-balancer controller.

Inspecting how RHOAI 3.5.6 wires its own `data-science-gateway` showed the exact native bare-metal pattern: pass a ConfigMap via `spec.infrastructure.parametersRef` forcing `spec.type: ClusterIP`, lock listener route attachment with `allowedRoutes.namespaces.from: Selector` matching `kubernetes.io/metadata.name` (preventing cross-namespace route hijacking per Red Hat Jira RHOAIENG-80360), and front it with a passthrough OpenShift Route (`08-llmd-gateway.yaml`, which also defines `GatewayClass/openshift-ai-inference`). Clusters that instead adopt Red Hat's custom-label MaaS selector `maas-gateway-access: "true"` pair it with `oc label ns redhat-ods-applications maas-gateway-access=true --overwrite` per RHOAIENG-83207:

```yaml
# Excerpt from 08-llmd-gateway.yaml (full file also defines GatewayClass)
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
      allowedRoutes:
        namespaces:
          from: Selector
          selector:
            matchExpressions:
              - key: kubernetes.io/metadata.name
                operator: In
                values:
                  - openshift-ingress
                  - redhat-ods-applications
                  - my-first-model
---
apiVersion: route.openshift.io/v1
kind: Route
metadata:
  name: openshift-ai-inference
  namespace: openshift-ingress
spec:
  host: inference-gateway.apps.ai.lab.local
  port:
    targetPort: 443
  tls:
    insecureEdgeTerminationPolicy: Redirect
    termination: passthrough
  to:
    kind: Service
    name: openshift-ai-inference-openshift-ai-inference
    weight: 100
```

With ClusterIP assigned via `parametersRef`, the Gateway flipped straight to **Programmed True**, and the matching passthrough Route pointed at port 443 exposed it externally — zero MetalLB required.

### 6. Non-Root PermissionError -> HF_HOME Under restricted-v2 SCC

Even when serving weights strictly from a local OCI ModelCar (`/mnt/models`), vLLM's internal Hugging Face libraries attempt to create cache folders under `$HOME/.cache/huggingface`. Under OpenShift's strictest default non-root security profile (**`restricted-v2` SCC**, *Security Context Constraints*), arbitrary UIDs map `$HOME` to a read-only `/` filesystem and crash with `PermissionError`.

Setting `HF_HOME=/tmp/hf_home` in the container `env` list on the `ServingRuntime` and `automountServiceAccountToken: false` on the `InferenceService` predictor (`05-llama-32-3b-runtime-isvc.yaml`) kept vLLM 100% compliant under `restricted-v2` with zero privilege escalation. Separately, setting `AUTH_SERVICE_TIMEOUT: "2s"` in `07-llmd-operators.yaml` prevented Authorino's default 200 ms cache-miss timeout (Red Hat Jira RHOAIENG-71638) from returning HTTP 500 or 503 under tight 8 vCPU load.

> **Key Takeaway:** Baking KV-cache math, `restricted-v2` cache paths (`HF_HOME=/tmp/hf_home`), Authorino timeout tuning, and bare-metal ClusterIP Gateway configs into Day-0 declarative YAML turned six fragile pitfalls into a clean, repeatable standup.

---

## 5. Modular Declarative Layout (Why Plain YAML Instead of Helm?)

Rather than relying on monolithic bash scripts or brittle `sed` patches, we organized all nine manifests into ordered, self-contained YAML files (00–08):

```text
manifests/lab-a1/
├── 00-lean-sno-gitops.yaml          # Disables idle default Argo CD on 8 vCPU SNO
├── 01-rhoai-operator.yaml           # Pins rhods-operator to eus-3.5 (3.5.6) + 100m CPU req
├── 02-rhoai-dsc.yaml                # 4-of-13 lean DSC (dashboard, kserve, ogx, trustyai)
├── 03-gpu-hardwareprofile.yaml      # HardwareProfile v1 (gpu-profile, 1x nvidia.com/gpu)
├── 04-my-first-model-ns-conn.yaml   # Namespace + public OCI ModelCar Secret
├── 05-llama-32-3b-runtime-isvc.yaml # vLLM v0.24.0 + 8 GB tuned args + HF_HOME=/tmp/hf_home
├── 06-mcp-servers.yaml              # ConfigMap/gen-ai-aa-mcp-servers (GitHub-MCP-Server)
├── 07-llmd-operators.yaml           # LWS stable-v1.1 + RHCL stable (AUTH_SERVICE_TIMEOUT=2s)
└── 08-llmd-gateway.yaml             # Bare-metal ClusterIP parametersRef Gateway + passthrough Route
```

Upstream Red Hat Showroom workshops wrap these CRDs inside Helm charts to stamp out dozens of student namespaces (`user1..user25`). For this series, we deliberately chose **plain numbered YAML files** so every exact CRD field, annotation, and CPU request stays readable line-by-line with zero template indirection — much easier to learn, audit, and promote into Kustomize or Argo CD GitOps later. Every manifest stays completely secret-free, with future credentials loaded strictly from git-ignored env files.

> **Key Takeaway:** Treating even a 1-node homelab with GitOps-grade declarative hygiene let us rebuild cleanly from snapshots in minutes without drift.

---

## 6. Live Telemetry & End-to-End Verification

Seeing pods reach Running is only half the story. We verified the full stack across the RHOAI 3.5.6 UI, MCP server discovery, `nvidia-smi` inside the GPU driver pod, and OpenShift Gateway/SCC status:

![RHOAI 3.5.6 Projects Deployments tab showing llama-32-3b-instruct Ready on NVIDIA RTX A1000 8GB](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/02-rhoai35-deployments-ready.png)

_Figure 4: RHOAI 3.5.6 Projects -> `my-first-model` -> Deployments showing `llama-32-3b-instruct` green **Ready** on vLLM NVIDIA GPU ServingRuntime for KServe (v0.24.0 Latest) bound to `HardwareProfile/gpu-profile` (displayed as NVIDIA RTX A1000 8GB)._

With the model endpoint Ready, opening **Settings -> MCP** inside Gen AI Playground confirmed zero-secret discovery of our declarative `GitHub-MCP-Server` ConfigMap alongside live 117 ms TTFT streaming:

![RHOAI 3.5.6 Gen AI Playground MCP tab showing GitHub-MCP-Server discovered](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/03-playground-mcp-settings.png)

_Figure 5: Gen AI Playground Settings -> MCP discovering `GitHub-MCP-Server` from `ConfigMap/gen-ai-aa-mcp-servers` alongside the live **117 ms TTFT** response._

Lab A1 verifies zero-secret MCP discovery here; invoking remote `api.githubcopilot.com/mcp` tools requires supplying a GitHub PAT in the lock prompt (and as noted above, the UI's 70 T/s badge counts combined prompt+output tokens versus ~27–28 real output tok/s).

Checking `nvidia-smi` directly inside the NVIDIA GPU Operator driver pod validated our KV-cache VRAM ceiling and 50 W thermal envelope between prompts (steady-state idle P8 / 0% GPU-Util with the full vLLM KV pool allocated):

![nvidia-smi output showing total GPU VRAM at 7,471 of 8,188 MiB with VLLM::EngineCore at 7,462 MiB and 58C on NVIDIA RTX A1000](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/04-nvidia-smi-vram-60c.png?v=2)

_Figure 6: Live `nvidia-smi` inside the NVIDIA GPU Operator driver pod — holding **7,471 / 8,188 MiB (91.2%)** (`VLLM::EngineCore` at **7,462 MiB**) at **58°C (30% fan, 50 W cap)** under CUDA 13.2._

Finally, inspecting the OpenShift control plane confirmed our bare-metal ClusterIP Gateway reached **Programmed True** behind its passthrough Route while vLLM ran strictly non-root under `restricted-v2`:

![OpenShift terminal showing ClusterIP Gateway Programmed True, passthrough Route, and restricted-v2 SCC](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a1/05-llmd-gateway-clusterip.png?v=3)

_Figure 7: Live verification of `openshift-ai-inference` (ClusterIP, Programmed True, passthrough Route on `inference-gateway.apps.ai.lab.local`) and zero-root `openshift.io/scc: restricted-v2` with `HF_HOME=/tmp/hf_home`._

### Live Lab A1 Telemetry Summary

Rolling those three live proofs together establishes our single-user bare-metal baseline before moving on to multi-tenant governance and concurrency sweeps:

| Metric | Live Measured Value | Context / Notes |
| :--- | :--- | :--- |
| **True Single-Stream Decode (CLI)** | **27.8 tok/s** (60 output tokens in 2.16 s) | Matches the RTX A1000 ~30 tok/s GDDR6 roofline (192 GB/s / 6.4 GB FP16) and Post #03's C = 1 sweep (27.2 tok/s) |
| **Playground UI Badge (Total Tokens)** | **70 T/s UI badge** (T: 102 in 1.46 s -> **~27–28 real output tok/s**) | OGX Playground divides total tokens (prompt + template + ~35 completion tokens) by wall time — making completion-token CLI timing a more reliable decode measure than total-token UI badges |
| **Time to First Token (TTFT)** | **117 ms** | Single-user Playground prompt captured in Figures 1 & 5 on a 50 W testbed GPU |
| **VRAM & Thermals** | **7,471 / 8,188 MiB (91.2%) · 58°C** | `VLLM::EngineCore` at 7,462 MiB; 30% fan; 224 MiB min KV slot at `--max-model-len=2048` |
| **Cold Pull vs. Cached Restart** | **~26 min cold · ~45 s cached** | First boot pulls ~6 GB OCI ModelCar + ~8 GB vLLM image |
| **Security Context (SCC)** | **`restricted-v2`** (non-root UID, e.g., 1000860000) | Zero `anyuid`, zero root, `HF_HOME=/tmp/hf_home` |

> **Key Takeaway:** Measuring completion-token CLI throughput (`27.8 tok/s`), steady VRAM (`7,471 / 8,188 MiB`), and non-root `restricted-v2` compliance gives us an honest bare-metal baseline before adding MaaS governance and concurrency testing.

---

## 7. From Homelab Physics to Enterprise Production

When GPU hardware is fixed — whether it is an 8 GB edge card or an 8× H100 node — five tuning levers across three buckets govern VRAM headroom:

| Bucket | Tuning Lever | VRAM Impact on RTX A1000 8 GB | Trade-Off |
| :--- | :--- | :--- | :--- |
| **1. Model Weights** | **Weight Quantization** (W4A16 / AWQ / GPTQ 4-bit; or FP8 8-bit) | Drops 3B weights **6.0 GiB → ~2.0 GiB** (4-bit) or **~3.0 GiB** (FP8) | Minimal accuracy loss (~1–2%) |
| **2. KV Cache** | **KV Cache Quantization** (`--kv-cache-dtype fp8`) | Cuts KV cache VRAM in **half** (112 → 56 KiB/token) | Requires Ada/Hopper for native FP8 (our Ampere RTX A1000 lacks FP8 Tensor Cores) |
| **2. KV Cache** | **Cap Context / Concurrency** (`--max-model-len`, `--max-num-seqs`) | Drops KV cache **2.14 GiB → 224 MiB** (our FP16 choice) | Shorter max prompt + reply window |
| **3. Runtime** | **Disable CUDA Graphs** (`--enforce-eager`) | Saves **~0.8–1.0 GiB** immediately | Slightly lower peak batch throughput |
| **3. Runtime / Model** | **Smaller Model (1B–2B) or `--cpu-offload-gb`** | Fits ultra-tight edge cards (4–6 GB) | Lower reasoning depth or PCIe latency penalty |

Every workaround we used on this single node also maps cleanly onto a full enterprise OpenShift AI cluster:

| Layer | MS-01 Bare-Metal Homelab Pattern | Enterprise Production Pattern |
| :--- | :--- | :--- |
| **Compute & HA** | 8 vCPU SNO + lean 4-component DSC + OLM CPU request tuning | Dedicated infra, worker, and GPU MachineSets with LimitRanges and PodDisruptionBudgets |
| **GPU & Model Sizing** | FP16 3B + `--max-model-len=2048 --enforce-eager` on 8 GB RTX A1000 | W4A16 / FP8 quantized 70B+ via Red Hat AI Inference Server + llm-d Prefill/Decode disaggregation |
| **Gateway / Ingress** | ClusterIP `parametersRef` Gateway + passthrough OpenShift Route | MetalLB (bare-metal BGP/L2) or Cloud NLB/ALB fronted by RHCL/Authorino + Limitador |
| **Storage & Model Delivery** | Local LVMS (`lvms-vg1`) + public OCI ModelCar (Quay.io) | OpenShift Data Foundation (ODF) + internal Quay/Harbor mirrored OCI ModelCars |

> **Key Takeaway:** The exact same Kubernetes scheduling, vLLM KV-cache math, and Gateway API mechanics we stress-tested on this 8 GB lab node govern multi-GPU L40S, H100, and H200 clusters — where production topologies layer on multi-GPU parallelism, HA MachineSets, and enterprise storage.

---

## What's Next & Join the Conversation

We now have a clean, single-model inference node running at ~27–28 output tok/s on our bare-metal testbed — which immediately raises the next enterprise question: **how do we turn one unprotected model into a governed, multi-tenant platform with token rate limits and cloud-burst failover?**

If you've run OpenShift AI or vLLM on constrained edge or bare-metal GPUs, what was the trickiest memory or Gateway API surprise your team hit? We'd love to compare notes in the comments.

**Series Navigation:** *Part 01 (You are here)* · **[Next: Post #02 — Governing Hybrid AI with MaaS & Gateway API ->](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Running Red Hat OpenShift AI 3.5 on an 8 GB Testbed: 6 Bare-Metal Battle Scars Cloud Sandboxes Hide](https://michlin0825.github.io/showroom-to-bare-metal/track-a/01-rhoai35-rtx-a1000/)
- **Reproducible Code & Manifests:** All modular, zero-`sed`, secret-free YAML manifests (00–08) live in **[`manifests/lab-a1/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a1)**.
