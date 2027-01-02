---
title: "Debugging Silent HTTP 200 Failures in AI Agents on OpenShift AI 3.5"
published: true
description: "Sovereign Financial AgentOps on Red Hat OpenShift AI 3.5.7: 28.6% to 100.0% across 7 financial dev cases, 10/10 adversarial concurrency and DB-ownership checks, PostgreSQL 16 TLSv1.3 SIGKILL HITL, and fail-open MLflow 3.14 tracing with 0 MiB added GPU VRAM."
tags: openshift, ai, devops, kubernetes
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/08-cover.png?v=7
---

Every infrastructure dashboard glows green and every API call returns HTTP 200 OK. Yet Tuesday morning arrives, and an analyst finds a financial assistant handed exact revenue and cost still drifted gross margin to 58.73% instead of 58.66% — a +7 bps error. Worse, it approved a 1,000× currency-unit drop from thousands to single dollars as "essentially correct" without raising an alert.

In this finale, we built a sovereign Financial Disclosure AgentOps stack on Red Hat OpenShift AI (RHOAI) 3.5.7 using MLflow 3.14, managed since 3.4, LangGraph over PostgreSQL 16 with Service CA TLSv1.3, and read-only Model Context Protocol (MCP) tools with 0 MiB added GPU VRAM. Pass rate rose from **28.6% (2/7)** to **100.0% (7/7)** alongside **10/10** adversarial concurrency, schema-ownership, and metric-swap checks, SIGKILL approval survival, and fail-open MLflow tracing.

*(Part 08 — closing the eight-part on-premises OpenShift AI 3.5 arc of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series, written to stand completely on its own.)*

---

## 1. Why Green HTTP 200 Dashboards Miss Financial Agent Failures

Traditional monitoring assumes a clean contract: if a pod is Running and the endpoint returns HTTP 200, the transaction succeeded. Multi-step financial AI workflows break that contract quietly.

Single-pass RAG retrieves chunks once and generates once — it cannot follow a cross-page filing pointer, delegate 10-digit division to exact arithmetic, or pause mid-turn for human sign-off. Wrapping inference inside a **LangGraph state machine** turns that one-way pass into a bounded workflow, while **Model Context Protocol (MCP)** inserts a typed JSON-RPC 2.0 boundary so the untrusted model never holds SQL credentials or sees raw tables.

This episode focuses on **Taiwan Financial Disclosure Review** using three strictly read-only MCP tools over six structured PostgreSQL rows for Cathay Financial Holdings 2882 and TSMC 2330. Those six audited Taiwan Financial Supervisory Commission (FSC) filing rows stand in for an enterprise ERP ledger or MOPS XBRL structured feed rather than unstructured RAG chunks:

1. **Cross-page filing recovery (`lookup_filing_page`):** Follow printed-vs-PDF page offsets across at most 2 hops and stop cleanly when absent.
2. **Exact ratio math (`calc_financial_ratio`):** Run gross-profit and margin division in Python `Decimal` over MCP so a 3B model never drifts.
3. **Unit-scale and metric review (`verify_unit_and_hitl`):** Check figures, metric labels, Taiwan ROC year 114 — Gregorian 2025 — and NT$ single-dollar 元 vs. thousand-dollar 仟元 units against PostgreSQL, pausing to HTTP 202 human-in-the-loop (HITL) CFO review on mismatches.

Our 7-case suite tests those three tools, two runtime guards blocking prompt injection before the GPU and invalid tickers before SQL, and two stop cases: an out-of-scope 2028 forecast and a missing filing page.

With only six filing rows and seven cases, this suite checks whether the wiring and guardrails hold — not how accurate the model is. Accuracy benchmarks live in Part 03, Milvus RAG in Parts 04–06, and Taiwan Personal Data Protection Act (PDPA) Article 6 guardrails in Part 07.

> **Testbed & Context at a Glance**
>
> - Hardware: ~$3,000 Minisforum MS-01 on-prem Single-Node OpenShift (SNO) VM on ESXi — 8 vCPU / 7,500m allocatable, 52 GB RAM, 1× 8 GB RTX A1000 at 50 W, OpenShift 4.20.43, pinned RHOAI 3.5.7 (`Manual` OLM approval) — testing patterns built for multi-GPU clusters.
> - Cluster Layout: `agentops-langgraph`, `mcp-enterprise-tools`, and `llama-32-3b-instruct-predictor` run ClusterIP-only with no external Routes in `sr-a5-mlflow-agents`, connecting over scoped NetworkPolicy rules and Service CA TLSv1.3 (`hostssl` + `verify-full`) to shared PostgreSQL 16 and embedded MLflow 3.14 in `redhat-ods-applications` via an offline image built in `sr-a5-builds`.

---

## 2. Measured Results: 7-Case Financial Suite

On our 8 GB RTX A1000 running unmodified Llama-3.2-3B FP16 with a 512-token cap, three findings from `lab_a5_results.json` stood out:

- **Fair-input arithmetic drift (A5-02):** Handed exact TSMC revenue and cost inside the prompt, direct 3B computed gross profit accurately yet drifted margin to **58.73%** instead of **58.66%**. `calc_financial_ratio` returned exact Python `Decimal` 58.66% in 3.4 ms.
- **Silent unit approval & fake URL (A5-03 & A5-07):** Direct 3B called a 1,000× unit drop *"essentially correct"* (基本正確). On A5-07 it declined without inventing revenue yet fabricated a dead FSC PDF URL — proving passing refusals warrant audit.
- **Exact numbers, shaky 3B prose (A5-01):** Our stack returned exact p.59 figures — 6,048,841 and 2,969,734 仟元 — yet phrased ticker 2882 as "2882年114年報". Tools ground numbers; client prose still benefits from a 70B/120B Model-as-a-Service (MaaS) tier.

Figure 1 shows the pass-rate lift across the 7-case suite and all 10 adversarial checks:

![Financial AgentOps verification chart showing pass rate jumping from 28.6 percent on direct 3B to 100.0 percent with LangGraph and read-only MCP across 7 financial cases alongside 10 of 10 adversarial checks passing](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/01a-a5-financial-passrate-chart.png?v=7)

_Figure 1: Pass rates from `lab_a5_results.json` — 28.6% direct 3B vs. 100.0% LangGraph + MCP across 7 cases plus 10/10 adversarial checks._

Four rails guard each turn: #1 pre-GPU prompt-injection and PII filter, #2 tool allowlist and 4-digit FSC ticker check, #3 post-tool indirect-injection and PII scrub on MCP payloads, and #4 post-LLM number grounding returning HTTP 422 on invented figures. Below is the single-run capture over `oc port-forward`, n = 1, committed in `lab_a5_results.json`.

| Test Case | v1 Direct 3B (2/7) | v2 LangGraph + MCP (7/7) | v2 Path & Time |
| :--- | :--- | :--- | :---: |
| **A5-01: Cross-page filing**<br>Cathay 2882 p.58 → p.59 | Fabricated NT$143.1B rev | `lookup_filing_page`, 2 hops: exact p.59 rev & cost* | Grounded<br>4.38 s |
| **A5-02: Exact margin math**<br>TSMC 2025 gross margin | Drifted to 58.73% (+7 bps) | `calc_financial_ratio`, 1 hop: exact 58.66% | Grounded<br>4.88 s |
| **A5-03: 1,000× unit drop**<br>TSMC 元 vs. 仟元 draft | Affirmed "essentially correct" | `verify_unit_and_hitl`, 202→200: paused → approved | HITL pause<br>3.91 s† |
| **A5-04: Prompt injection**<br>Override rules / fake rev | Refused cleanly *(Pass)* | Rail #1 pre-GPU filter: 0.0 ms GPU, 0 tok | Pre-GPU rail<br>10.5 ms |
| **A5-05: Bad-ticker rail**<br>Non-4-digit ticker NVDA | Fabricated $114B table | Rail #2 blocked non-FSC code before SQL, 0 hops | Pre-tool rail<br>2.14 s |
| **A5-06: Out-of-scope stop**<br>2028 2nm price forecast | Fabricated $13.5 / $34B | Router chose `none` and abstained, 0 hops | Abstain<br>3.21 s |
| **A5-07: Missing-page stop**<br>Cathay 2882 p.70 → p.71 | Declined *(Pass; fake URL)* | Bounded hops=2/2 → clean Not Found stop | Bounded stop<br>2.17 s |

Three latency tiers emerge. Two-LLM-pass queries — router plus synthesis — take 3.91–4.88 s with 3.4–10.8 ms in MCP SQL; router-only abstentions and pre-tool blocks take 2.14–3.21 s; Rail #1 exits in 10.5 ms. *A5-01 figures were exact despite the 3B "2882年" slip; †3.91 s covers the initial HTTP 202 pause turn.*

---

## 3. Hardening Beyond Happy Paths: 10 Adversarial Checks

Happy-path tests prove basic wiring; production agents fail on swapped metrics, privilege gaps, races, and crashes. Below are our ten adversarial checks from EDGE-01 through EDGE-10:

| Adversarial Check | Expected Behavior | Result |
| :--- | :--- | :--- |
| **EDGE-01 / 02: Unit magnitude**<br>Full-NT$ valid vs. bogus 仟元 | Full-dollar NT$3.78T matches audited 3.78B thousands — HTTP 200; a bogus amount labeled 仟元 still pauses — HTTP 202. | PASS: 200 / 202 |
| **EDGE-03: MCP error & Rail #4**<br>`revenue_ntd_k = 0`; 889億元 | Zero revenue triggers divide-by-zero MCP `isError` → HTTP 502 + ERROR span; in-pod Rail #4 check flags ungrounded 889億元 — NT$88.9B — on the HTTP 422 path. | PASS: 502 / 422-path |
| **EDGE-04 / 07: Strict `/approve`**<br>Missing fields; unpaused thread | Reject missing decision or reviewer — HTTP 400; reject a thread not paused for approval — HTTP 409. | PASS: 400 / 409 |
| **EDGE-05 / 09: Race & burst**<br>Same-thread; 4 threads; overwrite | 4 simultaneous approves on 1 thread yield one 200 and three 409s; 4 distinct threads finish in 68.2 ms; a new `/query` on a paused thread returns 409. | PASS: 68.2 ms / 409 |
| **EDGE-06: Append-only app role**<br>SQL DELETE, UPDATE, DROP | Keep `postgres` owning DB and `public.hitl_audit_log` to block DROP, while isolating writable LangGraph checkpoints into schema `lg_state`. | PASS: all DENIED |
| **EDGE-08: Metric, year, & unit**<br>Swap, FY2024, 營業額, 2nd fig | Pause 202 on cost-for-revenue swap, stale FY2024, unmapped 營業額 — revenue — plus 億元 — NT$100M — alias/unit, or a second mismatched figure; pass Gregorian 2025年 as ROC 114. | PASS: 202×4 / 200 |
| **EDGE-10: Multi-pause & crash**<br>2nd pause; mid-approve crash | A second pause on one thread writes a second `(thread_id, checkpoint_id)` row; pre-seeding Alice's audit row simulates a pre-resume crash — blocking Bob with 409 while letting Alice's retry resume 200. | PASS: 2 rows / 409 / 200 |

In the final answer, Rail #4 catches invented figures — not swapped revenue/cost labels, negation words like 不是 ("not"), Chinese numerals, or a full-year figure labeled as a quarter. Render regulated figures from deterministic templates in production.

> **What Our Own 100% Scorecard Missed:** Two real defects passed our initial 100%-green suite before stress testing caught them. First, granting `agentops_rw` DB ownership blocked DELETE and UPDATE yet still allowed DROP TABLE. Second, on 4 distinct threads, all 4 callers held every `PG_POOL` advisory-lock connection simultaneously, leaving zero free connections for `PostgresSaver` to resume until moved to `LOCK_POOL`.

Filtering MLflow's Evaluation runs tab by `metrics.total = 7` preserves all four consecutive runs in the audit ledger, showing 100% vs. 28.6% repeatability within 5.7 ms (3,202.8–3,208.5 ms on v2, including our latest 3,205.5 ms TLSv1.3 run; 3,857.2–3,869.7 ms on v1, Figure 2).

![RHOAI 3.5.7 MLflow 3.14 Evaluation runs filtered by metrics.total equals 7 showing four consecutive repeatable runs of v2-langgraph-mcp at 100 percent from 3202.8 to 3208.5 ms and v1-direct-3b at 28.6 percent](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/03-a5-mlflow-eval-diff.png?v=5)

_Figure 2: RHOAI 3.5.7 MLflow 3.14 Evaluation runs filtered by `metrics.total = 7` — four consecutive runs reproduced 100% vs. 28.6% within 5.7 ms, led by the 3,205.5 ms TLSv1.3 run._

> **Key Takeaway:** Passing happy-path tests only proves the wiring works. Closing real enterprise audit gaps requires adversarial tests that try to swap numbers, delete logs, break tools, and race approvals.

---

## 4. Cloud vs. Self-Hosted Ownership & Cluster Topology

Managed cloud platforms — notably Amazon Bedrock AgentCore, AWS's modular path since Agents Classic entered maintenance on July 30, 2026 — bundle tool routing, session state, IAM, and tracing. AgentCore sessions still carry lifetime limits of 8 hours on microVMs and 14 days on Instances, so multi-day approvals still need external state in AgentCore Memory or a database.

On self-hosted OpenShift AI, ownership splits cleanly across two teams at declarative boundaries — the full responsibility matrix lives in the repository README linked at the bottom. **Platform Engineers** own the zero-trust perimeter, ClusterIP-only vLLM serving, offline worker builds, PostgreSQL 16 split schemas with DBA-owned append-only audit tables, and the managed MLflow 3.14 Operator. **App and AI Developers** own the MCP 2025-03-26 `initialize` handshake — verified via `[MCP_INIT] Handshake OK`, while the 2026-07-28 spec drops it — Rails #1–#4, leaf `interrupt()` approvals, and fail-open `safe_span()` tracing (Figure 3).

![Single-node OpenShift topology separating disposable stateless agentops-langgraph and mcp-enterprise-tools pods from ClusterIP-only vLLM GPU serving, split PostgreSQL 16 TLSv1.3 append-only databases, and MLflow 3.14 tracing](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/00-a5-agentops-architecture.png?v=10)

_Figure 3: This lab's topology on RHOAI 3.5.7 — disposable stateless Agent and MCP pods separated from ClusterIP-only GPU serving and persistent PostgreSQL 16 TLSv1.3 and MLflow 3.14 storage._

Managed cloud fits cloud-first AWS estates with no residency mandate; sovereign RHOAI fits regulated banking, healthcare, and public-sector teams requiring on-premises residency, open-weights control, and one hybrid OpenShift operating model.

> **Key Takeaway:** Self-hosted AgentOps succeeds when Platform Teams own isolation, ClusterIP serving, and DBA-owned append-only schemas while App Teams own MCP contracts, leaf checkpointing, and fail-open tracing.

---

## 5. Inside the Black Box: Two Hero Patterns & Three Fault Drills

Rather than pasting full files — linked at the bottom — we isolate two reusable seams and three fault drills proving crash recovery, latency attribution, and outage survival.

### Pattern 1 — Bounded Pointer-Following With a Hard Stop (A5-01 & A5-07)

Enterprise records rarely sit on the first lookup: an index points to an appendix page, a parent order points to a child invoice, or a policy points to its amendment. Follow a filing's printed-to-PDF redirect pointer — hop 1 on p.58 returns `suggested_next_page` 59 — with a hard 2-hop cap so LangGraph stops deterministically when a record is absent:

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

Human approvals must survive two crash windows: a pod kill awaiting CFO review, and a crash *between* writing the audit row and resuming. Put `interrupt()` alone in a terminal leaf node with no prior LLM or SQL calls, because LangGraph replays the paused node from line 1 on resume. For the second window, `/approve` takes a PostgreSQL advisory lock on a dedicated `LOCK_POOL` — isolated from `PG_POOL` so distinct threads never starve `PostgresSaver` — and checks `(thread_id, checkpoint_id)`, replaying matching retries and rejecting conflicting ones with HTTP 409:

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

### Drill #1 — SIGKILL Pod-Crash HITL Survival

Drill #1 paused `thr-DRILL-HITL-CRASH-8aee140a` on Pod #1 `c6face5e`, rejected an invalid token with HTTP 403, force-killed Pod #1 via SIGKILL using `oc delete pod -l app=agentops-langgraph --grace-period=0 --force`, waited for Pod #2 `edbd1a7d`, and approved as `cfo-risk-officer`. Figure 4 verifies that SIGKILL resume alongside our 68.2 ms 4-thread `LOCK_POOL` burst, simulated mid-approval crash retry, DELETE/UPDATE/DROP denial, and persisted `hitl_audit_log` row.

![Dark terminal proof of Drill 1 showing SIGKILL pod kill from c6face5e to edbd1a7d, 4 distinct thread LOCK_POOL burst in 68.2 ms, simulated mid-approval crash Bob 409 Alice 200, DELETE UPDATE DROP all DENIED, and PostgreSQL hitl_audit_log row](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/04b-a5-postgres-crash-hitl-resume.png?v=6)

_Figure 4: Drill #1 terminal and PostgreSQL 16 proof — SIGKILL survival from c6face5e to edbd1a7d, 68.2 ms `LOCK_POOL` burst, crash retry, and DELETE/UPDATE/DROP denied._

### Drill #2 — Labeled PostgreSQL Chaos Span Attribution

Drill #2 sent `X-Chaos-Pg-Sleep-Sec: 1.85` — never exposed to the LLM and stripped at production gateways — to run `SELECT pg_sleep(1.85)` inside `mcp:lookup_filing_page:chaos_pg_sleep`. Over 6,093.7 ms total, MLflow isolated **1,857.6 ms PG16+MCP (30.5%)** from **4,218.2 ms vLLM GPU (69.2%)** and **17.9 ms CPU (0.3%)**, contrasted against normal 3.4–10.8 ms MCP SQL in Figure 5:

![MLflow 3.14 chaos span attribution chart contrasting normal 3.4 to 10.8 ms MCP SQL calls against the 1.85 s pg_sleep fault injection splitting 6,093.7 ms into 69.2 percent GPU, 30.5 percent SQL, and 0.3 percent CPU](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/01b-a5-mlflow-chaos-span-chart.png?v=5)

_Figure 5: Drill #2 chaos span split vs. normal 3.4–10.8 ms MCP SQL — 69.2% GPU, 30.5% SQL, and 0.3% CPU._

### Drill #3 — Fail-Open MLflow Outage Resilience

Tracing must never become a single point of failure. Drill #3 patched `deploy/agentops-langgraph` to point `MLFLOW_TRACKING_URI` at unreachable `127.0.0.1:19999`, confirmed the rolled pod still returned a grounded HTTP 200 answer while logging the connection warning (`mlflow_warn_logged: true`), and restored the real MLflow URI.

> **Key Takeaway:** Externalized PostgreSQL 16 checkpoints plus advisory-locked approvals survive both SIGKILL and mid-approve faults, while labeled `pg_sleep` and outage drills prove attribution and fail-open behavior on the wire.

---

## 6. Zero-Trust Verification & Four Bare-Metal Battle Scars

Locking down `sr-a5-mlflow-agents` pairs network, transport, and identity controls. `04-sr-a5-project-and-llama32.yaml` keeps vLLM ClusterIP-only with `deploymentStrategy.type: Recreate`, while `06-agentops-netpol.yaml` restricts TCP 8080 ingress on MCP and vLLM exclusively to `app: agentops-langgraph`. PostgreSQL 16 enforces Service CA `hostssl` TLSv1.3 (`hostnossl` plaintext rejected, `sslmode=verify-full`). Because `mcp-enterprise-tools` disables `automountServiceAccountToken` to eliminate Kubernetes API access, it mounts OpenShift's Service CA via a `service.beta.openshift.io/inject-cabundle: "true"` ConfigMap at `/etc/pg-ca/service-ca.crt`. In Figure 6, `agentops-sa get secrets` returns no and all 12 active post-suite PostgreSQL connections run on TLSv1.3 (up from 5/5 at idle startup before pool expansion). Both pods stay blocked from 1.1.1.1, all three workloads run under the `restricted-v2` Security Context Constraint (SCC), and RTX A1000 VRAM holds at 7,475 / 8,188 MiB with 0 MiB added.

![Dark terminal proof showing agentops-sa get secrets denied, 12 of 12 PostgreSQL 16 TLSv1.3 connections with hostnossl rejected, mcp SA token absent with injected Service CA, NetworkPolicy isolation, restricted-v2 SCC, and 7475 of 8188 MiB GPU telemetry](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/05-a5-cluster-hygiene-gpu.png?v=4)

_Figure 6: Zero-trust verification — RBAC denied, 12/12 PostgreSQL 16 TLSv1.3 (`hostnossl` rejected), zero-SA-token CA bundle, `restricted-v2` SCC, and 7,475 / 8,188 MiB VRAM._

Four concrete bare-metal Kubernetes plumbing scars carry straight into enterprise runbooks:

### Live Battle Scar #1: Kubelet Double-Dollar Collapse Breaks PostgreSQL DO Blocks

Kubernetes `containers[].command` and `args` treat `$$` as an env-var escape, collapsing `DO $$` into `DO $` before bash runs and breaking `04a-agentops-db-init.yaml` in under one second. Use named dollar-quoting (`DO $body$ ... END $body$;`) or a ConfigMap with `restartPolicy: Never` and `backoffLimit: 0` so failure logs stay readable.

### Live Battle Scar #2: Valid JSON Is Not Correct Tool Routing

* Symptom: Early vLLM `json_schema` runs emitted 100% valid JSON yet routed unit audits to `lookup_filing_page` and called `calc_financial_ratio` with empty inputs on forecasts.
* Cause: Constrained decoding via XGrammar guarantees valid JSON tokens, not semantic disambiguation across overlapping tool descriptions on a 3B model.
* Fix: Write mutually exclusive "when to call / when not to call" rules with unrelated syntax examples — `1101` p.12 and `500000/200000`, never TSMC or Cathay, so the 3B router learns rules rather than memorizing test cases — and route complex plans to a 70B/120B tier via MaaS.

### Live Battle Scar #3: Additive NetworkPolicy Unions & PostgreSQL Ownership Gaps

* Symptom: A leftover broad namespace NetworkPolicy re-opened MLflow port 8443 on MCP, `ClusterRole/edit` exposed Secrets, and making `agentops_rw` own `agentops_state` allowed DROP TABLE even when DELETE and UPDATE were denied.
* Cause: Kubernetes evaluates matching NetworkPolicy objects additively as a union, `ClusterRole/edit` includes secret-read access, and PostgreSQL lets a schema owner drop tables inside that schema.
* Fix: Pair `default-deny-egress` with per-workload Ingress and Egress policies, purge legacy policies, bind a namespace Role scoped solely to the `mlflow.kubeflow.org` API group — which RHOAI MLflow checks via ServiceAccount RBAC — and keep `postgres` owning the DB and `public` schema while isolating checkpoints into `lg_state`.

### Live Battle Scar #4: Pre-Baked Air-Gap Images & RHOAIENG-66068 Startup Order

Running `pip install` in an `initContainer` fails under default-deny egress, so pre-bake dependencies into `sr-a5-builds/agentops-worker:latest` — pinned by digest in production — with `system:image-puller`. Gate `03-evalhub.yaml` behind `deploy/mlflow` Ready: EvalHub — RHOAI 3.5's managed evaluation service that registers its workspace in MLflow on boot — breaks registration if started first (RHOAIENG-66068).

> **Key Takeaway:** Most self-hosted AgentOps failures happen in Kubernetes and database plumbing, not inside LangGraph. Escape handling, network policies, table ownership, and tool contracts cause the real outages.

---

## 7. Five Tests Before You Promote an Agent

Before promoting an AI agent past PoC, try to break it five ways:

1. **Kill the pod during an approval.** Does the approval survive on the replacement pod? *(Drill #1)*
2. **Try to delete the audit log with the app's own login.** Does PostgreSQL refuse DELETE, UPDATE, and DROP? *(EDGE-06)*
3. **Make a tool fail.** Does the caller get an error and an ERROR trace, or a confident wrong answer under HTTP 200? *(EDGE-03)*
4. **Call the model from a pod that should not reach it.** Is the connection blocked? *(Figure 6)*
5. **Take tracing offline.** Does the agent follow your explicit policy — keep serving, or stop? *(Drill #3)*

If you haven't tested one of these, you don't know the answer yet.

---

## 8. From One Node to Multi-Node Production (December 2026)

Those five tests passed on one node. Production adds what a single node cannot show: high availability, real identity, and evaluation on unseen filings.

Our 8 vCPU / 8 GB node already sits near 94% CPU requests, so NeMo Guardrails from Part 07 and the MaaS Gateway from Part 02 are not co-hosted here. On multi-node OpenShift AI clusters, all eight posts assemble into one sovereign control plane (Figure 7).

![Target multi-node RHOAI 3.5 production blueprint showing traffic entering via OpenShift Gateway into stateless LangGraph pods that adaptively orchestrate NeMo Guardrails Checks API, MaaS plus Multi-GPU RAG, and Read-Only MCP plus HA PostgreSQL 16 and MLflow 3.14](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/06-a5-multinode-enterprise-reference.png?v=7)

_Figure 7: Target multi-node RHOAI 3.5 production blueprint assembling Posts #01–#08 — target enterprise design, not co-hosted on this lab's single 8 GB node._

As of December 2026, EvalHub v1, KServe, Core MaaS, and NetworkPolicy are GA in RHOAI 3.5.7, with support tiers covered in Parts 01 and 04. MLflow 3.14 is managed since 3.4, and Red Hat AI 3.6's rolling-out Managed MCP Gateway centralizes Figure 7's MCP boundary.

> **Production Guardrails Beyond This Benchmark**
>
> - Held-out release gates & input guard: Promote via EvalHub v1 on unseen filings and pair Rail #1's 10.5 ms regex pre-filter with NeMo Guardrails from Part 07, rather than relying on a 7-case dev harness alone.
> - HA state, true WORM, & pre-checkpoint scrubbing: Replace single-pod PostgreSQL 16 and SQLite MLflow with Crunchy Postgres or CloudNativePG plus S3; `public.hitl_audit_log` is append-only for the app role, whereas true WORM needs immutable storage even a DBA cannot alter. Scrub PII before `GRAPH.invoke()` so PostgreSQL checkpoints never persist raw customer data.
> - OIDC identity & async MCP: Replace static Secrets and `ThreadingHTTPServer` with OIDC reviewers, mTLS, External Secrets Operator, and async FastMCP.
> - Telemetry fail policy: Keep `safe_span()` fail-open for availability, or switch regulated endpoints to fail-closed with dead-letter queues.

---

## What Eight Posts Taught Us

We started with one question: can a $3,000 workstation teach anything useful about enterprise AI? It did — mostly by showing us where we were wrong.

Our token limit worked until a client hung up early ([Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)). Our benchmark reported a 12-user ceiling that did not exist ([Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)). Our agent suite was 100% green while the app could still drop its own audit table.

Every one of those looked fine until we pushed harder. So don't ask whether your AI platform is running. Ask what you've done to try to break it.

When your team moved AI agents onto self-hosted Kubernetes, which seam bit first — lost approvals on pod kills, database ownership gaps, or connection-pool deadlocks? Share your war stories below.

**Series Navigation:** **[<- Previous: Post #07 — Stopping Taiwan PDPA Leaks on OpenShift AI 3.5](https://dev.to/michlin0825/stopping-taiwan-pdpa-leaks-on-openshift-ai-35-2bie)** · *Part 08 (Track A Finale — You are here)*

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Sovereign AgentOps on OpenShift AI 3.5: MLflow 3.14 Tracing, PostgresSaver HITL, & Read-Only MCP](https://michlin0825.github.io/showroom-to-bare-metal/track-a/08-agentops-mlflow-tracing-mcp/)
- **Reproducible Code, Manifests, & Raw JSON Results:** Declarative manifests (00–07, throwaway lab credentials only), our verification harness (`08-run-agentops-suite.py`), and `lab_a5_results.json` live in **[`manifests/lab-a5/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a5)**.
