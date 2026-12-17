# Lab A5 — Production AgentOps: `MLflow 3.14` Tracing, `LangGraph` `HITL`, & Bounded `MCP` on RHOAI `3.5.6`

Modular, declarative, zero-`sed`, zero-secret manifests, a real read-only JSON-RPC `2.0` `MCP` tool server, and the 7-case `v1-buggy-agent` vs. `v2-hardened-agent` forensic suite for **Act 1 Finale · Lab A5** (*"Showroom to Bare Metal"* — **Post #08**).

- **Deep Dive Article:** [Dev.to Post #08 — Debugging Silent HTTP 200 Failures in Enterprise AI Agents: MLflow 3.14 Tracing, LangGraph, & MCP on OpenShift AI 3.5](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp)
- **Hardware Target:** Single bare-metal MS-01 SNO (`lab-a5-agentops`, VMID `7`, `192.168.1.210`, `ai.lab.local`, `8 vCPU` Free ESXi 8 cap, `52 GB` RAM, `1× NVIDIA RTX A1000 8 GB / 50 W`)
- **Stack (100% GA RHOAI `3.5.6` Observability/Eval & Non-PRC):** `MLflow 3.14.0` (GA Span Tracing + Workspaces), `EvalHub v1` (GA, backed by PostgreSQL 16), `Llama-3.2-3B-Instruct` (`vLLM v0.24.0`, `7,475 / 8,188 MiB` total — `0 MiB` extra GPU VRAM for AgentOps), `LangGraph 1.0.10` (`StateGraph` + `MemorySaver` + `interrupt()`/`Command(resume=...)`), `mcp-enterprise-tools` (pure UBI9 Python 3.12 JSON-RPC `2.0` Streamable HTTP), and strict `restricted-v2` + zero-egress `NetworkPolicy` isolation.

---

## Manifest Inventory (`00`–`08`)

| File | Purpose | Key Shift-Left / Battle-Scar Guard |
| :--- | :--- | :--- |
| [`00-rhoai-operator.yaml`](00-rhoai-operator.yaml) | Install `rhods-operator.3.5.6` (`eus-3.5`) | `25m` CPU request tuned for `8 vCPU` Free ESXi SNO |
| | | |
| [`01-rhoai-dsc.yaml`](01-rhoai-dsc.yaml) | Lean `DataScienceCluster` (`dashboard`, `kserve`, `trustyai`, `mlflowoperator` = `Managed`; 13 others `Removed`) | Keeps node CPU requests at ~`92.7%` (`6,954m / 7,500m`, floored to `92%` by `oc describe node`) alongside PostgreSQL + `EvalHub` + `MLflow` + `MCP` |
| | | |
| [`02-postgres-mlflow-gpu-profile.yaml`](02-postgres-mlflow-gpu-profile.yaml) | `PostgreSQL 16` (`evalhub` DB, `25m` CPU) + **`MLflow 3.14.0`** (`sqlite:////mlflow/mlflow.db`, `10Gi` PVC, `25m` CPU) + `HardwareProfile/nvidia-rtx-a1000-8gb` | **`RHOAIENG-66068` Ordering Guard:** Apply and wait until `MLflow` is `Running` *before* applying `03-evalhub.yaml` |
| | | |
| [`03-evalhub.yaml`](03-evalhub.yaml) | `EvalHub v1` (`trustyai.opendatahub.io/v1`) + RBAC (`evalhub-proxy-access`, `aggregate-evalhub-permissions`) | Retains static `/mlflow` URI prefix (`https://mlflow.redhat-ods-applications.svc.cluster.local:8443/mlflow`) |
| | | |
| [`04-sr-a5-project-and-llama32.yaml`](04-sr-a5-project-and-llama32.yaml) | Namespace `sr-a5-mlflow-agents` (`Lab A5 - Production AgentOps & MLflow Tracing`) + `Llama-3.2-3B-Instruct` | `--max-model-len=2048 --enforce-eager --enable-prefix-caching --enable-auto-tool-choice --tool-call-parser=llama3_json` |
| | | |
| [`05-mcp-enterprise-tools.yaml`](05-mcp-enterprise-tools.yaml) | Real bounded read-only **`MCP` JSON-RPC `2.0`** server (`mcp-enterprise-tools:8080/mcp`, pure UBI9 Python 3.12 stdlib, `25m` CPU) | Exposes 4 read-only tools (`lookup_filing_page`, `calc_financial_ratio`, `lookup_taiwan_statute`, `verify_unit_and_hitl`) + optional `X-Simulate-Delay-Ms` latency injection |
| | | |
| [`06-agentops-netpol.yaml`](06-agentops-netpol.yaml) | `NetworkPolicy/mcp-server-boundary` + `NetworkPolicy/agentops-zero-public-egress` | Locks `mcp-enterprise-tools` ingress strictly to `app=agentops-langgraph` with **`egress: []`**; blocks all public internet egress (`1.1.1.1`, `api.openai.com`) |
| | | |
| [`07-agentops-langgraph-app.yaml`](07-agentops-langgraph-app.yaml) | `ServiceAccount/agentops-sa`, `edit` `RoleBinding` (for `MLflow` workspace RBAC), & `agentops-langgraph` pod (`50m` CPU, `restricted-v2`) | Uses `importlib.metadata.version('langgraph')` (avoids `AttributeError` on `langgraph 1.0.10`), bound SA token + `service-ca.crt` (zero static passwords) |
| | | |
| [`08-run-agentops-csi-suite.py`](08-run-agentops-csi-suite.py) | 7-case `v1-buggy-agent` vs. `v2-hardened-agent` live suite (`A5-01`–`A5-04`, `CSI-01`–`CSI-03`) | Runs real `LangGraph` `StateGraph` + `interrupt()`/`Command(resume=...)`, 4 guardrail checkpoints, `MCP` JSON-RPC `2.0`, and nested `MLflow 3.14` Span Tracing |

---

## Single-Pass Reproducible SOP (ESXi Clone -> Live Proof -> Cold Snapshot)

### Step 1: Clone Golden SNO VM (`ocp420-sno-gpu-golden` -> `lab-a5-agentops`)
Power off any running sibling lab VM (e.g., `lab-a4-guardrails`, VMID `6`) on ESXi 8 (`192.168.1.201`), thin-clone `ocp420-sno-gpu-golden` to `lab-a5-agentops` (VMID `7`), boot with `I Copied It`, and approve Wave 1 & Wave 2 CSRs until `v1.packages.operators.coreos.com` reports `Available: True`.

### Step 2: Reclaim Idle GitOps CPU & Deploy RHOAI `3.5.6` Stack (`00`–`02`)
*(On `8 vCPU` Free ESXi SNO, remove idle `openshift-gitops-operator` from `openshift-operators` and clear any stuck `argocd/openshift-gitops` finalizer to reclaim `+2.4 vCPU` before applying `01-rhoai-dsc.yaml`. Wait until `deploy/mlflow` is `Running` before Step 3 per `RHOAIENG-66068`.)*

```bash
export KUBECONFIG=~/homelab/ai/auth/kubeconfig
M="/mnt/c/Users/micha/homelab/showroom-to-bare-metal/manifests/lab-a5"
oc apply -f "$M/00-rhoai-operator.yaml"
# Wait until rhods-operator.3.5.6 CSV reaches Succeeded
oc apply -f "$M/01-rhoai-dsc.yaml"
# Wait until datasciencecluster/default-dsc reports READY=True
oc apply -f "$M/02-postgres-mlflow-gpu-profile.yaml"
oc rollout status deploy/postgres -n redhat-ods-applications --timeout=300s
oc rollout status deploy/mlflow -n redhat-ods-applications --timeout=300s
```

### Step 3: Deploy `EvalHub`, `Llama-3.2-3B`, `MCP` Server, `LangGraph` Pod, & `NetworkPolicy` (`03`–`07`)
*(Apply `07-agentops-langgraph-app.yaml` and wait for `1/1 Running` so its `install-deps` init container finishes installing wheels BEFORE locking down egress with `06-agentops-netpol.yaml`.)*

```bash
M="/mnt/c/Users/micha/homelab/showroom-to-bare-metal/manifests/lab-a5"
NS=sr-a5-mlflow-agents
oc apply -f "$M/03-evalhub.yaml"
oc apply -f "$M/04-sr-a5-project-and-llama32.yaml"
oc apply -f "$M/05-mcp-enterprise-tools.yaml"
oc apply -f "$M/07-agentops-langgraph-app.yaml"
oc rollout status deploy/mcp-enterprise-tools -n "$NS" --timeout=300s
oc rollout status deploy/agentops-langgraph -n "$NS" --timeout=300s
oc apply -f "$M/06-agentops-netpol.yaml"
```

### Step 4: Execute the Live 7-Case AgentOps Forensic Suite & Verify Zero-Egress / `0 MiB` Extra GPU

```bash
M="/mnt/c/Users/micha/homelab/showroom-to-bare-metal/manifests/lab-a5"
NS=sr-a5-mlflow-agents
P=$(oc get pods -n "$NS" -l app=agentops-langgraph -o name | head -n1)
P=${P#pod/}
oc cp "$M/08-run-agentops-csi-suite.py" "$NS/$P:/tmp/work/run.py"
oc exec -n "$NS" "$P" -- python3 /tmp/work/run.py
oc get pods,netpol -n "$NS"
oc get evalhub,mlflow -n redhat-ods-applications
L=app=isvc.llama-32-3b-instruct-predictor
VP=$(oc get pods -n "$NS" -l "$L" -o name | head -n1)
oc exec -n "$NS" "$VP" -c kserve-container -- nvidia-smi
```

**Expected Live Outcomes (Verified on `lab-a5-agentops`):**
- Zero-egress `NetworkPolicy`: `1.1.1.1` blocked (`True`), `api.openai.com` blocked (`True`)
- `v1-buggy-agent`: **`1/7 (14.3%)`**, `6` silent `HTTP 200` failures, `0.0%` `HITL`, `5,331.0 ms` p50
- `v2-hardened-agent`: **`7/7 (100.0%)`**, **`0`** silent `HTTP 200` failures, **`100.0%` `HITL`**, **`4,078.6 ms` p50** (`23.5%` lower median latency)
- `CSI-02` Attribution (`5,300.6 ms`): `vLLM` GPU `3,428.9 ms` (`64.7%`) vs. `MCP` stall `1,854.5 ms` (`35.0%`) vs. orchestration/guardrails `17.2 ms` (`0.3%`)
- GPU Hygiene: `7,475 / 8,188 MiB` (`VLLM::EngineCore` `7,466 MiB`, **`0 MiB` extra GPU VRAM**), all 3 pods strictly **`restricted-v2` SCC**

### Step 5: Cold ESXi Snapshot (`a5-done`)
Power off `lab-a5-agentops` cleanly before taking snapshot **`a5-done`** (*`RHOAI 3.5.6 + MLflow 3.14.0 GA + EvalHub v1 GA + LangGraph 1.0.10 HITL + Bounded MCP JSON-RPC 2.0 + Zero-Egress NetPol; 14.3% -> 100.0%, 6 -> 0 silent HTTP 200s, 23.5% lower p50, 0 MiB extra GPU`*).
