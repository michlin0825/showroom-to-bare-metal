# Lab A1 — Red Hat OpenShift AI 3.5.6 on an 8 GB On-Premises ESXi SNO

Modular, declarative, zero-secret manifests deploying **RHOAI 3.5.6 (`eus-3.5`, `Manual` CSV pin)**, **Llama-3.2-3B-Instruct** (digest-pinned FP16 and Red Hat W8A8-INT8 OCI ModelCars on vLLM `v0.24.0+rhaiv.16`), **Gen AI Playground** (`OGXServer` `v1beta1` + pgvector 0.8.7, Technology Preview), **MCP Server Registry**, and an **llm-d / RHCL Gateway API** (`ClusterIP` + passthrough `Route` + attached `HTTPRoute` verified over `--cacert` HTTPS).

- **Deep Dive Article (Dev.to):** [Running Red Hat OpenShift AI 3.5 on an 8 GB Testbed: 6 On-Premises Sizing and Routing Realities](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) · [Markdown source](../../blog/01-rhoai35-rtx-a1000-battle-scars.md)
- **Full Retina Edition (GitHub Pages):** [Track A · Post #01](https://michlin0825.github.io/showroom-to-bare-metal/track-a/01-rhoai35-rtx-a1000/)
- **Committed Live Telemetry (`lab_a1_results.json`, `n = 20` verified-TLS runs via `inference-gateway.apps.ai.lab.local`):**
  - **FP16 (`@sha256:86547525...`):** `6.04 GiB` weights · `0.45 GiB` KV (`4,208` tok) · **28.02 tok/s** p50 decode (`27.98` p10) · **49.3 / 75.1 ms** p50/p95 TTFT · `58°C → 90°C` load (`7,473 / 8,188 MiB`)
  - **Red Hat W8A8-INT8 (`@sha256:e03e3372...`):** `3.45 GiB` weights · **`3.03 GiB` KV (`28,384` tok, 6.75×)** · **41.95 tok/s** p50 decode (+49.7%) · **44.8 / 59.3 ms** p50/p95 TTFT · `54°C → 85°C` load (`7,479 / 8,188 MiB`)
  - **Pod Security:** `openshift.io/scc: restricted-v2` (`runAsUser: 1000860000`), `HF_HOME=/tmp/hf_home`, `automountServiceAccountToken: false` (OCP 4.20 also ships `restricted-v3`)

---

## Manifest & Benchmark Inventory

| File | Purpose |
| :--- | :--- |
| [`optional/00-lean-sno-gitops.yaml`](optional/00-lean-sno-gitops.yaml) | Optional SNO-only helper: disables default Argo CD instance (`DISABLE_DEFAULT_ARGOCD_INSTANCE=true`, +1,875m CPU) |
| [`01-rhoai-operator.yaml`](01-rhoai-operator.yaml) | Installs `rhods-operator` pinned to `eus-3.5` / `startingCSV: rhods-operator.3.5.6` (`Manual` approval) + 100m CPU request |
| [`02-rhoai-dsc.yaml`](02-rhoai-dsc.yaml) | Lean `DataScienceCluster` v2: enables `dashboard`, `kserve`, `ogx`, and `trustyai` (`Managed`); sets unused modules to `Removed` |
| [`03-gpu-hardwareprofile.yaml`](03-gpu-hardwareprofile.yaml) | `infrastructure.opendatahub.io/v1` `HardwareProfile/gpu-profile` for 1× `nvidia.com/gpu` |
| [`04-my-first-model-ns-conn.yaml`](04-my-first-model-ns-conn.yaml) | Creates `my-first-model` namespace + public OCI ModelCar connection `Secret` |
| [`05-llama-32-3b-runtime-isvc.yaml`](05-llama-32-3b-runtime-isvc.yaml) | `ServingRuntime` (`vllm-cuda-rhel9` v0.24.0, `HF_HOME=/tmp/hf_home`) + digest-pinned FP16 `InferenceService` (`--max-model-len=2048 --enforce-eager --gpu-memory-utilization=0.88`) |
| [`05b-llama-32-3b-int8-isvc.yaml`](05b-llama-32-3b-int8-isvc.yaml) | Optional A/B `InferenceService` using digest-pinned Red Hat `W8A8-INT8` ModelCar (`llama-3.2-3b-instruct-quantized.w8a8`) |
| [`06-mcp-servers.yaml`](06-mcp-servers.yaml) | Registers `GitHub-MCP-Server` in `ConfigMap/gen-ai-aa-mcp-servers` (`redhat-ods-applications`) |
| [`06a-ogx-playground.yaml`](06a-ogx-playground.yaml) | Declarative `OGXServer/lsd-genai-playground` (`ogx.io/v1beta1`) with `VLLM_MAX_TOKENS_1="1024"` |
| [`07-llmd-operators.yaml`](07-llmd-operators.yaml) | Installs `leader-worker-set` (`stable-v1.1`) + `rhcl-operator` (`stable`, `AUTH_SERVICE_TIMEOUT=2s`) |
| [`08-llmd-gateway.yaml`](08-llmd-gateway.yaml) | On-prem `GatewayClass` + `ConfigMap` (`spec.type: ClusterIP`) + `Gateway` (`allowedRoutes` selector) + passthrough `Route` + attached `HTTPRoute` |
| [`09-bench-a1-baseline.py`](09-bench-a1-baseline.py) | Verified-TLS (`--cacert`) 20-request streaming A/B harness + `--verify` Gateway/HTTPRoute/SCC check |
| [`lab_a1_results.json`](lab_a1_results.json) | Raw & summarized live `n = 20` FP16 vs. W8A8-INT8 benchmark telemetry from the 8 GB RTX A1000 ESXi SNO testbed |
