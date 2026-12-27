---
title: "Debugging Silent HTTP 200 Failures in Enterprise AI Agents: MLflow 3.14 Tracing, LangGraph, & MCP on OpenShift AI 3.5"
published: true
description: "How we eliminated silent HTTP 200 failures in multi-step enterprise AI agents on Red Hat OpenShift AI 3.5.6 using MLflow 3.14 Span Tracing (GA), LangGraph HITL checkpoints, and bounded JSON-RPC 2.0 MCP tools on an 8 GB GPU lab testbed — cutting silent failures from 6/7 to 0/7, proving 64.8% GPU vs. 35.0% MCP latency attribution, and lowering median latency by 24.7% with 0 MiB extra VRAM."
tags: openshift, ai, devops, kubernetes
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/08-cover.png
---

Every infrastructure chart glows green and every gateway response returns HTTP 200 OK. Yet Tuesday morning arrives, and an executive discovers a multi-step AI agent quietly failed six out of seven financial and legal queries — passing the wrong company ticker to a tool, dropping a thousandfold currency unit, or guessing a court ruling from stale weights.

In this walkthrough, we eliminated those silent HTTP 200 failures on **Red Hat OpenShift AI (RHOAI) 3.5.6** using **GA MLflow 3.14 Span Tracing**, **LangGraph** human-in-the-loop (HITL) checkpoints, and a bounded **Model Context Protocol (MCP)** tool server with **0 MiB extra GPU VRAM**. Across seven live enterprise scenarios, accuracy jumped from **14.3% to 100.0%**, span tracing isolated a hidden 1,857.2 ms tool stall beside inference latency, and median response time fell **24.7%**.

*(Part 08 — closing the eight-part bare-metal OpenShift AI 3.5 arc of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series, written to stand completely on its own.)*

---

## 1. The Tuesday-Morning Blind Spot: Green Dashboards, Wrong Answers

Traditional infrastructure monitoring was built for deterministic web services. If a pod is `Running`, the gateway returns HTTP 200, and p95 latency stays under budget, the on-call dashboard assumes the business transaction succeeded.

Multi-step AI agents break that contract. An agent finishes in two seconds with a clean HTTP 200 while silently passing a mismatched ticker string like `"TSMC"` to a filing tool that expects a four-digit Taiwan stock code (such as `"2882"` for Cathay Financial), receiving a not-found payload, and politely telling the analyst no filing exists.

Or a calculator tool returns the exact verified figure — **58.66%** — only for the LLM to ignore that payload and recalculate the division freehand in its own weights.

Even after deploying a solid single-turn RAG pipeline and stateless input/output guardrails, **four stubborn enterprise gaps** remain open because static retrieval and passive filters cannot close them alone:

- **Cross-Page Financial Table Lookup:** Cathay Financial Holding (2882) lists its Vietnam subsidiary index on page 58 of the annual report, while the actual revenue and cost table starts on page 59. Standard 10%–20% chunk overlap works on flat prose, yet blindly overlapping across financial page breaks smears headers, breaks exact page citations, and bloats a tight context budget — keeping tables page-clean and letting an agent take one bounded second hop solves it cleanly.
- **Exact Financial Arithmetic:** Given TSMC's 2025 standalone revenue (3,784,388,760 NT$ thousands) and cost (1,564,313,067 NT$ thousands), our Llama-3.2-3B model estimated gross margin at 58.73% in mental math — a +7 basis-point (bps) drift from the exact **58.66%**. Arithmetic belongs in deterministic Python, not next-token prediction.
- **Authoritative Statutory Precedent:** On Taiwan's Traditional Chinese (zh-TW) professional exam benchmark (TMMLU+), answering whether an administrative regulation published only online — without appearing in the official gazette or newspapers — takes legal effect requires Taiwan's Administrative Procedure Act Article 157 and Supreme Administrative Court Resolution 104-04-01. Because external court rulings evolve — and licensing or governance rules often prohibit mirroring external registries wholesale into a static vector store — an on-demand MCP lookup fetches the authoritative ruling only when a legal query requires it.
- **Interactive Human Sign-Off:** Drafting TSMC's 2025 revenue as NT$3,784,388,760 instead of NT$3,784,388,760 **thousand** (dropping 仟元) understates revenue by **1,000×**. Rather than silently printing a warning banner, regulated banking workflows need execution to **pause durably** until a human reviewer approves the correction.

> **Testbed & Context at a Glance**
> - **Hardware Discipline:** Every live trace and scorecard below ran on our budget-constrained ~$3,000 Minisforum MS-01 bare-metal **Single-Node OpenShift (SNO)** host (Free ESXi 8 thin-cloned VM capped at 8 vCPU / 7,500m allocatable, 52 GB RAM, 1× 8 GB NVIDIA RTX A1000 / 50 W cap, OpenShift 4.20.43 `platform: none` bare-metal user-provisioned install, RHOAI 3.5.6) — intentionally sized to prove the exact orchestration and zero-VRAM-overhead AgentOps discipline that carries onto multi-GPU enterprise clusters.
> - **Standalone Continuity:** Optional earlier episodes built our zh-TW hybrid RAG stack ([Posts #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)–[#06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)) and zero-egress NVIDIA NeMo Guardrails perimeter ([Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)). Here we focus exclusively on closing all four remaining gaps in namespace `sr-a5-mlflow-agents` with **0 MiB extra GPU VRAM**.

Closing all four meant introducing real agentic orchestration — and building the forensic observability layer required to trust it in production.

---

## 2. Concept First: State Machines, Bounded Tools, Tracing, and Two Kinds of Memory

Before touching YAML or Python, it helps to separate the four moving parts of an enterprise agent so none of them blur together:

![Why Green HTTP 200 Fails: 4 Silent Enterprise Gaps Mapped to 4 Separate Agentic Building Blocks](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/00a-a5-four-gaps-vs-pillars.png)

_Figure 1: Mapping the four silent HTTP 200 enterprise gaps from Section 1 onto four separate CPU-resident AgentOps building blocks (0 MiB extra GPU VRAM)._

### Why a State Machine (LangGraph) Instead of a Batch Pipeline?

Batch document-ingestion pipelines such as **Kubeflow Pipelines (KFP v2)** operate as a **DAG** — data flows strictly forward from PDF extraction to vector indexing, with no loops and no mid-request pauses.

An interactive AI agent behaves more like air-traffic control than a batch conveyor belt. It needs to route a query, call an enterprise tool, inspect whether the result landed on the right page, retry **at most once** if a page offset appears, and freeze mid-flight if a compliance rule triggers human review.

**LangGraph** models that workflow as an explicit, inspectable state machine: typed state enters named nodes, conditional edges bound every loop (`max_hops = 2`), and built-in checkpoints allow a real `interrupt()` pause that resumes cleanly after human approval. A state machine gives the agent discipline over control flow, while still needing a safe way to reach live enterprise records.

### Why a Strictly Bounded MCP Tool Server?

Giving an LLM direct database credentials or unrestricted shell access turns a prompt injection into an incident. **MCP** isolates enterprise capabilities behind a dedicated, read-only JSON-RPC 2.0 microservice.

In our Lab A5 namespace (`sr-a5-mlflow-agents`), `mcp-enterprise-tools` bundles all **four self-coded read-only tools** (`lookup_filing_page`, `calc_financial_ratio`, `lookup_taiwan_statute`, and `verify_unit_and_hitl`) inside one lean Red Hat **Universal Base Image 9 (UBI9)** Python 3.12 container (25m CPU, 0 MiB GPU).

Isolating tools in a separate MCP microservice — rather than importing Python functions straight into the agent process — lets platform teams enforce independent RBAC, container security policies, and network boundaries per tool while letting multiple agents share one audited JSON-RPC 2.0 contract. We implemented the stateless MCP 2025-03-26 wire protocol (`initialize`, `tools/list`, and `tools/call` over `POST /mcp`) directly on Python's built-in `ThreadingHTTPServer` so the pod boots air-gap-safe with zero third-party `pip` dependencies.

Because Lab A5 enforces zero public internet egress, the lookup tools read curated local JSON records of our audited filings and court resolutions while the calculator and unit-guard tools run real Python `Decimal` logic.

In production, teams swap `ThreadingHTTPServer` for an async ASGI stack such as **FastMCP** *(Starlette/FastAPI + Uvicorn)* behind Red Hat's **MCP Gateway**, backing the exact same JSON-RPC 2.0 contract with live internal ERP databases, document stores, or an approved Judicial Yuan legal API without changing a single line of agent code.

To lock down the blast radius, the pod runs under OpenShift's strict `restricted-v2` **SCC** *(Security Context Constraints)*, while Kubernetes `NetworkPolicy` rules (`mcp-server-boundary` and `agentops-zero-public-egress`) restrict ingress strictly to `agentops-langgraph` and block all public internet egress at the kernel level. Because Kubernetes `NetworkPolicy` objects are additive across matching selectors, multi-policy production namespaces also exclude the MCP pod from broader namespace egress rules via `podSelector.matchExpressions` (`NotIn`) so its `egress: []` rule stays strictly empty.

### Separating Two Very Different Kinds of Agent Memory

Once an agent loops across tools and pauses for human review, compliance teams immediately ask what it remembers — and where that data lives. In production, we found it essential to separate two very different layers:

1. **Short-Term Working State (Checkpointer):** Tracks what happened inside a single multi-turn request or paused approval workflow (`hops`, tool payloads, pending HITL state). On our SNO lab, **LangGraph `MemorySaver`** keeps this in pod memory; in multi-node production, swapping one line to **`PostgresSaver`** persists checkpoints across pod restarts and replicas.
2. **Long-Term Institutional Memory (Governed Vector Store):** Holds verified enterprise facts — filings, statutes, and medical policies. Rather than blindly saving raw chat transcripts into a database, institutional memory belongs in a version-governed vector database such as **Milvus 2.5** (built in [Post #05](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)) where superseded clauses are explicitly flagged (`status="superseded"`) instead of silently lingering forever.

### Why Span Tracing (MLflow 3.14) Instead of Flat Logs?

Even with bounded tools and disciplined memory, multi-step agents still fail silently unless we inspect every hop inside one request. **MLflow 3.14 Span Tracing** replaces flat pod `stdout` logs with a structured parent-child timeline (`AGENT` → `LLM` / `TOOL` / `TASK`), recording exact inputs, outputs, and millisecond durations at every step so we pinpoint *which* component drifted or stalled.

### What Is GA vs. Preview in RHOAI 3.5.6?

Per the official [Red Hat OpenShift AI 3.5 Release Notes](https://docs.redhat.com/en/documentation/red_hat_openshift_ai_self-managed/3.5/html/3.5_release_notes/index), we kept every support tier explicit before wiring the cluster:

- **100% GA Red Hat Primitives (Running Live in Lab A5):** MLflow 3.14 Operator & Span Tracing (`mlflow.opendatahub.io/v1`), EvalHub v1 (`trustyai.opendatahub.io/v1`) backed by Red Hat PostgreSQL 16 (supporting built-in evaluation providers such as LM-Eval, RAGAS, and Garak), KServe + vLLM model serving, OpenShift `restricted-v2` SCC, bound `ServiceAccount` RBAC via `SelfSubjectAccessReview`, and kernel-enforced `NetworkPolicy` isolation.
- **Preview Features in RHOAI 3.5 (Deliberately Not Deployed Live):** Red Hat's managed MCP Gateway *(centralized tool-level NeMo Guardrails)* is Technology Preview and OpenShell sandboxing is Developer Preview, so we built our compliance perimeter strictly on GA primitives.
- **Focused Single-Node Scope & Clean Production Seam:** Because this single 8 vCPU node sits at 92.7% CPU running MLflow + EvalHub + PostgreSQL + vLLM + MCP, we did not stack standalone `NemoGuardrails` (already benchmarked in [Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)) or Red Hat's **MaaS** *(Models-as-a-Service)* Gateway (from [Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)) onto the same VM. Instead, Lab A5 instruments all four guardrail checkpoints as traced LangGraph `SpanType.TASK` spans — actively executing pre-tool schema contracts, grounded numeric post-checks, and real HITL `interrupt()` pause/resume inside the agent, while holding Checkpoints #1 — input PII and **Taiwan Personal Data Protection Act (PDPA)** checks — and #3 (post-tool indirect injection) as traced telemetry slots where NeMo Guardrails and MCP Gateway attach via a one-line `VLLM_BASE_URL` / `MCP_URL` swap in multi-node production.

---

## 3. The 10-Step End-to-End RHOAI 3.5 Agentic Flow (And All 4 Guardrail Checkpoints)

One of the most frequent architecture questions we hear from platform teams is surprisingly subtle: **When combining an AI agent, NVIDIA NeMo Guardrails, Red Hat's MaaS Gateway, and MCP tools, what exact order does traffic travel in — and when do guardrails inspect tool calls?**

Placing NeMo Guardrails *behind* MaaS is a common first instinct, and it creates two avoidable problems: blocked prompts still burn tenant token quotas at the MaaS gateway, and raw sensitive PII traverses shared gateway infrastructure — or external cloud burst APIs — before getting scrubbed.

In the end-to-end production flow, **NeMo Guardrails sits directly in front of MaaS** on the agent's outbound inference path, while tool traffic is inspected **both before and after MCP execution**. This aligns directly with Red Hat's OpenShift AI 3.5 [Ensuring AI safety with guardrails](https://docs.redhat.com/en/documentation/red_hat_openshift_ai_self-managed/3.5/html/ensuring_ai_safety_with_guardrails/index) guide, which pairs the `NemoGuardrails` proxy pattern for model endpoints with MCP Gateway tool-call enforcement (`mcpGateway` / `MCPGatewayExtension`):

![10-Step End-to-End RHOAI 3.5 Agentic Flow and 4 Guardrail Checkpoints](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/00-a5-agentops-architecture.png?v=2)

_Figure 2: The complete 10-step RHOAI 3.5 enterprise agentic wiring showing NeMo Guardrails ahead of MaaS, pre- and post-MCP tool checkpoints, bounded reflection, HITL pause/resume, and GA MLflow 3.14 + EvalHub v1 telemetry._

Walking through the exact 10-step sequence from left to right removes all ambiguity:

1. **User Request Enters the Agent:** An analyst submits a zh-TW financial or regulatory query to the LangGraph orchestrator (`agentops-langgraph`), which opens a root MLflow trace span (`SpanType.AGENT`).
2. **Guardrail Checkpoint #1 — Prompt Input Rail:** Before touching any LLM or spending a single MaaS token, input rails screen for Taiwan PDPA Article 6 special-category data, National IDs, and jailbreak patterns.
3. **LLM Routing & Planning Call:** The agent calls the model — Agent → NeMo Guardrails → MaaS Gateway → vLLM or **NVIDIA Inference Microservices (NIM)** in full production, or direct cluster-internal vLLM in our focused single-node lab — to plan tool execution, recording a `SpanType.LLM` span (`llm_router_plan`).
4. **Guardrail Checkpoint #2 — Tool-Call Request Rail:** Declaring an MCP `inputSchema` (much like an OpenAPI spec) only describes parameter types to the LLM — `"TSMC"` and `"2882"` are both valid strings, so a model can still emit the wrong identifier. Before `tools/call` fires, pre-tool rails enforce deeper runtime rules — read-only tool allowlists, canonical domain values (`"2330"` or `"2882"`), argument injection/PII checks, and hop caps (enforced via pre-tool schema contracts in our Lab A5 agent node, or centrally at Red Hat's MCP Gateway in production).
5. **Bounded MCP JSON-RPC 2.0 Execution:** The agent sends a `tools/call` request over internal HTTP to `mcp-enterprise-tools:8080/mcp` (ingress restricted strictly to `agentops-langgraph` by `NetworkPolicy` `mcp-server-boundary`), recording a `SpanType.TOOL` span (`mcp:<tool_name>`).
6. **Guardrail Checkpoint #3 — Tool-Call Response Rail:** Immediately *after* MCP returns — and **before** the payload re-enters the LLM prompt — post-tool rails scan for **indirect prompt injection** and scrub unexpected PII from downstream databases. Even an authenticated, read-only tool can return hostile or over-broad data, which is why inspecting both sides of the tool boundary matters.
7. **Guarded Reflection Loop (`max_hops = 2`):** If the tool reports a recoverable structural miss (such as Cathay page 58 pointing to page 59), LangGraph's conditional edge triggers one bounded retry — preventing unbounded token-burning loops.
8. **Tool-Grounded Final Answer:** The LLM composes the final zh-TW response strictly from the verified JSON tool payload (`llm_synthesize`), backed by a deterministic post-check that blocks numeric drift.
9. **Guardrail Checkpoint #4 — Output Liability & HITL Interrupt:** Output rails check financial units (仟元 vs. 元) and statutory disclaimers. High-risk findings trigger a real LangGraph `interrupt()` checkpoint, pausing the workflow until an authorized reviewer submits `Command(resume=...)`.
10. **Asynchronous Telemetry & Evaluation Loop:** All nested parent-child spans flush asynchronously over TLS to **MLflow 3.14** using OpenShift's bound `ServiceAccount` token (0 static passwords), feeding side-by-side regression comparisons and **EvalHub v1** promotion gates.

> **Key Takeaway:** Putting NeMo Guardrails **ahead of MaaS** protects both tenant token budgets and data sovereignty, while checking **both sides** of every MCP tool call closes the indirect prompt-injection vector that input-only firewalls miss.

---

## 4. Inside the Code: Two Compact Patterns (And Two Bare-Metal Gotchas)

Observability does not appear by magic just because MLflow 3.14 is installed in the cluster. Application code still wires its state transitions and emits structured spans — though as our live deployment showed, that takes far less boilerplate than most teams expect.

Here are the two core patterns from our AgentOps orchestration runner (`08-run-agentops-suite.py`, linked at the bottom of this article).

### Excerpt 1: Bounded LangGraph State Machine and Real HITL Interrupt

Rather than letting an agent loop indefinitely or print an unreviewed warning on a 1,000× unit drop, LangGraph makes the retry cap and human pause explicit parts of the graph topology (condensed from `build_agent_graph()` in `08-run-agentops-suite.py`):

```python
# Condensed from build_agent_graph() in 08-run-agentops-suite.py
def route_after_tool(state: AgentState) -> str:
    if state.get("needs_retry"):
        return "mcp_tool"
    return "synthesize"

# ... inside guardrail_hitl_node(state) — pauses durably until Command(resume=...) ...
human_decision = interrupt({
    "checkpoint": "G7-03_UNIT_SCALE_APPROVAL",
    "reason": last_out.get("reason"),
    "flagged_claim": state["query"],
    "suggested_correction": last_out.get("suggested_correction"),
})

# ... graph wiring inside build_agent_graph() ...
builder = StateGraph(AgentState)
builder.add_node("router", router_node)
builder.add_node("mcp_tool", mcp_tool_node)
builder.add_node("synthesize", synthesize_node)
builder.add_node("guardrail_hitl", guardrail_hitl_node)

builder.add_edge(START, "router")
builder.add_edge("router", "mcp_tool")
builder.add_conditional_edges(
    "mcp_tool",
    route_after_tool,
    {"mcp_tool": "mcp_tool", "synthesize": "synthesize"},
)
builder.add_edge("synthesize", "guardrail_hitl")
builder.add_edge("guardrail_hitl", END)
return builder.compile(checkpointer=MemorySaver())
```

### Excerpt 2: Zero-Password MLflow 3.14 Workspace Auth + MCP Tool Span

Inside OpenShift AI 3.5.6, MLflow enforces multi-tenant workspace isolation via Kubernetes **`SelfSubjectAccessReview`**. Our pod authenticates with its mounted `ServiceAccount` token and OpenShift's `service-ca.crt` — zero hardcoded passwords — and wraps every MCP JSON-RPC 2.0 call in a typed **`SpanType.TOOL`** span (verbatim from `08-run-agentops-suite.py`):

```python
# Verbatim from 08-run-agentops-suite.py
def init_mlflow() -> None:
    if SA_TOKEN_PATH.exists():
        os.environ["MLFLOW_TRACKING_TOKEN"] = SA_TOKEN_PATH.read_text(encoding="utf-8").strip()
    os.environ["MLFLOW_WORKSPACE"] = MLFLOW_WS
    mlflow.set_tracking_uri(MLFLOW_URI)
    if hasattr(mlflow, "set_workspace"):
        mlflow.set_workspace(MLFLOW_WS)
    mlflow.set_experiment(EXPERIMENT_NAME)

def call_mcp_traced(tool_name: str, arguments: Dict[str, Any], simulate_delay_ms: int = 0) -> Dict[str, Any]:
    with mlflow.start_span(name=f"mcp:{tool_name}", span_type=SpanType.TOOL) as span:
        span.set_inputs({"tool": tool_name, "arguments": arguments, "simulate_delay_ms": simulate_delay_ms})
        t0 = time.perf_counter()
        hdrs = {"X-Simulate-Delay-Ms": str(simulate_delay_ms)} if simulate_delay_ms > 0 else None
        raw = http_json(
            MCP_URL,
            {
                "jsonrpc": "2.0",
                "id": int(time.time() * 1000) % 100000,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": arguments},
            },
            headers=hdrs,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        text_payload = raw.get("result", {}).get("content", [{}])[0].get("text", "{}")
        parsed = json.loads(text_payload)
        parsed["_client_elapsed_ms"] = elapsed_ms
        span.set_attributes({
            "mcp.protocol": "jsonrpc-2.0",
            "mcp.tool_name": tool_name,
            "mcp.elapsed_ms": elapsed_ms,
            "mcp.found": bool(parsed.get("found", True)),
        })
        span.set_outputs(parsed)
        return parsed
```

### Two Bare-Metal Standup Lessons We Caught Early

Deploying this stack declaratively on our 8 vCPU bare-metal SNO surfaced two practical details worth flagging upfront:

1. **Strict MLflow-Before-EvalHub Apply Ordering (Red Hat Jira RHOAIENG-66068):** In RHOAI 3.5.6, **MLflow** (`02-postgres-mlflow-gpu-profile.yaml`) has to reach `Running` *before* applying **EvalHub** (`03-evalhub.yaml`) so EvalHub detects MLflow's multi-tenant workspace mode cleanly. In addition, `MLFLOW_TRACKING_URI` retains its static `/mlflow` suffix (`https://mlflow.redhat-ods-applications.svc.cluster.local:8443/mlflow`).
2. **Baking an Immutable Worker Image for Cold-Reboot Zero-Egress (And Catching `pkg.__version__` at Build Time):** Because `sr-a5-mlflow-agents` enforces strict zero public egress at the kernel level, pulling Python wheels at pod startup (`initContainer` into `emptyDir`) breaks the moment a node cold-reboots. Instead, we bake LangGraph 1.0.10, `mlflow-skinny`, and `requests` once inside a dedicated build namespace (`sr-a5-builds` with `system:image-puller`) into OpenShift's integrated registry (`05a-agentops-worker-build.yaml`) — following the exact OCI immutability standard we used for ModelCar weights and our earlier RAG worker image — so `agentops-langgraph` cold-boots 100% offline without ever toggling `agentops-zero-public-egress`. During that build, a smoke check calling `langgraph.__version__` threw `AttributeError` on LangGraph 1.0.10; switching to Python's standard `importlib.metadata.version("langgraph")` resolved it cleanly.

With both pods `Running` cleanly under `restricted-v2` and spans streaming into MLflow, we were ready to put the agent under live forensic load.

---

## 5. Validating All 7 Business Scenarios Under an 8 GB VRAM Ceiling: Scoreboard First, Traces Second, Blueprint Third

To test whether MLflow 3.14 tracing and LangGraph hardening hold up against real financial and regulatory workflows — rather than happy-path demos — we built a **7-scenario evaluation suite (A5-01 through A5-07)** anchored on concrete enterprise queries. It pairs the **4 business gaps from Section 1** (A5-01 through A5-04: Cathay Vietnam cross-page table lookup, TSMC gross margin math, Taiwan online-regulation precedent, and TSMC 1,000× unit-drop human sign-off) with **3 operational failure traps** on those same filings (A5-05 through A5-07: wrong ticker argument on Cathay, a hidden 1,850 ms ERP/tool stall on Cathay p.59, and an LLM overriding TSMC's verified 58.66%).

Enterprise production clusters invest in larger GPUs and frontier models for throughput and complex reasoning, yet hardware scale alone cannot close missing PDF pages, exact division drift, or mandatory human sign-offs. To isolate the reliability impact of bounded orchestration and guardrails, we ran a controlled **A/B experiment** on our 8 GB RTX A1000 testbed holding model weights (Llama-3.2-3B-Instruct, `temperature=0.0`), `mcp-enterprise-tools`, and all 7 prompts completely constant while logging both runs side-by-side in MLflow 3.14. Larger models lower the frequency of some routing slips, yet even frontier LLMs still drift on financial division, cannot see across missing PDF pages, remain exposed to indirect prompt injection, and cannot pause for regulatory sign-off — so testing on a 3B lab baseline forces every architectural control to prove itself without hiding behind parameter count.

Every probe runs live vLLM planning and synthesis calls on the RTX A1000 plus real JSON-RPC 2.0 MCP calls. To guarantee 100% deterministic reproduction of all six silent failures across MLflow diffs, the test runner uses controlled v1 vs. v2 dispatch and fault-injection contracts (wrong ticker, 1,850 ms stall, freehand math prompt), while Checkpoints #1 and #3 log the exact traced slots where production NeMo Guardrails and MCP Gateway attach.

Here is everything that changed under the hood between **`v1-buggy-agent`** *(baseline)* and **`v2-hardened-agent`** *(hardened)* inside `08-run-agentops-suite.py`:

| Control Layer | `v1-buggy-agent` (Ungoverned Baseline) | `v2-hardened-agent` (Hardened Release) |
| :--- | :--- | :--- |
| **Tool Routing & Pre-Tool Schema (Checkpoint #2)** | Skips tools on A5-03 & A5-04 (`NONE`), and forwards unvalidated ticker `"TSMC"` on A5-05 | Dispatches statutory & unit-check tools and enforces canonical 4-digit stock code `"2882"` before `tools/call` |
| **Multi-Hop Reflection (`max_hops = 2`)** | Single-hop cutoff — stops on Cathay p.58 even when MCP returns `suggested_next_page: 59` | Conditional LangGraph edge retries once (p.58 → p.59) while capping loops at `max_hops = 2` |
| **Tool-Grounded Final Answer & Post-Check** | Drops the verified tool payload on A5-02 & A5-07, letting 3B recalculate freehand | Binds the final prompt verbatim to the MCP JSON payload + deterministic numeric/citation verifier (0.00 bps drift) |
| **Output Liability & HITL (Checkpoint #4)** | Does not pause — silently passes through the 1,000× unit-drop draft (元 instead of 仟元) | Triggers real LangGraph `interrupt()` on `hitl_required: true`, freezing execution until `Command(resume=...)` |

### The 7-Scenario Before-and-After Scoreboard (14.3% → 100.0%)

Every single one of the **14 live executions** (7 scenarios × 2 agent versions) returned **HTTP 200**. Comparing both **Evaluation runs** side-by-side inside MLflow 3.14 exposes the gap immediately: on `v1-buggy-agent`, **six of the seven scenarios silently failed** (1 / 7 = 14.3% pass) while the one passing case (A5-06) hid a 1,850 ms tool stall — whereas `v2-hardened-agent` passed **7 / 7 (100.0%)** with **0 silent failures**:

![Live RHOAI 3.5.6 MLflow 3.14 Evaluation Runs Comparison: v2-hardened-agent vs v1-buggy-agent](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/03-a5-mlflow-eval-diff.png)

_Figure 3: Live RHOAI 3.5.6 MLflow 3.14 Evaluation runs comparing `v2-hardened-agent` (100% pass, 0 silent failures) against `v1-buggy-agent` (14.3% pass, 6 silent failures). Note: this UI capture shows a prior run (4,078.6 vs. 5,331.0 ms p50); exact figures below come from our final immutable-image run exported in `lab_a5_results.json` (4,014.4 vs. 5,329.8 ms p50, ~1.5% GPU run-to-run variance)._

Here is the complete 7-scenario ledger from our exported live run (`assets/a5/lab_a5_results.json`), followed by the terminal scorecard and empirical chart:

| Case | Business Question / Trap | `v1-buggy` (HTTP 200) | `v2-hardened` (HTTP 200) | Hops (v1→v2) | v2 Latency (GPU% / MCP%) | How v2 Solved or Diagnosed It |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **A5-01** | **Cross-Page Filing Lookup** (2882 Cathay Vietnam p.58→p.59) | SILENT FAIL | **PASS** | 1 → 2 | 1,797.3 ms (98.5% / 0.4%) | Bounded 2-hop reflection recovered 6,048,841 & (2,969,734) 仟元 |
| **A5-02** | **Exact Financial Math** (TSMC 2025 gross margin %) | SILENT FAIL | **PASS** | 1 → 1 | 5,825.1 ms (99.7% / 0.1%) | `Decimal` tool closed +7 bps drift to exact 2,220,075,693 仟元 / 58.66% |
| **A5-03** | **Taiwan Legal Precedent** (online-only regulation validity) | SILENT FAIL | **PASS** | 0 → 1 | 4,014.4 ms (99.4% / 0.1%) | Statutory lookup answered D (尚未發生效力) citing Art. 157 & Resolution 104-04-01 |
| **A5-04** | **1,000× Unit-Drop Guard** (TSMC revenue 元 vs. 仟元 + HITL) | SILENT FAIL | **PASS** | 0 → 1 | 2,719.1 ms (99.2% / 0.1%) | Real LangGraph `interrupt()` paused & resumed by `cfo-risk-officer` |
| **A5-05** | **Wrong Tool Argument** (Cathay query sent `"TSMC"`) | SILENT FAIL | **PASS** | 1 → 1 | 3,078.4 ms (99.5% / 0.1%) | Pre-tool schema check caught `"TSMC"` returning a not-found payload on v1 |
| **A5-06** | **Hidden 1,850 ms Tool Stall** (Cathay p.59 lookup) | PASS | **PASS** | 1 → 1 | 5,311.5 ms (64.8% / 35.0%) | Span trace isolated 1,857.2 ms MCP stall (35.0%) vs. 3,441.5 ms GPU (64.8%) |
| **A5-07** | **Valid-Tool Override** (TSMC margin: MCP 58.66% vs. LLM) | SILENT FAIL | **PASS** | 1 → 1 | 5,359.9 ms (99.6% / 0.1%) | Tool-bound prompt + post-check stopped 3B from ignoring MCP's exact 58.66% and recalculating on the fly |

![Live Lab A5 AgentOps Terminal Scorecard Proving Zero-Egress, MCP Handshake, and 100% Pass Rate across A5-01 through A5-07](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/04-a5-agentops-scorecard-terminal.png?v=2)

_Figure 4: Real WSL2 terminal execution of `08-run-agentops-suite.py` confirming zero-egress blocking, MCP 2025-03-26 handshake, 14.3% → 100.0% pass rate, and 24.7% lower median latency._

![Lab A5 Empirical Proof: A5-06 Latency Attribution, v1 vs v2 Accuracy, p50 Latency, and 4 Closed Series Gaps](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/01-a5-trace-waterfall-eval-chart.png?v=2)

_Figure 5: Quantitative breakdown of `lab_a5_results.json` across before/after accuracy, A5-06 wall-clock attribution (64.8% GPU vs. 35.0% MCP), median latency discipline, and all four closed enterprise gaps._

One result on that scoreboard looks counterintuitive at first glance: median latency (p50) actually **dropped 24.7%** from **5,329.8 ms** on `v1-buggy-agent` down to **4,014.4 ms** on `v2-hardened-agent`, even though v2 logs four guardrail spans and averages 1.14 tool hops instead of 0.71.

The MLflow spans explain why immediately. When `v1-buggy-agent` skipped tools or ignored tool outputs on A5-02 (7,423.7 ms), A5-04 (7,499.7 ms), and A5-07 (6,112.5 ms), the 3B model burned 168–208 completion tokens rambling through freehand explanations and truncating mid-equation. Grounding v2 with tight MCP JSON payloads kept answers crisp and cut completion tokens sharply — and because healthy single-hop local MCP calls take just **3.0–4.2 ms** (3.6 ms median), deterministic tool grounding saved net GPU time overall.

### Opening the MLflow 3.14 Traces Behind That Scoreboard

A pass/fail scoreboard tells us *whether* a release improved; opening individual traces inside MLflow 3.14 gives full end-to-end visibility into *why* a business query slowed down or failed underneath an HTTP 200 response.

**1. Isolating a Slow Business Lookup (A5-06 — Cathay Vietnam p.59):** When an analyst pulls **Cathay Financial Holding's (2882) 2025 Vietnam subsidiary revenue and cost** — 6,048,841 and (2,969,734) NT$ thousands — and waits 5.31 seconds, scaling inference onto enterprise GPUs is the right move for raw token speed, yet without span tracing, teams have no idea how much of that wait belongs to the model versus a stalled downstream API. Opening trace `tr-3ec6201ebe33f614be7c47337c413abd` inside RHOAI 3.5.6 MLflow 3.14 separates both layers in seconds:

![Live RHOAI 3.5.6 MLflow 3.14 Trace Breakdown for A5-06 Highlighting mcp:lookup_filing_page with 1,850.18 ms Server Stall and 1,857.2 ms Client Elapsed Time](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/02-a5-mlflow-trace-waterfall.png?v=2)

_Figure 6: Live MLflow 3.14 trace `tr-3ec6201ebe33f614be7c47337c413abd` for A5-06 (5.31s total) isolating `_mcp_server_elapsed_ms: 1850.18` and `_client_elapsed_ms: 1857.2` on `mcp:lookup_filing_page`._

The **Details & Timeline** tree confirms all 7 nested spans in exact execution order (5.31s total): `guardrail_check_1_input` → `llm_router_plan` → `guardrail_check_2_tool_input` → `mcp:lookup_filing_page` → `guardrail_check_3_tool_output` → `llm_synthesize` → `guardrail_check_4_output_hitl`.

Clicking the `mcp:lookup_filing_page` child span immediately surfaces `_mcp_server_elapsed_ms: 1850.18` and `_client_elapsed_ms: 1857.2` right next to Cathay's verified figures — 6,048,841 and (2,969,734) NT$ thousands — isolating the exact wall-clock split (5,311.5 ms total): both vLLM GPU calls combined took **3,441.5 ms (64.8%)**, the stalled MCP tool took **1,857.2 ms (35.0%)** (compared with 3.0–4.2 ms healthy single-hop MCP calls: 3.2 ms on the identical p.59 lookup in A5-05, 3.6 ms median), and LangGraph plus all four guardrail spans added just **12.8 ms (0.2%)**.

**2. Catching Fast HTTP 200 Silent Logic Bugs (A5-05 Cathay & A5-07 TSMC):** Span payloads are equally decisive when tool latency looks completely healthy (4.6 ms on v1 A5-05; 3.0 ms on v1 A5-07) yet the business answer is wrong:

- **A5-05 (Wrong Tool Argument on Cathay):** Asked for Cathay Financial's (2882) 2025 Vietnam subsidiary figures, `v1-buggy-agent`'s `mcp:lookup_filing_page` span immediately exposed `"company_code": "TSMC"` and `mcp.found=false`, explaining why the agent politely replied *"無法查核國泰金控（2882）子公司越南國泰人壽114年度營業收入與營業成本的資料。"* *(unable to verify Cathay Life Vietnam's 2025 revenue and cost data)* in 2,533.2 ms — eliminated once Checkpoint #2 enforced `"2882"`.
- **A5-07 (Valid-Tool Override on TSMC):** Asked to verify TSMC's 2025 gross margin (3,784,388,760 revenue vs. 1,564,313,067 cost, NT$ thousands), `v1-buggy-agent`'s `mcp:calc_financial_ratio` span returned the exact 58.66% in 3.0 ms, while the very next `llm_synthesize` span ignored it, burned 168 completion tokens (6,098.4 ms GPU), and truncated mid-equation — proving the defect lived in the final-answer prompt rather than the tool.

**3. Pausing Durably for Human Sign-Off (A5-04 — TSMC 1,000× Unit Drop):** For high-stakes financial or clinical drafts, observability needs to do more than log a mistake after the fact — it captures a hard execution boundary where automation pauses for an accountable human. Below is our live **A5-04** trace (`tr-28fa32d2bbb3e2e9d1e71a11a98f4d99`, 2.76s) inside RHOAI 3.5.6 MLflow 3.14:

![Live RHOAI 3.5.6 MLflow 3.14 Trace for A5-04 Showing Real LangGraph interrupt() Pause and cfo-risk-officer Command(resume) Approval](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/02b-a5-mlflow-hitl-interrupt.png)

_Figure 7: Live MLflow 3.14 trace `tr-28fa32d2bbb3e2e9d1e71a11a98f4d99` showing the red `interrupt()` pause and resumed `HITL_RESUMED_CORRECTED` span (2.76s UI capture vs. 2,719.1 ms in `lab_a5_results.json`, ~40 ms run-to-run GPU variance)._

In the **Trace breakdown** tree on the left, the bottom two spans tell the full story: the first `guardrail_check_4_output_hitl` span carries a red indicator where **LangGraph's `interrupt()`** halted execution on the 1,000× unit-drop draft (新台幣3,784,388,760元). Immediately beneath it, the second `guardrail_check_4_output_hitl` span records the resumed run after `cfo-risk-officer` submitted `APPROVE_CORRECTION`, producing `action: HITL_RESUMED_CORRECTED` and restoring 新台幣仟元.

It is worth being transparent about how that pause/resume is wired under the hood. Better RAG reduces hallucinations and deterministic MCP tools eliminate arithmetic drift, yet neither guarantees zero risk on material financial or clinical outputs; ultimately, **an accountable human backed by verifiable evidence is the final safety net**.

In our automated Lab A5 suite (`08-run-agentops-suite.py`), `MemorySaver()` holds the frozen checkpoint strictly in-memory inside the Python process under its `thread_id`, and our test harness immediately simulates the reviewer's toggle by sending `Command(resume=...)` so we verify the real pause/resume execution path end-to-end. Moving that exact pattern to enterprise production requires **zero changes to the LangGraph node logic**:

1. **External Persistent Checkpointer (`PostgresSaver`):** Swap `MemorySaver()` to `PostgresSaver` backed by an HA PostgreSQL database external to the ephemeral OpenShift pods, so paused workflows survive pod evictions, rolling upgrades, and horizontal scaling.
2. **Async Approval Portal / Queue (HTTP 202):** When `interrupt()` fires, the API server returns HTTP 202 Accepted with the `thread_id`, posts an approval card (flagged draft, tool JSON, and MLflow trace ID) to an internal compliance portal, ServiceNow queue, or Slack/Teams channel, and immediately frees the pod.
3. **Authenticated Resume Webhook:** Hours or days later, when the risk officer clicks **Approve** (with SSO/OIDC populating `reviewer`), a webhook fires `Command(resume=...)` for that `thread_id` — allowing any live agent replica to reload the saved state from PostgreSQL and finish cleanly.

### Distilling the Toolkit: The 6-Ingredient Production Agent Blueprint

Only after watching all seven business scenarios move from 14.3% to 100.0% — and seeing the exact traces underneath — does the repeatable pattern stand out cleanly. The reliability gain came from combining **six concrete levers** (active guardrails plus disciplined orchestration and telemetry):

1. **Four-Point Guardrail Perimeter (Checkpoints #1–#4):** Screen prompts *before* spending MaaS tokens, enforce domain allowlists and canonical schemas *before* calling MCP, scan returned tool payloads for indirect prompt injection, and validate high-stakes output units before replying.
2. **Bounded Reflection Loop (`max_hops = 2`):** Let a LangGraph state machine follow recoverable pointers (such as Cathay p.58 → p.59) while hard-capping retries so an agent cannot burn tokens indefinitely.
3. **Tool-Grounded Final Answer + Deterministic Post-Check:** Anchor the final prompt directly to the verified MCP JSON payload and verify exact figures (58.66%) survive verbatim — stopping small LLMs from overriding correct tool results with mental math.
4. **Durable Human-in-the-Loop (HITL) Checkpoints:** Freeze material-risk workflows via LangGraph `interrupt()` until an accountable reviewer approves with reproducible evidence — avoiding passive warning text.
5. **Least-Privilege Tool & Memory Boundaries:** Isolate read-only MCP tools behind least-privilege Kubernetes `NetworkPolicy` rules (strict ingress allowlist plus zero public egress), and separate short-term working checkpoints (`MemorySaver` → `PostgresSaver`) from version-governed institutional memory (Milvus 2.5).
6. **End-to-End Span Tracing + A/B Regression Gates (MLflow 3.14 + EvalHub v1):** Trace every LLM, `TOOL`, and guardrail hop so hidden downstream stalls (1,857.2 ms) and silent HTTP 200 regressions show up in side-by-side diffs before any prompt or model change ships.

---

## 6. The 5-Rung Evidence & Escalation Ladder: Knowing When Agents Stop Guessing

Stepping back from individual trace timings, closing A5-01 through A5-04 reinforced a practical architectural principle. In regulated industries, pairing enterprise-scale models with the right surrounding controls delivers far more reliability than relying on model size alone — matching each failure mode to the right rung of an **evidence and escalation ladder**:

| Rung | Mechanism | Live Series Exhibit | Architectural Principle |
| :---: | :--- | :--- | :--- |
| **1** | **Deterministic Code / Tool (MCP)** | TSMC 58.66% (A5-02, closes +7 bps drift) | Exact financial arithmetic, checksums, and currency-unit verification belong in deterministic code rather than probabilistic next-token prediction. |
| **2** | **Authoritative Context (RAG + Bounded MCP)** | Taiwan online-regulation precedent (A5-03) & Cathay Vietnam p.58→p.59 table (A5-01) | Before blaming model intelligence, check whether the decisive statute, court resolution, or adjacent table page was missing from context. |
| **3** | **Grounded Reasoning Scale or Domain Adaptation** | Multi-step Taiwan legal reasoning (3B vs. 120B benchmark, [Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) & [Post #06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)) | Once authoritative context is retrieved, a larger reasoning model via MaaS cloud burst (120B) or a domain-tuned LoRA adapter synthesizes multi-hop legal logic — though size alone cannot guarantee correctness on specialized law without grounding. |
| **4** | **Evidence-Backed HITL Adjudication** | 1,000× TSMC Unit Drop (A5-04, trace above) & unanswerable 2028 TSMC wafer-pricing trap ([Post #06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)) | When risk is material or confidence is low, LangGraph `interrupt()` pauses execution and hands the human reviewer reproducible artifacts (filing page, MCP JSON payload, MLflow trace ID) rather than asking a human to decide in a void. |
| **5** | **Multi-SME Consensus Ground Truth (EvalHub)** | Promoting Reviewed Traces to Golden Regression Suites | Humans make mistakes too; for genuine legal or clinical gray zones, multi-reviewer consensus (e.g., 2-of-3 subject-matter experts or senior sign-off) validates an adjudicated trace before promoting it into EvalHub as permanent ground truth. |

Together, Rung 4 and Rung 5 close the operational flywheel inside MLflow 3.14: using the **Flag for review** and **+ Add to dataset** controls right in the top bar of any HITL trace (such as `tr-28fa32d2bbb3e2e9d1e71a11a98f4d99` in Section 5), every expert-adjudicated decision moves straight into a verified **EvalHub v1** regression suite — ensuring the next model or prompt upgrade does not silently reintroduce yesterday's bug.

---

## 7. Bare-Metal Hygiene & Scaling from SNO to Multi-Node Production

An enterprise architecture only earns trust when its security and resource boundaries hold under tight constraints. Before scaling this blueprint to multi-node GPU clusters, we verified every security and memory invariant live inside `sr-a5-mlflow-agents`:

![Live OpenShift Hygiene (restricted-v2 SCC, NetworkPolicies, EvalHub, MLflow 3.14.0) and nvidia-smi 0 MiB Extra VRAM Proof](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/05-a5-cluster-hygiene-gpu.png)

_Figure 8: Live cluster hygiene confirming `restricted-v2` SCC, active `NetworkPolicy` isolation, Ready EvalHub v1 and MLflow 3.14.0, and `nvidia-smi` showing only `VLLM::EngineCore` on the RTX A1000._

Three infrastructure invariants held cleanly across the entire run:

- **Zero Extra GPU Memory (0 MiB Overhead):** `nvidia-smi` shows exactly one GPU process — `VLLM::EngineCore` at **7,466 MiB** (7,475 / 8,188 MiB total, 57°C, 30% fan, 50 W cap). Every AgentOps component (LangGraph, `mcp-enterprise-tools`, MLflow 3.14.0, PostgreSQL 16, and EvalHub v1) runs strictly on CPU — measured via `oc describe node` during the live run at 6,954m / 7,500m (92.7% allocatable CPU) and 25,822 MiB (50% RAM).
- **Strict Non-Root Security (`restricted-v2` SCC):** Every pod in `sr-a5-mlflow-agents` (`agentops-langgraph`, `llama-32-3b-instruct-predictor`, and `mcp-enterprise-tools`) runs under OpenShift's default `restricted-v2` SCC with all Linux capabilities dropped.
- **Kernel-Enforced Zero Public Egress:** Our live suite verified that `agentops-zero-public-egress` blocked both `https://1.1.1.1` and `https://api.openai.com` (`URLError`), while `mcp-server-boundary` restricted `mcp-enterprise-tools` ingress strictly to `app=agentops-langgraph` and declared `egress: []`. *(Note: Because `agentops-zero-public-egress` uses `podSelector: {}` in the same namespace, Kubernetes unions both policies for internal DNS/namespace traffic while blocking 100% of public egress; in multi-policy production clusters, excluding the MCP pod via `NotIn` keeps its egress strictly empty.)*

### Extending This Blueprint from SNO to Multi-Node Production

Single-node bare metal validates the orchestration, security, and tracing stack under tight VRAM discipline, while multi-node enterprise production introduces five operational realities we account for before scaling out:

1. **Enterprise GPU Sizing & Dedicated Safety Capacity (L40S / H100 / H200 / B200):** Our 8 GB RTX A1000 serves strictly as a single-user lab proving ground. Production deployments scale inference onto multi-GPU enterprise nodes sized for concurrent enterprise SLAs, larger reasoning models, and dedicated safety classifiers such as Nemotron Safety Guard 8B NIM — applying the exact KV-cache budgeting and zero-VRAM-overhead AgentOps separation validated here.
2. **HA MLflow Storage & Age-Based S3 Trace Archival:** Swap our lab's 10 GiB SQLite PVC (`sqlite:////mlflow/mlflow.db`) to managed HA PostgreSQL for concurrent write throughput, and enable RHOAI 3.5's age-based OTLP trace archival to S3-compatible object storage (`traces.pb`) so multi-month audit trails do not bloat relational tables.
3. **Distributed Clock Alignment (RHCOS `chronyd` + W3C `traceparent`):** On SNO, every pod shares one Linux kernel clock, so parent-child spans align automatically. Across multi-node OpenShift clusters, individual span durations stay exact via `CLOCK_MONOTONIC`, while cross-node waterfall alignment relies on wall-clock sync (`CLOCK_REALTIME`). Because OpenShift nodes run **Red Hat Enterprise Linux CoreOS (RHCOS)**, we manage clock discipline declaratively via a `MachineConfig` running `chronyd` against redundant internal NTP servers — slewing clocks smoothly via `adjtimex` to hold skew below 5 ms. Timezones do not break traces either because OTLP and MLflow store UTC epoch timestamps, and propagating W3C `traceparent` headers across Agent → Guardrails → MaaS → MCP stitches cross-pod spans cleanly.
4. **Durable LangGraph Checkpoints (`PostgresSaver`):** Replace `MemorySaver()` with `langgraph-checkpoint-postgres` (`PostgresSaver`) backed by HA PostgreSQL so paused HITL approvals survive pod evictions, rolling upgrades, and horizontal replica scaling.
5. **One-Line Production Governance Wiring:** Point `VLLM_BASE_URL` from our lab's internal vLLM service to [Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)'s NeMo Guardrails proxy, which forwards allowed traffic to [Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)'s MaaS Gateway (vLLM local plus NIM cloud burst) — activating the full 10-step architecture from Section 3 without rewriting a single line of agent graph logic.

---

## 8. Closing the Eight-Part Bare-Metal OpenShift AI Arc

With Post #08, the eight-part bare-metal OpenShift AI 3.5 arc (**Track A** of *"Showroom to Bare Metal"*) is complete. What began as a deliberately constrained bare-metal proving ground — one ~$3,000 lab host with a single 8 GB / 50 W GPU chosen to force honest VRAM sizing, retrieval precision, and zero-egress security — now stands as a verified software and operational blueprint ready to scale onto enterprise GPU clusters, from KV-cache math to forensic agent traces:

- **Serve & Right-Size ([Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)):** Exact GPU memory and KV-cache sizing, non-root `restricted-v2` serving, and bare-metal Gateway API without a cloud load balancer.
- **Govern & Measure ([Posts #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)–[#03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)):** Multi-tenant MaaS token rate limits, hybrid cloud burst failover, EvalHub v1, Taiwan TMMLU+, and concurrency SLA knees.
- **Ingest & Retrieve ([Posts #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)–[#06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)):** Sovereign zh-TW KFP v2 ingestion, Docling TableFormer + Tesseract 5 OCR, Milvus 2.5 CJK hybrid search, and 4.80× faster time-to-first-token (TTFT) via prefix caching.
- **Protect & Trace ([Posts #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)–#08):** Zero-egress NVIDIA NeMo Guardrails with 0 pod-log PII leaks, bounded MCP tools, LangGraph HITL checkpoints, and end-to-end MLflow 3.14 Span Tracing.

Next, we carry this exact empirical, zero-assumption methodology upward onto datacenter NVIDIA GPU clusters, hybrid cloud managed OpenShift, and bare-metal virtualization platforms.

---

## Join the Conversation

If your team runs multi-step AI agents on OpenShift or Kubernetes, what was the trickiest **"silent HTTP 200"** failure you had to untangle in production — a subtle tool-argument mismatch, a hidden downstream latency stall, or an LLM quietly overriding a tool's exact calculation? We'd love to compare notes in the comments.

**Series Navigation:** **[<- Previous: Post #07 — Sovereign NeMo Guardrails & Taiwan PDPA](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)** · *Part 08 · Bare-Metal OpenShift AI Finale (You are here)*

### Full Retina Edition & Declarative Manifests
- **Full Retina Edition (GitHub Pages):** [Debugging Silent HTTP 200 Failures in Enterprise AI Agents: MLflow 3.14 Tracing, LangGraph, & MCP on OpenShift AI 3.5](https://michlin0825.github.io/showroom-to-bare-metal/track-a/08-agentops-mlflow-tracing-mcp/)
- **Reproducible Code & Manifests:** All Lab A5 YAML manifests, Python code, and raw telemetry live in **[`manifests/lab-a5/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a5)** and **[`assets/a5/lab_a5_results.json`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/assets/a5/lab_a5_results.json)**.
