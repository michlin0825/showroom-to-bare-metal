# Lab A1 — Red Hat OpenShift AI 3.5.6 on Constrained Bare Metal (8 GB GPU + 8 vCPU SNO)

Modular, declarative, zero-`sed` manifests deploying **RHOAI 3.5.6 (`eus-3.5`)**, **Llama-3.2-3B-Instruct** (OCI ModelCar + `vLLM v0.24.0`), **Gen AI Playground (`OGX` + `pgvector 0.8.7`)**, **MCP Server Registry**, and an **`llm-d` / RHCL Gateway API** (`ClusterIP` + passthrough `Route` for `platform: none` bare metal).

- **Full Deep-Dive Article (Live on Dev.to):** [Running Red Hat OpenShift AI 3.5 on an 8 GB GPU & Free ESXi 8: 6 Production Battle Scars Cloud Sandboxes Hide](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) ([Markdown source](../../blog/01-rhoai35-rtx-a1000-battle-scars.md))
- **Live Verified Telemetry (`NVIDIA RTX A1000 8GB`, OCP `4.20` SNO):**
  - Playground throughput: **`70 tok/s`** · **`TTFT: 117ms`** (`102` tokens in `1.46s`; `50–70 tok/s` across runs)
  - VRAM & thermals: **`7471 / 8188 MiB`** (`91.2%`) · **`58°C`** (`30%` fan)
  - Pod security: **`openshift.io/scc: restricted-v2`**, non-root UID, `HF_HOME=/tmp/hf_home`

---

## Manifest Inventory (Apply in Numeric Order)

| File | Purpose |
| :--- | :--- |
| `00-lean-sno-gitops.yaml` | Optional: disables default Argo CD instance on `8 vCPU` SNO (`DISABLE_DEFAULT_ARGOCD_INSTANCE=true`) |
| `01-rhoai-operator.yaml` | Installs `rhods-operator` pinned to `eus-3.5` (`3.5.6`) with lean SNO CPU request (`100m`) |
| `02-rhoai-dsc.yaml` | Lean `DataScienceCluster` `v2`: enables `dashboard`, `kserve`, `ogx`, & `trustyai` (`Managed`); sets unused modules to `Removed` |
| `03-gpu-hardwareprofile.yaml` | `infrastructure.opendatahub.io/v1` `HardwareProfile` (`gpu-profile`) for `1x nvidia.com/gpu` |
| `04-my-first-model-ns-conn.yaml` | Creates `my-first-model` namespace + public OCI ModelCar connection `Secret` |
| `05-llama-32-3b-runtime-isvc.yaml` | `ServingRuntime` (`vllm-cuda-rhel9 v0.24.0`, `HF_HOME=/tmp/hf_home`) + `InferenceService` (`--max-model-len=2048 --enforce-eager --gpu-memory-utilization=0.88`) |
| `06-mcp-servers.yaml` | Registers `GitHub-MCP-Server` in `ConfigMap/gen-ai-aa-mcp-servers` (`redhat-ods-applications`) |
| `07-llmd-operators.yaml` | Installs `leader-worker-set` (`stable-v1.1`) + `rhcl-operator` (`stable`, `AUTH_SERVICE_TIMEOUT=2s`) |
| `08-llmd-gateway.yaml` | Bare-metal `GatewayClass` + `ConfigMap` (`spec.type: ClusterIP`) + `Gateway` + passthrough `Route` |

---

## Before You Apply
1. In `08-llmd-gateway.yaml`, replace `inference-gateway.apps.ai.lab.local` with `inference-gateway.apps.<your-cluster-domain>`.
2. After creating the Playground in RHOAI `3.5.6` UI (`Gen AI studio -> Playground`), patch `VLLM_MAX_TOKENS_1="1024"` on `OGXServer/lsd-genai-playground` so Playground stays within `--max-model-len=2048` (see Battle Scar #4 in Post #01).
