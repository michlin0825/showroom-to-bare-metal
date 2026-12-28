#!/usr/bin/env python3
"""Lab A1 verified-TLS streaming benchmark harness (FP16 vs Red Hat W8A8-INT8).

Measures TTFT (p50/p95), true completion decode tok/s (p50/p10), and active GPU load
temperature/VRAM via the llm-d ClusterIP Gateway + passthrough Route using verified
cluster CA TLS (zero insecure/unverified SSL).
"""
import argparse
import http.client
import json
import os
import re
import ssl
import statistics
import subprocess
import threading
import time
from datetime import datetime, timezone

PROMPTS = [
    "Explain why Kubernetes schedules pods by CPU requests rather than live CPU utilization in three concise sentences.",
    "Explain what the KV cache stores during autoregressive LLM decoding in three concise sentences.",
    "Summarize how OpenShift restricted-v2 SCC handles arbitrary UIDs and why HF_HOME=/tmp/hf_home prevents startup crashes.",
    "Describe why a ClusterIP Gateway API service behind a passthrough OpenShift Route avoids LoadBalancer Pending on on-prem SNO.",
    "Compare FP16 and W8A8 INT8 model quantization on an 8 GB Ampere GPU in three concise sentences.",
    "Explain why disabling CUDA graphs with --enforce-eager saves GPU VRAM on a memory-constrained serving pod.",
    "Explain why OpenShift AI 3.5 RawDeployment removes the need for Knative Serverless when serving a single LLM.",
    "Summarize how OCI ModelCar containers decouple model weight distribution from vLLM runtime container upgrades.",
    "Explain why memory bandwidth rather than FLOPS caps single-stream LLM token generation speed on workstation GPUs.",
    "Describe the difference between Time-to-First-Token (TTFT) and inter-token decode throughput in LLM serving.",
]


def oc_text(args):
    p = subprocess.run(["oc"] + args, capture_output=True, text=True, timeout=30)
    return p.stdout.strip()


def export_ingress_ca(ca_path):
    raw = oc_text(["get", "cm", "default-ingress-cert", "-n", "openshift-config-managed", "-o", "json"])
    pem = json.loads(raw)["data"]["ca-bundle.crt"]
    with open(ca_path, "w", encoding="utf-8") as f:
        f.write(pem)
    return ca_path


def _safe_float(val):
    try:
        return round(float(val), 1)
    except (TypeError, ValueError):
        return None


def _safe_int(val):
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return None


def probe_nvidia_smi():
    pods = oc_text(["get", "pod", "-n", "nvidia-gpu-operator", "-o", "name"])
    matches = [p for p in pods.splitlines() if "driver-daemonset" in p]
    if not matches:
        return {}
    pod = matches[0]
    out = oc_text([
        "exec", "-n", "nvidia-gpu-operator", pod, "-c", "nvidia-driver-ctr", "--",
        "nvidia-smi", "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw,power.limit",
        "--format=csv,noheader,nounits"
    ])
    parts = [x.strip() for x in out.split(",")]
    if len(parts) < 7:
        return {"raw": out}
    return {
        "gpu_name": parts[0],
        "temp_c": _safe_int(parts[1]),
        "gpu_util_pct": _safe_int(parts[2]),
        "vram_used_mib": _safe_int(parts[3]),
        "vram_total_mib": _safe_int(parts[4]),
        "power_w": _safe_float(parts[5]),
        "power_limit_w": _safe_float(parts[6]),
    }


def parse_vllm_startup_logs():
    pods = oc_text(["get", "pod", "-n", "my-first-model", "-l", "app=isvc.llama-32-3b-instruct-predictor", "-o", "name"])
    if not pods:
        return {}
    pod = pods.splitlines()[0]
    logs = oc_text(["logs", pod, "-n", "my-first-model", "-c", "kserve-container"])
    info = {"pod": pod}
    for key, pat in [
        ("vllm_version", r"Initializing a V1 LLM engine \(([^)]+)\)"),
        ("model_loading_line", r"(Model loading took [^\n]+)"),
        ("kv_cache_mem_line", r"(Available KV cache memory: [^\n]+)"),
        ("kv_cache_tokens_line", r"(GPU KV cache size: [^\n]+)"),
        ("init_engine_line", r"(init engine \([^\n]+)"),
    ]:
        m = re.search(pat, logs)
        if m:
            info[key] = m.group(1).strip()
    m_gib = re.search(r"Model loading took ([0-9.]+) GiB", logs)
    m_kv = re.search(r"Available KV cache memory: ([0-9.]+) GiB", logs)
    m_tok = re.search(r"GPU KV cache size: ([0-9,]+) tokens", logs)
    if m_gib:
        info["weights_gib"] = float(m_gib.group(1))
    if m_kv:
        info["kv_cache_gib"] = float(m_kv.group(1))
    if m_tok:
        info["kv_cache_tokens"] = int(m_tok.group(1).replace(",", ""))
    return info


def stream_one(conn, model, prompt, max_tokens):
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "stream": True,
        "stream_options": {"include_usage": True},
    }).encode("utf-8")
    t0 = time.perf_counter()
    conn.request("POST", "/v1/chat/completions", body=body, headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    if resp.status != 200:
        err = resp.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {resp.status}: {err[:300]}")
    t_first = None
    chunks_with_text = 0
    completion_tokens = None
    prompt_tokens = None
    while True:
        raw_line = resp.readline()
        if not raw_line:
            break
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line.startswith("data: "):
            continue
        payload = line[6:]
        if payload == "[DONE]":
            break
        obj = json.loads(payload)
        if obj.get("usage"):
            completion_tokens = obj["usage"].get("completion_tokens")
            prompt_tokens = obj["usage"].get("prompt_tokens")
        choices = obj.get("choices") or []
        if choices:
            delta = choices[0].get("delta") or {}
            if delta.get("content"):
                if t_first is None:
                    t_first = time.perf_counter()
                chunks_with_text += 1
    t_end = time.perf_counter()
    resp.read()  # Drain trailing SSE newline / chunked terminator for keep-alive reuse
    out_toks = completion_tokens or chunks_with_text
    ttft_ms = (t_first - t0) * 1000.0 if t_first else (t_end - t0) * 1000.0
    decode_s = max(t_end - (t_first or t0), 1e-6)
    wall_s = t_end - t0
    decode_tps = (max(out_toks - 1, 1)) / decode_s
    e2e_tps = out_toks / wall_s
    return {
        "http": 200,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": out_toks,
        "ttft_ms": round(ttft_ms, 1),
        "wall_ms": round(wall_s * 1000.0, 1),
        "decode_tps": round(decode_tps, 2),
        "e2e_tps": round(e2e_tps, 2),
    }


def percentile(vals, pct):
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((pct / 100.0) * (len(s) - 1)))))
    return s[idx]


def run_verify(host):
    ca_path = export_ingress_ca("/tmp/ocp-a1-ingress-ca.crt")
    svc = json.loads(oc_text(["get", "svc", "openshift-ai-inference-openshift-ai-inference", "-n", "openshift-ingress", "-o", "json"]))
    gw = json.loads(oc_text(["get", "gateway", "openshift-ai-inference", "-n", "openshift-ingress", "-o", "json"]))
    rt = json.loads(oc_text(["get", "route", "openshift-ai-inference", "-n", "openshift-ingress", "-o", "json"]))
    hr = json.loads(oc_text(["get", "httproute", "llama-32-3b-gateway-route", "-n", "my-first-model", "-o", "json"]))
    pods = oc_text(["get", "pod", "-n", "my-first-model", "-o", "name"]).splitlines()
    pod_name = [p for p in pods if "llama-32-3b" in p][0]
    pod = json.loads(oc_text(["get", pod_name, "-n", "my-first-model", "-o", "json"]))

    gw_prog = next((c["status"] for c in gw["status"]["conditions"] if c["type"] == "Programmed"), "Unknown")
    hr_conds = {c["type"]: c["status"] for c in hr["status"]["parents"][0]["conditions"]}
    ctx = ssl.create_default_context(cafile=ca_path)
    conn = http.client.HTTPSConnection(host, 443, context=ctx, timeout=15)
    conn.request("GET", "/v1/models")
    resp = conn.getresponse()
    body = json.loads(resp.read().decode("utf-8"))
    conn.close()
    model_id = body["data"][0]["id"] if body.get("data") else "none"

    scc = pod["metadata"]["annotations"].get("openshift.io/scc", "unknown")
    uid = pod["spec"]["containers"][0].get("securityContext", {}).get("runAsUser", "range")
    hf_home = next((e["value"] for e in pod["spec"]["containers"][0].get("env", []) if e["name"] == "HF_HOME"), "unset")
    sccs = [l.split()[0] for l in oc_text(["get", "scc"]).splitlines() if l.startswith("restricted")]

    print("=== Lab A1: ClusterIP Gateway + HTTPRoute + Live TLS + SCC ===\n")
    print("[1] On-Prem ClusterIP Gateway (openshift-ingress)")
    print(f"  Service   : {svc['metadata']['name']}")
    print(f"  ClusterIP : {svc['spec']['clusterIP']} (type={svc['spec']['type']}, 0 Cloud LB)")
    print(f"  Gateway   : {gw['metadata']['name']} | Programmed={gw_prog}")
    print(f"  Route     : {rt['spec']['host']} | TLS={rt['spec']['tls']['termination']}\n")
    print("[2] Attached HTTPRoute & Verified-TLS Inference Proof")
    print(f"  HTTPRoute : my-first-model/{hr['metadata']['name']}")
    print(f"  Status    : Accepted={hr_conds.get('Accepted')} | ResolvedRefs={hr_conds.get('ResolvedRefs')}")
    print(f"  HTTPS GET : /v1/models (--cacert) -> HTTP {resp.status} ({model_id})\n")
    print("[3] Non-Root Security Context & Cache Path (my-first-model)")
    print(f"  Pod SCC   : {scc} (runAsUser={uid})")
    print(f"  Env Fix   : HF_HOME={hf_home}")
    print(f"  Built-in  : {', '.join(sccs)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="fp16", help="Label e.g. fp16 or int8_w8a8")
    ap.add_argument("--verify", action="store_true", help="Print live Gateway + HTTPRoute + TLS + SCC summary")
    ap.add_argument("--host", default="inference-gateway.apps.ai.lab.local")
    ap.add_argument("--model", default="llama-32-3b-instruct")
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--warmup", type=int, default=2)
    ap.add_argument("--max-tokens", type=int, default=80)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab_a1_results.json"))
    args = ap.parse_args()
    if args.verify:
        run_verify(args.host)
        return

    ca_path = export_ingress_ca("/tmp/ocp-a1-ingress-ca.crt")
    ctx = ssl.create_default_context(cafile=ca_path)
    idle_gpu = probe_nvidia_smi()
    startup = parse_vllm_startup_logs()

    load_samples = []
    stop_flag = threading.Event()

    def sampler():
        while not stop_flag.is_set():
            s = probe_nvidia_smi()
            if s:
                load_samples.append(s)
            stop_flag.wait(1.5)

    conn = http.client.HTTPSConnection(args.host, 443, context=ctx, timeout=60)
    for w in range(args.warmup):
        stream_one(conn, args.model, PROMPTS[w % len(PROMPTS)], args.max_tokens)

    t = threading.Thread(target=sampler, daemon=True)
    t.start()
    samples = []
    for i in range(args.runs):
        prompt = f"[Run {i+1:02d}] " + PROMPTS[i % len(PROMPTS)]
        try:
            r = stream_one(conn, args.model, prompt, args.max_tokens)
        except (http.client.HTTPException, ConnectionError):
            conn.close()
            conn = http.client.HTTPSConnection(args.host, 443, context=ctx, timeout=60)
            r = stream_one(conn, args.model, prompt, args.max_tokens)
        samples.append(r)
        print(
            f"  [{args.mode}] #{i+1:02d} HTTP {r['http']} | out={r['completion_tokens']:3d} tok "
            f"| TTFT={r['ttft_ms']:6.1f} ms | decode={r['decode_tps']:5.2f} tok/s | e2e={r['e2e_tps']:5.2f} tok/s"
        )
    stop_flag.set()
    t.join(timeout=5)
    conn.close()

    ttfts = [r["ttft_ms"] for r in samples]
    dtps = [r["decode_tps"] for r in samples]
    etps = [r["e2e_tps"] for r in samples]
    peak_temp = max([s["temp_c"] for s in load_samples if s.get("temp_c") is not None] or [idle_gpu.get("temp_c") or 0])
    peak_util = max([s["gpu_util_pct"] for s in load_samples if s.get("gpu_util_pct") is not None] or [0])
    peak_vram = max([s["vram_used_mib"] for s in load_samples if s.get("vram_used_mib") is not None] or [idle_gpu.get("vram_used_mib") or 0])
    pw_vals = [s["power_w"] for s in load_samples if s.get("power_w") is not None]
    peak_power = max(pw_vals) if pw_vals else None

    summary = {
        "mode": args.mode,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "host": args.host,
        "tls_verified": True,
        "model": args.model,
        "runs": args.runs,
        "warmup": args.warmup,
        "max_tokens": args.max_tokens,
        "startup": startup,
        "idle_gpu": idle_gpu,
        "peak_load_gpu": {
            "peak_temp_c": peak_temp,
            "peak_gpu_util_pct": peak_util,
            "peak_vram_used_mib": peak_vram,
            "peak_power_w": peak_power,
            "samples_collected": len(load_samples),
        },
        "metrics": {
            "ttft_p50_ms": round(statistics.median(ttfts), 1),
            "ttft_p95_ms": round(percentile(ttfts, 95), 1),
            "decode_tps_p50": round(statistics.median(dtps), 2),
            "decode_tps_p10": round(percentile(dtps, 10), 2),
            "e2e_tps_p50": round(statistics.median(etps), 2),
            "mean_completion_tokens": round(statistics.mean([r["completion_tokens"] for r in samples]), 1),
        },
        "raw_runs": samples,
    }

    data = {}
    if os.path.exists(args.out):
        with open(args.out, "r", encoding="utf-8") as f:
            data = json.load(f)
    data[args.mode] = summary
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

    m = summary["metrics"]
    print(
        f"\n=== [{args.mode}] SUMMARY (n={args.runs}, verified TLS via {args.host}) ===\n"
        f"  Weights / KV Cache : {startup.get('weights_gib')} GiB / {startup.get('kv_cache_gib')} GiB ({startup.get('kv_cache_tokens')} tok)\n"
        f"  TTFT p50 / p95     : {m['ttft_p50_ms']} ms / {m['ttft_p95_ms']} ms\n"
        f"  Decode p50 / p10   : {m['decode_tps_p50']} tok/s / {m['decode_tps_p10']} tok/s (e2e p50={m['e2e_tps_p50']} tok/s)\n"
        f"  GPU Idle -> Peak   : {idle_gpu.get('temp_c')}C -> {peak_temp}C | Util={peak_util}% | VRAM={peak_vram} MiB | Power={peak_power}W\n"
        f"  Saved to           : {args.out}"
    )


if __name__ == "__main__":
    main()
