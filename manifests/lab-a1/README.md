# Lab A1 — Red Hat OpenShift AI 3.5.6 on Constrained Bare Metal (8 GB GPU + 8 vCPU SNO)

Modular, declarative, zero-secret manifests deploying **RHOAI 3.5.6 (`eus-3.5`)**, **Llama-3.2-3B-Instruct** (OCI ModelCar + vLLM v0.24.0), **Gen AI Playground** (OGX + pgvector 0.8.7, Technology Preview), **MCP Server Registry**, and an **llm-d / RHCL Gateway API** (`ClusterIP` + passthrough `Route` for `platform: none` bare metal).

- **Deep Dive Article (Dev.to):** [Running Red Hat OpenShift AI 3.5 on an 8 GB Testbed: 6 Bare-Metal Battle Scars Cloud Sandboxes Hide](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) · [Markdown source](../../blog/01-rhoai35-rtx-a1000-battle-scars.md)
- **Full Retina Edition (GitHub Pages):** [Track A · Post #01](https://michlin0825.github.io/showroom-to-bare-metal/track-a/01-rhoai35-rtx-a1000/)
- **Live Verified Telemetry (NVIDIA RTX A1000 8 GB, OpenShift 4.20 SNO):**
  - Measured decode throughput: **~27–28 output tok/s** (27.8 tok/s CLI streaming; Playground UI badge shows 70 T/s across 102 total prompt+completion tokens / 1.46 s) · **117 ms TTFT**
  - VRAM & thermals: **7,471 / 8,188 MiB** total VRAM (91.2%; `VLLM::EngineCore` 7,462 MiB) · **58°C** (30% fan, 50 W cap)
  - Pod security: `openshift.io/scc: restricted-v2`, non-root UID, `HF_HOME=/tmp/hf_home`

---

## Manifest Inventory (00–08, Apply in Numeric Order)

| File | Purpose |
| :--- | :--- |
| [`00-lean-sno-gitops.yaml`](00-lean-sno-gitops.yaml) | Optional: disables default Argo CD instance on 8 vCPU SNO (`DISABLE_DEFAULT_ARGOCD_INSTANCE=true`) |
| [`01-rhoai-operator.yaml`](01-rhoai-operator.yaml) | Installs `rhods-operator` pinned to `eus-3.5` (3.5.6) with lean SNO CPU request (100m) |
| [`02-rhoai-dsc.yaml`](02-rhoai-dsc.yaml) | Lean `DataScienceCluster` v2: enables `dashboard`, `kserve`, `ogx`, and `trustyai` (`Managed`); sets 9 unused modules to `Removed` |
| [`03-gpu-hardwareprofile.yaml`](03-gpu-hardwareprofile.yaml) | `infrastructure.opendatahub.io/v1` `HardwareProfile/gpu-profile` for 1× `nvidia.com/gpu` |
| [`04-my-first-model-ns-conn.yaml`](04-my-first-model-ns-conn.yaml) | Creates `my-first-model` namespace + public OCI ModelCar connection `Secret` |
| [`05-llama-32-3b-runtime-isvc.yaml`](05-llama-32-3b-runtime-isvc.yaml) | `ServingRuntime` (`vllm-cuda-rhel9` v0.24.0, `HF_HOME=/tmp/hf_home`) + `InferenceService` (`--max-model-len=2048 --enforce-eager --gpu-memory-utilization=0.88`) |
| [`06-mcp-servers.yaml`](06-mcp-servers.yaml) | Registers `GitHub-MCP-Server` in `ConfigMap/gen-ai-aa-mcp-servers` (`redhat-ods-applications`) |
| [`07-llmd-operators.yaml`](07-llmd-operators.yaml) | Installs `leader-worker-set` (`stable-v1.1`) + `rhcl-operator` (`stable`, `AUTH_SERVICE_TIMEOUT=2s`) |
| [`08-llmd-gateway.yaml`](08-llmd-gateway.yaml) | Bare-metal `GatewayClass` + `ConfigMap` (`spec.type: ClusterIP`) + `Gateway` (`allowedRoutes` namespace selector) + passthrough `Route` |

---

## Before You Apply
1. In `08-llmd-gateway.yaml`, replace `inference-gateway.apps.ai.lab.local` with `inference-gateway.apps.<your-cluster-domain>`.
2. `08-llmd-gateway.yaml` allowlists namespaces by `kubernetes.io/metadata.name` (`openshift-ingress`, `redhat-ods-applications`, `my-first-model`) to prevent cross-namespace route hijacking (Red Hat Jira RHOAIENG-80360). If you switch the Gateway selector to Red Hat's custom-label MaaS pattern (`maas-gateway-access: "true"`), also label `redhat-ods-applications` per RHOAIENG-83207: `oc label ns redhat-ods-applications maas-gateway-access=true --overwrite`.
3. After creating the Playground in RHOAI 3.5.6 UI (Gen AI studio -> Playground), patch `VLLM_MAX_TOKENS_1="1024"` on `OGXServer/lsd-genai-playground` so Playground stays within `--max-model-len=2048` (see Surprise #4 in Post #01).
