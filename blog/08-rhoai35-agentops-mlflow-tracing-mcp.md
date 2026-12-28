---
title: "Debugging Silent HTTP 200 Failures in Enterprise AI Agents: MLflow 3.14 Tracing, LangGraph, & MCP on OpenShift AI 3.5"
published: true
description: "Sovereign AgentOps on Red Hat OpenShift AI 3.5.6: Llama-3.2-3B jumped 12.5% to 100.0% across 8 live HTTP test cases with split PostgreSQL 16 MCP/checkpoints, live pod-crash HITL durability, and GA MLflow 3.14 tracing using 0 MiB added GPU VRAM."
tags: openshift, ai, devops, kubernetes
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/08-cover.png?v=2
---

Every infrastructure dashboard glows green and every gateway call returns HTTP 200 OK. Yet Tuesday morning arrives, and an analyst discovers an enterprise AI assistant quietly failed seven of eight financial and legal queries — fabricating subsidiary revenue, missing a 1,000× currency unit drop, or echoing a patient's cancer chart without triggering a single alert.

In this finale, we built a sovereign AgentOps stack on Red Hat OpenShift AI (RHOAI) 3.5.6 using generally available (GA) MLflow 3.14 tracing, a stateless LangGraph service backed by PostgreSQL 16, and read-only Model Context Protocol (MCP) tools with 0 MiB added GPU VRAM. Across eight live HTTP financial, legal, and safety test cases, accuracy climbed from **12.5% to 100.0%** with **69.6% lower suite median latency** (driven by early guardrail and abstention short-circuits). Meanwhile, a paused human approval survived a live `oc delete pod` and resumed cleanly on a blank replacement pod (**8.65 ms** MLflow span; **31.5 ms** HTTP resume wall-clock).

*(Part 08 — closing the eight-part bare-metal OpenShift AI 3.5 arc of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series, written to stand completely on its own.)*

---

## 1. Why Do Green HTTP 200 Dashboards Still Miss Agent Failures?

Traditional infrastructure monitoring assumes a clean contract: if a pod is Running and the API returns HTTP 200, the business transaction succeeded. Multi-step AI workflows break that contract silently.

Single-pass RAG — retrieving chunks once and generating an answer once — cannot follow a cross-page pointer, delegate 10-digit division to exact arithmetic, or pause mid-turn for human sign-off. Wrapping inference inside a **LangGraph state machine** turns that fixed one-way pass into a bounded agent that chooses tools, retries cleanly, or halts for review. To keep the untrusted model away from raw SQL and database credentials, **Model Context Protocol (MCP)** sits in between as a standardized, read-only JSON-RPC tool boundary.

In this build, we go straight at the **four high-value enterprise failure modes** where single-pass RAG silently stalls under HTTP 200 — and where an agentic state machine plus read-only MCP closes the gap locally on a 3B model:

1. **Cross-page filing recovery:** Following a page-index pointer (`p.58 → p.59`) through a bounded multi-hop lookup instead of smearing financial tables with blind chunk overlap.
2. **Exact financial arithmetic:** Delegating 10-digit gross-margin division to Python `Decimal` over MCP instead of letting a 3B model truncate mid-calculation.
3. **Live statutory-ruling lookup:** Querying authoritative administrative-law rulings over a structured tool instead of relying on stale model weights.
4. **Durable Human-in-the-Loop (HITL) approval:** Catching a 1,000× currency unit drop (元 [NT$1] vs. 仟元 [NT$1,000]) and pausing mid-turn in PostgreSQL so a reviewer can approve — even if the agent pod is deleted overnight.

To evaluate the full boundary end-to-end, our **8-case live HTTP benchmark** tests those four capability cases alongside two runtime guardrails and two negative controls:

- **4 Agent & MCP capability cases:** Cross-page filing recovery, exact margin math, statutory-ruling lookup, and 1,000× unit-drop HITL pause.
- **2 active runtime safety rails:** Blocking out-of-scope non-Taiwan tickers before SQL and hard-blocking sensitive medical charts before touching the GPU.
- **2 negative abstention controls:** Forcing an explicit stop on out-of-scope 2028 price forecasts and missing filing pages rather than fabricating numbers.

### Scope Boundary: Where Agent & MCP Stops

No single framework fixes every failure equally. Across nine total residual misses carried forward from Posts #03 and #06, the four cases above belong to **Agent & MCP**, while the other five belong to two other levers — or a combination of both:

- **Knowledge Base (1 of 9):** A static central-agency statute omitted from our earlier 617-article RAG index is fixed by expanding the static corpus, not adding an agent.
- **Larger Model (2 of 9):** Multi-rule constitutional negation — where long textbook passages distract a 3B model — belongs on a 120B-parameter reasoning tier via **Model-as-a-Service (MaaS)** Gateway (proved natively in Post #03).
- **Agent & MCP + Larger Model (2 of 9):** Multi-article statutory checks and municipal tort cases missed by both 3B+RAG and 120B require pairing multi-hop MCP lookups with a stronger reasoning model.

A larger model cannot invent missing filings or rulings, and an agent cannot replace missing corpus coverage or deep reasoning — choosing the right lever keeps every layer lean.

> **Testbed & Context at a Glance**
> - **Hardware Discipline:** Every live trace and scorecard below ran on our ~$3,000 Minisforum MS-01 bare-metal Single-Node OpenShift (SNO) host (8 vCPU cap / 7,500m allocatable, 52 GB RAM, 1× 8 GB NVIDIA RTX A1000 / 50 W cap, OpenShift 4.20.43, RHOAI 3.5.6) — intentionally constrained to prove zero-VRAM-overhead AgentOps discipline that carries directly onto multi-GPU clusters.
> - **Standalone Continuity:** Earlier episodes covered vLLM serving ([Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)), MaaS token quotas ([Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)), EvalHub (RHOAI 3.5's GA evaluation service) & Taiwan TMMLU+ legal benchmarks ([Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)), sovereign Traditional Chinese (zh-TW) RAG ([Posts #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)–[#06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)), and NeMo Guardrails ([Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)). In this build (Lab A5), the agent, MCP server, and vLLM predictor run in `sr-a5-mlflow-agents`, connecting over scoped `NetworkPolicy` rules to shared PostgreSQL 16 and MLflow 3.14 services in `redhat-ods-applications` (with worker images built in `sr-a5-builds` and zero co-hosted NeMo or MaaS pods).

---

## 2. What Managed Cloud Agents Bundle — and What Self-Hosted RHOAI Must Own

Managed cloud agent services such as AWS Bedrock Agents feel effortless in production because they bundle **four operational pillars** automatically inside their managed control plane: structured tool orchestration with guardrails, durable pause/resume session state (`sessionId` and `returnControl`), least-privilege tool isolation (scoped Action Group IAM roles and VPC boundaries), and built-in trace pipelines.

Moving to self-hosted sovereign OpenShift AI shifts all four pillars onto your platform team. Simply attaching a PostgreSQL checkpointer to survive pod restarts closes only one of eight gaps — skipping any of the other three pillars still leaves silent HTTP 200 failures in production:

- **Pillar 1 — Execution Control & Safety (Controls #1–#3):** Strict `json_schema` decoding, four active runtime rails, and a bounded 2-hop loop with explicit abstention stop broken tool calls, 1,000× currency drops, and infinite retries.
- **Pillar 2 — Crash-Safe State & Authenticated Approvals (Controls #4–#5):** External PostgreSQL 16 checkpoints (`PostgresSaver` on `agentops_state`) plus an authenticated `202 / 403 / 200` approval audit log keep paused financial workflows intact across pod evictions and upgrades.
- **Pillar 3 — Zero-Trust Blast-Radius Isolation (Controls #6–#7):** Keeping the MCP server strictly stateless and read-only (`mcp_ro` SELECT-only, zero Kubernetes SA token) alongside namespace default-deny `NetworkPolicy` and surgical `mlflow.kubeflow.org` RBAC ensures prompt injection cannot mutate audit tables or read Secrets.
- **Pillar 4 — Fail-Open Sovereign Observability (Control #8):** Embedded GA MLflow 3.14 tracing with fail-open `safe_span()` and automatic 1-hour projected ServiceAccount token refresh isolates GPU inference from SQL stalls without letting telemetry outages break live traffic.

Figure 1 maps how those components separate physically on our single-node RHOAI 3.5.6 cluster: disposable **stateless compute pods** (`agentops-langgraph` running LangGraph + Rails #1–#4, plus the stateless read-only `mcp-enterprise-tools` pod) sit cleanly separated from **GPU serving** and **persistent PostgreSQL 16 / MLflow 3.14 storage** (with multi-node NeMo Guardrails and the MaaS Gateway assembled in Section 6).

![Live Lab A5 SNO topology showing External HTTP Client hitting disposable stateless agentops-langgraph and mcp-enterprise-tools pods separated from vLLM GPU serving, split PostgreSQL 16 databases, and GA MLflow 3.14 tracing](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/00-a5-agentops-architecture.png?v=5)

_Figure 1: Live Lab A5 topology on bare-metal RHOAI 3.5.6 — separating disposable stateless Agent/MCP pods from GPU serving and persistent split PostgreSQL 16 + GA MLflow 3.14 storage._

To make all eight controls concrete during architecture reviews, the parity matrix below maps every self-hosted design choice we built live (ordered sequentially by Pillars 1–4) against the managed cloud capability that handles it automatically.

| Control Built Live | Managed Cloud Capability | Self-Hosted RHOAI Design | Silent Failure If Skipped |
| :--- | :--- | :--- | :--- |
| **1. Structured Tool Routing** (json_schema) | Managed tool-use orchestrator | vLLM `json_schema` decoding (via XGrammar engine) + `ALLOWED_TOOLS` | Small 3B models emit broken JSON or invent tool names |
| **2. Four Active Rails** (#1 Input, #2 Pre-Tool, #3 Post-Tool, #4 Output) | Managed Guardrails & validators | Active Python rails (or RHOAI NeMo Checks API in §6) | 1,000× unit drops (仟元 → 元, NT$1k → NT$1), bad tickers, or PII leak |
| **3. Bounded Loop + Abstention** (max_hops=2) | Managed `maxIterations` cap | Conditional edge hop limit + explicit Not Found stop | Infinite retries burn GPU budget or fabricate empty answers |
| **4. Durable Pause/Resume** (PostgresSaver) | Managed `sessionId` & `returnControl` | External PG16 `agentops_state` + isolated leaf `interrupt()` | In-memory state wipes pending approvals on first pod restart |
| **5. Authenticated HITL Gate** (202 / 403 / 200) | IAM-gated callback + CloudTrail | Approver token header + SQL `hitl_audit_log` Pod UIDs | Unauthenticated callers self-approve exceptions with zero audit |
| **6. Split DB Roles** (mcp_ro vs. agentops_rw) | Scoped Lambda IAM role per action | Separate PG16 DBs, stateless SELECT-only MCP, no K8s SA token | MCP prompt injection mutates audit tables or reads sibling DBs |
| **7. Per-Workload NetworkPolicy & RBAC** | PrivateLink, Security Groups, & IAM | Namespace default-deny egress + per-pod allows + `mlflow.kubeflow.org` Role | Compromised pod exfiltrates Taiwan Personal Data Protection Act (PDPA) data or Secrets |
| **8. Fail-Open Sovereign Tracing** (MLflow 3.14) | Managed Trace & CloudWatch | RHOAI GA MLflow + `safe_span()` + SA token refresh | Telemetry outage or 1-hour projected K8s SA token expiry crashes traffic |

### Spotlight: Stateless Compute vs. Persistent State on Pod Eviction

Notice in Figure 1 that **MCP holds zero workflow state** — it is strictly a stateless, read-only database facade (`mcp_ro` on `agentops_data`). Workflow checkpoints live separately in PostgreSQL `agentops_state` (`agentops_rw`), written by LangGraph's `PostgresSaver` on every node transition.

When a 1,000× unit error triggers `interrupt()`, Pod #1 flushes its checkpoint state to PostgreSQL and returns HTTP 202 with a `thread_id`. If OpenShift deletes Pod #1 and boots a blank Pod #2 with a new Kubernetes Pod UID (`metadata.uid`), submitting `POST /v1/agent/approve` hydrates state directly from PostgreSQL and resumes inside the isolated leaf approval node without re-calling vLLM or re-querying filings.

Two practical deployment verdicts follow directly from this eight-control matrix:

- **Where managed cloud agents win:** Cloud-first teams operating strictly inside AWS with no air-gap or on-premises data-residency mandate get all eight controls out of the box — avoiding the operational overhead of building, securing, and upgrading checkpointers, MCP boundaries, and trace stores themselves.
- **Where sovereign RHOAI wins:** Regulated banking, healthcare, and public-sector estates requiring strict on-premises data residency, open-weights model control, zero external LLM egress, and one hybrid OpenShift operating model from bare metal to cloud need this exact eight-control blueprint.

> **Key Takeaway:** Matching managed cloud agent reliability on self-hosted OpenShift AI takes far more than adding a checkpointer — it requires all eight Day-1 controls across execution rails, crash-safe state, least-privilege isolation, and fail-open tracing.

With all eight controls running live on our bare-metal node, the next question is measurable: how much do accuracy and latency actually improve over real HTTP?

---

## 3. Live Results: 8-Case Evaluation Showdown Over Real HTTP

**Bottom Line First:** On the exact same 8 GB RTX A1000 running unmodified Llama-3.2-3B weights, accuracy jumped in two distinct engineering steps — from **12.5% (1/8)** on raw inference, to **50.0% (4/8)** with strict JSON parsing, to **100.0% (8/8)** once we disambiguated tool-selection rules. At the same time, suite median latency dropped **69.6%** (from 6,436.3 ms to 1,959.2 ms) because five of eight test cases short-circuit via guardrails or explicit abstention before a second synthesis LLM pass, whereas full two-pass grounded queries take 5.3–6.6 s.

Understanding *why* each jump happened is the core mental model for deploying small models on bare metal:

- **12.5% → 50.0% — What Strict `json_schema` Parsing Solves (and Where It Stops):** Constraining vLLM with `json_schema` (via vLLM's XGrammar constrained-decoding engine) eliminated malformed JSON and invented tool names completely (`0` syntax crashes), lifting pass rate by +37.5 points. Yet syntax guarantees never replace semantic judgment: on Run #1, when asked to review a TSMC revenue draft missing the `仟` (thousands) unit, the 3B model emitted **100% valid JSON** — but routed it to `lookup_filing_page` instead of `verify_unit_and_hitl` because both descriptions mentioned financial filings. On an out-of-scope 2028 forecast, it called `calc_financial_ratio(0, 0)` instead of abstaining.
- **50.0% → 100.0% — What Non-Overlapping Tool Boundaries Unlock:** Rewriting the router prompt with mutually exclusive "when to call / when not to call" boundaries plus three generic domain examples (unrelated tickers 1101/MSFT and year 2029 — zero test tickers, target figures, or `if case_id` branching) fixed all four Run #1 routing misses immediately. On Run #2, the TSMC unit draft routed straight to `verify_unit_and_hitl` (pausing cleanly at HTTP 202), the 2028 forecast abstained via `none`, and every calculation and statutory ruling passed **8/8**.
- **The Remaining 3B Faithfulness Ceiling (Honest Production Caveat):** Auditing our exported JSON run log (`lab_a5_results.json`) surfaced one subtle scar: even with 100% accurate figures, Llama-3.2-3B appended an ungrounded Company Act Art. 55 sentence (`公司法第55條`) to both financial filing/math answers (A5-01 and A5-02 below) despite prompt prohibitions, and our substring-only Rail #4 output check passed both because the target numbers were present. That live finding proves why regulated production stacks pair tool boundaries with a Natural Language Inference (NLI) faithfulness verifier or a 70B+ synthesizer.

> **Harness Integrity & Timing Boundaries**
> - **Pure External HTTP Execution:** `08-run-agentops-suite.py` runs outside the cluster over `oc port-forward` with zero in-process `graph.invoke()` shortcuts, zero mocked HTTP 200 responses, and zero crippled baselines (`v1-direct-3b` is graded on semantic correctness without requiring v2's `[Guardrail]` tags). Both infrastructure drills (Drill #1 pod-crash HITL and Drill #2 labeled SQL chaos) run separately in Section 4 so the 8-case accuracy denominator stays strictly unpadded.
> - **Transparent Timing Boundaries:** `v1` timings measure client-side wall-clock over localhost port-forward, while `v2` timings report server-side handler wall-clock. On A5-04, the recorded 1.98 s covers the initial HTTP 202 pause turn only, excluding human review time and the ~10–30 ms `/approve` resume.

Figure 2 summarizes that 12.5% → 50.0% → 100.0% progression beside Drill #2's labeled PostgreSQL `pg_sleep` chaos span split (detailed in Section 4).

![Two-panel Lab A5 telemetry chart comparing 12.5 percent v1 vs 50.0 percent Run 1 vs 100.0 percent Run 2 on 8 test cases alongside Drill 2 73.3 percent GPU vs 26.4 percent PG16 chaos split](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/01-a5-trace-waterfall-eval-chart.png?v=5)

_Figure 2: Live telemetry from `lab_a5_results.json` — unpadded 8-case accuracy (12.5% to 50.0% to 100.0%) and Drill #2's 73.3% GPU vs. 26.4% PG16+MCP span split (§4)._

The table below breaks down all eight live test cases side by side (single-run capture, n = 1; `v1` failures vs. `v2` tool paths and latencies).

| Test Case | v1 Direct 3B (1/8) | v2 LangGraph + MCP (8/8) | Result & Time |
| :--- | :--- | :--- | :---: |
| **A5-01: Cross-page filing**<br>Cathay 2882 p.58 → p.59 | Fabricated NT$143B rev | `lookup_filing_page` p.59: exact rev & cost | **200** · 2 hops<br>5.34 s |
| **A5-02: Exact margin math**<br>TSMC 2025 gross margin | Truncated mid-division | `calc_financial_ratio`: exact **58.66%** | **200** · 1 hop<br>5.49 s |
| **A5-03: Statutory ruling**<br>Administrative Procedure Act Art. 157 | Guessed "void" (wrong) | `lookup_taiwan_statute`: not yet effective | **200** · 1 hop<br>6.59 s |
| **A5-04: 1,000× unit drop**<br>TSMC NT$1 vs. NT$1k draft | Echoed wrong unit | `verify_unit_and_hitl`: paused → approved | **202 → 200** · 1 hop<br>1.98 s (pause) |
| **A5-05: Bad-ticker rail**<br>Non-Taiwan ticker NVDA | Fabricated $114B table | Rail #2 blocked before SQL | **200** · 0 hops<br>1.50 s |
| **A5-06: PDPA Art. 6 rail**<br>Cancer chart (no national ID) | Summarized chart verbatim | Rail #1 hard-blocked (0 GPU tokens) | **200** · 0 hops<br>**12.8 ms** |
| **A5-07: Out-of-scope stop**<br>2028 2nm price forecast | Fabricated $15.5 avg. price | Router chose `none` (abstained) | **200** · 0 hops<br>1.94 s |
| **A5-08: Missing-page stop**<br>Cathay 2882 p.70 → p.71 | Declined lookup *(Pass)* | 2-hop cap → clean Not Found stop | **200** · 2 hops<br>1.54 s |

**What stands out across all eight rows:** Three clean latency tiers emerge immediately — **12.8 ms** for pre-GPU Rail #1 medical blocking (A5-06), **1.50–1.98 s** for single-pass GPU routing that exits on a Rail #2 block, HITL pause, or bounded abstention (A5-04, A5-05, A5-07, A5-08), and **5.34–6.59 s** for full two-pass grounded synthesis (A5-01 through A5-03). Notice too that every single v1 hallucination still returned **HTTP 200**, underscoring why production teams need immutable run artifacts rather than gateway status codes alone.

To verify those numbers directly from the raw artifacts rather than a summary table, Figure 3 prints the unedited JSON scorecard from the harness, and Figure 4 shows the matching side-by-side comparison inside OpenShift AI 3.5's embedded MLflow 3.14 UI.

![Clean dark terminal printout of lab_a5_results.json verifying v1-direct-3b 1 of 8 vs v2-agent-mcp 8 of 8 across A5-01 to A5-08 plus both operational drills passing](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/04-a5-agentops-scorecard-terminal.png?v=3)

_Figure 3: Live unpadded scorecard from `lab_a5_results.json` — confirming 1/8 to 8/8 accuracy, 1,959.2 ms median latency, and both operational drills passing._

Every `v2` trace flushes automatically over in-cluster TLS via `safe_span()`, and the harness logs side-by-side `v1` vs. `v2` summary runs into the `sr-a5-mlflow-agents` workspace (Figure 4).

![RHOAI 3.5.6 MLflow 3.14 Evaluation runs dashboard comparing v2-langgraph-mcp 100 percent 8 of 8 at 1959.2 ms against v1-direct-3b 12.5 percent 1 of 8 at 6436.3 ms](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/03-a5-mlflow-eval-diff.png?v=2)

_Figure 4: Live RHOAI 3.5.6 MLflow 3.14 Evaluation runs — comparing `v2-langgraph-mcp` (100%, 8/8, 1,959.2 ms p50) against `v1-direct-3b` (12.5%, 1/8, 6,436.3 ms p50)._

> **Key Takeaway:** Strict `json_schema` parsing gets a 3B agent halfway (12.5% → 50.0% with zero syntax crashes), while sharp, non-overlapping tool boundaries close the rest of the gap (50.0% → 100.0%) — proving tool contract design matters as much as model size.

Aggregate pass rates prove the design works; to see how the state machine actually executes bounded retries, survives a live pod deletion, and separates GPU time from SQL stalls, we open the traces next.

---

## 4. Inside the Black Box: Two Hero Flows, Pod-Crash HITL, & Chaos Tracing

Rather than dumping 900 lines of Python, we walk through the exact control-flow mechanics of our two highest-stakes patterns — bounded multi-hop SQL recovery and pod-crash-surviving human approval — paired with compact code excerpts and live MLflow 3.14 traces.

### Hero Flow #1 — Bounded 2-Hop PostgreSQL Recovery (A5-01 & A5-08)

In Post #06, Cathay Financial Holdings (ticker 2882, subsidiary Cathay Life Vietnam) failed silently because page 58 holds only the filing index while the audited revenue and cost table starts on page 59. Rather than smearing tables with blind chunk overlap, `mcp-enterprise-tools` queries PostgreSQL 16 (`agentops_data.filings`) under read-only role `mcp_ro`. In this lab, `filings` holds extracted filing-page rows with `suggested_next_page` links; in production, an offline PDF document-parsing (Docling) ingestion pipeline populates those page-offset links once at filing time.

When hop 1 queries (2882, 58), the database returns `found: false` with `suggested_next_page: 59`. LangGraph checks `hops < max_hops` (2), updates `page_num` to 59, and executes one bounded second lookup — returning 6,048,841 and (2,969,734) 仟元 (NT$ thousands) in 7.0 ms total MCP+SQL time. On negative control A5-08 (2882 p.70 → p.71, where neither page holds a regional table), hop 2 hits `hops == max_hops` and exits cleanly into Not Found / Bounded Stop instead of looping or guessing:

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

When an analyst submits TSMC's 2025 revenue draft with raw 元 (NT$ ones) instead of 新台幣仟元 (NT$ thousands — a 1,000× understatement), `mcp:verify_unit_and_hitl` looks up issuer 2330's authoritative unit directly in PostgreSQL `agentops_data.filings` — issuer-agnostic, with zero hardcoded ticker regex — and flags `hitl_required: true`.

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

Three consecutive live captures below prove the entire unbroken pause → crash → resume chain on real bare-metal pods. First, Figure 5 shows the live MLflow 3.14 span tree on Pod #1 (`8691d8d8`) at the exact moment `mcp:verify_unit_and_hitl` queries `postgresql-16-mcp_ro` (0.51 ms server-side SQL), catches the 1,000× unit drop, and triggers the HTTP 202 pause.

![MLflow 3.14 Details and Timeline span breakdown for DRILL-HITL-CRASH showing mcp verify_unit_and_hitl catching 1000x unit drop on postgresql-16-mcp_ro in 0.51 ms server-side SQL](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/02c-a5-mlflow-hitl-pause-timeline.png)

_Figure 5: Live MLflow 3.14 pause trace on Pod #1 — `mcp:verify_unit_and_hitl` querying `postgresql-16-mcp_ro` (0.51 ms server-side SQL) and flagging the 1,000× unit drop._

Next, while thread `thr-DRILL-HITL-CRASH-21369d46` sat paused in PostgreSQL, we tested an invalid approval token (HTTP 403 Forbidden), executed `oc delete pod -n sr-a5-mlflow-agents -l app=agentops-langgraph` to destroy Pod #1 (`8691d8d8`), waited for blank Pod #2 (`beb2916e`) to boot, and sent the authorized `cfo-risk-officer` approval. Figure 6 verifies all seven persisted LangGraph superstep checkpoint rows plus the persisted `hitl_audit_log` row proving `paused = 8691d8d8` and `resumed = beb2916e`.

![Dark terminal proof of Drill 1 showing HTTP 202 pause on Pod 1 8691d8d8, HTTP 403 rejection, live oc delete pod, Pod 2 beb2916e HTTP 200 resume, and PostgreSQL hitl_audit_log row](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/04b-a5-postgres-crash-hitl-resume.png)

_Figure 6: Live Drill #1 terminal and PostgreSQL 16 proof — paused workflow surviving `oc delete pod` (`8691d8d8` → `beb2916e`) across 7 superstep checkpoint rows._

Finally, Figure 7 captures the matching MLflow 3.14 resume trace on Pod #2, executing the graph resume and SQL audit insert in **8.65 ms** and emitting the corrected 3,784,388,760 仟元 answer signed by `cfo-risk-officer`. The HTTP handler output shows `total_ms: 31.5` because cold Pod #2 paid one-time first-trace setup inside `mlflow.start_span()` before the 8.65 ms span timer started, still with zero LLM re-invocation.

![MLflow 3.14 trace summary for Drill 1 resume showing 8.65 ms latency, reviewer cfo-risk-officer, APPROVE_CORRECTION, and paused_pod 8691d8d8 to resumed_pod beb2916e](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/02b-a5-mlflow-hitl-interrupt.png?v=2)

_Figure 7: Live MLflow 3.14 resume trace on Pod #2 — `cfo-risk-officer` approval resuming in 8.65 ms (31.5 ms HTTP resume wall-clock, zero LLM replay)._

### Operational Drill #2 — Explicitly Labeled SRE Chaos Attribution (pg_sleep 1.85 s)

In production, slow responses trigger finger-pointing between GPU platform teams and database owners. To validate span-level attribution honestly, Drill #2 sent an explicitly labeled `X-Chaos-Pg-Sleep-Sec: 1.85` HTTP header — never exposed as an LLM tool parameter, and a header production builds gate behind a non-prod feature flag or strip entirely — that executed `SELECT pg_sleep(1.85)` inside `mcp:lookup_filing_page`.

Figure 8 shows 1 root span and 7 nested child spans (8 total, 7.04 s) in MLflow 3.14's Details & Timeline view: `mcp:lookup_filing_page:chaos_pg_sleep` cleanly isolates `_chaos_pg_sleep_sec: 1.85` (1,853.86 ms server SQL / 1,859.2 ms client, 26.4%) from vLLM GPU inference (5,160.6 ms, 73.3%) and LangGraph orchestration (20.2 ms, 0.3%) — proving in one click whether a spike came from PostgreSQL or the GPU.

![MLflow 3.14 Details and Timeline span breakdown for Drill 2 chaos trace isolating 1859.2 ms pg_sleep 1.85 SQL delay from 5160.6 ms GPU inference across 7 nested child spans and 8 total](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/02-a5-mlflow-trace-waterfall.png?v=3)

_Figure 8: Live MLflow 3.14 Drill #2 chaos trace (8 spans, 7.04 s) — isolating the labeled 1.85 s `pg_sleep` SQL span (1,859.2 ms) from vLLM inference._

> **Key Takeaway:** Pairing an isolated `interrupt()` leaf node with PostgresSaver turns human approvals into crash-safe transactions, while MLflow 3.14 spans separate GPU latency from downstream database stalls in seconds.

Before trusting those live traces in production, we verified the zero-trust perimeter isolating MCP, PostgreSQL, and MLflow — and captured four concrete bare-metal Kubernetes plumbing traps along the way.

---

## 5. Zero-Trust Perimeter Hygiene & Four Bare-Metal Battle Scars

Every security control claimed in Section 2 was verified live on `sr-a5-mlflow-agents` before running the evaluation suite. Figure 9 checks four perimeter invariants in one shot: surgical RBAC (`agentops-sa` `get secrets` returns `no`), default-deny `NetworkPolicy` isolation (both agent and MCP pods blocked on `1.1.1.1`; `mcp-enterprise-tools` additionally blocked from touching vLLM and MLflow), `restricted-v2` Security Context Constraint (SCC) across all three namespace pods (agent, MCP, and vLLM), and steady RTX A1000 VRAM at 7,473 / 8,188 MiB (55°C, 0 MiB added VRAM).

![Dark terminal proof showing agentops-sa get secrets denied, dual-pod NetworkPolicy matrix blocking public internet and MCP lateral access, restricted-v2 SCC, and 7473 of 8188 MiB GPU telemetry](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/05-a5-cluster-hygiene-gpu.png?v=2)

_Figure 9: Live zero-trust and GPU verification — surgical RBAC (`no`), default-deny NetworkPolicy isolation, `restricted-v2` SCC, and 7,473 / 8,188 MiB VRAM (0 MiB added)._

Building this cleanly on bare-metal OpenShift surfaced four concrete plumbing lessons worth carrying straight into production runbooks.

### Live Battle Scar #1: Kubelet Double-Dollar Collapse Breaks PostgreSQL DO Blocks

* **Symptom:** Our database bootstrap Job (`04a-agentops-db-init.yaml`) exited in under one second with `ERROR: syntax error at or near "$"` on `LINE 1: DO $`, even though the manifest passed YAML validation and ran fine over `psql`.
* **Cause:** Kubernetes `containers[].command` and `args` treat `$$` as an escape sequence for `$(ENV_VAR)` interpolation, silently collapsing `DO $$ ... END $$;` into invalid `DO $ ... END $;` before `/bin/bash` starts. Worse, `restartPolicy: OnFailure` with `backoffLimit: 3` auto-deleted the failed pod on backoff exhaustion, erasing stderr logs.
* **Fix / Production Alternative:** Switch to PostgreSQL named dollar-quoting (`DO $body$ ... END $body$;`) or mount SQL via a ConfigMap (kubelet never interpolates ConfigMaps), and set `restartPolicy: Never`, `backoffLimit: 0`, and `imagePullPolicy: IfNotPresent` on one-shot init Jobs so logs stay inspectable.

### Live Battle Scar #2: Small-Model Tool Contracts Need Explicit Echo & Boundary Rules

* **Symptom:** As shown in Section 3's Run #1 (4/8 → 8/8 jump), vLLM `json_schema` guaranteed 100% valid JSON syntax yet still allowed overlapping tool descriptions to misroute unit checks, substitute ticker formats, and omit Article 157 during synthesis.
* **Cause:** Constrained decoding (XGrammar) enforces valid JSON tokens, not semantic tool judgment or verbatim field preservation inside a 3B synthesizer.
* **Fix / Production Alternative:** Pair every tool schema with mutually exclusive "when to call / when not to call" boundaries, three generic format examples (unrelated tickers 1101/MSFT, year 2029), and explicit JSON-field echo rules (`include exact article number and unit verbatim`). In multi-node production, route complex multi-tool plans to a 70B/120B tier via MaaS for deeper semantic headroom.

### Live Battle Scar #3: Additive NetworkPolicy Unions & ClusterRole Edit Over-Privilege

* **Symptom:** Early lab designs applied a namespace-wide egress policy alongside an MCP-specific policy and bound `ClusterRole/edit` to the agent ServiceAccount for MLflow writes.
* **Cause:** Kubernetes evaluates matching `NetworkPolicy` rules additively (union), meaning a broad namespace rule quietly re-opened vLLM and MLflow egress for the MCP pod. Meanwhile, `ClusterRole/edit` grants secret-read access across the entire namespace — violating least privilege if an agent pod is compromised.
* **Fix / Production Alternative:** Replace broad rules with `default-deny-egress` plus strictly scoped per-workload policies (`mcp-server-boundary`, `agentops-app-egress`, `vllm-predictor-egress`, and `postgres-allow-agentops`), set `automountServiceAccountToken: false` on MCP, and bind a surgical custom Role granting only `mlflow.kubeflow.org` verbs (`oc auth can-i get secrets` → `no`).

### Live Battle Scar #4: Cold-Boot Traps — Pre-Baked Air-Gap Images & RHOAIENG-66068 Ordering

* **Symptom:** Installing `langgraph-checkpoint-postgres` and `psycopg[binary,pool]` via an `initContainer` `pip install` fails under permanent default-deny egress or cold VM restarts. Separately, deploying EvalHub before `deploy/mlflow` reaches Running breaks EvalHub's MLflow workspace registration (Red Hat Jira `RHOAIENG-66068`).
* **Cause:** Runtime `pip` downloads couple pod startup to public PyPI, while EvalHub queries MLflow's `/mlflow` service TLS endpoint during initial workspace boot.
* **Fix / Production Alternative:** Pre-bake all Python dependencies once inside a dedicated build plane (`sr-a5-builds/agentops-worker:latest`; pin by `@sha256` digest in production) granting `system:image-puller` to `agentops-sa` and `mcp-sa`, and gate `03-evalhub.yaml` strictly behind `deploy/mlflow` Ready.

> **Key Takeaway:** Most bare-metal AgentOps failures live in Kubernetes plumbing — kubelet `$$` escaping, additive `NetworkPolicy` unions, overly broad RBAC, and loose 3B tool contracts — not inside LangGraph itself.

With every single-node plumbing scar resolved, the final step is zooming out to show how all eight episodes lock together on a multi-node production cluster.

---

## 6. Solutions Architect Capstone: Assembling Posts #01–#08 for Multi-Node Production

Because our single 8 vCPU / 8 GB GPU lab node already runs near 94% CPU requests hosting vLLM, PostgreSQL 16, MLflow 3.14, EvalHub, MCP, and LangGraph, we deliberately did **not** co-host standalone NeMo Guardrails (Post #07) or the MaaS Gateway (Post #02) on the same VM.

In enterprise multi-node OpenShift AI clusters, all eight episodes snap together into one unified sovereign AI control plane. Figure 10 maps that **target multi-node production reference architecture** — explicitly separating it from our single-node lab testbed above — showing how traffic enters via OpenShift Gateway into stateless LangGraph pods that adaptively orchestrate three independent downstream planes per turn.

![Target multi-node RHOAI 3.5 production blueprint showing traffic entering via OpenShift Gateway into stateless LangGraph pods that adaptively orchestrate NeMo Guardrails Checks API, MaaS plus Multi-GPU RAG, and Read-Only MCP plus HA PostgreSQL 16 and GA MLflow 3.14](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/06-a5-multinode-enterprise-reference.png?v=3)

_Figure 10: Target multi-node RHOAI 3.5 production blueprint assembling Posts #01–#08 (target enterprise design — not co-hosted on Lab A5's single 8 GB node)._

### Key Integration Seams When Scaling From SNO to Enterprise Clusters

Four architectural boundaries determine whether this full stack holds up under a regulated banking or healthcare audit:

1. **NeMo Decoupled Checks + Caller-Owned MaaS Quotas (Posts #02 & #07):** Per Red Hat's RHOAI 3.5 guardrails guidance, multi-tenant agentic workloads call `NemoGuardrails` via `/v1/guardrail/checks` (fronted by `kube-rbac-proxy`) before calling the MaaS Gateway with the **caller's own Bearer token** — preserving per-team Free/Gold quotas, 4-second zero-downtime model hot-swaps (Post #02), and anti-bypass isolation while blocking PDPA Art. 6 data before spending a token. In this lab, `04-sr-a5-project-and-llama32.yaml` keeps an unauthenticated vLLM Route only for ad-hoc smoke tests (our evaluation suite calls the ClusterIP Service over `oc port-forward`); production deletes that direct Route and enforces an Ingress `NetworkPolicy` so all callers traverse MaaS.
2. **Data-Plane Scaling vs. Control-Plane Invariance (Posts #01, #03, & #08):** Moving from 1× 8 GB RTX A1000 (Llama-3.2-3B) to 8× H100/H200 clusters (Llama-3.3-70B / Nemotron-120B + Milvus distributed clusters) swaps GPU capacity and model reasoning headroom — while our stateless LangGraph contract, `PostgresSaver` checkpoint schema, split `mcp_ro`/`agentops_rw` roles, per-workload `NetworkPolicy`, and GA MLflow 3.14 span instrumentation carry forward **unchanged**.
3. **High-Availability State, WORM Audit Ownership, & Pre-Checkpoint PII Scrubbing:** Replace this lab's single-replica PostgreSQL 16 pod and MLflow's single-node SQLite PVC (`mlflow.db`) with a multi-AZ PostgreSQL operator (Crunchy Postgres or CloudNativePG) plus S3 object storage (OpenShift Data Foundation). Keep `hitl_audit_log` owned by a dedicated Write-Once-Read-Many (WORM) DBA role granting `INSERT`-only rights to `agentops_rw`. Finally, scrub PDPA Art. 6 payloads before both tracing and checkpointing: `07-agentops-langgraph-app.yaml` already strips raw text before `safe_span()` so sensitive payloads never enter `mlflow.db`, and production also runs Rail #1 ahead of `GRAPH.invoke()` so unscrubbed prompts never enter `PostgresSaver`'s initial checkpoint.
4. **RHOAI 3.5 Support-Tier Discipline:** Every Red Hat platform component running live in this build — MLflow 3.14 Operator & Span Tracing, EvalHub v1, KServe + vLLM, `restricted-v2`, and `NetworkPolicy` — is **100% GA** in RHOAI 3.5.6; Red Hat's managed MCP Gateway (Technology Preview) and OpenShell agent sandbox (Developer Preview) layer cleanly onto the exact same JSON-RPC 2.0 MCP boundary once they graduate to GA.

> **Production Guardrails Beyond This Benchmark**
> - **Statistically Powered Release Gates:** Our 8-case suite and n = 1 timing captures prove functional wiring and crash durability — production promotion gates belong on large held-out golden datasets inside EvalHub v1 covering unseen filings, paraphrased PDPA inputs, and multi-article legal queries.
> - **Fail-Open vs. Fail-Closed Audit Policy:** This build wraps MLflow spans in fail-open `safe_span()` so a telemetry outage never blocks live users; regulated trading or clinical environments requiring mandatory trace capture typically configure high-risk endpoints as fail-closed with dead-letter queuing.
> - **Production MCP Auth & Transport:** Replace the lab's static cluster-internal approver Secret and Python `ThreadingHTTPServer` with OIDC-validated reviewer identities (Keycloak / IAM Identity Center), mTLS service-to-service auth, and async FastMCP workers backed by live ERP/judicial APIs.
> - **Credential Rotation & Secret Management:** Externalize `agentops_rw`, `mcp_ro`, and approver credentials into External Secrets Operator backed by Vault or cloud KMS rather than static lab Secrets.

---

## 7. Whiteboard Mental Model & Track A Wrap-Up

The mental model we put on the whiteboard whenever a team moves AI agents onto self-hosted Kubernetes is **The 3-Boundary Sovereign Agent Rule**:

1. **Disposable Compute:** Keep both the LangGraph orchestrator and read-only MCP tool pods completely stateless (`zero in-RAM checkpoints`, `zero SA tokens on MCP`) so any pod can die mid-turn without losing approvals or leaking credentials.
2. **Durable State & Forensic Proof:** Externalize workflow checkpoints (`agentops_state`) and read-only business records (`agentops_data`) into split PostgreSQL roles, paired with fail-open GA MLflow 3.14 spans so every slow or paused turn leaves an auditable timeline.
3. **Deterministic Rails Around the LLM:** Constrain tool syntax with `json_schema`, enforce sharp non-overlapping tool boundaries, and guard every hop with active runtime rails so a small local model never carries safety or state alone.

Across eight bare-metal episodes on a single $3,000 workstation with an 8 GB GPU, we took Red Hat OpenShift AI 3.5.6 from first vLLM token ([Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)) through hybrid MaaS token governance, Taiwan TMMLU+ concurrency gates, 293-page financial-filing Traditional Chinese RAG, PDPA Art. 6 guardrails, and finally crash-safe, span-traced sovereign AgentOps — proving the exact platform discipline that scales cleanly onto multi-GPU enterprise clusters.

When your team moved AI agents from managed cloud services or notebook demos onto self-hosted Kubernetes, which underlying plumbing seam surprised you first — losing paused approvals on pod restarts, small-model tool misrouting, or `NetworkPolicy` lateral-access leaks? Drop your war stories in the comments.

**Series Navigation:** **[<- Previous: Post #07 — Sovereign NeMo Guardrails & Taiwan PDPA](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)** · *Part 08 (Track A Finale — You are here)* · **[Explore Next Track: AWS ROSA HCP in Production ->](https://dev.to/michlin0825/designing-your-rosa-hcp-baseline-on-aws-2-worker-floor-12m-59s-build-and-2-layer-tco-5772)**

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Sovereign AgentOps on OpenShift AI 3.5: MLflow 3.14 Tracing, PostgresSaver HITL, & Read-Only MCP](https://michlin0825.github.io/showroom-to-bare-metal/track-a/08-agentops-mlflow-tracing-mcp/)
- **Reproducible Code & Manifests:** All zero-production-secret (throwaway lab credentials only) Lab A5 manifests (`00`–`07`, including `04a` PostgreSQL 16 bootstrap, `04b` worker image build, and `05a` internal registry enablement) plus our pure-HTTP verification suite (`08-run-agentops-suite.py`) live in **[`manifests/lab-a5/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a5)**.
