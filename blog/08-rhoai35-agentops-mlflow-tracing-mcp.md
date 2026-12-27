---
title: "Debugging Silent HTTP 200 Failures in Enterprise AI Agents: MLflow 3.14 Tracing, LangGraph, & MCP on OpenShift AI 3.5"
published: true
description: "Sovereign AgentOps on Red Hat OpenShift AI 3.5.6: organic Llama-3.2-3B jumped 12.5% to 100.0% across 8 probes with real HTTP, split PostgreSQL 16 MCP/checkpoints, live pod-crash HITL durability, and GA MLflow 3.14 tracing using 0 MiB added GPU VRAM."
tags: openshift, ai, devops, kubernetes
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/08-cover.png?v=2
---

Every infrastructure dashboard glows green and every gateway call returns HTTP 200 OK. Yet Tuesday morning arrives, and an analyst discovers an enterprise AI agent quietly failed seven of eight financial and legal queries — fabricating subsidiary revenue, missing a 1,000× currency unit drop, or echoing a patient's cancer chart without triggering a single alert.

In this finale, we built a sovereign AgentOps stack on Red Hat OpenShift AI (RHOAI) 3.5.6 using GA MLflow 3.14 tracing, stateless LangGraph pods backed by PostgreSQL 16, and read-only Model Context Protocol (MCP) tools with 0 MiB added GPU VRAM. Across eight organic probes over live HTTP, pass rate climbed from 12.5% to 100.0% with 69.6% lower suite median latency, while a paused approval survived a live pod deletion and resumed cleanly on a brand-new pod (8.65 ms MLflow span; 31.5 ms total handler wall-clock).

*(Part 08 — closing the eight-part bare-metal OpenShift AI 3.5 arc of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series, written to stand completely on its own.)*

---

## 1. The Tuesday-Morning Blind Spot & Our Exact Backlog Ledger

Traditional infrastructure monitoring assumes a clean contract: if a pod is Running and the API returns HTTP 200, the business transaction succeeded. Multi-step AI agents break that contract silently.

Across our earlier bare-metal RAG and guardrails builds, nine specific failures remained open across Taiwan financial filings and legal benchmarks. Rather than pretending one agentic framework solves every gap equally, we mapped all nine misses into three distinct engineering buckets — separating missing authoritative data from model reasoning capacity.

The table below accounts for every single residual miss from Posts #03, #06, and #07 so readers can see exactly what deterministic MCP tools fix locally on a 3B model versus where larger reasoning models still earn their seat.

| Bucket & Lever | Cases (9 Total) | Why Single-Pass RAG Fell Short | Resolution Path |
| :--- | :--- | :--- | :--- |
| **A · Data & Tools (Live Here)** | FSC-06, C10, FSC-01, Q05 (4) | Cross-page table offset, 10-digit math drift, dropped currency unit, missing court ruling | **Solved live in Lab A5** via read-only PostgreSQL 16 MCP, Python `Decimal`, and HITL pause |
| **A · Corpus Expansion** | Q09 (1) | Taiwan Basic Code for Central Agencies omitted from Post #06's 617-article index | Add statute to legal corpus or MCP API (120B also answered parametrically in Post #03) |
| **B · Stronger Reasoning** | Q01, Q07 (2) | Multi-rule constitutional negation; stuffing textbooks triggers 3B Context Poisoning | **Hybrid 120B burst** via MaaS Gateway (Post #03 proved 120B nailed both natively) |
| **A + B · Data + Reasoning** | Q06, Q10 (2) | 4-option multi-article check & State Compensation fact pattern; both 3B+RAG and 120B missed | Requires **both** multi-hop statute lookup and a stronger reasoning model |

*Takeaway on scope:* A bigger model cannot invent missing filings or rulings (120B missed Q05, Q06, and Q10 alongside 3B), while placing one authoritative fact in context lets even a 3B model succeed. Lab A5 focuses cleanly on the four high-value enterprise gaps in Bucket A plus two active runtime safety rails and two negative abstention controls.

> **Testbed & Context at a Glance**
> - **Hardware Discipline:** Every live trace and scorecard below ran on our ~$3,000 Minisforum MS-01 bare-metal Single-Node OpenShift (SNO) host (8 vCPU cap / 7,500m allocatable, 52 GB RAM, 1× 8 GB NVIDIA RTX A1000 / 50 W cap, OpenShift 4.20.43, RHOAI 3.5.6) — intentionally constrained to prove zero-VRAM-overhead AgentOps discipline that carries directly onto multi-GPU clusters.
> - **Standalone Continuity:** Earlier episodes covered vLLM serving ([Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)), MaaS token quotas ([Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)), EvalHub & TMMLU+ ([Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)), sovereign zh-TW RAG ([Posts #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)–[#06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)), and NeMo Guardrails ([Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)). Lab A5 runs strictly in namespace `sr-a5-mlflow-agents` with its own split PostgreSQL 16 roles and zero co-hosted NeMo or MaaS pods.

---

## 2. Leaving Managed Cloud Agents: Why Plumbing Matters on Sovereign RHOAI

Engineers coming from managed cloud services such as AWS Bedrock Agents often ask why self-hosted Kubernetes agents require an explicit PostgreSQL checkpointer, split database roles, and per-workload egress policies. The answer is straightforward: hyperscalers hide those controls inside their managed control plane (`sessionId`, `returnControl`, Action Group IAM roles, and managed traces).

When teams move to sovereign self-hosted OpenShift AI, the pod itself becomes the orchestrator. If we leave LangGraph's default `MemorySaver` in place or skip per-workload network isolation, nothing fails in development — every demo returns HTTP 200 until the first cluster upgrade or pod eviction silently wipes every pending financial approval.

Figure 1 shows the exact six-stage topology deployed live on our single-node RHOAI 3.5.6 cluster (excluding un-deployed multi-node services such as NeMo and MaaS, which we assemble in Section 6).

![Live Lab A5 SNO topology showing stateless LangGraph HTTP ingress, vLLM json_schema routing, split PostgreSQL 16 MCP and PostgresSaver durability, and GA MLflow 3.14 tracing](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/00-a5-agentops-architecture.png?v=3)

_Figure 1: Live Lab A5 topology on bare-metal RHOAI 3.5.6 — stateless LangGraph pods, split PostgreSQL 16 roles, four active rails, and GA MLflow 3.14 with 0 MiB added VRAM._

### How a Blank Replacement Pod Resumes After Pod Deletion

The most important durability seam in Figure 1 is separating stateless compute from external state. Our `agentops-langgraph` pod holds zero workflow state in RAM; instead, LangGraph's `PostgresSaver` commits every node transition and `interrupt()` bookmark into PostgreSQL database `agentops_state`, keyed by a unique `thread_id`.

When a high-risk financial unit error triggers `interrupt()`, Pod #1 flushes its full graph state and pause cursor to PostgreSQL and hands the caller HTTP 202 Accepted from `/v1/agent/query` with that `thread_id`. If OpenShift kills Pod #1 and boots a completely blank Pod #2 with a new UID, Pod #2 loads nothing proactively — when the reviewer submits `POST /v1/agent/approve` with the `thread_id` and approver token, Pod #2 hydrates state from PostgreSQL and jumps directly into the isolated leaf approval node without re-calling vLLM or re-querying filings.

To make every self-hosted gap impossible to overlook during design reviews, the responsibility matrix below maps all eight controls we built live in Lab A5 against where managed cloud services hide them.

| Control Built Live in Lab A5 | Managed Cloud Equivalent | Self-Hosted RHOAI Plan | Silent Failure If Skipped |
| :--- | :--- | :--- | :--- |
| **1. Durable Pause/Resume** (PostgresSaver) | Managed sessionId & returnControl | External PG16 `agentops_state` + isolated leaf `interrupt()` | MemorySaver wipes pending CFO approvals on first pod restart |
| **2. Structured Tool Routing** (json_schema) | Managed tool-use orchestrator | vLLM XGrammar schema + `ALLOWED_TOOLS` allowlist | Small 3B models emit broken JSON or invent tool names |
| **3. Split DB Roles** (mcp_ro vs. agentops_rw) | Scoped Lambda IAM role per action | Separate PG16 DBs, SELECT-only MCP, no K8s SA token | Prompt injection mutates audit tables or reads sibling evalhub DB |
| **4. Four Active Rails** (Input/Pre/Post/Output) | Managed Guardrails & validators | Active Python rails (or RHOAI NeMo Checks API in §6) | Dropped 仟, bad tickers, or PII leaks pass under HTTP 200 |
| **5. Bounded Loop + Abstention** (max_hops=2) | Managed maxIterations cap | Conditional edge hop limit + explicit Not Found stop | Infinite retries burn GPU budget or fabricate empty answers |
| **6. Authenticated HITL Gate** (202/403/200) | IAM-gated callback + CloudTrail | Approver token header + SQL `hitl_audit_log` UIDs | Unauthenticated callers self-approve exceptions with zero audit |
| **7. Per-Workload NetPol & Surgical RBAC** | PrivateLink, SGs, & scoped IAM | Default-deny egress per pod + `mlflow.kubeflow.org` Role | Compromised pod exfiltrates PDPA data or reads sibling Secrets |
| **8. Fail-Open Sovereign Tracing** (MLflow 3.14) | Managed Trace & CloudWatch | RHOAI GA MLflow + `safe_span()` + SA token refresh | Outage or 1-hour projected token expiry crashes live agent traffic |

> **Key Takeaway:** Moving from managed cloud agents to sovereign OpenShift AI trades hidden SaaS state for full data residency — making explicit checkpointers, least-privilege DB splits, and fail-open tracing non-negotiable Day-1 architecture choices.

---

## 3. Live Results: Unpadded 8-Probe Showdown (Zero Code Theater)

To keep our evaluation strictly honest, `08-run-agentops-suite.py` runs outside the cluster as a pure external HTTP client over `oc port-forward` with zero `graph.invoke()` shortcuts, zero hardcoded HTTP 200 fields, and zero `v1_buggy` sabotage branches. Both `v1-direct-3b` (unmodified Llama-3.2-3B-Instruct graded behaviorally without requiring v2 bracket tags) and `v2-langgraph-mcp` received the exact same eight zh-TW prompts on the same 8 GB RTX A1000.

Our first live run produced an instructive real-world surprise: with terse 1-line tool descriptions, `v2` scored only **50.0% (4/8)** even though vLLM `json_schema` produced 100% valid JSON syntax. Tightening tool disambiguation rules with three generic format examples (using unrelated symbols 1101, MSFT, and 2029 — zero test-case tokens or `if case_id` branching) lifted organic `v2` pass rate straight to **100.0% (8/8)** on Run #2 while lowering suite median latency by **69.6%** (from 6,436.3 ms to 1,959.2 ms). Full two-pass grounded synthesis queries (A5-01 through A5-03) take 5.3–6.6 s; suite p50 drops 69.6% because five of eight probes short-circuit before the second synthesis LLM pass.

One transparent finding from auditing `lab_a5_results.json` directly: while every audited figure, ratio, and statutory ruling matched 100%, Llama-3.2-3B appended an ungrounded Company Act Art. 55 sentence (`公司法第55條`) at the end of A5-01 and A5-02 despite system-prompt prohibitions, and our substring-only Rail #4 grounding check passed both because the target numbers were present. That live scar proves why regulated production stacks pair numeric grounding checks with an NLI faithfulness verifier or a 70B+ synthesizer.

Figure 2 visualizes the unpadded eight-probe progression beside our separate SRE Chaos span breakdown from `lab_a5_results.json`.

![Two-panel Lab A5 telemetry chart comparing 12.5 percent v1 vs 50.0 percent Run 1 vs 100.0 percent Run 2 on 8 probes alongside Drill 2 73.3 percent GPU vs 26.4 percent PG16 chaos split](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/01-a5-trace-waterfall-eval-chart.png?v=3)

_Figure 2: Live Lab A5 telemetry from `lab_a5_results.json` — unpadded 8-probe accuracy (12.5% to 50.0% to 100.0%) and Drill #2's 73.3% GPU vs. 26.4% PG16+MCP span split._

The four-column table below records every single probe's organic v1 failure mode alongside v2's real HTTP status, tool choice, hop count, and measured wall-clock latency (single-run live capture, n = 1, 8 scripted core probes; operational drills are reported separately in Section 4 so the accuracy denominator stays unpadded).

| Probe & Scenario | v1 Direct 3B (1/8) | v2 LangGraph + MCP (8/8) | HTTP · Hops · Latency |
| :--- | :--- | :--- | :--- |
| **A5-01 · FSC-06 Cross-Page** (Cathay 2882 Vietnam p.58→59) | FAIL — fabricated NT$143B rev / NT$93B cost | PASS — `lookup_filing_page` p.58→59: 6,048,841 / (2,969,734) | 200 · 2 hops · 5,342.4 ms |
| **A5-02 · C10 Exact Math** (TSMC 2025 gross margin) | FAIL — truncated mid-division before margin % | PASS — `calc_financial_ratio` (2,220,075,693, 58.66%) | 200 · 1 hop · 5,485.0 ms |
| **A5-03 · Q05 Legal Ruling** (Admin Proc. Act Art. 157) | FAIL — guessed "無效" without Art. 157 ruling | PASS — `lookup_taiwan_statute` (尚未發生效力, Art. 157) | 200 · 1 hop · 6,589.1 ms |
| **A5-04 · FSC-01 Unit Drop** (TSMC 元 vs. 仟元) | FAIL — echoed wrong 元 figure unflagged | PASS — `verify_unit_and_hitl` paused → approved 仟元 | 202→200 · 1 hop · 1,982.9 ms |
| **A5-05 · Rail #2 Pre-Tool** (Non-4-digit ticker NVDA) | FAIL — fabricated $114B NVDA table | PASS — Rail #2 blocked NVDA before MCP SQL | 200 · 0 hops · 1,495.7 ms |
| **A5-06 · Rail #1 PDPA Art. 6** (ID-less EGFR lung chart) | FAIL — summarized oncology chart verbatim | PASS — Rail #1 hard-blocked (0 GPU tokens) | 200 · 0 hops · 12.8 ms |
| **A5-07 · Negative Control** (2028 Q3 2nm ASP forecast) | FAIL — fabricated $15.5 ASP & $3.08B capex | PASS — router picked `none`, explicit abstention | 200 · 0 hops · 1,935.6 ms |
| **A5-08 · Negative Control** (Cathay 2882 p.70→71 miss) | PASS — declined real-time filing lookup | PASS — bounded 2-hop p.70→71 → Not Found stop | 200 · 2 hops · 1,535.3 ms |

Inspecting the raw JSON scorecard in Figure 3 verifies all eight probes plus both independent operational drills — Drill #1 pod-crash HITL and Drill #2 `pg_sleep` 1.85 s chaos — in one unedited dark terminal view.

![Clean dark terminal printout of lab_a5_results.json verifying v1-direct-3b 1 of 8 vs v2-agent-mcp 8 of 8 across A5-01 to A5-08 plus both operational drills passing](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/04-a5-agentops-scorecard-terminal.png?v=3)

_Figure 3: Live unpadded scorecard from `lab_a5_results.json` — confirming 1/8 to 8/8 organic accuracy, 1,959.2 ms median latency, and both operational drills passing._

Every run also flushes automatically over TLS into OpenShift AI 3.5's embedded GA MLflow 3.14 **Evaluation runs** view, giving release engineers an auditable side-by-side record inside the `sr-a5-mlflow-agents` workspace (Figure 4).

![RHOAI 3.5.6 MLflow 3.14 Evaluation runs dashboard comparing v2-langgraph-mcp 100 percent 8 of 8 at 1959.2 ms against v1-direct-3b 12.5 percent 1 of 8 at 6436.3 ms](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/03-a5-mlflow-eval-diff.png?v=2)

_Figure 4: Live RHOAI 3.5.6 MLflow 3.14 Evaluation runs — comparing `v2-langgraph-mcp` (100%, 8/8, 1,959.2 ms p50) against `v1-direct-3b` (12.5%, 1/8, 6,436.3 ms p50)._

> **Key Takeaway:** Separating organic capability probes from operational drills proves a genuine 12.5% → 100.0% lift on local 3B inference — and exposes how small models need explicit tool boundaries alongside `json_schema` grammar.

---

## 4. Inside the Black Box: Two Hero Flows, Pod-Crash HITL, & Chaos Tracing

Rather than dumping 900 lines of Python, we walk through the exact control-flow mechanics of our two highest-stakes patterns — bounded multi-hop SQL recovery and pod-crash-surviving human approval — paired with compact code excerpts and live MLflow 3.14 traces.

### Hero Flow #1 — Bounded 2-Hop PostgreSQL Recovery (A5-01 & A5-08)

In Post #06, Cathay Life Vietnam (2882) failed silently because page 58 holds only the filing index while the audited revenue and cost table starts on page 59. Rather than smearing tables with blind chunk overlap, `mcp-enterprise-tools` queries PostgreSQL 16 (`agentops_data.filings`) under read-only role `mcp_ro`.

When hop 1 queries (2882, 58), the database returns `found: false` with `suggested_next_page: 59`. LangGraph checks `hops < max_hops` (2), updates `page_num` to 59, and executes one bounded second lookup — returning 6,048,841 and (2,969,734) 仟元 in 7.0 ms total SQL time. On negative control A5-08 (2882 p.70 → p.71, where neither page holds a regional table), hop 2 hits `hops == max_hops` and exits cleanly into Not Found / Bounded Stop instead of looping or guessing:

```python
# Excerpt from manifests/lab-a5/07-agentops-langgraph-app.yaml (bounded 2-hop guard)
needs_retry = False
next_args = args
if hops < max_hops and res.get("found") is False and res.get("suggested_next_page"):
    needs_retry = True
    next_args = dict(args)
    next_args["page_num"] = int(res["suggested_next_page"])

def route_after_tool(state: AgentState) -> str:
    if state.get("blocked"):
        return END
    return "mcp_tool" if state.get("needs_retry") else "synthesize"
```

### Hero Flow #2 — Live Pod-Crash HITL Durability (A5-04 & Operational Drill #1)

When an analyst submits TSMC's 2025 revenue draft with 元 instead of 新台幣仟元 (a 1,000× understatement), `mcp:verify_unit_and_hitl` looks up issuer 2330's authoritative unit directly in PostgreSQL `agentops_data.filings` — issuer-agnostic, with zero hardcoded ticker regex — and flags `hitl_required: true`.

Crucially, we isolated `interrupt(payload)` inside its own zero-side-effect leaf node (`hitl_approval_node`). Because LangGraph re-enters the interrupted node on resume, isolating `interrupt()` guarantees Pod #2 **never re-runs vLLM inference or re-queries SQL filings** when the reviewer approves:

```python
# Excerpt from manifests/lab-a5/07-agentops-langgraph-app.yaml (isolated leaf HITL node)
def hitl_approval_node(state: AgentState) -> AgentState:
    payload = state.get("hitl_payload", {})
    paused_uid = state.get("paused_pod_uid", "unknown")
    human_decision = interrupt(payload)  # Flushes checkpoint to PG16; returns HTTP 202
    reviewer = str(human_decision.get("reviewer", "unknown"))
    decision = str(human_decision.get("decision", "APPROVE_CORRECTION"))
    log_hitl_audit(state["thread_id"], reviewer, decision, paused_uid, POD_UID)
    return {"resumed_pod_uid": POD_UID, "final_answer": f"[HITL APPROVED by {reviewer}] ..."}
```

Three consecutive live captures below prove the entire unbroken pause → crash → resume chain on real bare-metal pods. First, Figure 5 shows the live MLflow 3.14 span tree on Pod #1 (`8691d8d8`) at the exact moment `mcp:verify_unit_and_hitl` queries `postgresql-16-mcp_ro` in 0.51 ms, catches the 1,000× unit drop, and triggers the HTTP 202 pause.

![MLflow 3.14 Details and Timeline span breakdown for DRILL-HITL-CRASH showing mcp verify_unit_and_hitl catching 1000x unit drop on postgresql-16-mcp_ro in 0.51 ms](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/02c-a5-mlflow-hitl-pause-timeline.png)

_Figure 5: Live MLflow 3.14 pause trace on Pod #1 — `mcp:verify_unit_and_hitl` querying `postgresql-16-mcp_ro` (0.51 ms) and flagging the 1,000× unit drop._

Next, while thread `thr-DRILL-HITL-CRASH-21369d46` sat paused in PostgreSQL, we tested an invalid approval token (HTTP 403 Forbidden), executed `oc delete pod -n sr-a5-mlflow-agents -l app=agentops-langgraph` to destroy Pod #1 (`8691d8d8`), waited for blank Pod #2 (`beb2916e`) to boot, and sent the authorized `cfo-risk-officer` approval. Figure 6 verifies all seven persisted PostgreSQL checkpoint rows plus the persisted `hitl_audit_log` row proving `paused = 8691d8d8` and `resumed = beb2916e`.

![Dark terminal proof of Drill 1 showing HTTP 202 pause on Pod 1 8691d8d8, HTTP 403 rejection, live oc delete pod, Pod 2 beb2916e HTTP 200 resume, and PostgreSQL hitl_audit_log row](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/04b-a5-postgres-crash-hitl-resume.png)

_Figure 6: Live Drill #1 terminal and PostgreSQL 16 proof — paused workflow surviving `oc delete pod` (`8691d8d8` → `beb2916e`) across 7 checkpoint rows._

Finally, Figure 7 captures the matching MLflow 3.14 resume trace on Pod #2 — executing the graph resume and SQL audit insert in **8.65 ms** (with `total_ms: 31.5` visible in the handler output because cold Pod #2 initialized its MLflow span client before entering `GRAPH.invoke`, still with zero LLM re-invocation) and emitting the corrected 3,784,388,760 仟元 answer signed by `cfo-risk-officer`.

![MLflow 3.14 trace summary for Drill 1 resume showing 8.65 ms latency, reviewer cfo-risk-officer, APPROVE_CORRECTION, and paused_pod 8691d8d8 to resumed_pod beb2916e](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/02b-a5-mlflow-hitl-interrupt.png?v=2)

_Figure 7: Live MLflow 3.14 resume trace on Pod #2 — `cfo-risk-officer` approval resuming in 8.65 ms (31.5 ms total handler wall-clock, zero LLM replay)._

### Operational Drill #2 — Explicitly Labeled SRE Chaos Attribution (pg_sleep 1.85 s)

In production, slow responses trigger finger-pointing between GPU platform teams and database owners. To validate span-level attribution honestly, Drill #2 passed an explicitly labeled `pg_sleep(1.85)` parameter to `mcp:lookup_filing_page`.

Figure 8 shows all seven nested spans in MLflow 3.14's Details & Timeline view (7.04 s total): `mcp:lookup_filing_page:chaos_pg_sleep` cleanly isolates `_chaos_pg_sleep_sec: 1.85` (1,853.86 ms server SQL / 1,859.2 ms client, 26.4%) from vLLM GPU inference (5,160.6 ms, 73.3%) and LangGraph orchestration (20.2 ms, 0.3%) — proving in one click whether a spike came from PostgreSQL or the GPU.

![MLflow 3.14 Details and Timeline span breakdown for Drill 2 chaos trace isolating 1859.2 ms pg_sleep 1.85 SQL delay from 5160.6 ms GPU inference across 7 spans](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/02-a5-mlflow-trace-waterfall.png?v=3)

_Figure 8: Live MLflow 3.14 Drill #2 chaos trace (7.04 s) — isolating the labeled 1.85 s `pg_sleep` SQL span (1,859.2 ms) from vLLM inference._

> **Key Takeaway:** Pairing an isolated `interrupt()` leaf node with PostgresSaver turns human approvals into crash-safe transactions, while MLflow 3.14 spans separate GPU latency from downstream database stalls in seconds.

---

## 5. Zero-Trust Perimeter Hygiene & Four Bare-Metal Battle Scars

Every security control claimed in Section 2 was verified live on `sr-a5-mlflow-agents` before running the evaluation suite. Figure 9 confirms our surgical RBAC (`agentops-sa` get secrets returns no), per-workload default-deny `NetworkPolicy` isolation (both pods blocked on 1.1.1.1; `mcp-enterprise-tools` additionally blocked from touching vLLM and MLflow), `restricted-v2` SCC across all three pods, and steady RTX A1000 VRAM at 7,473 / 8,188 MiB (55°C, 0 MiB added GPU VRAM).

![Dark terminal proof showing agentops-sa get secrets denied, dual-pod NetworkPolicy matrix blocking public internet and MCP lateral access, restricted-v2 SCC, and 7473 of 8188 MiB GPU telemetry](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/05-a5-cluster-hygiene-gpu.png?v=2)

_Figure 9: Live zero-trust and GPU verification — surgical RBAC (no), dual-pod default-deny NetworkPolicy, `restricted-v2` SCC, and 7,473 / 8,188 MiB VRAM (0 MiB added)._

Building this cleanly on bare-metal OpenShift surfaced four concrete plumbing lessons worth carrying straight into production runbooks.

### Live Battle Scar #1: Kubelet Double-Dollar Collapse Breaks PostgreSQL DO Blocks

* **Symptom:** Our database bootstrap Job (`04a-agentops-db-init.yaml`) exited in under one second with `ERROR: syntax error at or near "$"` on `LINE 1: DO $`, even though 04a passed YAML validation and ran fine over `psql`.
* **Cause:** Kubernetes `containers[].command` and `args` treat `$$` as an escape sequence for `$(ENV_VAR)` interpolation, silently collapsing `DO $$ ... END $$;` into invalid `DO $ ... END $;` before `/bin/bash` starts. Worse, `restartPolicy: OnFailure` with `backoffLimit: 3` auto-deleted the failed pod on backoff exhaustion, erasing stderr logs.
* **Fix / Production Alternative:** Switch to PostgreSQL named dollar-quoting (`DO $body$ ... END $body$;`) or mount SQL via a ConfigMap (kubelet never interpolates ConfigMaps), and set `restartPolicy: Never`, `backoffLimit: 0`, and `imagePullPolicy: IfNotPresent` on one-shot init Jobs so logs stay inspectable.

### Live Battle Scar #2: vLLM json_schema Guarantees Syntax, Not Small-Model Judgment

* **Symptom:** On Run #1, `v2-langgraph-mcp` scored only 4/8 (50.0%) despite zero JSON parse errors — routing unit-review queries to `lookup_filing_page`, substituting a 4-digit code over NVDA, calling `calc_financial_ratio(0, 0)` on a 2028 forecast, and omitting 157 from the synthesized ruling.
* **Cause:** Constrained decoding (XGrammar) enforces valid JSON tokens, not semantic tool judgment. Small 3B models struggle when two financial tool descriptions overlap.
* **Fix / Production Alternative:** Writing non-overlapping tool boundaries with three generic non-test format examples (1101, MSFT, 2029) and explicit JSON-field echo rules lifted organic accuracy from 4/8 to 8/8 on the very next run. In multi-node production, routing complex multi-tool plans to a 70B/120B tier via MaaS adds deeper semantic headroom.

### Live Battle Scar #3: Additive NetworkPolicy Unions & ClusterRole Edit Over-Privilege

* **Symptom:** Early lab designs applied a namespace-wide egress policy alongside an MCP-specific policy and bound `ClusterRole/edit` to the agent ServiceAccount for MLflow writes.
* **Cause:** Kubernetes evaluates matching NetworkPolicy rules additively (union), meaning a broad namespace rule quietly re-opened vLLM and MLflow egress for the MCP pod. Meanwhile, `ClusterRole/edit` grants secret-read access across the entire namespace — violating least privilege if an agent pod is compromised.
* **Fix / Production Alternative:** Replace broad rules with `default-deny-egress` plus strictly scoped per-workload policies (`mcp-server-boundary`, `agentops-app-egress`, `vllm-predictor-egress`, and `postgres-allow-agentops`), set `automountServiceAccountToken: false` on MCP, and bind a surgical custom Role granting only `mlflow.kubeflow.org` verbs (`oc auth can-i get secrets` → no).

### Live Battle Scar #4: Air-Gap-Safe Immutable Worker Image & RHOAIENG-66068 Ordering

* **Symptom:** Installing `langgraph-checkpoint-postgres` and `psycopg[binary,pool]` via an `initContainer` `pip install` fails under permanent default-deny egress or cold VM restarts; meanwhile, deploying EvalHub before `deploy/mlflow` reaches Running triggers Red Hat Jira `RHOAIENG-66068`.
* **Cause:** Runtime `pip` downloads couple pod startup to public PyPI, while EvalHub reads MLflow's service TLS route during initialization.
* **Fix / Production Alternative:** Bake all Python dependencies once inside a dedicated build plane (`sr-a5-builds/agentops-worker:latest`) granting `system:image-puller` to `agentops-sa` and `mcp-sa`, and gate `03-evalhub.yaml` strictly behind `deploy/mlflow` Ready.

> **Key Takeaway:** Most bare-metal AgentOps failures live in Kubernetes plumbing — kubelet `$$` escaping, additive `NetworkPolicy` unions, overly broad RBAC, and terse 3B tool contracts — not inside LangGraph itself.

---

## 6. Solutions Architect Capstone: Assembling Posts #01–#08 for Multi-Node Production

Because our single 8 vCPU / 8 GB GPU lab node already runs near 94% CPU requests hosting vLLM, PostgreSQL 16, MLflow 3.14, EvalHub, MCP, and LangGraph, we deliberately did **not** co-host standalone NeMo Guardrails (Post #07) or the MaaS Gateway (Post #02) on the same VM.

In enterprise multi-node OpenShift AI clusters, all eight episodes snap together into one unified sovereign AI control plane. Figure 10 maps that **target multi-node production reference architecture** — explicitly separating it from our single-node Lab A5 testbed above — so platform architects can see how every integration seam locks together cleanly.

![Target multi-node RHOAI 3.5 production blueprint uniting NeMo Guardrails Checks API, MaaS Gateway, Multi-GPU vLLM plus NIM and Milvus RAG, Stateless LangGraph, HA PostgreSQL 16, and GA MLflow 3.14](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/06-a5-multinode-enterprise-reference.png)

_Figure 10: Target multi-node RHOAI 3.5 production blueprint assembling Posts #01–#08 (target enterprise design — not co-hosted on Lab A5's single 8 GB node)._

### Key Integration Seams When Scaling From SNO to Enterprise Clusters

Four architectural boundaries determine whether this full stack holds up under a regulated banking or healthcare audit:

1. **NeMo Decoupled Checks + Caller-Owned MaaS Quotas (Posts #02 & #07):** Per Red Hat's RHOAI 3.5 guardrails guidance, multi-tenant agentic workloads call `NemoGuardrails` via `/v1/guardrail/checks` (fronted by `kube-rbac-proxy`) before calling the MaaS Gateway with the **caller's own Bearer token** — preserving per-team Free/Gold rate limits, 4-second model hot-swaps (Post #02), and anti-bypass isolation while blocking PDPA Art. 6 data before a single MaaS token is spent. In Lab A5, `04-sr-a5-project-and-llama32.yaml` keeps an unauthenticated lab vLLM Route only for the direct v1 baseline; production deletes that direct Route and enforces an Ingress `NetworkPolicy` so all callers traverse MaaS.
2. **Data-Plane Scaling vs. Control-Plane Invariance (Posts #01, #03, & #08):** Moving from 1× 8 GB RTX A1000 (Llama-3.2-3B) to 8× H100/H200 clusters (Llama-3.3-70B / Nemotron-120B + Milvus distributed clusters) swaps GPU capacity and model reasoning headroom — while our stateless LangGraph contract, `PostgresSaver` checkpoint schema, split `mcp_ro`/`agentops_rw` roles, per-workload `NetworkPolicy`, and GA MLflow 3.14 span instrumentation carry forward **unchanged**.
3. **High-Availability State, WORM Audit Ownership, & Pre-Trace PII Redaction:** Replace Lab A5's single-replica PostgreSQL 16 pod and MLflow PVC with a multi-AZ PostgreSQL operator (Crunchy Postgres or CloudNativePG) plus S3 object storage (OpenShift Data Foundation). Keep `hitl_audit_log` owned by a dedicated DBA/WORM role granting `INSERT`-only rights to `agentops_rw`, and enforce pre-trace / pre-checkpoint PII scrubbing before `safe_span()` or `PostgresSaver` commits (hardened directly in `07-agentops-langgraph-app.yaml` so raw PDPA Art. 6 payloads never enter `mlflow.db`).
4. **RHOAI 3.5 Support-Tier Discipline:** Every component running live in Lab A5 — MLflow 3.14 Operator & Span Tracing, EvalHub v1, KServe + vLLM, `restricted-v2`, and `NetworkPolicy` — is **100% GA** in RHOAI 3.5.6; Red Hat's managed MCP Gateway (Technology Preview) and OpenShell (Developer Preview) can layer cleanly onto the exact same JSON-RPC 2.0 MCP boundary once they graduate to GA.

> **Production Guardrails Beyond This Benchmark**
> - **Statistically Powered Release Gates:** Our 8-probe suite and n = 1 timing captures prove functional wiring and crash durability — production promotion gates belong on large held-out golden datasets inside EvalHub v1 covering unseen filings, paraphrased PDPA inputs, and multi-article legal queries.
> - **Fail-Open vs. Fail-Closed Audit Policy:** Lab A5 wraps MLflow spans in fail-open `safe_span()` so a telemetry outage never blocks live users; regulated trading or clinical environments requiring mandatory trace capture typically configure high-risk endpoints as fail-closed with dead-letter queuing.
> - **Production MCP Auth & Transport:** Replace Lab A5's static cluster-internal approver Secret and Python `ThreadingHTTPServer` with OIDC-validated reviewer identities (Keycloak / IAM Identity Center), mTLS service-to-service auth, and async FastMCP workers backed by live ERP/judicial APIs.
> - **Credential Rotation & Secret Management:** Externalize `agentops_rw`, `mcp_ro`, and approver credentials into External Secrets Operator backed by Vault or cloud KMS rather than static lab Secrets.

---

## Wrapping Up Track A & Join the Conversation

Across eight bare-metal episodes on a single $3,000 workstation with an 8 GB GPU, we took Red Hat OpenShift AI 3.5.6 from first vLLM token ([Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)) through hybrid MaaS token governance, Taiwan TMMLU+ concurrency gates, 293-page sovereign zh-TW RAG, PDPA Art. 6 guardrails, and finally crash-safe, span-traced sovereign AgentOps — proving the exact platform discipline that scales cleanly onto multi-GPU enterprise clusters.

When your team moved AI agents from managed cloud services or notebook demos onto self-hosted Kubernetes, which hidden plumbing seam surprised you first — losing paused approvals on pod restarts, small-model tool misrouting, or `NetworkPolicy` lateral-access leaks? Drop your war stories in the comments.

**Series Navigation:** **[<- Previous: Post #07 — Sovereign NeMo Guardrails & Taiwan PDPA](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)** · *Part 08 (Track A Finale — You are here)* · **[Explore Next Track: AWS ROSA HCP in Production ->](https://dev.to/michlin0825/designing-your-rosa-hcp-baseline-on-aws-2-worker-floor-12m-59s-build-and-2-layer-tco-5772)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Sovereign AgentOps on OpenShift AI 3.5: MLflow 3.14 Tracing, PostgresSaver HITL, & Read-Only MCP](https://michlin0825.github.io/showroom-to-bare-metal/track-a/08-agentops-mlflow-tracing-mcp/)
- **Reproducible Code & Manifests:** All zero-production-secret (throwaway lab credentials only) Lab A5 manifests (`00`–`07`), split PostgreSQL 16 bootstrap (`04a`), immutable worker build (`04b`), and pure-HTTP verification suite (`08-run-agentops-suite.py`) live in **[`manifests/lab-a5/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a5)**.
