# Lab A1 — Red Hat OpenShift AI 3.5.6 on an 8 GB On-Premises ESXi SNO

Modular, declarative, zero-secret manifests deploying **RHOAI 3.5.6 (`eus-3.5`, `Manual` CSV pin)**, **Llama-3.2-3B-Instruct** (digest-pinned FP16 and Red Hat W8A8-INT8 OCI ModelCars on vLLM `v0.24.0+rhaiv.16` with `Recreate` strategy), **Gen AI Playground** (`OGXServer` `v1beta1` + pgvector 0.8.7, Technology Preview), **MCP Server Registry**, and a **ClusterIP Gateway API** (`Gateway` + passthrough `Route` + attached `HTTPRoute` verified over `--cacert` HTTPS; `llm-d` `LLMInferenceService` arrives in Lab A2 / Post #02).

- **Deep Dive Article (Dev.to):** [OpenShift AI 3.5 on an 8 GB GPU: 6 Setup Fixes and a 50% Faster INT8 Model](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) · [Markdown source](../../blog/01-rhoai35-rtx-a1000-battle-scars.md)
- **Full Retina Edition (GitHub Pages):** [Track A · Post #01](https://michlin0825.github.io/showroom-to-bare-metal/track-a/01-rhoai35-rtx-a1000/)
- **Sizing Note:** Testbed runs 8 vCPUs / 52 GB RAM (intentionally below Red Hat's documented 32 CPU / 128 GiB SNO minimum for lab-only testing).
- **Recorded Live Telemetry (`lab_a1_results.json`, `n = 20`, `C = 1`, `58–67` tok in / `80` max out via `inference-gateway.apps.ai.lab.local`):**
  - **FP16 (`@sha256:86547525...`):** `6.04 GiB` weights · `0.45 GiB` KV (`4,208` tok) · **28.02 tok/s** p50 decode (`27.98` p10) · **49.3 ms** p50 TTFT (`75.1 ms` p95) · `58°C → 90°C` observed burst (`7,473 / 8,188 MiB`)
  - **Red Hat W8A8-INT8 (`@sha256:e03e3372...`):** `3.45 GiB` weights · **`3.03 GiB` KV (`28,384` tok, +2.58 GiB / +24,176 tok, 6.75× at `0.88`)** · **41.95 tok/s** p50 decode (+49.7%) · **44.8 ms** p50 TTFT (`59.3 ms` p95) · `54°C → 85°C` observed burst (`7,479 / 8,188 MiB`)
  - **Pod Security:** `openshift.io/scc: restricted-v2` (`runAsUser: 1000860000`), `HF_HOME=/tmp/hf_home`, `automountServiceAccountToken: false` (OCP 4.20 also ships `restricted-v3`)

---

## Manifest & Benchmark Inventory

| File | Purpose |
| :--- | :--- |
| [`optional/00-lean-sno-gitops.yaml`](optional/00-lean-sno-gitops.yaml) | Optional SNO-only helper: disables default Argo CD instance (`DISABLE_DEFAULT_ARGOCD_INSTANCE=true`, +1,875m CPU) |
| [`01-rhoai-operator.yaml`](01-rhoai-operator.yaml) | Installs `rhods-operator` pinned to `eus-3.5` / `startingCSV: rhods-operator.3.5.6` (`Manual` approval) + 100m CPU request |
| [`02-rhoai-dsc.yaml`](02-rhoai-dsc.yaml) | Lean `DataScienceCluster` v2: enables `dashboard`, `kserve`, `ogx`, and `trustyai` (`Managed`); sets unused modules to `Removed` |
| [`03-gpu-hardwareprofile.yaml`](03-gpu-hardwareprofile.yaml) | `infrastructure.opendatahub.io/v1` `HardwareProfile/gpu-profile` for 1× `nvidia.com/gpu` |
| [`04-my-first-model-ns-conn.yaml`](04-my-first-model-ns-conn.yaml) | Creates `my-first-model` namespace + digest-pinned FP16 OCI ModelCar connection `Secret` |
| [`05-llama-32-3b-runtime-isvc.yaml`](05-llama-32-3b-runtime-isvc.yaml) | `ServingRuntime` (`vllm-cuda-rhel9` v0.24.0, `HF_HOME=/tmp/hf_home`) + digest-pinned FP16 `InferenceService` (`Recreate` strategy) |
| [`05b-llama-32-3b-int8-isvc.yaml`](05b-llama-32-3b-int8-isvc.yaml) | Optional A/B: dedicated INT8 connection `Secret` (`llama-32-3b-instruct-int8`) + digest-pinned Red Hat `W8A8-INT8` `InferenceService` (`Recreate`) |
| [`06-mcp-servers.yaml`](06-mcp-servers.yaml) | Registers `GitHub-MCP-Server` in `ConfigMap/gen-ai-aa-mcp-servers` (`redhat-ods-applications`) |
| [`06a-ogx-playground.yaml`](06a-ogx-playground.yaml) | Declarative `OGXServer/lsd-genai-playground` (`ogx.io/v1beta1`, `VLLM_MAX_TOKENS_1="1024"`) — apply after initial UI Playground creation |
| [`07-llmd-operators.yaml`](07-llmd-operators.yaml) | Installs `leader-worker-set` (`stable-v1.1`) + `rhcl-operator` (`stable`, `AUTH_SERVICE_TIMEOUT=2s` preparing for Post #02 auth) |
| [`08-llmd-gateway.yaml`](08-llmd-gateway.yaml) | On-prem `GatewayClass` + `ConfigMap` (`spec.type: ClusterIP`) + `Gateway` (`allowedRoutes` selector) + passthrough `Route` + attached `HTTPRoute` |
| [`09-bench-a1-baseline.py`](09-bench-a1-baseline.py) | Verified-TLS (`--cacert`) 20-request streaming A/B harness + `--verify` Gateway/HTTPRoute/SCC check |
| [`lab_a1_results.json`](lab_a1_results.json) | Raw & summarized live n = 20 FP16 vs. W8A8-INT8 benchmark telemetry from the 8 GB RTX A1000 ESXi SNO testbed |

---

## Directory Layout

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

---

## SNO CPU Budget Breakdown & Operational Notes

On an 8 vCPU SNO (7,500m allocatable), default cluster components pushed CPU requests to 7,494m (99%). Declarative tuning reclaimed **3,075m** without hot-patching OLM-managed Deployments:

- **Default Argo CD instance disabled** via [`optional/00-lean-sno-gitops.yaml`](optional/00-lean-sno-gitops.yaml): **+1,875m** (multi-node clusters keep GitOps on infra nodes; removing the idle GitOps operator on a lab SNO frees an additional **+500m**, bringing the total to **3,575m**).
- **RHOAI operator tuning** via `Subscription.spec.config.resources` in [`01-rhoai-operator.yaml`](01-rhoai-operator.yaml): lowering `rhods-operator` from 500m to 100m across 3 replicas frees **+1,200m**.
- **Lean DataScienceCluster** via [`02-rhoai-dsc.yaml`](02-rhoai-dsc.yaml): setting unused modules such as `workbenches` to `Removed` frees another **+1,000m**.
- **Gateway namespace selector note (`RHOAIENG-83207`):** Lab A1 scopes `allowedRoutes` in [`08-llmd-gateway.yaml`](08-llmd-gateway.yaml) by `kubernetes.io/metadata.name` to prevent cross-namespace route hijacking (`RHOAIENG-80360`). Clusters using Red Hat's `maas-gateway-access: "true"` label instead should pair it with `oc label ns redhat-ods-applications maas-gateway-access=true` per Red Hat Jira `RHOAIENG-83207`.

---

## Archived Console Verification Screenshots

Additional RHOAI 3.5.6 Console screenshots captured during Lab A1 verification (trimmed from the main blog post to keep reading flow focused):

- **Projects -> Deployments Ready:** [02-rhoai35-deployments-ready.png](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/assets/a1/02-rhoai35-deployments-ready.png) — confirms `llama-32-3b-instruct` Ready on vLLM NVIDIA GPU ServingRuntime v0.24.0 bound to `HardwareProfile/gpu-profile`.
- **Gen AI Playground MCP Settings:** [03-playground-mcp-settings.png](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/assets/a1/03-playground-mcp-settings.png) — confirms declarative zero-secret discovery of `GitHub-MCP-Server` from `ConfigMap/gen-ai-aa-mcp-servers`.
