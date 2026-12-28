#!/usr/bin/env python3
"""Lab A2 Bare-Metal MaaS Concurrency Sweep (Python 3.9 stdlib, zero pip).
Measures TTFT (ms), per-user tok/s, aggregate tok/s, & ITL across 1/2/4/8 streams.
"""
import concurrent.futures
import json
import os
import ssl
import sys
import time
import urllib.request

URL = os.environ.get("MAAS_URL", "https://maas.apps.ai.lab.local/v1/chat/completions")
KEY = os.environ["GOLD_KEY"]
MODEL = os.environ.get(
    "MAAS_MODEL",
    "publishers/sr-a2-evalhub-maas/models/llama-32-3b-instruct",
)
PROMPT = (
    "Explain why token-based rate limiting matters for enterprise LLM gateways "
    "in 4 concise bullet points."
)
MAX_TOKENS = int(os.environ.get("MAX_TOKENS", "128"))
CA_BUNDLE = os.environ.get("CA_BUNDLE", "/tmp/ocp-a2-ingress-ca.crt")
CTX = ssl.create_default_context(cafile=CA_BUNDLE)


def run_one(_idx: int):
    payload = json.dumps({
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "temperature": 0.1,
        "stream": True,
        "stream_options": {"include_usage": True},
        "messages": [{"role": "user", "content": PROMPT}],
    }).encode("utf-8")
    req = urllib.request.Request(
        URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    t0 = time.perf_counter()
    ttft = None
    chunks = 0
    comp_tokens = 0
    with urllib.request.urlopen(req, context=CTX, timeout=120) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="ignore").strip()
            if not line.startswith("data: "):
                continue
            data = line[6:]
            if data == "[DONE]":
                break
            obj = json.loads(data)
            if obj.get("usage") and obj["usage"].get("completion_tokens"):
                comp_tokens = int(obj["usage"]["completion_tokens"])
            choices = obj.get("choices") or []
            if choices and choices[0].get("delta", {}).get("content"):
                if ttft is None:
                    ttft = (time.perf_counter() - t0) * 1000.0
                chunks += 1
    total_s = time.perf_counter() - t0
    toks = comp_tokens if comp_tokens > 0 else chunks
    gen_s = max(total_s - (ttft or 0.0) / 1000.0, 1e-6)
    itl = (gen_s * 1000.0) / max(toks - 1, 1)
    return {
        "ttft_ms": ttft or total_s * 1000.0,
        "total_s": total_s,
        "tokens": toks,
        "user_tps": toks / total_s,
        "itl_ms": itl,
    }


def sweep(concurrency: int):
    t_wall0 = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
        res = list(ex.map(run_one, range(concurrency)))
    wall_s = time.perf_counter() - t_wall0
    ttfts = sorted(r["ttft_ms"] for r in res)
    itls = sorted(r["itl_ms"] for r in res)
    tot_tok = sum(r["tokens"] for r in res)
    agg_tps = tot_tok / wall_s
    avg_user_tps = sum(r["user_tps"] for r in res) / len(res)
    p50_ttft = ttfts[len(ttfts) // 2]
    p95_ttft = ttfts[-1]
    p50_itl = itls[len(itls) // 2]
    print(
        f"C={concurrency:<2d} | TTFT p50={p50_ttft:6.1f}ms p95={p95_ttft:6.1f}ms"
        f" | ITL={p50_itl:5.1f}ms | User={avg_user_tps:5.1f} tok/s"
        f" | Agg={agg_tps:6.1f} tok/s | Wall={wall_s:4.2f}s | Tok={tot_tok}"
    )


if __name__ == "__main__":
    levels = [int(x) for x in sys.argv[1:]] if len(sys.argv) > 1 else [1, 2, 4, 8]
    print(f"Target: {URL} | Model: {MODEL} | max_tokens={MAX_TOKENS}")
    for c in levels:
        sweep(c)
