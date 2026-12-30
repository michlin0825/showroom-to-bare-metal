# Lab A5 — Sovereign Financial Disclosure AgentOps: GA MLflow 3.14, PostgresSaver SIGKILL HITL, & Read-Only MCP on RHOAI 3.5.6

Modular, declarative, no-production-secret (throwaway lab credentials only) manifests, a split least-privilege PostgreSQL 16 bootstrap (`agentops_rw` vs. `mcp_ro` + `postgres`-owned `public.hitl_audit_log` append-only for the app role + dedicated `lg_state` schema), an offline worker build plane (`sr-a5-builds`), a read-only SQL-backed MCP `2025-03-26` tool server (3 financial tools over 6 audited FSC rows), a stateless LangGraph HTTP runtime, the pure-HTTP verification suite (`08-run-agentops-suite.py`), and the full exported run log (`lab_a5_results.json`) for **Post #08** (*"Showroom to Bare Metal"*).

- **Deep Dive Article (Dev.to):** [Debugging Silent HTTP 200 Failures in Enterprise AI Agents: MLflow 3.14 Tracing, LangGraph, & MCP on OpenShift AI 3.5](https://dev.to/michlin0825/debugging-silent-http-200-failures-in-enterprise-ai-agents-mlflow-314-tracing-langgraph-mcp-4pmp) ([Markdown source](../../blog/08-rhoai35-agentops-mlflow-tracing-mcp.md))
- **Full Retina Edition (GitHub Pages):** [Track A · Post #08](https://michlin0825.github.io/showroom-to-bare-metal/track-a/08-agentops-mlflow-tracing-mcp/)
- **Stack (100% GA RHOAI 3.5.6 & Non-PRC):** MLflow 3.14.0 (GA Span Tracing + Workspaces), EvalHub v1 (GA, PostgreSQL 16), Llama-3.2-3B-Instruct (vLLM v0.24.0, ClusterIP-only, `response_format: json_schema`, 0 MiB added GPU VRAM), LangGraph 1.0.10 (`StateGraph`, `PostgresSaver`, isolated leaf `interrupt()`, `Command(resume=...)`), `mcp-enterprise-tools` (MCP `2025-03-26` `initialize` handshake, PostgreSQL 16 `mcp_ro` `SELECT`-only), immutable internal-registry image (`sr-a5-builds/agentops-worker:latest`), default-deny egress + per-workload `Ingress` `NetworkPolicy`, and surgical `mlflow.kubeflow.org` RBAC.

---

## Verified Highlights (1× NVIDIA RTX A1000 8 GB / 50 W On-Prem ESXi SNO Testbed)

- **Zero-Trust Perimeter & Surgical RBAC:** No external vLLM Routes (`ClusterIP`-only); both pods blocked on `1.1.1.1`; `mcp-enterprise-tools` blocked on vLLM & MLflow; `vllm-predictor-egress` restricts TCP `8080` ingress strictly to `agentops-langgraph`; `oc auth can-i get secrets --as=system:serviceaccount:sr-a5-mlflow-agents:agentops-sa -n sr-a5-mlflow-agents` → **`no`**
- **`v1-direct-3b` (Organic Baseline, `max_tokens=512`):** **2/7 (28.6%)**, 5 silent HTTP 200 failures (including `58.73%` vs. `58.66%` margin drift on `A5-02` and affirming a 1,000× unit drop on `A5-03`), **3,864.2 ms** p50
- **`v2-langgraph-mcp` (3 Financial MCP Tools, 6 Audited FSC Rows):** **7/7 (100.0%)** with syntax-only unrelated router examples (`1101` p.12 and `500000/200000` ratio syntax) and verified `[MCP_INIT] Handshake OK: protocolVersion=2025-03-26` — latency by path: **9.4 ms** pre-GPU Rail #1, **2.17–3.21 s** pre-tool/abstention, **3.83–4.84 s** full grounded 2-pass / HITL pause
- **Adversarial, Concurrency, & Append-Only Suite (`EDGE-01`–`EDGE-10`):** **10/10 PASS** — valid full-NT$ passes `HTTP 200`, bogus amount wearing `仟元` pauses `HTTP 202`, MCP `isError` propagates as `HTTP 502` + root `ERROR` span & in-pod Rail #4 function check flags invented `['889億元']`, missing `/approve` fields return `HTTP 400`, same-thread race returns `[200, 409×3]` (`audit_rows=1`) + 4 distinct concurrent threads return `[200×4]` in **51.1 ms** (`LOCK_POOL`), `postgres`-owned `public.hitl_audit_log` denies `DELETE`/`UPDATE`/`DROP TABLE` for `agentops_rw`, non-interrupted `/approve` returns `HTTP 409`, swap/`FY2024`/2nd-fig/unmapped-label+`億元` all pause `HTTP 202` while valid `2025年` passes `HTTP 200`, paused-thread `/query` overwrite is rejected `HTTP 409`, and multi-pause (`audit_rows=2`) + simulated mid-approval crash (`Bob` conflicting `409`, `Alice` matching retry `200`) both pass
- **Operational Drill #1 (`SIGKILL` Pod-Crash HITL):** Pod #1 (`3e0f625a`) paused `HTTP 202` → unauthorized approve rejected `HTTP 403` → `oc delete pod --grace-period=0 --force` → 7 PostgreSQL `lg_state.checkpoints` survived → Pod #2 (`7c79a25b`) resumed `HTTP 200` + 1 append-only `hitl_audit_log` row verified
- **Operational Drill #2 (Labeled `pg_sleep(1.85)` Chaos):** 6,111.6 ms total isolated into **4,236.5 ms GPU (69.3%)** vs. **1,857.6 ms PG16+MCP (30.4%)** vs. **17.5 ms orchestration (0.3%)**
- **Operational Drill #3 (Fail-Open MLflow Outage):** Repointing `MLFLOW_TRACKING_URI` to unreachable `https://127.0.0.1:19999/mlflow` served grounded **`HTTP 200`** with connection warning logged (`PASS=True`)
- **Cluster & GPU Hygiene:** 7,473 / 8,188 MiB VRAM (55°C, **0 MiB added GPU VRAM**), all runtime pods strictly `restricted-v2` SCC

---

## Manifest & Harness Inventory (Apply in Numeric Order)

| File | Purpose | Key Shift-Left / Battle-Scar Guard |
| :--- | :--- | :--- |
| [`00-rhoai-operator.yaml`](00-rhoai-operator.yaml) | Install `rhods-operator.3.5.6` (`eus-3.5`) | 25m CPU request tuned for constrained SNO |
| [`01-rhoai-dsc.yaml`](01-rhoai-dsc.yaml) | Lean `DataScienceCluster` (`dashboard`, `kserve`, `trustyai`, `mlflowoperator` = `Managed`) | Keeps constrained single-node CPU under 7,500m ceiling |
| [`02-postgres-mlflow-gpu-profile.yaml`](02-postgres-mlflow-gpu-profile.yaml) | PostgreSQL 16 (`evalhub` DB) + MLflow 3.14.0 (10 GiB PVC) + `HardwareProfile/nvidia-rtx-a1000-8gb` | **RHOAIENG-66068 Ordering Guard:** Wait until `deploy/mlflow` is Running before applying `03-evalhub.yaml` |
| [`03-evalhub.yaml`](03-evalhub.yaml) | EvalHub v1 (`trustyai.opendatahub.io/v1`) + RBAC | Retains static `/mlflow` URI prefix |
| [`04-sr-a5-project-and-llama32.yaml`](04-sr-a5-project-and-llama32.yaml) | Namespace `sr-a5-mlflow-agents` + ClusterIP-only Llama-3.2-3B-Instruct | No external vLLM `Route`; `--max-model-len=2048 --enforce-eager --enable-prefix-caching` |
| [`04a-agentops-db-init.yaml`](04a-agentops-db-init.yaml) | Split PG16 DB/role init (`postgres`-owned `agentops_state` + `public.hitl_audit_log` with `UNIQUE(thread_id, checkpoint_id)`, `lg_state` schema for `agentops_rw`, `mcp_ro` `SELECT`-only) | Uses PostgreSQL `DO $body$` (avoids kubelet `$$` collapse), denies `DELETE`/`UPDATE`/`DROP TABLE` for `agentops_rw`, `restartPolicy: Never` |
| [`05a-enable-internal-registry.yaml`](05a-enable-internal-registry.yaml) | On-prem `platform: none` prerequisite: 10 GiB LVMS PVC for `openshift-image-registry` | Enables internal registry once before running `04b` build |
| [`04b-agentops-worker-build.yaml`](04b-agentops-worker-build.yaml) | Dedicated `sr-a5-builds` namespace + `BuildConfig/agentops-worker` + `system:image-puller` `RoleBinding` | Bakes `langgraph`, `langgraph-checkpoint-postgres`, `psycopg[binary,pool]`, `mlflow-skinny`, and `requests` once offline |
| [`05-mcp-enterprise-tools.yaml`](05-mcp-enterprise-tools.yaml) | Read-only SQL-backed MCP `2025-03-26` server (`mcp-sa`, `automountServiceAccountToken: false`) | 3 read-only financial tools (`lookup_filing_page`, `calc_financial_ratio`, `verify_unit_and_hitl`) with metric/year/multi-figure checks + `pg_sleep` chaos hook |
| [`06-agentops-netpol.yaml`](06-agentops-netpol.yaml) | `default-deny-egress` + per-workload `Ingress`/`Egress` policies (`mcp`, `agent`, `vLLM`, `postgres`) | Eliminates Kubernetes additive-NetworkPolicy union leaks and blocks direct pod bypass to vLLM |
| [`07-agentops-langgraph-app.yaml`](07-agentops-langgraph-app.yaml) | Stateless LangGraph HTTP server (`/query`, `/approve`) + surgical `Role/agentops-mlflow-writer` | MCP handshake, `PostgresSaver`, leaf `interrupt()`, advisory lock + `(thread_id, checkpoint_id)` recovery, anti-invention Rail #4 (HTTP 422), root `ERROR` traces, fail-open `safe_span()` |
| [`08-run-agentops-suite.py`](08-run-agentops-suite.py) | Pure external HTTP suite running NetPol verify, 7-case financial suite, 10 adversarial/race/ownership checks, & 3 fault drills | Auto-reconnecting `oc port-forward` across `SIGKILL` & MLflow outage drill |
| [`lab_a5_results.json`](lab_a5_results.json) | Full raw exported verification results from RHOAI 3.5.6 run | Exact answers, latencies, edge checks, and drill telemetry cited in Post #08 |

---

## Self-Hosted Responsibility Matrix (OpenShift AI Platform vs. App / AI Dev)

| Concern | OpenShift / Platform Team (YAML, DB, NetPol) | App / AI Dev Team (LangGraph & MCP Code) |
| :--- | :--- | :--- |
| **Tool contract & rails** | Serve vLLM ClusterIP-only on GPU profile; pre-bake offline worker image in `sr-a5-builds` | Run MCP 2025-03-26 handshake; propagate `isError` as HTTP 502; enforce Rails #1–#4 (HTTP 422 on ungrounded prose) |
| **Durable HITL & audit** | Split PG16 DBs (`agentops_state` vs. `agentops_data`); own DB & `public.hitl_audit_log` as `postgres` (app INSERT/SELECT only) | Isolate `interrupt()` in a leaf node (`lg_state` checkpoints); lock `/approve` with advisory lock + `(thread_id, checkpoint_id)` |
| **Zero-trust perimeter** | Default-deny egress + per-pod Ingress NetworkPolicy on MCP & vLLM; omit external vLLM Route; surgical `mlflow.kubeflow.org` Role | Keep MCP stateless with no K8s SA token (`automountServiceAccountToken: false`); enforce `mcp_ro` SELECT-only queries |
| **Fail-open tracing** | Operate MLflow 3.14 Operator (managed component since 3.4) + service CA TLS in `redhat-ods-applications` | Wrap spans in fail-open `safe_span()`, set root trace `SpanStatusCode.ERROR` on 422/502, and refresh 1-hour SA tokens |

---

## Archived Supplemental Captures

Three supplemental captures remain archived in `assets/a5/` for forensic reference while Post #08 focuses on its streamlined 7-figure set:

- [04-a5-agentops-scorecard-terminal.png](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/assets/a5/04-a5-agentops-scorecard-terminal.png) — CLI printout summarizing `lab_a5_results.json` (superseded in Post #08 by Figure 1 chart and Figure 2 MLflow UI)
- [02b-a5-mlflow-hitl-interrupt.png](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/assets/a5/02b-a5-mlflow-hitl-interrupt.png) — Prior-run MLflow 3.14 HITL resume trace (`92b1a8d3` -> `2439d6f2`, `pod_survived_crash: true`, 6.72 ms span)
- [02-a5-mlflow-trace-waterfall.png](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/assets/a5/02-a5-mlflow-trace-waterfall.png) — Drill #2 MLflow 3.14 8-span trace timeline (`6.13 s` / `1,857.1 ms` client SQL / `1,853.53 ms` server SQL)
