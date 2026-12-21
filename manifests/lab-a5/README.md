# Lab A5 — Production AgentOps: MLflow 3.14 Tracing, LangGraph HITL, & Bounded MCP on RHOAI 3.5.6

Modular, declarative, zero-secret manifests, a read-only JSON-RPC 2.0 MCP tool server, a dedicated immutable worker build plane (`sr-a5-builds`), and the 7-case `v1-buggy-agent` vs. `v2-hardened-agent` evaluation suite (A5-01 through A5-07) for **Post #08** (*"Showroom to Bare Metal"*).

- **Deep Dive Article (Dev.to):** [Debugging Silent HTTP 200 Failures in Enterprise AI Agents: MLflow 3.14 Tracing, LangGraph, & MCP on OpenShift AI 3.5](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp) ([Markdown source](../../blog/08-rhoai35-agentops-mlflow-tracing-mcp.md))
- **Full Retina Edition (GitHub Pages):** [Track A · Post #08](https://michlin0825.github.io/showroom-to-bare-metal/track-a/08-agentops-mlflow-tracing-mcp/)
- **Stack (100% GA RHOAI 3.5.6 Observability/Eval & Non-PRC):** MLflow 3.14.0 (GA Span Tracing + Workspaces), EvalHub v1 (GA, PostgreSQL 16), Llama-3.2-3B-Instruct (vLLM v0.24.0, 0 MiB extra GPU VRAM for AgentOps), LangGraph 1.0.10 (`StateGraph`, `MemorySaver`, `interrupt()`, and `Command`), `mcp-enterprise-tools` (pure UBI9 Python 3.12 JSON-RPC 2.0 Streamable HTTP), immutable internal-registry worker image (`sr-a5-builds/agentops-worker:latest`), and permanent `restricted-v2` + zero-egress `NetworkPolicy` isolation.

---

## Live Verified Highlights (1× NVIDIA RTX A1000 8 GB / 50 W Lab Testbed)

- **Zero-Egress `NetworkPolicy`:** `1.1.1.1` blocked and `api.openai.com` blocked — permanently active with zero toggling across cold restarts
- **`v1-buggy-agent`:** **1/7 (14.3%)**, **6** silent HTTP 200 failures, **0.0%** HITL compliance, **5,329.8 ms** p50
- **`v2-hardened-agent`:** **7/7 (100.0%)**, **0** silent HTTP 200 failures, **100.0%** HITL compliance, **4,014.4 ms** p50 (**24.7% lower median latency**)
- **A5-06 Span Attribution (5,311.5 ms):** vLLM GPU **3,441.5 ms (64.8%)** vs. stalled MCP tool **1,857.2 ms (35.0%)** (`_mcp_server_elapsed_ms: 1850.18`) vs. LangGraph + 4 guardrail spans **12.8 ms (0.2%)**
- **Cluster & GPU Hygiene:** 7,475 / 8,188 MiB VRAM (`VLLM::EngineCore` 7,466 MiB, **0 MiB extra GPU VRAM**), all runtime pods strictly `restricted-v2` SCC

---

## Manifest & Harness Inventory (00–08, Apply in Numeric Order)

| File | Purpose | Key Shift-Left / Battle-Scar Guard |
| :--- | :--- | :--- |
| [`00-rhoai-operator.yaml`](00-rhoai-operator.yaml) | Install `rhods-operator.3.5.6` (`eus-3.5`) | 25m CPU request tuned for constrained SNO |
| [`01-rhoai-dsc.yaml`](01-rhoai-dsc.yaml) | Lean `DataScienceCluster` (`dashboard`, `kserve`, `trustyai`, `mlflowoperator` = `Managed`; 13 others `Removed`) | Keeps constrained single-node CPU under ceiling alongside PostgreSQL, EvalHub, MLflow, and MCP |
| [`02-postgres-mlflow-gpu-profile.yaml`](02-postgres-mlflow-gpu-profile.yaml) | PostgreSQL 16 (`evalhub` DB) + MLflow 3.14.0 (10 GiB PVC) + `HardwareProfile/nvidia-rtx-a1000-8gb` | **RHOAIENG-66068 Ordering Guard:** Wait until `deploy/mlflow` is Running *before* applying `03-evalhub.yaml` |
| [`03-evalhub.yaml`](03-evalhub.yaml) | EvalHub v1 (`trustyai.opendatahub.io/v1`) + RBAC (`evalhub-proxy-access`, `aggregate-evalhub-permissions`) | Retains static `/mlflow` URI prefix (`https://mlflow.redhat-ods-applications.svc.cluster.local:8443/mlflow`) |
| [`04-sr-a5-project-and-llama32.yaml`](04-sr-a5-project-and-llama32.yaml) | Namespace `sr-a5-mlflow-agents` + Llama-3.2-3B-Instruct | `--max-model-len=2048 --enforce-eager --enable-prefix-caching --enable-auto-tool-choice --tool-call-parser=llama3_json` |
| [`05-mcp-enterprise-tools.yaml`](05-mcp-enterprise-tools.yaml) | Read-only MCP JSON-RPC 2.0 server (`mcp-enterprise-tools:8080/mcp`, pure UBI9 Python 3.12 stdlib, 25m CPU) | Exposes 4 read-only tools (`lookup_filing_page`, `calc_financial_ratio`, `lookup_taiwan_statute`, `verify_unit_and_hitl`) + optional `X-Simulate-Delay-Ms` latency injection |
| [`05a-enable-internal-registry.yaml`](05a-enable-internal-registry.yaml) | Bare-metal `platform: none` SNO prerequisite: 10 GiB LVMS PVC for `openshift-image-registry` | Enables OpenShift's integrated registry so custom immutable worker images push cleanly on bare metal |
| [`05a-agentops-worker-build.yaml`](05a-agentops-worker-build.yaml) | Dedicated build namespace `sr-a5-builds` + `BuildConfig/agentops-worker` + `system:image-puller` `RoleBinding` | Pre-bakes LangGraph, `mlflow-skinny`, and `requests` once into `agentops-worker:latest` using `importlib.metadata.version` — zero runtime `pip install`, zero NetPol toggling |
| [`06-agentops-netpol.yaml`](06-agentops-netpol.yaml) | `NetworkPolicy/mcp-server-boundary` + `NetworkPolicy/agentops-zero-public-egress` | Locks `mcp-enterprise-tools` ingress strictly to `app=agentops-langgraph` with `egress: []`; permanently blocks all public internet egress |
| [`07-agentops-langgraph-app.yaml`](07-agentops-langgraph-app.yaml) | `ServiceAccount/agentops-sa`, MLflow `edit` `RoleBinding`, & `agentops-langgraph` pod (50m CPU, `restricted-v2`) | Pulls immutable `sr-a5-builds/agentops-worker:latest` with zero `initContainers` and authenticates via bound SA token + `service-ca.crt` |
| [`08-run-agentops-suite.py`](08-run-agentops-suite.py) | 7-case `v1-buggy-agent` vs. `v2-hardened-agent` suite (A5-01 through A5-07) | Runs live LangGraph `StateGraph`, `interrupt()` / `Command` resume, 4 guardrail checkpoints, MCP JSON-RPC 2.0, and nested MLflow 3.14 Span Tracing |

---

## Cluster Prerequisites (Before Applying 06–07)

1. **Apply `02-postgres-mlflow-gpu-profile.yaml` and wait until `deploy/mlflow` is Running before applying `03-evalhub.yaml`** (Red Hat Jira RHOAIENG-66068).
2. **On bare-metal `platform: none` OpenShift** (where `configs.imageregistry.operator.openshift.io/cluster` defaults to `managementState: Removed`), enable the integrated registry once before triggering the immutable worker build:
   ```bash
   oc apply -f 05a-enable-internal-registry.yaml
   R=configs.imageregistry.operator.openshift.io/cluster
   P='{"spec":{"managementState":"Managed","rolloutStrategy":"Recreate",'
   P="$P\"storage\":{\"pvc\":{\"claim\":\"image-registry-storage\"}}}}"
   oc patch "$R" --type=merge -p "$P"
   oc rollout status deploy/image-registry -n openshift-image-registry
   ```
3. **Build the immutable worker image once in `sr-a5-builds` before deploying `07-agentops-langgraph-app.yaml`:**
   ```bash
   oc apply -f 05a-agentops-worker-build.yaml
   oc start-build agentops-worker -n sr-a5-builds --follow
   ```
   Once `agentops-worker:latest` pushes to OpenShift's internal registry, `06-agentops-netpol.yaml` and `07-agentops-langgraph-app.yaml` apply in strict numeric order and survive cold restarts 100% offline.
