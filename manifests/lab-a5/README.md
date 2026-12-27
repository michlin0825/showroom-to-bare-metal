# Lab A5 — Sovereign AgentOps: GA MLflow 3.14, PostgresSaver Pod-Crash HITL, & Read-Only MCP on RHOAI 3.5.6

Modular, declarative, zero-production-secret (throwaway lab credentials only) manifests, a split least-privilege PostgreSQL 16 bootstrap (`agentops_rw` vs. `mcp_ro`), a dedicated immutable worker build plane (`sr-a5-builds`), a read-only SQL-backed JSON-RPC 2.0 MCP tool server, stateless LangGraph HTTP runtime, and the pure-HTTP 8-probe + 2-drill verification suite for **Post #08** (*"Showroom to Bare Metal"*).

- **Deep Dive Article (Dev.to):** [Debugging Silent HTTP 200 Failures in Enterprise AI Agents: MLflow 3.14 Tracing, LangGraph, & MCP on OpenShift AI 3.5](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp) ([Markdown source](../../blog/08-rhoai35-agentops-mlflow-tracing-mcp.md))
- **Full Retina Edition (GitHub Pages):** [Track A · Post #08](https://michlin0825.github.io/showroom-to-bare-metal/track-a/08-agentops-mlflow-tracing-mcp/)
- **Stack (100% GA RHOAI 3.5.6 & Non-PRC):** MLflow 3.14.0 (GA Span Tracing + Workspaces), EvalHub v1 (GA, PostgreSQL 16), Llama-3.2-3B-Instruct (vLLM v0.24.0, `response_format: json_schema`, 0 MiB added GPU VRAM), LangGraph 1.0.10 (`StateGraph`, `PostgresSaver`, `interrupt()`, `Command(resume=...)`), `mcp-enterprise-tools` (PostgreSQL 16 `mcp_ro` `SELECT`-only), immutable internal-registry image (`sr-a5-builds/agentops-worker:latest`), per-workload default-deny `NetworkPolicy`, and surgical `mlflow.kubeflow.org` RBAC.

---

## Live Verified Highlights (1× NVIDIA RTX A1000 8 GB / 50 W Lab Testbed)

- **Dual-Pod `NetworkPolicy` & Surgical RBAC:** Both pods blocked on `1.1.1.1`; `mcp-enterprise-tools` additionally blocked on vLLM & MLflow; `oc auth can-i get secrets --as=system:serviceaccount:sr-a5-mlflow-agents:agentops-sa -n sr-a5-mlflow-agents` → **`no`**
- **`v1-direct-3b` (Organic Baseline):** **1/8 (12.5%)**, 7 silent HTTP 200 failures, **6,436.3 ms** p50
- **`v2-langgraph-mcp` (Run #1 → Run #2):** **4/8 (50.0%, 3,375.8 ms p50)** with terse 3B prompt → **8/8 (100.0%, 1,959.2 ms p50, 69.6% lower)** after generic tool disambiguation — zero `if case_id` hacks
- **Operational Drill #1 (Live Pod-Crash HITL Durability):** Pod #1 (`8691d8d8`) paused HTTP 202 → unauthorized approve rejected HTTP 403 → live `oc delete pod` → 7 PostgreSQL checkpoints survived → Pod #2 (`beb2916e`) resumed HTTP 200 (**8.65 ms** MLflow span / **31.5 ms** total handler wall-clock, zero LLM replay) + `hitl_audit_log` row verified
- **Operational Drill #2 (Labeled `pg_sleep(1.85)` Chaos):** 7,040.0 ms total cleanly isolated into **5,160.6 ms GPU (73.3%)** vs. **1,859.2 ms PG16+MCP (26.4%)** vs. **20.2 ms orchestration (0.3%)**
- **Cluster & GPU Hygiene:** 7,473 / 8,188 MiB VRAM (55°C, **0 MiB added GPU VRAM**), all runtime pods strictly `restricted-v2` SCC

---

## Manifest & Harness Inventory (Apply in Numeric Order)

| File | Purpose | Key Shift-Left / Battle-Scar Guard |
| :--- | :--- | :--- |
| [`00-rhoai-operator.yaml`](00-rhoai-operator.yaml) | Install `rhods-operator.3.5.6` (`eus-3.5`) | 25m CPU request tuned for constrained SNO |
| [`01-rhoai-dsc.yaml`](01-rhoai-dsc.yaml) | Lean `DataScienceCluster` (`dashboard`, `kserve`, `trustyai`, `mlflowoperator` = `Managed`; 13 others `Removed`) | Keeps constrained single-node CPU under 7,500m ceiling |
| [`02-postgres-mlflow-gpu-profile.yaml`](02-postgres-mlflow-gpu-profile.yaml) | PostgreSQL 16 (`evalhub` DB) + MLflow 3.14.0 (10 GiB PVC) + `HardwareProfile/nvidia-rtx-a1000-8gb` | **RHOAIENG-66068 Ordering Guard:** Wait until `deploy/mlflow` is Running before applying `03-evalhub.yaml` |
| [`03-evalhub.yaml`](03-evalhub.yaml) | EvalHub v1 (`trustyai.opendatahub.io/v1`) + RBAC | Retains static `/mlflow` URI prefix |
| [`04-sr-a5-project-and-llama32.yaml`](04-sr-a5-project-and-llama32.yaml) | Namespace `sr-a5-mlflow-agents` + Llama-3.2-3B-Instruct | `--max-model-len=2048 --enforce-eager --enable-prefix-caching` |
| [`04a-agentops-db-init.yaml`](04a-agentops-db-init.yaml) | Split PG16 DB/role init (`agentops_state`/`agentops_rw` vs. `agentops_data`/`mcp_ro` `SELECT`-only) + lab Secrets | Uses PostgreSQL `DO $body$` (avoids kubelet `$$` collapse), `restartPolicy: Never`, `imagePullPolicy: IfNotPresent` |
| [`05a-enable-internal-registry.yaml`](05a-enable-internal-registry.yaml) | Bare-metal `platform: none` prerequisite: 10 GiB LVMS PVC for `openshift-image-registry` | Enables internal registry once before running `04b` build |
| [`04b-agentops-worker-build.yaml`](04b-agentops-worker-build.yaml) | Dedicated `sr-a5-builds` namespace + `BuildConfig/agentops-worker` + `system:image-puller` `RoleBinding` | Bakes `langgraph`, `langgraph-checkpoint-postgres`, `psycopg[binary,pool]`, `mlflow-skinny`, and `requests` once offline |
| [`05-mcp-enterprise-tools.yaml`](05-mcp-enterprise-tools.yaml) | Read-only SQL-backed MCP JSON-RPC 2.0 server (`mcp-sa`, `automountServiceAccountToken: false`) | 4 parameterized read-only tools (`lookup_filing_page`, `calc_financial_ratio`, `lookup_taiwan_statute`, `verify_unit_and_hitl`) + labeled `pg_sleep` chaos hook |
| [`06-agentops-netpol.yaml`](06-agentops-netpol.yaml) | `default-deny-egress` + 3 per-workload policies + `postgres-allow-agentops` | Eliminates Kubernetes additive-NetworkPolicy union leaks completely |
| [`07-agentops-langgraph-app.yaml`](07-agentops-langgraph-app.yaml) | Stateless LangGraph HTTP server (`/query`, `/approve`) + surgical `Role/agentops-mlflow-writer` | `PostgresSaver` `ConnectionPool`, isolated leaf `hitl_approval_node`, `vLLM json_schema`, 4 active rails, fail-open `safe_span()` |
| [`08-run-agentops-suite.py`](08-run-agentops-suite.py) | Pure external HTTP client running dual-pod NetPol verify, 8-probe organic showdown, & 2 operational drills | Auto-reconnecting `oc port-forward` across live `oc delete pod` + exports `lab_a5_results.json` |
