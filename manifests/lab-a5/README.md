# Lab A5 — Sovereign Financial Disclosure AgentOps: GA MLflow 3.14, PostgresSaver SIGKILL HITL, & Read-Only MCP on RHOAI 3.5.6

Modular, declarative, zero-production-secret (throwaway lab credentials only) manifests, a split least-privilege PostgreSQL 16 bootstrap (`agentops_rw` vs. `mcp_ro` + `postgres`-owned WORM `hitl_audit_log`), a dedicated offline worker build plane (`sr-a5-builds`), a read-only SQL-backed MCP `2025-03-26` tool server (3 financial tools over 6 audited FSC rows), a stateless LangGraph HTTP runtime, the pure-HTTP verification suite (`08-run-agentops-suite.py`), and the full exported run log (`lab_a5_results.json`) for **Post #08** (*"Showroom to Bare Metal"*).

- **Deep Dive Article (Dev.to):** [Debugging Silent HTTP 200 Failures in Enterprise AI Agents: MLflow 3.14 Tracing, LangGraph, & MCP on OpenShift AI 3.5](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp) ([Markdown source](../../blog/08-rhoai35-agentops-mlflow-tracing-mcp.md))
- **Full Retina Edition (GitHub Pages):** [Track A · Post #08](https://michlin0825.github.io/showroom-to-bare-metal/track-a/08-agentops-mlflow-tracing-mcp/)
- **Stack (100% GA RHOAI 3.5.6 & Non-PRC):** MLflow 3.14.0 (GA Span Tracing + Workspaces), EvalHub v1 (GA, PostgreSQL 16), Llama-3.2-3B-Instruct (vLLM v0.24.0, ClusterIP-only, `response_format: json_schema`, 0 MiB added GPU VRAM), LangGraph 1.0.10 (`StateGraph`, `PostgresSaver`, isolated leaf `interrupt()`, `Command(resume=...)`), `mcp-enterprise-tools` (MCP `2025-03-26` `initialize` handshake, PostgreSQL 16 `mcp_ro` `SELECT`-only), immutable internal-registry image (`sr-a5-builds/agentops-worker:latest`), default-deny egress + per-workload `Ingress` `NetworkPolicy`, and surgical `mlflow.kubeflow.org` RBAC.

---

## Live Verified Highlights (1× NVIDIA RTX A1000 8 GB / 50 W On-Prem ESXi SNO Testbed)

- **Zero-Trust Perimeter & Surgical RBAC:** Zero external vLLM Routes (`ClusterIP`-only); both pods blocked on `1.1.1.1`; `mcp-enterprise-tools` blocked on vLLM & MLflow; `vllm-predictor-egress` restricts TCP `8080` ingress strictly to `agentops-langgraph`; `oc auth can-i get secrets --as=system:serviceaccount:sr-a5-mlflow-agents:agentops-sa -n sr-a5-mlflow-agents` → **`no`**
- **`v1-direct-3b` (Organic Baseline, `max_tokens=512`):** **1/7 (14.3%)**, 6 silent HTTP 200 failures (including `58.73%` vs. `58.66%` margin drift on `A5-02` and 5 fabricated subsidiaries on `A5-07`), **7,216.2 ms** p50
- **`v2-langgraph-mcp` (3 Financial MCP Tools, 6 Audited FSC Rows):** **7/7 (100.0%)** with syntax-only unrelated router examples (`1101`/`2454`) and verified `[MCP_INIT] Handshake OK: protocolVersion=2025-03-26` — latency by path: **6.9 ms** pre-GPU Rail #1, **2.15–3.21 s** pre-tool/abstention, **3.91–4.88 s** full grounded 2-pass / HITL pause
- **Adversarial, Concurrency, & WORM Suite (`EDGE-01`–`EDGE-07`):** **7/7 PASS** — valid full-NT$ passes `HTTP 200`, bogus amount wearing `仟元` pauses `HTTP 202`, MCP `isError` propagates as `HTTP 502` + `ERROR` span, missing `/approve` fields return `HTTP 400`, 4 simultaneous `/approve` calls return **`[200, 409, 409, 409]`** (`audit_rows=1`), WORM `hitl_audit_log` denies `DELETE`/`UPDATE` for `agentops_rw`, and non-interrupted `/approve` returns `HTTP 409`
- **Operational Drill #1 (`SIGKILL` Pod-Crash HITL):** Pod #1 (`7354509a`) paused `HTTP 202` → unauthorized approve rejected `HTTP 403` → live `oc delete pod --grace-period=0 --force` → 7 PostgreSQL checkpoints survived → Pod #2 (`79d8f132`) resumed `HTTP 200` (**10.32 ms** MLflow span / **49.5 ms** HTTP resume, zero LLM replay) + 1 WORM `hitl_audit_log` row verified
- **Operational Drill #2 (Labeled `pg_sleep(1.85)` Chaos):** 6,111.1 ms total isolated into **4,231.7 ms GPU (69.2%)** vs. **1,858.3 ms PG16+MCP (30.4%)** vs. **21.1 ms orchestration (0.3%)**
- **Operational Drill #3 (Live Fail-Open MLflow Outage):** Repointing `MLFLOW_TRACKING_URI` to unreachable `https://127.0.0.1:19999/mlflow` served grounded **`HTTP 200`** with connection warning logged (`PASS=True`)
- **Cluster & GPU Hygiene:** 7,473 / 8,188 MiB VRAM (55°C, **0 MiB added GPU VRAM**), all runtime pods strictly `restricted-v2` SCC

---

## Manifest & Harness Inventory (Apply in Numeric Order)

| File | Purpose | Key Shift-Left / Battle-Scar Guard |
| :--- | :--- | :--- |
| [`00-rhoai-operator.yaml`](00-rhoai-operator.yaml) | Install `rhods-operator.3.5.6` (`eus-3.5`) | 25m CPU request tuned for constrained SNO |
| [`01-rhoai-dsc.yaml`](01-rhoai-dsc.yaml) | Lean `DataScienceCluster` (`dashboard`, `kserve`, `trustyai`, `mlflowoperator` = `Managed`) | Keeps constrained single-node CPU under 7,500m ceiling |
| [`02-postgres-mlflow-gpu-profile.yaml`](02-postgres-mlflow-gpu-profile.yaml) | PostgreSQL 16 (`evalhub` DB) + MLflow 3.14.0 (10 GiB PVC) + `HardwareProfile/nvidia-rtx-a1000-8gb` | **RHOAIENG-66068 Ordering Guard:** Wait until `deploy/mlflow` is Running before applying `03-evalhub.yaml` |
| [`03-evalhub.yaml`](03-evalhub.yaml) | EvalHub v1 (`trustyai.opendatahub.io/v1`) + RBAC | Retains static `/mlflow` URI prefix |
| [`04-sr-a5-project-and-llama32.yaml`](04-sr-a5-project-and-llama32.yaml) | Namespace `sr-a5-mlflow-agents` + ClusterIP-only Llama-3.2-3B-Instruct | Zero external vLLM `Route`; `--max-model-len=2048 --enforce-eager --enable-prefix-caching` |
| [`04a-agentops-db-init.yaml`](04a-agentops-db-init.yaml) | Split PG16 DB/role init (`agentops_rw`, `mcp_ro` `SELECT`-only, `postgres`-owned WORM `hitl_audit_log` + `UNIQUE(thread_id)`) | Uses PostgreSQL `DO $body$` (avoids kubelet `$$` collapse), `restartPolicy: Never`, `imagePullPolicy: IfNotPresent` |
| [`05a-enable-internal-registry.yaml`](05a-enable-internal-registry.yaml) | On-prem `platform: none` prerequisite: 10 GiB LVMS PVC for `openshift-image-registry` | Enables internal registry once before running `04b` build |
| [`04b-agentops-worker-build.yaml`](04b-agentops-worker-build.yaml) | Dedicated `sr-a5-builds` namespace + `BuildConfig/agentops-worker` + `system:image-puller` `RoleBinding` | Bakes `langgraph`, `langgraph-checkpoint-postgres`, `psycopg[binary,pool]`, `mlflow-skinny`, and `requests` once offline |
| [`05-mcp-enterprise-tools.yaml`](05-mcp-enterprise-tools.yaml) | Read-only SQL-backed MCP `2025-03-26` server (`mcp-sa`, `automountServiceAccountToken: false`) | 3 read-only financial tools (`lookup_filing_page`, `calc_financial_ratio`, `verify_unit_and_hitl`) + magnitude check + `pg_sleep` chaos hook |
| [`06-agentops-netpol.yaml`](06-agentops-netpol.yaml) | `default-deny-egress` + per-workload `Ingress`/`Egress` policies (`mcp`, `agent`, `vLLM`, `postgres`) | Eliminates Kubernetes additive-NetworkPolicy union leaks and blocks direct pod bypass to vLLM |
| [`07-agentops-langgraph-app.yaml`](07-agentops-langgraph-app.yaml) | Stateless LangGraph HTTP server (`/query`, `/approve`) + surgical `Role/agentops-mlflow-writer` | MCP `initialize` handshake, `PostgresSaver`, isolated leaf `interrupt()`, atomic `UNIQUE` lock, fail-closed Rail #4 (HTTP 422), `sys.exc_info()` fail-open `safe_span()` |
| [`08-run-agentops-suite.py`](08-run-agentops-suite.py) | Pure external HTTP suite running NetPol verify, 7-case financial suite, 7 adversarial/race/WORM checks, & 3 live fault drills | Auto-reconnecting `oc port-forward` across live `SIGKILL` & MLflow outage drill |
| [`lab_a5_results.json`](lab_a5_results.json) | Full raw exported verification results from live RHOAI 3.5.6 run | Exact answers, latencies, edge checks, and drill telemetry cited in Post #08 |
