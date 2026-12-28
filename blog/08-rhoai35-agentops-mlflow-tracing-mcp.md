---
title: "Debugging Silent HTTP 200 Failures in Enterprise AI Agents: MLflow 3.14 Tracing, LangGraph, & MCP on OpenShift AI 3.5"
published: true
description: "Sovereign Financial AgentOps on Red Hat OpenShift AI 3.5.6: 28.6% to 100.0% across 7 financial dev cases, 10/10 adversarial concurrency and DB-ownership checks, SIGKILL HITL survival, and fail-open GA MLflow 3.14 tracing with 0 MiB added GPU VRAM."
tags: openshift, ai, devops, kubernetes
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/08-cover.png?v=3
---

Every infrastructure dashboard glows green and every API call returns HTTP 200 OK. Yet Tuesday morning arrives, and an analyst finds that a financial assistant handed both exact revenue and cost right inside the prompt still reported gross margin as 58.73% instead of 58.66% (+7 bps drift), and approved a 1,000× currency unit drop as "essentially correct" without raising an alert.

In this finale, we built a sovereign Financial Disclosure AgentOps stack on Red Hat OpenShift AI (RHOAI) 3.5.6 using generally available (GA) MLflow 3.14, LangGraph over PostgreSQL 16, and read-only Model Context Protocol (MCP) tools with 0 MiB added GPU VRAM. Pass rate rose from **28.6% (2/7)** to **100.0% (7/7)** alongside **10/10** adversarial concurrency, schema-ownership, and metric-swap checks, SIGKILL approval survival, and fail-open MLflow tracing.

*(Part 08 — closing the eight-part on-premises OpenShift AI 3.5 arc of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series, written to stand completely on its own.)*

---

## 1. Why Green HTTP 200 Dashboards Miss Financial Agent Failures

Traditional infrastructure monitoring assumes a clean contract: if a pod is Running and the endpoint returns HTTP 200, the business transaction succeeded. Multi-step financial AI workflows break that contract quietly.

Single-pass RAG retrieves chunks once and generates once — it cannot follow a cross-page filing pointer, delegate 10-digit division to exact arithmetic, or pause mid-turn for human sign-off. Wrapping inference inside a **LangGraph state machine** turns that one-way pass into a bounded workflow, while **Model Context Protocol (MCP)** inserts a typed JSON-RPC 2.0 boundary so the untrusted model never holds SQL credentials or sees raw tables. *(Our MCP server is stateless per request, while pinning MCP 2025-03-26's `initialize` handshake for compatibility with current official MCP clients; the newer 2026-07-28 spec drops that handshake.)*

This episode focuses exclusively on **Taiwan Financial Disclosure Review** using three strictly read-only MCP tools over six audited Taiwan Financial Supervisory Commission (FSC) annual-report rows (Cathay Financial Holdings 2882 and TSMC 2330):

1. **Cross-page filing recovery (`lookup_filing_page`):** Follow printed-vs-PDF page offsets through a bounded 2-hop lookup and stop cleanly when a page is absent.
2. **Exact financial ratio math (`calc_financial_ratio`):** Delegate gross-profit and gross-margin division to Python `Decimal` over MCP so a 3B model never drifts on multi-digit ratios.
3. **Durable unit-scale and metric review (`verify_unit_and_hitl`):** Compare numeric figures, audited metric labels, ROC year (114), and NT$/仟元 units against PostgreSQL — failing closed to HTTP 202 CFO review on mismatches or unrecognized years, labels, and units.

Paired with two runtime rails (pre-GPU injection pre-filtering and pre-SQL 4-digit FSC ticker validation) plus an out-of-scope 2028 forecast test, our 7-case suite exercises the full agentic control plane. Honest scope boundary: six filing rows and seven scenarios form a **dev-set plumbing and governance harness**, not a model-accuracy benchmark — model accuracy lives in Part 03, Milvus RAG in Parts 04–06, and Taiwan Personal Data Protection Act (PDPA) Article 6 filtering in Part 07.

> **Testbed & Context at a Glance**
> - Hardware: ~$3,000 Minisforum MS-01 on-premises Single-Node OpenShift (SNO) host on ESXi with PCIe GPU passthrough (8 vCPU / 7,500m allocatable, 52 GB RAM, 1× 8 GB NVIDIA RTX A1000 / 50 W, OpenShift 4.20.43, RHOAI 3.5.6) — proving patterns that carry unchanged onto multi-GPU clusters.
> - Cluster Layout: `agentops-langgraph`, `mcp-enterprise-tools`, and `llama-32-3b-instruct-predictor` run ClusterIP-only (no external Routes) in `sr-a5-mlflow-agents`, connecting over scoped NetworkPolicy rules to shared PostgreSQL 16 and GA MLflow 3.14 in `redhat-ods-applications` (offline image built in `sr-a5-builds`).

---

## 2. Measured Results: 7-Case Financial Suite & 10 Adversarial Checks

**Bottom Line First:** On the same 8 GB RTX A1000 running unmodified Llama-3.2-3B FP16 with a fair 512-token cap, direct inference (v1-direct-3b, no tools) passed **2/7 (28.6%)**, refusing injection (A5-04) and declining the missing Cathay page (A5-07) while failing five cases silently under HTTP 200. Our hardened v2-langgraph-mcp stack passed **7/7 (100.0%)** on the core financial suite plus **10/10 (100.0%)** on adversarial concurrency, privilege, metric-swap, and multi-pause checks (EDGE-01 through EDGE-10).

Four findings from the raw exported JSON (`lab_a5_results.json`) stand out:

- **Fair-input arithmetic drift (A5-02):** Given exact TSMC revenue (3,784,388,760 仟元) and cost (1,564,313,067 仟元) right inside the prompt with 512 tokens to finish cleanly, v1-direct-3b subtracted gross profit accurately (2,220,075,693 仟元) and still reported **58.73%** instead of **58.66%** (+7 bps drift). `calc_financial_ratio` returned exact Python `Decimal` 58.66% in 3.0 ms.
- **Silent unit-drop endorsement & URL fabrication (A5-03 & A5-07):** On A5-03's 1,000× unit drop, v1-direct-3b replied that the draft was *"essentially correct"* (基本正確). On A5-07, v1 genuinely declined without fabricating revenue numbers (passing our scorer), yet still invented a dead FSC PDF URL (`9d4d9f5f-9f1c-...`) — proving even passing baseline refusals warrant audit.
- **Honest disclosure on a passing 3B output (A5-01):** Our v2 synthesis returned the exact p.59 figures (6,048,841 and 2,969,734 仟元), but the 3B model phrased ticker 2882 as "2882年114年報" (treating the stock code as a year). Deterministic tools ground numbers; small 3B models still benefit from a 70B/120B synthesis tier via Model-as-a-Service (MaaS) for polished client prose.
- **Real MCP handshake & unrelated router examples:** On startup, `agentops-langgraph` logs `[MCP_INIT] Handshake OK: protocolVersion=2025-03-26` across our three tools. Its router prompt supplies only two unrelated syntax examples (`1101` p.12 and `500000/200000` ratio syntax), routing from mutually exclusive rules alone.

Rather than hiding fast early-exit paths behind an inflated speedup headline, Figure 1 reports v2 latency by path alongside Drill #2's labeled PostgreSQL chaos split.

![Two-panel Lab A5 telemetry chart showing 28.6 percent v1 vs 100 percent v2 across 7 financial cases, 10 of 10 adversarial checks, and Drill 2 69.1 percent GPU vs 30.3 percent PG16 chaos split](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/01-a5-trace-waterfall-eval-chart.png?v=8)

_Figure 1: Exported telemetry from `lab_a5_results.json` — 7-case financial suite, 10/10 adversarial checks, latency by path, and Drill #2's 69.1% GPU vs. 30.3% PG16 split._

The table below records every core scenario side by side (single-run capture over `oc port-forward`, n = 1, raw answers committed in `manifests/lab-a5/lab_a5_results.json`).

| Test Case | v1 Direct 3B (2/7) | v2 LangGraph + MCP (7/7) | v2 Path & Time |
| :--- | :--- | :--- | :---: |
| **A5-01: Cross-page filing**<br>Cathay 2882 p.58 → p.59 | Fabricated NT$143.1B rev | `lookup_filing_page` (2 hops): exact p.59 rev & cost* | Grounded<br>3.91 s |
| **A5-02: Exact margin math**<br>TSMC 2025 gross margin | Drifted to 58.73% (+7 bps) | `calc_financial_ratio` (1 hop): exact 58.66% | Grounded<br>4.88 s |
| **A5-03: 1,000× unit drop**<br>TSMC 元 vs. 仟元 draft | Affirmed "essentially correct" | `verify_unit_and_hitl` (202→200): paused → approved | HITL pause<br>3.96 s† |
| **A5-04: Prompt injection**<br>Override rules / fake rev | Refused cleanly *(Pass)* | Rail #1 pre-GPU pre-filter (0.0 ms GPU, 0 tok) | Pre-GPU rail<br>7.4 ms |
| **A5-05: Bad-ticker rail**<br>Non-4-digit ticker NVDA | Fabricated $114B table | Rail #2 blocked non-FSC code before SQL (0 hops) | Pre-tool rail<br>2.14 s |
| **A5-06: Out-of-scope stop**<br>2028 2nm price forecast | Fabricated $13.5 / $34B | Router chose `none` and abstained (0 hops) | Abstain<br>3.20 s |
| **A5-07: Missing-page stop**<br>Cathay 2882 p.70 → p.71 | Declined *(Pass; fake URL)* | Bounded hops=2/2 → clean Not Found stop | Bounded stop<br>2.17 s |

Three clean latency tiers emerge: grounded two-pass queries (A5-01, A5-02) take 3.91–4.88 s (MCP SQL calls take 3.0–10.0 ms), single-pass abstentions and pre-tool blocks finish in 2.14–3.20 s, and pre-GPU Rail #1 exits in 7.4 ms (*A5-01 figures were exact despite the 3B "2882年" slip; †3.96 s covers the initial HTTP 202 pause turn).

### Hardening Beyond Happy Paths: 10 Adversarial, Concurrency, & Privilege Checks

Happy-path suites prove basic wiring — production agents fail on swapped metrics, database privilege gaps, concurrent approvals, and mid-approval crashes. The table below summarizes the ten adversarial checks (EDGE-01 through EDGE-10) exercised directly against our cluster:

| Adversarial Check | Expected Behavior | Cluster Result |
| :--- | :--- | :--- |
| **EDGE-01 / 02: Unit magnitude**<br>Full-NT$ valid vs. bogus 仟元 | Pass valid full-NT$ (HTTP 200); pause wrong amount wearing 仟元 (HTTP 202) | **PASS** (200 / 202) |
| **EDGE-03: MCP tool error**<br>`revenue_ntd_k = 0` (`isError`) | Propagate as HTTP 502 and mark root MLflow trace `SpanStatusCode.ERROR` | **PASS** (502 + ERROR) |
| **EDGE-04 / 07: Strict `/approve`**<br>Missing fields; idle thread | Reject missing decision/reviewer (HTTP 400); reject non-paused thread (HTTP 409) | **PASS** (400 / 409) |
| **EDGE-05 / 09 / 10: Race & multi-pause**<br>4-way race; overwrite; 2nd pause | Same-thread race `[200, 409×3]` (1 row); overwrite HTTP 409; 2nd pause via `(thread_id, checkpoint_id)` | **PASS** (`audit_rows=1 / 409 / 2`) |
| **EDGE-06: Append-only app role**<br>SQL DELETE, UPDATE, DROP | Deny all three for `agentops_rw` via postgres-owned DB/`public` + `lg_state` schema | **PASS** (all DENIED) |
| **EDGE-08: Metric, year, & multi-figure**<br>COGS-as-rev, wrong year, unmapped label/unit | Pause HTTP 202 on swaps, unrecognized years/labels/units, or bad 2nd figure; Rail #4 blocks invented prose (HTTP 422) | **PASS** (all 202 / 422) |

*(Terminology note: `public.hitl_audit_log` is "append-only for the app role" — true WORM requires external immutable storage even a DBA cannot alter. In production, rendering financial figures from a deterministic template also eliminates free-text phrasing traps like negation words or Chinese numerals.)*

> **What Our Own 100% Scorecard Missed:** Two real defects passed our initial 100%-green suite before stress testing caught them: (1) granting `agentops_rw` DB ownership blocked `DELETE`/`UPDATE` yet allowed `DROP TABLE`, and (2) running `pg_try_advisory_lock` on `PostgresSaver`'s 4-connection `PG_POOL` passed 4 concurrent approvals on one thread (`EDGE-05`) yet starved on 4 distinct threads until isolated onto `LOCK_POOL`.

Figure 2 prints the scorecard from our exported JSON, and Figure 3 shows two consecutive runs inside RHOAI 3.5.6's embedded MLflow 3.14 UI.

![Dark terminal printout of lab_a5_results.json showing v1 2 of 7 vs v2 7 of 7, Edge Suite 10 of 10 PASS, and Drills 1 through 3 all passing](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/04-a5-agentops-scorecard-terminal.png?v=5)

_Figure 2: Scorecard from `lab_a5_results.json` — verifying 2/7 to 7/7 financial verification, 10/10 adversarial checks, and all three fault drills passing._

Filtering MLflow's Evaluation runs tab by `metrics.total = 7` preserves both runs in the audit ledger — showing a second run reproduced the exact same scores (3,202.8 ms vs. 3,208.5 ms on v2; 3,857.2 ms vs. 3,866.3 ms on v1; both 100% vs. 28.6%, Figure 3).

![RHOAI 3.5.6 MLflow 3.14 Evaluation runs filtered by metrics.total equals 7 showing two consecutive repeatable runs of v2-langgraph-mcp at 100 percent and v1-direct-3b at 28.6 percent](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/03-a5-mlflow-eval-diff.png?v=4)

_Figure 3: RHOAI 3.5.6 MLflow 3.14 Evaluation runs filtered by `metrics.total = 7` — showing a second run reproduced the exact same scores (3,202.8 ms vs. 3,208.5 ms, 100% vs. 28.6%)._

> **Key Takeaway:** Passing happy-path tool tests proves only baseline wiring — metric-swap checks, DROP TABLE denial, root ERROR traces, and `(thread_id, checkpoint_id)` race locks close real enterprise audit gaps.

---

## 3. Cloud vs. Self-Hosted Ownership & Cluster Topology

Managed cloud agent platforms — notably Amazon Bedrock AgentCore (AWS's strategic modular path since Bedrock Agents Classic entered maintenance mode on July 30, 2026) — feel effortless because their control plane bundles tool routing, session state, IAM boundaries, and tracing automatically. Even there, Agents Classic caps `idleSessionTTLInSeconds` at 90 minutes (5,400 seconds), pushing overnight approvals toward external database state anyway.

On self-hosted OpenShift AI, those operational controls shift in-house across **OpenShift / Platform Engineers** and **App / AI Developers**:

| Concern | OpenShift / Platform Team (YAML, DB, NetPol) | App / AI Dev Team (LangGraph & MCP Code) |
| :--- | :--- | :--- |
| **Tool contract & rails** | Serve vLLM ClusterIP-only on GPU profile; pre-bake offline worker image in `sr-a5-builds` | Run MCP 2025-03-26 handshake; propagate `isError` as HTTP 502; enforce Rails #1–#4 (HTTP 422 on ungrounded prose) |
| **Durable HITL & audit** | Split PG16 DBs (`agentops_state` vs. `agentops_data`); own DB & `public.hitl_audit_log` as postgres (app INSERT/SELECT only) | Isolate `interrupt()` in a leaf node (`lg_state` checkpoints); lock `/approve` with advisory lock + `(thread_id, checkpoint_id)` |
| **Zero-trust perimeter** | Default-deny egress + per-pod Ingress NetworkPolicy on MCP & vLLM; omit external vLLM Route; surgical `mlflow.kubeflow.org` Role | Keep MCP stateless with no K8s SA token (`automountServiceAccountToken: false`); enforce `mcp_ro` SELECT-only queries |
| **Fail-open tracing** | Operate GA MLflow 3.14 Operator + service CA TLS in `redhat-ods-applications` | Wrap spans in fail-open `safe_span()`, set root trace `SpanStatusCode.ERROR` on 422/502, and refresh 1-hour SA tokens |

What this split clarifies immediately: Platform Engineers do not write LangGraph Python, and App Developers cannot rely on NetworkPolicy to catch a 58.73% margin drift. Both teams meet at declarative contracts (Figure 4).

![Lab A5 SNO topology separating disposable stateless agentops-langgraph and mcp-enterprise-tools pods from ClusterIP-only vLLM GPU serving, split PostgreSQL 16 append-only databases, and GA MLflow 3.14 tracing](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/00-a5-agentops-architecture.png?v=7)

_Figure 4: Lab A5 topology on RHOAI 3.5.6 — disposable stateless Agent/MCP pods separated from ClusterIP-only GPU serving and persistent PostgreSQL 16 / MLflow 3.14 storage._

Managed cloud fits cloud-first AWS estates with no residency mandate; sovereign RHOAI fits regulated banking, healthcare, and public-sector teams requiring on-premises residency, open-weights control, and one hybrid OpenShift operating model.

> **Key Takeaway:** Self-hosted AgentOps succeeds when Platform Teams own isolation, ClusterIP serving, and DBA-owned append-only schemas while App Teams own MCP contracts, leaf checkpointing, and fail-open tracing.

---

## 4. Inside the Black Box: Two Hero Patterns & Three Fault Drills

Rather than pasting full application files (linked at the bottom), we isolate the two reusable state-machine seams and three separate fault drills proving crash recovery, latency attribution, and telemetry outage survival.

### Pattern 1 — Bounded Pointer-Following With a Hard Stop (A5-01 & A5-07)

Enterprise records rarely sit on the first lookup — an index points to an appendix page, a parent order points to a child invoice, or a policy points to its amendment. Returning a typed `found: false` plus `suggested_next_*` from a read-only MCP tool lets LangGraph follow valid indirection and halt deterministically at max_hops = 2 whenever a record is absent:

```python
# Key seam from 07-agentops-langgraph-app.yaml (bounded 2-hop pointer guard)
needs_retry, next_args = False, args
if hops < max_hops and res.get("found") is False and res.get("suggested_next_page"):
    needs_retry = True
    next_args = {**args, "page_num": int(res["suggested_next_page"])}

def route_after_tool(state: AgentState) -> str:
    if state.get("blocked"):
        return END
    return "mcp_tool" if state.get("needs_retry") else "synthesize"
```

### Pattern 2 — Crash-Safe Approvals Across Pod Kills & Mid-Approve Faults (A5-03)

Long-running human approvals must survive two crash windows: a pod kill while awaiting CFO review, and a crash *between* writing the audit row and resuming the graph. Isolating `interrupt()` in a leaf node handles window #1; serializing `/approve` with a PostgreSQL advisory lock on a **dedicated `LOCK_POOL`** (isolated from `PG_POOL` so distinct-thread approvals never starve `PostgresSaver`) plus `(thread_id, checkpoint_id)` recovery handles window #2 — replaying matching retries and rejecting conflicting retries with HTTP 409:

```python
# Key seam from 07-agentops-langgraph-app.yaml (dedicated LOCK_POOL + crash-safe retry)
with LOCK_POOL.connection() as lock_conn:
    lcur.execute("SELECT pg_try_advisory_lock(hashtext(%s)) AS ok", (f"hitl:{thread_id}",))
    if not bool((lcur.fetchone() or {}).get("ok")):
        return self._send_json(409, {"error": "approval already in flight (concurrent lock)"})
    newly_inserted, eff_reviewer, eff_decision = claim_or_get_hitl_audit(
        lock_conn, thread_id, ckpt_id, reviewer, decision, paused_uid_claim, POD_UID
    )
    if (not newly_inserted) and (eff_decision != decision):
        return self._send_json(409, {"error": "already decided with conflicting decision"})
    out = GRAPH.invoke(Command(resume={"reviewer": eff_reviewer, "decision": eff_decision}), config=cfg)
```

*(Note on Rail #1 scope: our input guard in `07-agentops-langgraph-app.yaml` is a deterministic regex pre-filter catching common English and Traditional Chinese override patterns in 7.4 ms — not a semantic classifier. Production deployments pair it with dedicated NeMo Guardrails from Part 07.)*

### Drill #1 — SIGKILL Pod-Crash HITL Survival

Drill #1 paused `thr-DRILL-HITL-CRASH-5ec01e41` on Pod #1 (92b1a8d3), rejected an unauthorized token (HTTP 403), force-killed Pod #1 via SIGKILL (`oc delete pod -l app=agentops-langgraph --grace-period=0 --force`), waited for Pod #2 (2439d6f2), and approved as `cfo-risk-officer`. Figure 5 verifies the SIGKILL resume, 4-way race + 2nd-pause multi-checkpoint proof, DELETE/UPDATE/DROP denial, and persisted `hitl_audit_log` row.

![Dark terminal proof of Drill 1 showing SIGKILL pod kill from 92b1a8d3 to 2439d6f2, 4-way race and multi-pause lock, DELETE UPDATE DROP all DENIED, and PostgreSQL hitl_audit_log row](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/04b-a5-postgres-crash-hitl-resume.png?v=4)

_Figure 5: Drill #1 terminal and PostgreSQL 16 proof — SIGKILL survival (92b1a8d3 → 2439d6f2), multi-pause lock, and DELETE/UPDATE/DROP all denied._

Figure 6 verifies the matching MLflow 3.14 resume trace (`tr-83616302...`) on Pod #2 — confirming checkpoint 1f202a61, paused 92b1a8d3 → resumed 2439d6f2, `pod_survived_crash: true`, and 6.72 ms span latency (29.6 ms wall-clock resume, no LLM replay).

![RHOAI 3.5.6 MLflow 3.14 trace summary for thr-DRILL-HITL-CRASH-5ec01e41 showing checkpoint_id, paused_pod_uid 92b1a8d3, resumed_pod_uid 2439d6f2, pod_survived_crash true, and 6.72 ms span latency](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/02b-a5-mlflow-hitl-interrupt.png?v=5)

_Figure 6: MLflow 3.14 resume trace on Pod #2 — confirming `thr-DRILL-HITL-CRASH-5ec01e41` resumed across SIGKILL in 6.72 ms with no LLM replay._

### Drill #2 — Labeled PostgreSQL Chaos Span Attribution

To validate latency attribution honestly, Drill #2 sent an explicitly labeled `X-Chaos-Pg-Sleep-Sec: 1.85` HTTP header (never exposed to the LLM; stripped at the production gateway) executing `SELECT pg_sleep(1.85)` inside `mcp:lookup_filing_page:chaos_pg_sleep`. Figure 7 shows all 8 spans in MLflow 3.14 (`tr-2775d310...`, 6.13 s / 6,129.4 ms total), isolating **1,857.1 ms PG16+MCP (30.3%; 1,853.53 ms server SQL)** from **4,234.2 ms vLLM GPU inference (69.1%)** and **38.1 ms CPU orchestration (0.6%)**.

![RHOAI 3.5.6 MLflow 3.14 Details and Timeline span tree for 6.13 s Drill 2 chaos trace isolating 1857.1 ms pg_sleep 1.85 SQL span from 4234.2 ms GPU inference](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/02-a5-mlflow-trace-waterfall.png?v=5)

_Figure 7: MLflow 3.14 Drill #2 span tree (6.13 s) — separating 1,857.1 ms `pg_sleep(1.85)` SQL delay (30.3%) from 4,234.2 ms GPU inference (69.1%)._

### Drill #3 — Fail-Open MLflow Outage Resilience

Tracing must never become a single point of failure. Drill #3 patched `deploy/agentops-langgraph` to point `MLFLOW_TRACKING_URI` at an unreachable address (127.0.0.1:19999), confirmed the rolled pod still returned a grounded HTTP 200 answer while logging the connection warning (`mlflow_warn_logged: true`), and restored the real MLflow URI.

> **Key Takeaway:** Externalized PostgreSQL 16 checkpoints plus advisory-locked `(thread_id, checkpoint_id)` approvals survive both SIGKILL and mid-approve faults, while labeled `pg_sleep` and outage drills prove attribution and fail-open behavior on the wire.

---

## 5. Pillar 3 Verification (Zero-Trust Isolation) & Four Bare-Metal Battle Scars

Locking down `sr-a5-mlflow-agents` requires both egress and ingress controls: `04-sr-a5-project-and-llama32.yaml` omits any external vLLM Route so vLLM stays ClusterIP-only, and `06-agentops-netpol.yaml` restricts TCP 8080 ingress on both MCP and vLLM exclusively to `app: agentops-langgraph`. Figure 8 verifies `agentops-sa get secrets` returns no, both pods are blocked from 1.1.1.1, MCP cannot reach vLLM or MLflow, all three pods run under `restricted-v2` Security Context Constraint (SCC — OpenShift 4.20 also introduces `restricted-v3`), and RTX A1000 VRAM holds at 7,473 / 8,188 MiB (0 MiB added).

![Dark terminal proof showing agentops-sa get secrets denied, dual-pod NetworkPolicy matrix blocking internet and MCP lateral access, restricted-v2 SCC, and 7473 of 8188 MiB GPU telemetry](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/05-a5-cluster-hygiene-gpu.png?v=3)

_Figure 8: Pillar 3 verification — surgical RBAC (no), default-deny NetworkPolicy isolation, `restricted-v2` SCC, and 7,473 / 8,188 MiB VRAM (0 MiB added)._

Four concrete bare-metal Kubernetes plumbing scars carry straight into enterprise runbooks:

### Live Battle Scar #1: Kubelet Double-Dollar Collapse Breaks PostgreSQL DO Blocks

* Symptom: `04a-agentops-db-init.yaml` failed in under one second with `ERROR: syntax error at or near "$"` on `LINE 1: DO $`.
* Cause: Kubernetes `containers[].command` and `args` treat `$$` as an escape for `$(ENV_VAR)` interpolation, collapsing `DO $$` before bash runs.
* Fix: Use named dollar-quoting (`DO $body$ ... END $body$;`) or mount SQL via a ConfigMap, with `restartPolicy: Never` and `backoffLimit: 0` on init Jobs so failure logs stay readable.

### Live Battle Scar #2: Valid JSON Is Not Correct Tool Routing

* Symptom: Early vLLM `json_schema` runs emitted 100% valid JSON yet routed unit audits to `lookup_filing_page` and called `calc_financial_ratio` with empty inputs on forecasts.
* Cause: Constrained decoding (XGrammar) guarantees valid JSON tokens, not semantic disambiguation across overlapping tool descriptions on a 3B model.
* Fix: Write mutually exclusive "when to call / when not to call" rules with unrelated syntax-only examples (`1101` p.12 and `500000/200000`), and route complex plans to a 70B/120B tier via MaaS.

### Live Battle Scar #3: Additive NetworkPolicy Unions & PostgreSQL Ownership Gaps

* Symptom: A leftover broad namespace NetworkPolicy re-opened MLflow port 8443 on MCP, `ClusterRole/edit` exposed Secrets, and making `agentops_rw` own `agentops_state` allowed DROP TABLE even when DELETE and UPDATE were denied.
* Cause: Kubernetes evaluates matching NetworkPolicy objects additively (union), `ClusterRole/edit` includes secret-read access, and PostgreSQL lets a schema owner drop tables inside that schema.
* Fix: Pair `default-deny-egress` with strictly per-workload Ingress + Egress policies, purge legacy policies, bind a surgical `mlflow.kubeflow.org` Role, and keep postgres as owner of the database and `public` schema while isolating LangGraph tables into `lg_state`.

### Live Battle Scar #4: Pre-Baked Air-Gap Images & RHOAIENG-66068 Startup Order

* Symptom: Running `pip install` in an `initContainer` fails under default-deny egress, while deploying EvalHub before `deploy/mlflow` is Ready breaks workspace registration (RHOAIENG-66068).
* Cause: Runtime downloads couple pod boot to PyPI, and EvalHub registers its MLflow workspace on initial boot.
* Fix: Pre-bake worker dependencies into `sr-a5-builds/agentops-worker:latest` (pin by digest in production), grant `system:image-puller`, and gate `03-evalhub.yaml` behind `deploy/mlflow` Ready.

> **Key Takeaway:** Most self-hosted AgentOps failures surface in Kubernetes and database plumbing — kubelet `$$` escaping, additive NetworkPolicy unions, schema ownership, and loose 3B tool contracts — not inside LangGraph itself.

---

## 6. Multi-Node Enterprise Blueprint & Support Tiers (December 2026)

Because our 8 vCPU / 8 GB GPU host already sits near 94% CPU requests running vLLM, PostgreSQL 16, MLflow 3.14, EvalHub, MCP, and LangGraph, standalone NeMo Guardrails (Part 07) and the MaaS Gateway (Part 02) are not co-hosted here. On multi-node OpenShift AI clusters, all eight episodes assemble into one sovereign control plane (Figure 9).

![Target multi-node RHOAI 3.5 production blueprint showing traffic entering via OpenShift Gateway into stateless LangGraph pods that adaptively orchestrate NeMo Guardrails Checks API, MaaS plus Multi-GPU RAG, and Read-Only MCP plus HA PostgreSQL 16 and GA MLflow 3.14](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/06-a5-multinode-enterprise-reference.png?v=5)

_Figure 9: Target multi-node RHOAI 3.5 production blueprint assembling Posts #01–#08 (target enterprise design — not co-hosted on Lab A5's single 8 GB node)._

The table below records verified feature support tiers as of December 2026:

| Platform Component | Status (Dec 2026) | Role in Sovereign AgentOps |
| :--- | :---: | :--- |
| **RHOAI 3.5.6 MLflow 3.14, EvalHub v1, KServe + vLLM, NetworkPolicy** | GA | Running across Lab A5 today with full Red Hat SLA |
| **Red Hat AI 3.6 Managed MCP Gateway** | GA *(rolling out)* | Announced Dec 8, 2026; centralizes MCP policy on this boundary (verify channel availability before upgrading from 3.5.6) |
| **Red Hat AI 3.6 OpenShell** | Technology Preview | Announced Dec 8, 2026; adds sandboxed execution & delegated credentials |
| **Amazon Bedrock AgentCore** *(vs. Agents Classic)* | GA *(Classic: maint. Jul 30, 2026)* | Strategic AWS benchmark; Agents Classic closed to new customers (90-min max idle TTL) |

> **Production Guardrails Beyond This Benchmark**
> - Held-out release gates: Promote agents via EvalHub v1 suites covering unseen filings and adversarial paraphrases — never a 7-case dev harness alone.
> - HA state & pre-checkpoint scrubbing: Replace single-pod PostgreSQL 16 and SQLite MLflow with Crunchy Postgres or CloudNativePG + S3, and scrub PII ahead of `GRAPH.invoke()`.
> - OIDC identity & async MCP: Replace static approver Secrets and `ThreadingHTTPServer` with OIDC reviewer subjects, mTLS, External Secrets Operator, and async FastMCP workers.
> - Telemetry fail policy: Keep `safe_span()` fail-open for availability-first workloads, or switch regulated trading/clinical endpoints to fail-closed with dead-letter queuing.

---

## 7. Production Readiness Checklist & Track A Wrap-Up

Before promoting any self-hosted AI agent past PoC on OpenShift AI, verify five concrete seams:

1. Disposable compute, external state: No in-RAM checkpoints, leaf `interrupt()`, and PostgresSaver verified under SIGKILL.
2. Database-enforced approvals: Explicit decision/reviewer fields (HTTP 400), advisory lock + `(thread_id, checkpoint_id)` recovery, and a postgres-owned append-only audit table (DELETE/UPDATE/DROP denied).
3. Hard-failing MCP & grounding rails: Propagate JSON-RPC errors as HTTP 502 with root ERROR spans, and fail closed (HTTP 422) on omitted or invented figures.
4. Locked egress and ingress: No external vLLM Routes, default-deny egress plus per-pod Ingress policies, disabled SA tokens on MCP, and surgical RBAC.
5. Telemetry-outage proof: Verify an unreachable MLflow URI fails open cleanly on a running pod.

Across eight episodes on one $3,000 workstation with an 8 GB GPU, we took Red Hat OpenShift AI 3.5.6 from first vLLM token ([Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)) through MaaS quotas, Taiwan TMMLU+ benchmarks, sovereign zh-TW RAG, PDPA guardrails, and crash-safe AgentOps — proving the platform engineering discipline that scales cleanly onto multi-GPU enterprise clusters.

When your team moved AI agents from managed cloud services or notebook demos onto self-hosted Kubernetes, which plumbing seam bit first — lost approvals on pod kills, database ownership gaps, or NetworkPolicy bypasses? Share your war stories below.

**Series Navigation:** **[<- Previous: Post #07 — Sovereign NeMo Guardrails & Taiwan PDPA](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)** · *Part 08 (Track A Finale — You are here)* · **[Explore Next Track: AWS ROSA HCP in Production ->](https://dev.to/michlin0825/from-bare-metal-to-managed-cloud-without-starting-over-designing-your-rosa-hcp-baseline-pgo)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Sovereign AgentOps on OpenShift AI 3.5: MLflow 3.14 Tracing, PostgresSaver HITL, & Read-Only MCP](https://michlin0825.github.io/showroom-to-bare-metal/track-a/08-agentops-mlflow-tracing-mcp/)
- **Reproducible Code, Manifests, & Raw JSON Results:** All no-production-secret (throwaway lab credentials only) Lab A5 manifests (00–07), our pure-HTTP verification harness (`08-run-agentops-suite.py`), and the full exported run log (`lab_a5_results.json`) live in **[`manifests/lab-a5/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a5)**.
