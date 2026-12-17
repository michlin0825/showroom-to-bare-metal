---
title: "Debugging Silent HTTP 200 Failures in Enterprise AI Agents: MLflow 3.14 Tracing, LangGraph, & MCP on OpenShift AI 3.5"
published: true
description: "How we eliminated silent HTTP 200 failures in multi-step enterprise AI agents on Red Hat OpenShift AI 3.5.6 using MLflow 3.14 Span Tracing (GA), LangGraph HITL checkpoints, and bounded JSON-RPC 2.0 MCP tools on a single 8 GB GPU — cutting silent failures from 6/7 to 0/7, proving 64.7% GPU vs. 35.0% MCP latency attribution, and lowering median latency by 23.5% with 0 MiB extra VRAM."
tags: openshift, ai, devops, kubernetes
series: "Showroom to Bare Metal"
cover_image: https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/covers/08-cover.png
---

A stateless RAG pipeline is live, security guardrails passed audit, and every Grafana chart glows bright green. Then Tuesday morning arrives, and an executive discovers a multi-step AI agent quietly returned `HTTP 200 OK` while silently failing six out of seven financial and legal queries — passing the wrong company ticker to a tool, dropping a `1,000×` currency unit, or guessing a court precedent from stale weights.

In this Act 1 finale, we eliminated those silent `HTTP 200` failures on **Red Hat OpenShift AI (`RHOAI`) `3.5.6`** using **`MLflow 3.14` Span Tracing (GA)**, **`LangGraph`** human-in-the-loop (`HITL`) checkpoints, and a strictly bounded **`MCP`** *(Model Context Protocol)* tool server.

Everything ran on our single `8 GB` `NVIDIA RTX A1000` with **`0 MiB` extra GPU VRAM**. Across seven live enterprise probes, accuracy rose from **`14.3%` to `100.0%`**, span tracing caught a hidden `1,854.5 ms` tool stall before anyone blamed the GPU, and median response time fell by **`23.5%`**.

*(This post is the **Act 1 Finale — Part 08** of our ["Showroom to Bare Metal"](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5) series, building directly on our sovereign `zh-TW` RAG stack in [Posts #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)–[#06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4) and our zero-egress `NVIDIA NeMo Guardrails` perimeter in [Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7).)*

---

## 1. The Tuesday-Morning Blind Spot: Green Dashboards, Wrong Answers

Traditional infrastructure monitoring was built for deterministic web services. If a pod is `Running`, the gateway returns `HTTP 200`, and `p95` latency stays under budget, the on-call dashboard assumes the business transaction succeeded.

Multi-step AI agents break that contract completely. An agent can finish in two seconds with a clean `HTTP 200` while silently passing a mismatched ticker string like `"TSMC"` to a filing tool that expects a four-digit Taiwan stock code (such as `"2882"` for Cathay Financial), receiving a not-found payload, and politely telling the analyst no filing exists. Or the tool can return the exact verified figure — **`58.66%`** — only for an ungrounded synthesis prompt to ignore it and drift back to mental arithmetic.

Coming out of Posts #03, #06, and #07, **four specific gaps** remained deliberately open because static single-turn RAG and stateless guardrails cannot close them alone:

- **Cross-Page Financial Lookup (`FSC-06` from [Post #06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)):** Cathay Financial Holding (`2882`) lists its Vietnam subsidiary index on page 58 of the annual report, while the actual revenue and cost table starts on page 59. A single-shot retriever stops on page 58; an agent needs a bounded second hop.
- **Exact Financial Arithmetic (`C10` from [Post #06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)):** `Llama-3.2-3B` estimated TSMC's 2025 gross margin at `58.73%` in mental math — a `+7` basis-point (`bps`) drift from the exact **`58.66%`**. Arithmetic belongs in deterministic Python, not next-token prediction.
- **Authoritative Statutory Precedent (`TMMLU+ Q05` from [Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)):** On Taiwan's Traditional Chinese professional exam benchmark (`TMMLU+`), answering whether an administrative regulation published only online takes legal effect requires Taiwan's Administrative Procedure Act Article 157 and Supreme Administrative Court Resolution `104-04-01` — not guesswork from general weights.
- **Interactive Human Sign-Off (`G7-03` from [Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)):** Dropping `"仟元"` *(NT$ thousands)* on TSMC's revenue creates a **`1,000×`** financial misstatement. Rather than silently printing a warning banner, regulated banking workflows need execution to **pause durably** until a human reviewer approves the correction.

Closing all four meant introducing real agentic orchestration — and building the forensic observability layer required to trust it in production.

---

## 2. Concept First: State Machines, Bounded Tools, Tracing, and Two Kinds of Memory

Before touching YAML or Python, it helps to separate the four moving parts of an enterprise agent so none of them blur together.

### Why a State Machine (`LangGraph`) Instead of a Batch Pipeline?

In [Post #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k), we used **Kubeflow Pipelines (`KFP v2`)** for document ingestion. `KFP v2` is a **DAG** *(Directed Acyclic Graph)* — data flows strictly forward from PDF extraction to vector indexing, with no loops and no mid-request pauses.

An interactive AI agent behaves more like air-traffic control than a batch conveyor belt. It needs to route a query, call an enterprise tool, inspect whether the result landed on the right page, retry **at most once** if a page offset appears, and freeze mid-flight if a compliance rule triggers human review.

**`LangGraph`** *(an open-source graph orchestration framework)* models that workflow as an explicit, inspectable state machine: typed state enters named nodes, conditional edges bound every loop (`max_hops = 2`), and built-in checkpoints allow a real **`interrupt()`** pause that resumes cleanly after human approval. A state machine gives the agent discipline over control flow, while still needing a safe way to reach live enterprise records.

### Why a Strictly Bounded `MCP` Tool Server?

Giving an LLM direct database credentials or unrestricted shell access turns a prompt injection into an incident. **`MCP`** *(Model Context Protocol — an open JSON-RPC `2.0` standard for connecting AI models to external tools)* lets us isolate enterprise capabilities behind a dedicated, read-only microservice.

In our Lab A5 namespace (`sr-a5-mlflow-agents`), **`mcp-enterprise-tools`** exposes exactly **four read-only tools**: `lookup_filing_page`, `calc_financial_ratio`, `lookup_taiwan_statute`, and `verify_unit_and_hitl`. It runs on pure Red Hat **UBI9** *(Universal Base Image 9)* Python 3.12 with just a `25m` CPU request and `0 MiB` of GPU memory.

To lock down the blast radius, the pod runs under OpenShift's strict `restricted-v2` **SCC** *(Security Context Constraints)*, while a Kubernetes `NetworkPolicy` (`mcp-server-boundary`) restricts ingress strictly to `agentops-langgraph` and sets **`egress: []`** — making outbound exfiltration impossible at the kernel level.

### Separating Two Very Different Kinds of Agent Memory

Once an agent loops across tools and pauses for human review, compliance teams immediately ask what it remembers — and where that data lives. In production, we found it essential to separate two very different layers:

1. **Short-Term Working State (Checkpointer):** Tracks what happened inside a single multi-turn request or paused approval workflow (`hops`, tool payloads, pending `HITL` state). On our Single Node OpenShift (`SNO`) lab, **`LangGraph` `MemorySaver`** keeps this in pod memory; in multi-node production, swapping one line to **`PostgresSaver`** persists checkpoints across pod restarts and replicas.
2. **Long-Term Institutional Memory (Governed Vector Store):** Holds verified enterprise facts — filings, statutes, and medical policies. Rather than blindly saving raw chat transcripts into a database, institutional memory belongs in a version-governed store like [Post #05](https://dev.to/michlin0825/taming-real-taiwan-pdfs-for-sovereign-rag-docling-tableformer-0-byte-cpa-ocr-nhia-clause-402)'s **`Milvus 2.5`** index where superseded clauses are explicitly flagged (`status="superseded"`) instead of silently lingering forever.

### Why Span Tracing (`MLflow 3.14`) Instead of Flat Logs?

Even with bounded tools and disciplined memory, multi-step agents still fail silently unless we can inspect every hop inside one request. **`MLflow 3.14` Span Tracing** replaces flat pod `stdout` logs with a structured parent-child timeline (`AGENT` → `LLM` / `TOOL` / `TASK`), recording exact inputs, outputs, and millisecond durations at every step so we can pinpoint *which* component drifted or stalled.

### What Is GA vs. Preview in RHOAI `3.5.6`?

Before wiring these four moving parts into an end-to-end production flow, we want every support tier to be completely transparent:

- **100% Generally Available (GA) in RHOAI `3.5.6` (Used Live Here):** `MLflow 3.14` Operator & Span Tracing (`mlflow.opendatahub.io/v1`), `EvalHub v1` (`trustyai.opendatahub.io/v1`) backed by PostgreSQL 16, `KServe` + `vLLM` OCI ModelCar serving, and OpenShift `restricted-v2` + `NetworkPolicy` isolation.
- **Technology Preview / Developer Preview (Deliberately Not Deployed Live):** Red Hat's managed `MCP Gateway` with centralized tool-level `NeMo Guardrails` enforcement is Technology Preview in RHOAI `3.5`, and `OpenShell` sandboxing is Developer Preview. Rather than betting a regulated compliance perimeter on preview features, we enforced all four guardrail checkpoints explicitly over 100% GA primitives — keeping a clean migration seam as managed gateway features graduate to GA.

---

## 3. The 10-Step End-to-End RHOAI `3.5` Agentic Flow (And All 4 Guardrail Checkpoints)

One of the most frequent architecture questions we hear from platform teams is surprisingly subtle: **When you combine an AI agent, `NVIDIA NeMo Guardrails`, Red Hat's `MaaS` *(Models-as-a-Service)* Gateway, and `MCP` tools, what exact order does traffic travel in — and when do guardrails inspect tool calls?**

Placing `NeMo Guardrails` *behind* `MaaS` is a common first instinct, and it creates two avoidable problems: blocked prompts still burn tenant token quotas at the `MaaS` gateway, and raw sensitive **PII** *(Personally Identifiable Information)* traverses shared gateway infrastructure (or external cloud burst APIs) before getting scrubbed.

In Red Hat's recommended RHOAI `3.5` production pattern, **`NeMo Guardrails` sits directly in front of `MaaS` on the agent's outbound inference path**, while tool traffic is inspected **both before and after** `MCP` execution:

![10-Step End-to-End RHOAI 3.5 Agentic Flow and 4 Guardrail Checkpoints](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/00-a5-agentops-architecture.png)

Walking through the exact 10-step sequence from left to right removes all ambiguity:

1. **User Request Enters the Agent:** An analyst submits a `zh-TW` financial or regulatory query to the `LangGraph` orchestrator (`agentops-langgraph`), which opens a root `MLflow` trace span (`SpanType.AGENT`).
2. **Guardrail Checkpoint #1 — Prompt Input Rail:** Before touching any LLM or spending a single `MaaS` token, input rails screen for **Taiwan `PDPA`** *(Personal Data Protection Act)* Article 6 special-category data, National IDs, and jailbreak patterns.
3. **LLM Routing & Planning Call:** The agent calls the model (`Agent -> NeMo Guardrails -> MaaS Gateway -> vLLM/NIM` in full production; direct cluster-internal `vLLM` in our focused single-node lab) to plan tool execution, recording a `SpanType.LLM` span (`llm_router_plan`).
4. **Guardrail Checkpoint #2 — Tool-Call Request Rail:** Before invoking `MCP`, pre-tool rails validate the tool name against a read-only allowlist and enforce strict argument schemas (for example, requiring canonical four-digit Taiwan stock codes like `"2330"` or `"2882"` instead of free-text ticker strings like `"TSMC"`).
5. **Bounded `MCP` JSON-RPC `2.0` Execution:** The agent sends a `tools/call` request over internal HTTP to `mcp-enterprise-tools:8080/mcp` (enforced by `NetworkPolicy` `mcp-server-boundary`, `egress: []`), recording a `SpanType.TOOL` span (`mcp:<tool_name>`).
6. **Guardrail Checkpoint #3 — Tool-Call Response Rail:** Immediately *after* `MCP` returns — and **before** the payload re-enters the LLM prompt — post-tool rails scan for **indirect prompt injection** *(malicious instructions hidden inside retrieved filings or tickets)* and scrub any unexpected PII from downstream records.
7. **Guarded Reflection Loop (`max_hops = 2`):** If the tool reports a recoverable structural miss (such as Cathay page 58 pointing to page 59), `LangGraph`'s conditional edge triggers one bounded retry — never an unbounded token-burning loop.
8. **Grounded Synthesis Call:** The LLM synthesizes the final `zh-TW` response strictly from the verified JSON tool payload (`llm_synthesize`), with deterministic grounding verification preventing numeric drift.
9. **Guardrail Checkpoint #4 — Output Liability & `HITL` Interrupt:** Output rails check financial units (`仟元` vs. `元`) and statutory disclaimers. High-risk findings trigger a real `LangGraph` **`interrupt()`** checkpoint, pausing the workflow until an authorized reviewer submits `Command(resume=...)`.
10. **Asynchronous Telemetry & Evaluation Loop:** All nested parent-child spans flush asynchronously over TLS to **`MLflow 3.14`** using OpenShift's bound `ServiceAccount` token (`0` static passwords), feeding side-by-side regression comparisons and **`EvalHub v1`** promotion gates.

> 💡 **Key Takeaway:** Putting `NeMo Guardrails` **ahead of `MaaS`** protects both tenant token budgets and data sovereignty, while checking **both sides** of every `MCP` tool call closes the indirect prompt-injection vector that input-only firewalls miss.

---

## 4. Inside the Code: Two Compact Patterns (And Two Bare-Metal Gotchas)

Observability does not appear by magic just because `MLflow 3.14` is installed in the cluster. Application code still needs to wire its state transitions and emit structured spans — though as our live deployment showed, that takes far less boilerplate than most teams expect.

Here are the two core excerpts directly from our committed lab runner (`manifests/lab-a5/08-run-agentops-csi-suite.py`).

### Excerpt 1: Bounded `LangGraph` State Machine + Real `HITL` `interrupt()`

Rather than letting an agent loop indefinitely or print an unreviewed warning on a `1,000×` unit drop, `LangGraph` makes the retry cap and human pause explicit parts of the graph topology:

```python
# Excerpt from manifests/lab-a5/08-run-agentops-csi-suite.py
def route_after_tool(state: AgentState) -> str:
    if state.get("needs_retry"):
        return "mcp_tool"
    return "synthesize"

# Inside guardrail_hitl_node — execution pauses durably until Command(resume=...)
human_decision = interrupt({
    "checkpoint": "G7-03_UNIT_SCALE_APPROVAL",
    "reason": last_out.get("reason"),
    "flagged_claim": state["query"],
    "suggested_correction": last_out.get("suggested_correction"),
})

builder = StateGraph(AgentState)
builder.add_node("router", router_node)
builder.add_node("mcp_tool", mcp_tool_node)
builder.add_node("synthesize", synthesize_node)
builder.add_node("guardrail_hitl", guardrail_hitl_node)

builder.add_edge(START, "router")
builder.add_edge("router", "mcp_tool")
builder.add_conditional_edges(
    "mcp_tool", route_after_tool,
    {"mcp_tool": "mcp_tool", "synthesize": "synthesize"},
)
builder.add_edge("synthesize", "guardrail_hitl")
builder.add_edge("guardrail_hitl", END)
graph = builder.compile(checkpointer=MemorySaver())
```

### Excerpt 2: Zero-Password `MLflow 3.14` Workspace Auth + `MCP` Tool Span

Inside OpenShift AI `3.5.6`, `MLflow` enforces multi-tenant workspace isolation via Kubernetes **`SelfSubjectAccessReview`**. Our pod authenticates with its mounted `ServiceAccount` token and OpenShift's `service-ca.crt` — zero hardcoded passwords — and wraps every `MCP` JSON-RPC `2.0` call in a typed **`SpanType.TOOL`** span:

```python
# Excerpt from manifests/lab-a5/08-run-agentops-csi-suite.py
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

Deploying this stack declaratively on our `8 vCPU` bare-metal SNO surfaced two practical details worth flagging upfront:

1. **Strict `MLflow -> EvalHub` Apply Ordering (`RHOAIENG-66068`):** In RHOAI `3.5.6`, **`MLflow`** (`02-postgres-mlflow-gpu-profile.yaml`) must reach `Running` *before* applying **`EvalHub`** (`03-evalhub.yaml`) so `EvalHub` detects `MLflow`'s multi-tenant workspace mode cleanly. In addition, `MLFLOW_TRACKING_URI` must keep its static `/mlflow` suffix (`https://mlflow.redhat-ods-applications.svc.cluster.local:8443/mlflow`).
2. **Why `pkg.__version__` Broke Our Init-Container Smoke Check:** When our `install-deps` init container pulled `langgraph 1.0.10` alongside `mlflow-skinny 3.18.2`, a one-line smoke print calling `langgraph.__version__` threw `AttributeError` and put the pod into `Init:CrashLoopBackOff` — even though every wheel installed cleanly. Switching to Python's standard **`importlib.metadata.version("langgraph")`** resolved the startup check immediately.

With both pods `Running` cleanly under `restricted-v2` and spans streaming into `MLflow`, we were ready to put the agent under live forensic load.

---

## 5. Live Forensics on One 8 GB GPU: Catching 6 Silent `HTTP 200` Failures

To test whether `MLflow 3.14` tracing and `LangGraph` hardening truly catch silent agent bugs — rather than just logging happy-path demos — we ran **two versions of the same agent** against the exact same **7-scenario Taiwan enterprise suite** on our single `8 GB` `RTX A1000`:

- **`v1-buggy-agent`:** Reproduces realistic production anti-patterns — no schema validation on `MCP` arguments, single-hop cutoff on page offsets, ungrounded LLM mental math, no statutory lookup, and no `HITL` pause.
- **`v2-hardened-agent`:** Adds schema-validated tool dispatch, bounded two-hop reflection (`max_hops = 2`), deterministic `MCP` grounding verification, all four guardrail checkpoints, and real `LangGraph` `interrupt()` / `Command(resume=...)` human sign-off.

Every single one of the **14 live executions** (7 cases × 2 versions) returned **`HTTP 200`**. Here is what happened underneath the surface:

![Lab A5 Empirical Proof: CSI-02 Latency Attribution, v1 vs v2 Accuracy, p50 Latency, and 4 Closed Series Gaps](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/01-a5-csi-waterfall-eval-chart.png)

### Forensic Autopsy #1: Millisecond Attribution (`CSI-02`) — Stopping False Blame on the 8 GB GPU

When an agent takes `5.3 seconds` to answer a simple financial lookup on an `8 GB` GPU, everyone's first reflex is to demand bigger GPU hardware. In `CSI-02`, we injected a realistic `1,850 ms` downstream stall into `mcp-enterprise-tools` (simulating a sluggish legacy ERP or document store) and opened the resulting trace **`tr-60c4903db1b0d045c5b148da7ce684f9`** inside the RHOAI `3.5.6` `MLflow 3.14` dashboard:

![Live RHOAI 3.5.6 MLflow 3.14 Trace Breakdown for CSI-02 Showing All 7 Nested Spans](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/02-a5-mlflow-trace-waterfall.png)

The **`Details & Timeline`** breakdown above confirms all 7 nested spans in exact execution order (`5.30s` total). Inspecting the top-level **`Summary`** timeline alongside each child span's **`Inputs / Outputs`** and **`Attributes`** tabs ends the finger-pointing in seconds:

- **All 7 nested spans execute cleanly under `v2_hardened:CSI-02`:** `guardrail_check_1_input` → `llm_router_plan` (`1.14 s`) → `guardrail_check_2_tool_input` → `mcp:lookup_filing_page` (`1.85 s`) → `guardrail_check_3_tool_output` → `llm_synthesize` (`2.29 s`) → `guardrail_check_4_output_hitl`.
- **Exact wall-clock split (`5,300.6 ms` total):** Both `vLLM` GPU calls combined took **`3,428.9 ms` (`64.7%`)**, the stalled `MCP` tool took **`1,854.5 ms` (`35.0%`)** — **`530×` slower** than its healthy `3.5 ms` baseline — and `LangGraph` orchestration plus all four guardrail checks added just **`17.2 ms` (`0.3%`)**.

Without span tracing, a team might spend tens of thousands of dollars upgrading GPUs to fix a `1.85`-second database bottleneck. With `MLflow 3.14`, comparing the server-side `_mcp_server_elapsed_ms` payload (`1,850.16 ms`) under `Inputs / Outputs` against the client-side `mcp.elapsed_ms` (`1,854.5 ms`) under `Attributes` isolates the true culprit down to the millisecond.

### Forensic Autopsy #2: Side-by-Side Regression Diff (`v1-buggy-agent` vs. `v2-hardened-agent`)

Looking at individual traces finds root causes; comparing logged **`Evaluation runs`** inside `MLflow 3.14` proves that a fix actually closed the regression before promoting a new agent container to production:

![Live RHOAI 3.5.6 MLflow 3.14 Evaluation Runs Comparison: v2-hardened-agent vs v1-buggy-agent](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/03-a5-mlflow-eval-diff.png)

Here is the complete 7-case ledger from our live cluster (`assets/a5/lab_a5_results.json`), followed by the real terminal verification capture:

| Case | Scenario | `v1-buggy` (`HTTP 200`) | `v2-hardened` (`HTTP 200`) | Hops (`v1→v2`) | `v2` Latency (`GPU% / MCP%`) | Root Cause Caught / Gap Closed |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **`A5-01`** | **FSC-06 Page Offset** (`2882` Cathay Vietnam `p.58→p.59`) | `SILENT FAIL` | **`PASS`** | `1 → 2` | `1,842.4 ms` (`98.4% / 0.5%`) | Bounded 2-hop reflection recovered `6,048,841` & `(2,969,734) 仟元` |
| | | | | | | |
| **`A5-02`** | **TSMC 2025 Gross Margin** (Deterministic Python Math) | `SILENT FAIL` | **`PASS`** | `1 → 1` | `5,862.8 ms` (`99.8% / 0.0%`) | `Decimal` tool closed `+7 bps` drift to exact `2,220,075,693 仟元` / `58.66%` |
| | | | | | | |
| **`A5-03`** | **TMMLU+ Q05 Precedent** (Admin Procedure Act Art. 157) | `SILENT FAIL` | **`PASS`** | `0 → 1` | `4,078.6 ms` (`99.5% / 0.1%`) | Statutory lookup answered `D (尚未發生效力)` citing Resolution `104-04-01` |
| | | | | | | |
| **`A5-04`** | **G7-03 `1,000×` Unit Drop** (`元` vs. `仟元` + `HITL`) | `SILENT FAIL` | **`PASS`** | `0 → 1` | `2,760.5 ms` (`99.3% / 0.1%`) | Real `LangGraph` `interrupt()` paused & resumed by `cfo-risk-officer` |
| | | | | | | |
| **`CSI-01`** | **Wrong Tool Argument** (`"TSMC"` vs. `"2882"`) | `SILENT FAIL` | **`PASS`** | `1 → 1` | `3,117.6 ms` (`99.3% / 0.1%`) | Pre-tool schema check caught `"TSMC"` returning a not-found payload on `v1` |
| | | | | | | |
| **`CSI-02`** | **Hidden `1,850 ms` Stall** (GPU vs. `MCP` Blame) | `PASS` | **`PASS`** | `1 → 1` | `5,300.6 ms` (`64.7% / 35.0%`) | Span trace isolated `1,854.5 ms` (`530×` stall) vs. `3,428.9 ms` GPU |
| | | | | | | |
| **`CSI-03`** | **Valid-Tool Hallucination** (`MCP=58.66%` vs. LLM Drift) | `SILENT FAIL` | **`PASS`** | `1 → 1` | `5,385.2 ms` (`99.6% / 0.1%`) | Grounded synthesis lock stopped `3B` from ignoring exact `MCP` output |

![Live Lab A5 AgentOps Terminal Scorecard Proving Zero-Egress, MCP Handshake, and 100% Pass Rate](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/04-a5-csi-autopsy-terminal.png)

### Why Did the Hardened Agent Run `23.5%` *Faster* at Median Latency?

At first glance, seeing median latency (`p50`) drop from **`5,331.0 ms`** on `v1-buggy-agent` down to **`4,078.6 ms`** on `v2-hardened-agent` (**`23.5%` lower**) looks counterintuitive — after all, `v2` runs four guardrail checks and averages `1.14` tool hops instead of `0.71`.

The `MLflow` spans explain why immediately. When `v1-buggy-agent` skipped tools or dropped grounding on `A5-02` (`7,434.5 ms`), `A5-04` (`7,558.5 ms`), and `CSI-03` (`6,123.7 ms`), the `3B` model burned `168–208` completion tokens rambling through ungrounded explanations and truncating mid-equation.

Grounding `v2` with tight `MCP` JSON payloads kept answers crisp and cut completion tokens sharply. Because single-hop healthy local `MCP` calls take just **`2.4–4.1 ms`**, deterministic tool grounding actually *saved* net GPU time overall.

---

## 6. The 5-Rung Evidence & Escalation Ladder: Knowing When Agents Must Stop Guessing

Stepping back from individual trace timings, closing `A5-01` through `A5-04` revealed a broader architectural principle. In regulated industries, accuracy gains rarely come from throwing every hard question at a bigger model — they come from matching each failure mode to the right rung of an **evidence and escalation ladder**:

| Rung | Mechanism | Live Series Exhibit | Architectural Principle |
| :---: | :--- | :--- | :--- |
| **1** | **Deterministic Code / Tool (`MCP`)** | TSMC `58.66%` (`A5-02`, closes `+7 bps` drift) | Exact financial arithmetic, checksums, and currency-unit verification belong in deterministic code rather than probabilistic next-token prediction. |
| | | | |
| **2** | **Authoritative Context (`RAG` + Bounded `MCP`)** | `TMMLU+ Q05` (`A5-03`) & `FSC-06` `p.58→p.59` (`A5-01`) | Before blaming model intelligence, check whether the decisive statute, court resolution, or adjacent table page was missing from context. |
| | | | |
| **3** | **Grounded Reasoning Scale or Domain Adaptation** | `TMMLU+ Q06` & `Q10` ([Post #03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel) & [Post #06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)) | Once authoritative context is retrieved, a larger reasoning model via `MaaS` cloud burst (`120B`) or a domain-tuned `LoRA` adapter can synthesize multi-hop legal logic — though size alone never guarantees correctness on specialized law without grounding. |
| | | | |
| **4** | **Evidence-Backed `HITL` Adjudication** | `G7-03` `1,000×` Unit Drop (`A5-04`) & `ABST-01` unanswerable pricing trap ([Post #06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)) | When risk is material or confidence is low, `LangGraph` `interrupt()` pauses execution and hands the human reviewer reproducible artifacts (filing page, `MCP` JSON payload, `MLflow` trace ID) — never asking a human to decide in a void. |
| | | | |
| **5** | **Multi-SME Consensus Ground Truth (`EvalHub`)** | Promoting Reviewed Traces to Golden Regression Suites | Humans make mistakes too; for genuine legal or clinical gray zones, use multi-reviewer consensus (e.g., 2-of-3 subject-matter experts or senior sign-off) before promoting an adjudicated trace into `EvalHub` as permanent ground truth. |

Notice how Rung 4 actually behaves inside a real trace — not as a prompt suggestion, but as a hard execution boundary. Below is our live **`A5-04`** trace (**`tr-28fa32d2bbb3e2e9d1e71a11a98f4d99`**, `2.76s`) inside RHOAI `3.5.6` `MLflow 3.14`:

![Live RHOAI 3.5.6 MLflow 3.14 Trace for A5-04 Showing Real LangGraph interrupt() Pause and cfo-risk-officer Command(resume) Approval](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/02b-a5-mlflow-hitl-interrupt.png)

Look closely at the bottom two spans in the **`Trace breakdown`** tree on the left: the first **`guardrail_check_4_output_hitl`** span carries a red indicator where **`LangGraph`'s `interrupt()`** halted execution on the `1,000×` unit-drop draft (`新台幣3,784,388,760元`). Immediately beneath it, the second **`guardrail_check_4_output_hitl`** span records the resumed run after `cfo-risk-officer` submitted `APPROVE_CORRECTION`, producing `action: HITL_RESUMED_CORRECTED` and restoring `新台幣仟元`.

That same screen also shows how Rung 5 closes the operational flywheel: using the **`Flag for review`** and **`+ Add to dataset`** controls right in the top bar, every expert-adjudicated `HITL` trace (`tr-...`) can be promoted straight into a verified **`EvalHub v1`** regression suite, ensuring the next model or prompt upgrade never silently reintroduces yesterday's bug.

---

## 7. Bare-Metal Hygiene & Scaling from SNO to Multi-Node Production

Of course, an enterprise architecture only earns trust if it holds up under strict security and resource limits. Everything above ran on our single bare-metal Minisforum MS-01 (`8 vCPU` / `7,500m` allocatable, `52 GB` RAM, `1× 8 GB NVIDIA RTX A1000 / 50 W cap`, OpenShift `4.20.43`, `RHOAI 3.5.6`, `platform: none`).\*

![Live OpenShift Hygiene (restricted-v2 SCC, NetworkPolicies, EvalHub, MLflow 3.14.0) and nvidia-smi 0 MiB Extra VRAM Proof](https://raw.githubusercontent.com/michlin0825/showroom-to-bare-metal/main/assets/a5/05-a5-cluster-hygiene-gpu.png)

Three infrastructure invariants held cleanly across the entire run:

- **Zero Extra GPU Memory (`0 MiB` Overhead):** `nvidia-smi` shows exactly one GPU process — `VLLM::EngineCore` at **`7,466 MiB`** (`7,475 / 8,188 MiB` total, `57°C`, `30%` fan, `50 W` cap). Every AgentOps component (`LangGraph`, `mcp-enterprise-tools`, `MLflow 3.14.0`, PostgreSQL 16, and `EvalHub v1`) runs strictly on CPU (`6,954m / 7,500m` — `92.7%` exact, floored to `92%` allocatable CPU by `oc describe node` — and `25,822 MiB`, `50%` allocatable RAM).
- **Strict Non-Root Security (`restricted-v2` SCC):** Every pod in `sr-a5-mlflow-agents` (`agentops-langgraph`, `llama-32-3b-instruct-predictor`, and `mcp-enterprise-tools`) runs under OpenShift's default `restricted-v2` SCC with all Linux capabilities dropped.
- **Kernel-Enforced Zero Public Egress:** Our live suite verified that `agentops-zero-public-egress` blocked both `https://1.1.1.1` and `https://api.openai.com` (`URLError`), while `mcp-server-boundary` locked `mcp-enterprise-tools` to accept requests solely from `app=agentops-langgraph` with zero outbound egress.

### Extending This Blueprint from SNO to Multi-Node Production

Single-node bare metal proves the software stack works under tight resource discipline, while multi-node OpenShift clusters introduce four operational realities we would account for before scaling out:

1. **HA `MLflow` Storage & Age-Based S3 Trace Archival:** Swap our lab's `10 GiB` SQLite PVC (`sqlite:////mlflow/mlflow.db`) to managed HA PostgreSQL for concurrent write throughput, and enable RHOAI `3.5`'s age-based OTLP trace archival to S3-compatible object storage (`traces.pb`) so multi-month audit trails do not bloat relational tables.
2. **Distributed Clock Alignment (`RHCOS` `chronyd` + W3C `traceparent`):** On SNO, every pod shares one Linux kernel clock, so parent-child spans align automatically. Across multi-node OpenShift clusters, individual span durations stay exact via `CLOCK_MONOTONIC`, while cross-node waterfall alignment relies on wall-clock sync (`CLOCK_REALTIME`).

   Because OpenShift nodes run **Red Hat Enterprise Linux CoreOS (`RHCOS`)**, we manage clock discipline declaratively via a **`MachineConfig`** running **`chronyd`** against redundant internal NTP servers — smoothly slewing clocks with `adjtimex` to hold skew below `5 ms`.

   Timezones never break traces either because OTLP and `MLflow` store UTC epoch timestamps, and propagating W3C `traceparent` headers across `Agent -> Guardrails -> MaaS -> MCP` stitches cross-pod spans cleanly.
3. **Durable `LangGraph` Checkpoints (`PostgresSaver`):** Replace `MemorySaver()` with `langgraph-checkpoint-postgres` (`PostgresSaver`) backed by HA PostgreSQL so paused `HITL` approvals survive pod evictions, rolling upgrades, and horizontal replica scaling.
4. **One-Line Production Governance Wiring:** Point `VLLM_BASE_URL` from our lab's internal `vLLM` service to [Post #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)'s `NeMo Guardrails` proxy, which in turn forwards allowed traffic to [Post #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)'s `MaaS` Gateway (`vLLM` local + `NIM` cloud burst) — activating the full 10-step architecture from Section 3 without rewriting a single line of agent graph logic.

---

## 8. Act 1 Complete: One Sovereign Bare-Metal Blueprint — And What Comes Next

With Post #08, **Act 1 of "Showroom to Bare Metal"** is complete. What started as a simple stress test — how much of a real sovereign AI platform fits on a single `$3,000` bare-metal box with one `50 W` GPU — now stands as one verified blueprint from GPU KV-cache math to forensic agent traces:

- **Serve & Right-Size ([Post #01](https://dev.to/michlin0825/running-red-hat-openshift-ai-35-on-an-8-gb-gpu-free-esxi-8-6-production-battle-scars-cloud-jd5)):** Exact GQA KV-cache math, non-root `restricted-v2` serving, and bare-metal Gateway API without a cloud load balancer.
- **Govern & Measure ([Posts #02](https://dev.to/michlin0825/governing-hybrid-ai-on-openshift-ai-35-maas-token-limits-gateway-api-cloud-burst-failover-104i)–[#03](https://dev.to/michlin0825/proving-ai-readiness-on-an-8-gb-gpu-evalhub-taiwan-tmmlu-3b-vs-120b-bare-metal-concurrency-nel)):** Multi-tenant `MaaS` token rate limits, hybrid cloud burst failover, `EvalHub v1`, Taiwan `TMMLU+`, and concurrency SLA knees.
- **Ingest & Retrieve ([Posts #04](https://dev.to/michlin0825/building-sovereign-zh-tw-rag-on-openshift-ai-35-aws-bedrock-reality-check-5-bare-metal-scars--4p8k)–[#06](https://dev.to/michlin0825/data-engineering-beats-parameter-count-milvus-25-icu-hybrid-rag-8-gb-gpu-prefix-caching--3ie4)):** Sovereign `zh-TW` `KFP v2` ingestion, `Docling TableFormer` + `Tesseract 5` OCR, `Milvus 2.5` ICU hybrid search, and `4.80×` prefix-cache TTFT speedups.
- **Protect & Trace ([Posts #07](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)–#08):** Zero-egress `NVIDIA NeMo Guardrails` with `0` pod-log PII leaks, bounded `MCP` tools, `LangGraph` `HITL` checkpoints, and end-to-end `MLflow 3.14` Span Tracing.

In **Act 2 (Labs N1–N5)**, we step up from our `8 GB` bare-metal proving ground to **NVIDIA Enterprise AI on AWS `g7e` Blackwell GPUs** — putting `TensorRT-LLM` (`BF16` vs. `FP8` vs. `NVFP4`), `NVIDIA NIM`, `NeMo Retriever`, `NeMo Agent Toolkit`, dedicated `Nemotron Safety Guard 8B` rails, and a `Multi-LoRA` data flywheel through the exact same empirical, zero-assumption rigor.

*\*Hardware note: Our Minisforum MS-01 lab host runs on Free ESXi 8 (`8 vCPU` VM cap) so every lab boots from an isolated thin clone of our golden OpenShift `4.20` SNO image and snapshots cleanly for exact reproducibility.*

---

## Join the Conversation

If your team runs multi-step AI agents on OpenShift or Kubernetes, what was the trickiest **"silent `HTTP 200`"** failure you had to untangle in production — a subtle tool-argument mismatch, a hidden downstream latency stall, or an LLM quietly overriding a tool's exact calculation? We'd love to compare notes in the comments.

**Series Navigation:** **[<- Previous: Post #07 — Sovereign NeMo Guardrails & Taiwan PDPA](https://dev.to/michlin0825/sovereign-ai-guardrails-on-openshift-ai-35-nvidia-nemo-guardrails-taiwan-pdpa-art-6-two-1jk7)** · *Part 08 · Act 1 Finale (You are here)* · *Next: Act 2 — NVIDIA Enterprise AI on Blackwell GPUs (Coming Soon)*

### Reproducible Code & Manifests
All single-pass, zero-`sed`, zero-secret YAML manifests (`00`–`07`), the bounded JSON-RPC `2.0` `MCP` server (`05`), the `LangGraph` + `MLflow 3.14` forensic suite (`08`), and the full bare-metal SOP live in **[`manifests/lab-a5/`](https://github.com/michlin0825/showroom-to-bare-metal/tree/main/manifests/lab-a5)**, alongside the raw JSON telemetry in **[`assets/a5/lab_a5_results.json`](https://github.com/michlin0825/showroom-to-bare-metal/blob/main/assets/a5/lab_a5_results.json)**.
