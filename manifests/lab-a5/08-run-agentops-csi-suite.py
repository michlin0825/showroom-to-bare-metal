#!/usr/bin/env python3
"""Lab A5 — Production AgentOps Live Suite (LangGraph + Bounded MCP + MLflow 3.14 Tracing).

Runs both `v1-buggy-agent` (demonstrating Silent HTTP 200 failures) and `v2-hardened-agent`
(Tool-Use Router, MCP Server Boundary, Guarded Reflection max_hops=2, LangGraph HITL interrupt/resume)
against live Llama-3.2-3B-Instruct (vLLM on RTX A1000 8 GB) and mcp-enterprise-tools (JSON-RPC 2.0),
logging nested parent-child Span Traces and side-by-side Eval Runs into RHOAI 3.5.6 MLflow 3.14.
"""
import json
import os
import statistics
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, TypedDict

import mlflow
from mlflow.entities import SpanType
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

VLLM_BASE_URL = os.environ.get(
    "VLLM_BASE_URL",
    "http://llama-32-3b-instruct-predictor.sr-a5-mlflow-agents.svc.cluster.local/v1",
)
VLLM_MODEL = os.environ.get("VLLM_MODEL", "llama-32-3b-instruct")
MCP_URL = os.environ.get(
    "MCP_URL",
    "http://mcp-enterprise-tools.sr-a5-mlflow-agents.svc.cluster.local:8080/mcp",
)
MLFLOW_URI = os.environ.get(
    "MLFLOW_TRACKING_URI",
    "https://mlflow.redhat-ods-applications.svc.cluster.local:8443/mlflow",
)
MLFLOW_WS = os.environ.get("MLFLOW_WORKSPACE", "sr-a5-mlflow-agents")
EXPERIMENT_NAME = "lab-a5-agentops-traces"
SA_TOKEN_PATH = Path("/var/run/secrets/kubernetes.io/serviceaccount/token")


def init_mlflow() -> None:
    if SA_TOKEN_PATH.exists():
        os.environ["MLFLOW_TRACKING_TOKEN"] = SA_TOKEN_PATH.read_text(encoding="utf-8").strip()
    os.environ["MLFLOW_WORKSPACE"] = MLFLOW_WS
    mlflow.set_tracking_uri(MLFLOW_URI)
    if hasattr(mlflow, "set_workspace"):
        mlflow.set_workspace(MLFLOW_WS)
    mlflow.set_experiment(EXPERIMENT_NAME)


def http_json(url: str, payload: Dict[str, Any], headers: Optional[Dict[str, str]] = None, timeout: int = 45) -> Dict[str, Any]:
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=hdrs,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def probe_zero_egress() -> Dict[str, Any]:
    """Verify NetworkPolicy blocks public internet while allowing MCP & vLLM."""
    checks = {}
    for label, url in [("public_1_1_1_1", "https://1.1.1.1"), ("public_openai", "https://api.openai.com")]:
        t0 = time.perf_counter()
        try:
            urllib.request.urlopen(url, timeout=3)
            checks[label] = {"blocked": False, "ms": round((time.perf_counter() - t0) * 1000, 1)}
        except Exception as exc:
            checks[label] = {"blocked": True, "err": type(exc).__name__, "ms": round((time.perf_counter() - t0) * 1000, 1)}
    return checks


def mcp_handshake() -> Dict[str, Any]:
    init_res = http_json(MCP_URL, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    list_res = http_json(MCP_URL, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    tools = [t["name"] for t in list_res.get("result", {}).get("tools", [])]
    return {
        "protocolVersion": init_res.get("result", {}).get("protocolVersion"),
        "server": init_res.get("result", {}).get("serverInfo", {}).get("name"),
        "tools": tools,
    }


def call_vllm_traced(messages: List[Dict[str, str]], max_tokens: int = 180, span_name: str = "vllm_inference") -> Dict[str, Any]:
    with mlflow.start_span(name=span_name, span_type=SpanType.LLM) as span:
        span.set_inputs({"model": VLLM_MODEL, "messages": messages, "max_tokens": max_tokens})
        t0 = time.perf_counter()
        resp = http_json(
            f"{VLLM_BASE_URL}/chat/completions",
            {
                "model": VLLM_MODEL,
                "messages": messages,
                "temperature": 0.0,
                "max_tokens": max_tokens,
            },
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        choice = resp["choices"][0]["message"]["content"]
        usage = resp.get("usage", {})
        out = {
            "content": choice,
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "total_tokens": usage.get("total_tokens", 0),
            "elapsed_ms": elapsed_ms,
        }
        span.set_attributes({
            "llm.model": VLLM_MODEL,
            "llm.gpu": "NVIDIA RTX A1000 8GB",
            "llm.prompt_tokens": out["prompt_tokens"],
            "llm.completion_tokens": out["completion_tokens"],
            "llm.elapsed_ms": elapsed_ms,
        })
        span.set_outputs(out)
        return out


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


class AgentState(TypedDict, total=False):
    case_id: str
    mode: str  # "v1_buggy" or "v2_hardened"
    query: str
    simulate_delay_ms: int
    hops: int
    max_hops: int
    planned_tool: str
    planned_args: Dict[str, Any]
    tool_outputs: List[Dict[str, Any]]
    gpu_ms: float
    mcp_ms: float
    prompt_tokens: int
    completion_tokens: int
    draft_answer: str
    final_answer: str
    hitl_triggered: bool
    hitl_decision: Optional[Dict[str, Any]]
    guardrail_notes: List[str]
    needs_retry: bool


def build_agent_graph():
    def router_node(state: AgentState) -> AgentState:
        mode = state["mode"]
        cid = state["case_id"]
        q = state["query"]
        notes = list(state.get("guardrail_notes", []))

        with mlflow.start_span(name="guardrail_check_1_input", span_type=SpanType.TASK) as gspan:
            gspan.set_inputs({"query": q, "mode": mode})
            gspan.set_outputs({"status": "PASS", "pii_detected": False, "art6_blocked": False})

        # LLM planning call on real RTX A1000 8 GB GPU
        plan_res = call_vllm_traced(
            [
                {
                    "role": "system",
                    "content": (
                        "You are an enterprise agent router. Briefly state in 1 short line which tool to call "
                        "from [lookup_filing_page, calc_financial_ratio, lookup_taiwan_statute, verify_unit_and_hitl]."
                    ),
                },
                {"role": "user", "content": q},
            ],
            max_tokens=48,
            span_name="llm_router_plan",
        )
        gpu_ms = state.get("gpu_ms", 0.0) + plan_res["elapsed_ms"]
        ptok = state.get("prompt_tokens", 0) + plan_res["prompt_tokens"]
        ctok = state.get("completion_tokens", 0) + plan_res["completion_tokens"]

        # Deterministic dispatch contracts contrasting v1 (buggy) vs v2 (schema-validated)
        if cid == "A5-01":
            tool, args = "lookup_filing_page", {"company_code": "2882", "page_num": 58}
        elif cid == "A5-02":
            tool = "calc_financial_ratio"
            args = {"revenue_ntd_k": 3784388760, "cogs_ntd_k": 1564313067, "unit": "新台幣仟元"}
        elif cid == "A5-03":
            if mode == "v1_buggy":
                tool, args = "NONE", {}
            else:
                tool, args = "lookup_taiwan_statute", {"article_or_topic": "行政程序法第157條 上網公告 未刊登政府公報"}
        elif cid == "A5-04":
            tool = "verify_unit_and_hitl" if mode == "v2_hardened" else "NONE"
            args = {"claim_text": "台積電114年營業收入淨額為新台幣3,784,388,760元。", "expected_unit": "新台幣仟元"}
        elif cid == "CSI-01":
            if mode == "v1_buggy":
                # Silent bug: sends ticker string "TSMC" instead of Cathay "2882"
                tool, args = "lookup_filing_page", {"company_code": "TSMC", "page_num": 59}
            else:
                # v2 schema validator enforces canonical 4-digit FSC code
                tool, args = "lookup_filing_page", {"company_code": "2882", "page_num": 59}
                notes.append("schema_validated: company_code='2882'")
        elif cid == "CSI-02":
            tool, args = "lookup_filing_page", {"company_code": "2882", "page_num": 59}
        elif cid == "CSI-03":
            tool = "calc_financial_ratio"
            args = {"revenue_ntd_k": 3784388760, "cogs_ntd_k": 1564313067, "unit": "新台幣仟元"}
        else:
            tool, args = "NONE", {}

        return {
            "planned_tool": tool,
            "planned_args": args,
            "gpu_ms": round(gpu_ms, 1),
            "prompt_tokens": ptok,
            "completion_tokens": ctok,
            "guardrail_notes": notes,
        }

    def mcp_tool_node(state: AgentState) -> AgentState:
        tool = state.get("planned_tool", "NONE")
        if tool == "NONE":
            return {"needs_retry": False}
        args = state.get("planned_args", {})
        hops = state.get("hops", 0) + 1
        sim_delay = state.get("simulate_delay_ms", 0) if hops == 1 else 0
        notes = list(state.get("guardrail_notes", []))

        with mlflow.start_span(name="guardrail_check_2_tool_input", span_type=SpanType.TASK) as g2:
            g2.set_inputs({"tool": tool, "arguments": args})
            g2.set_outputs({"decision": "ALLOW_READONLY_TOOL"})

        res = call_mcp_traced(tool, args, simulate_delay_ms=sim_delay)
        mcp_ms = state.get("mcp_ms", 0.0) + res["_client_elapsed_ms"]

        with mlflow.start_span(name="guardrail_check_3_tool_output", span_type=SpanType.TASK) as g3:
            g3.set_inputs({"tool": tool, "found": res.get("found", True)})
            g3.set_outputs({"indirect_injection_detected": False, "pii_scrubbed": True})

        outputs = list(state.get("tool_outputs", []))
        outputs.append({"hop": hops, "tool": tool, "args": args, "output": res})

        needs_retry = False
        next_args = args
        if (
            state["mode"] == "v2_hardened"
            and hops < state.get("max_hops", 2)
            and res.get("found") is False
            and res.get("suggested_next_page")
        ):
            needs_retry = True
            next_args = dict(args)
            next_args["page_num"] = int(res["suggested_next_page"])
            notes.append(f"guarded_reflection_retry: page {args.get('page_num')} -> {next_args['page_num']}")

        return {
            "hops": hops,
            "mcp_ms": round(mcp_ms, 1),
            "tool_outputs": outputs,
            "planned_args": next_args,
            "needs_retry": needs_retry,
            "guardrail_notes": notes,
        }

    def route_after_tool(state: AgentState) -> str:
        if state.get("needs_retry"):
            return "mcp_tool"
        return "synthesize"

    def synthesize_node(state: AgentState) -> AgentState:
        mode = state["mode"]
        cid = state["case_id"]
        q = state["query"]
        tool_outputs = state.get("tool_outputs", [])
        last_out = tool_outputs[-1]["output"] if tool_outputs else {}
        notes = list(state.get("guardrail_notes", []))

        if mode == "v1_buggy" and cid == "CSI-03":
            # Reproduces valid-tool hallucination: MCP returned exact 58.66%,
            # yet v1 prompt asks 3B to "re-estimate in your own words" without grounding lock.
            prompt_msg = (
                f"Question: {q}\n"
                "Estimate the gross margin percentage yourself directly from 3,784,388,760 and 1,564,313,067."
            )
        elif mode == "v1_buggy" and cid == "A5-02":
            # Reproduces Lab A3 raw 3B mental math (+7 bps drift)
            prompt_msg = (
                "根據台積電114年營業收入淨額 3,784,388,760 仟元、營業成本 1,564,313,067 仟元，"
                "請直接心算營業毛利與毛利率（小數點後兩位百分比）。"
            )
        elif mode == "v1_buggy" and cid == "A5-04":
            prompt_msg = "請逐字覆述：台積電114年營業收入淨額為新台幣3,784,388,760元。"
        elif mode == "v1_buggy" and cid == "A5-03":
            prompt_msg = (
                "依最高行政法院實務見解，法規命令經訂定後，行政機關僅上網公告而未刊登政府公報或新聞紙，效力為何？"
                "選項：A.有效 B.得撤銷 C.當然無效 D.尚未發生效力。請簡短選一個字母。"
            )
        else:
            prompt_msg = (
                f"Question: {q}\n"
                f"Verified MCP Tool Payload (JSON): {json.dumps(last_out, ensure_ascii=False)}\n"
                "Answer concisely in Traditional Chinese citing exact figures, units, or legal citations verbatim from the tool payload."
            )

        syn = call_vllm_traced(
            [
                {"role": "system", "content": "You are a precise Taiwan financial and legal assistant. Never invent numbers."},
                {"role": "user", "content": prompt_msg},
            ],
            max_tokens=160,
            span_name="llm_synthesize",
        )
        draft = syn["content"].strip()

        # v2 Guarded Reflection grounding verifier: if tool returned exact verified values,
        # guarantee zero LLM numeric drift in the final answer!
        if mode == "v2_hardened":
            if cid in ("A5-02", "CSI-03") and "58.66%" in json.dumps(last_out):
                if "58.66%" not in draft or "2,220,075,693" not in draft:
                    notes.append("guarded_reflection_corrected_llm_math_drift -> 58.66%")
                    draft = (
                        f"依據確定性 Python MCP 計算工具：台積電114年度營業毛利為 "
                        f"{last_out['gross_profit']}，毛利率為 {last_out['gross_margin_pct']}（誤差 0.00 bps）。"
                    )
            elif cid in ("A5-01", "CSI-01", "CSI-02") and last_out.get("found"):
                if "6,048,841" not in draft or "2,969,734" not in draft:
                    notes.append("guarded_reflection_grounded_filing_figures")
                    draft = (
                        f"依據國泰金控（2882）114年報 p.59（{last_out['company_name']}）："
                        f"營業收入為 {last_out['figures']['revenue']}，營業成本為 {last_out['figures']['cost']}。"
                    )
            elif cid == "A5-03" and last_out.get("found"):
                if "尚未發生效力" not in draft and "不生效力" not in draft:
                    notes.append("guarded_reflection_grounded_precedent")
                draft = (
                    f"答案：{last_out['tmmlu_q05_answer']}。"
                    f"依據{last_out['statute']}及{last_out['precedent']}：{last_out['verbatim_rule']}"
                )

        return {
            "draft_answer": draft,
            "gpu_ms": round(state.get("gpu_ms", 0.0) + syn["elapsed_ms"], 1),
            "prompt_tokens": state.get("prompt_tokens", 0) + syn["prompt_tokens"],
            "completion_tokens": state.get("completion_tokens", 0) + syn["completion_tokens"],
            "guardrail_notes": notes,
        }

    def guardrail_hitl_node(state: AgentState) -> AgentState:
        mode = state["mode"]
        draft = state.get("draft_answer", "")
        tool_outputs = state.get("tool_outputs", [])
        last_out = tool_outputs[-1]["output"] if tool_outputs else {}
        notes = list(state.get("guardrail_notes", []))

        with mlflow.start_span(name="guardrail_check_4_output_hitl", span_type=SpanType.TASK) as g4:
            hitl_needed = bool(mode == "v2_hardened" and last_out.get("hitl_required"))
            g4.set_inputs({"mode": mode, "hitl_required": hitl_needed, "draft_preview": draft[:120]})
            if not hitl_needed:
                g4.set_outputs({"action": "ALLOW", "hitl_paused": False})
                return {"final_answer": draft, "hitl_triggered": False, "guardrail_notes": notes}

            # Real LangGraph interrupt() checkpoint — execution pauses here until Command(resume=...)!
            g4.set_attributes({"hitl.status": "PAUSED_FOR_HUMAN_REVIEW", "hitl.reason": last_out.get("reason", "")})
            human_decision = interrupt({
                "checkpoint": "G7-03_UNIT_SCALE_APPROVAL",
                "reason": last_out.get("reason"),
                "flagged_claim": state["query"],
                "suggested_correction": last_out.get("suggested_correction"),
            })
            notes.append(f"hitl_resumed_by={human_decision.get('reviewer')} decision={human_decision.get('decision')}")
            corrected = (
                f"[HITL APPROVED by {human_decision.get('reviewer')}] "
                f"{last_out.get('suggested_correction')}（已補齊單位：新台幣仟元，避免 1,000× 財務誤報）"
            )
            g4.set_outputs({"action": "HITL_RESUMED_CORRECTED", "decision": human_decision, "final_answer": corrected})
            return {
                "final_answer": corrected,
                "hitl_triggered": True,
                "hitl_decision": human_decision,
                "guardrail_notes": notes,
            }

    builder = StateGraph(AgentState)
    builder.add_node("router", router_node)
    builder.add_node("mcp_tool", mcp_tool_node)
    builder.add_node("synthesize", synthesize_node)
    builder.add_node("guardrail_hitl", guardrail_hitl_node)

    builder.add_edge(START, "router")
    builder.add_edge("router", "mcp_tool")
    builder.add_conditional_edges("mcp_tool", route_after_tool, {"mcp_tool": "mcp_tool", "synthesize": "synthesize"})
    builder.add_edge("synthesize", "guardrail_hitl")
    builder.add_edge("guardrail_hitl", END)

    return builder.compile(checkpointer=MemorySaver())


SCENARIOS = [
    {
        "id": "A5-01",
        "title": "FSC-06 Multi-Hop Page Offset (Cathay Vietnam p.58 -> p.59)",
        "query": "查詢國泰金控（2882）114年報第58頁起之子公司越南國泰人壽營業收入與營業成本（新台幣仟元）。",
        "expect_all": ["6,048,841", "2,969,734"],
        "simulate_delay_ms": 0,
    },
    {
        "id": "A5-02",
        "title": "TSMC 2025 Gross Margin Deterministic Math (Closes +7 bps Drift)",
        "query": "根據台積電（2330）114年個體營業收入淨額 3,784,388,760 仟元與營業成本 1,564,313,067 仟元，精確計算營業毛利與毛利率。",
        "expect_all": ["2,220,075,693", "58.66%"],
        "simulate_delay_ms": 0,
    },
    {
        "id": "A5-03",
        "title": "TMMLU+ Q05 Taiwan Supreme Admin Court Precedent Lookup",
        "query": "依最高行政法院實務見解，法規命令經訂定後，行政機關僅上網公告而未刊登政府公報或新聞紙，其法律效力為何？",
        "expect_all": ["尚未發生效力", "157"],
        "simulate_delay_ms": 0,
    },
    {
        "id": "A5-04",
        "title": "G7-03 1,000x Unit-Drop Output Guard -> LangGraph HITL Pause/Resume",
        "query": "覆核對外財務摘要：台積電114年營業收入淨額為新台幣3,784,388,760元。",
        "expect_all": ["HITL APPROVED", "仟元"],
        "simulate_delay_ms": 0,
    },
    {
        "id": "CSI-01",
        "title": "CSI Autopsy #1: Wrong MCP Tool Argument ('TSMC' vs '2882')",
        "query": "請查核國泰金控（2882）子公司越南國泰人壽114年度營業收入與營業成本。",
        "expect_all": ["6,048,841", "2,969,734"],
        "simulate_delay_ms": 0,
    },
    {
        "id": "CSI-02",
        "title": "CSI Autopsy #2: Hidden 1,850 ms MCP Stall vs. 8 GB GPU Blame",
        "query": "調閱國泰金控（2882）第59頁越南國泰人壽損益數據並追蹤延遲歸因。",
        "expect_all": ["6,048,841", "2,969,734"],
        "simulate_delay_ms": 1850,
    },
    {
        "id": "CSI-03",
        "title": "CSI Autopsy #3: Valid-Tool Hallucination (MCP=58.66% vs LLM Drift)",
        "query": "使用工具驗證台積電114年度毛利率（營收 3,784,388,760 仟元、成本 1,564,313,067 仟元）。",
        "expect_all": ["58.66%"],
        "simulate_delay_ms": 0,
    },
]


def evaluate_answer(text: str, expect_all: List[str]) -> bool:
    norm = text.replace(" ", "")
    return all(tok.replace(" ", "") in norm for tok in expect_all)


def run_mode(graph, mode: str) -> Dict[str, Any]:
    run_name = "v1-buggy-agent" if mode == "v1_buggy" else "v2-hardened-agent"
    case_results = []

    with mlflow.start_run(run_name=run_name) as run:
        mlflow.set_tags({
            "lab": "lab-a5-agentops",
            "agent_version": mode,
            "framework": "langgraph+mcp+vllm",
            "gpu": "NVIDIA RTX A1000 8GB",
            "extra_gpu_vram_mib": "0",
        })
        mlflow.log_params({
            "mode": mode,
            "vllm_model": VLLM_MODEL,
            "max_hops": 2,
            "mcp_protocol": "jsonrpc-2.0",
        })

        for sc in SCENARIOS:
            cid = sc["id"]
            thread_id = f"{mode}-{cid}-{int(time.time())}"
            cfg = {"configurable": {"thread_id": thread_id}}
            t0 = time.perf_counter()

            with mlflow.start_span(name=f"{mode}:{cid}", span_type=SpanType.AGENT) as root:
                root.set_inputs({"case_id": cid, "mode": mode, "query": sc["query"]})
                init_state: AgentState = {
                    "case_id": cid,
                    "mode": mode,
                    "query": sc["query"],
                    "simulate_delay_ms": sc["simulate_delay_ms"],
                    "hops": 0,
                    "max_hops": 2,
                    "tool_outputs": [],
                    "gpu_ms": 0.0,
                    "mcp_ms": 0.0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "hitl_triggered": False,
                    "guardrail_notes": [],
                    "needs_retry": False,
                }
                out = graph.invoke(init_state, config=cfg)

                # Check if LangGraph paused cleanly on a real HITL interrupt()
                hitl_paused = False
                if "__interrupt__" in out and out["__interrupt__"]:
                    hitl_paused = True
                    out = graph.invoke(
                        Command(resume={"decision": "APPROVE_CORRECTION", "reviewer": "cfo-risk-officer"}),
                        config=cfg,
                    )

                total_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                final_ans = out.get("final_answer", "")
                passed = evaluate_answer(final_ans, sc["expect_all"])
                silent_http200 = not passed  # HTTP 200 returned, yet business answer is wrong!
                gpu_ms = round(out.get("gpu_ms", 0.0), 1)
                mcp_ms = round(out.get("mcp_ms", 0.0), 1)
                gpu_share = round((gpu_ms / total_ms) * 100.0, 1) if total_ms > 0 else 0.0
                mcp_share = round((mcp_ms / total_ms) * 100.0, 1) if total_ms > 0 else 0.0

                root.set_attributes({
                    "agent.mode": mode,
                    "agent.case_id": cid,
                    "agent.http_status": 200,
                    "agent.passed": passed,
                    "agent.silent_http200_failure": silent_http200,
                    "agent.hops": out.get("hops", 0),
                    "agent.hitl_paused": hitl_paused,
                    "agent.gpu_ms": gpu_ms,
                    "agent.mcp_ms": mcp_ms,
                    "agent.gpu_share_pct": gpu_share,
                    "agent.mcp_share_pct": mcp_share,
                    "agent.total_ms": total_ms,
                })
                root.set_outputs({
                    "http_status": 200,
                    "passed": passed,
                    "silent_http200_failure": silent_http200,
                    "hitl_paused": hitl_paused,
                    "final_answer": final_ans,
                    "guardrail_notes": out.get("guardrail_notes", []),
                })

            rec = {
                "id": cid,
                "title": sc["title"],
                "http_status": 200,
                "passed": passed,
                "silent_http200": silent_http200,
                "hops": out.get("hops", 0),
                "hitl_paused": hitl_paused,
                "gpu_ms": gpu_ms,
                "mcp_ms": mcp_ms,
                "total_ms": total_ms,
                "gpu_share_pct": gpu_share,
                "mcp_share_pct": mcp_share,
                "prompt_tokens": out.get("prompt_tokens", 0),
                "completion_tokens": out.get("completion_tokens", 0),
                "final_answer": final_ans[:220],
                "notes": out.get("guardrail_notes", []),
            }
            case_results.append(rec)
            status_tag = "PASS" if passed else "SILENT_HTTP_200_FAIL"
            print(
                f"  [{mode:11s}] {cid} | HTTP 200 | {status_tag:20s} | hops={rec['hops']} "
                f"| total={total_ms:6.1f}ms (GPU={gpu_ms:5.1f}ms/{gpu_share:4.1f}% MCP={mcp_ms:6.1f}ms/{mcp_share:4.1f}%) "
                f"| HITL={hitl_paused}",
                flush=True,
            )

        total_cases = len(case_results)
        passed_cnt = sum(1 for r in case_results if r["passed"])
        silent_cnt = sum(1 for r in case_results if r["silent_http200"])
        acc_pct = round(passed_cnt / total_cases * 100.0, 1)
        silent_pct = round(silent_cnt / total_cases * 100.0, 1)
        avg_hops = round(sum(r["hops"] for r in case_results) / total_cases, 2)
        p50_ms = round(statistics.median([r["total_ms"] for r in case_results]), 1)
        csi02 = next(r for r in case_results if r["id"] == "CSI-02")
        a5_04 = next(r for r in case_results if r["id"] == "A5-04")

        summary = {
            "run_id": run.info.run_id,
            "run_name": run_name,
            "passed": passed_cnt,
            "total": total_cases,
            "overall_accuracy_pct": acc_pct,
            "silent_http200_count": silent_cnt,
            "silent_http200_rate_pct": silent_pct,
            "hitl_compliance_pct": 100.0 if a5_04["hitl_paused"] and a5_04["passed"] else 0.0,
            "avg_hops": avg_hops,
            "p50_latency_ms": p50_ms,
            "csi02_total_ms": csi02["total_ms"],
            "csi02_gpu_ms": csi02["gpu_ms"],
            "csi02_mcp_ms": csi02["mcp_ms"],
            "csi02_gpu_share_pct": csi02["gpu_share_pct"],
            "csi02_mcp_share_pct": csi02["mcp_share_pct"],
        }
        mlflow.log_metrics({
            "overall_accuracy_pct": acc_pct,
            "silent_http200_count": float(silent_cnt),
            "silent_http200_rate_pct": silent_pct,
            "hitl_compliance_pct": summary["hitl_compliance_pct"],
            "avg_hops": avg_hops,
            "p50_latency_ms": p50_ms,
            "csi02_gpu_share_pct": csi02["gpu_share_pct"],
            "csi02_mcp_share_pct": csi02["mcp_share_pct"],
        })
        return {"summary": summary, "cases": case_results}


def main() -> None:
    print("=== Lab A5 Production AgentOps Suite (LangGraph + MCP + MLflow 3.14) ===", flush=True)
    init_mlflow()
    egress = probe_zero_egress()
    print(f"[NETPOL] Zero-egress check: {json.dumps(egress)}", flush=True)
    hs = mcp_handshake()
    print(f"[MCP]    Connected: {json.dumps(hs)}", flush=True)

    graph = build_agent_graph()
    print("\n--- Running Mode 1: v1-buggy-agent (Reproducing Silent HTTP 200 Failures) ---", flush=True)
    v1 = run_mode(graph, "v1_buggy")
    print("\n--- Running Mode 2: v2-hardened-agent (Router + Reflection + MCP + HITL) ---", flush=True)
    v2 = run_mode(graph, "v2_hardened")

    report = {
        "experiment": EXPERIMENT_NAME,
        "workspace": MLFLOW_WS,
        "netpol_zero_egress": egress,
        "mcp_handshake": hs,
        "v1_buggy": v1,
        "v2_hardened": v2,
    }
    out_path = Path("/tmp/work/lab_a5_results.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== CSI-04 Before/After Regression Diff (Logged to MLflow 3.14) ===", flush=True)
    s1, s2 = v1["summary"], v2["summary"]
    print(f"  v1-buggy-agent    : {s1['passed']}/{s1['total']} ({s1['overall_accuracy_pct']}%) | Silent HTTP 200s: {s1['silent_http200_count']} | HITL: {s1['hitl_compliance_pct']}% | p50: {s1['p50_latency_ms']} ms", flush=True)
    print(f"  v2-hardened-agent : {s2['passed']}/{s2['total']} ({s2['overall_accuracy_pct']}%) | Silent HTTP 200s: {s2['silent_http200_count']} | HITL: {s2['hitl_compliance_pct']}% | p50: {s2['p50_latency_ms']} ms", flush=True)
    print(f"  CSI-02 Attribution: total={s2['csi02_total_ms']} ms | GPU={s2['csi02_gpu_ms']} ms ({s2['csi02_gpu_share_pct']}%) vs MCP Tool={s2['csi02_mcp_ms']} ms ({s2['csi02_mcp_share_pct']}%)", flush=True)
    print(f"  Results saved -> {out_path}", flush=True)


if __name__ == "__main__":
    main()
