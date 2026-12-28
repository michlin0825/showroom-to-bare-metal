#!/usr/bin/env python3
"""Lab A2 — Live MaaS Streaming Quota, Reasoning Output, & Noisy-Neighbor Suite.

Verifies over OpenShift Ingress CA (--cacert, strict TLS verification):
  1. Streaming token accounting (`stream: true`, NO client stream_options)
     proving vLLM `--enable-force-include-usage` prevents Free-tier bypass.
  2. Non-empty external reasoning-model reply (`content` + `finish_reason`).
  3. Concurrent noisy-neighbor containment: hammers FREE tier with 4 workers
     while measuring GOLD tier HTTP 200 rate and TTFT p50/p95 on the same GPU.
  4. Optional `--verify` compact cluster proof (Gateway Selector, IPP, PG TLS).
"""
import argparse
import base64
import concurrent.futures
import http.client
import json
import math
import os
import ssl
import statistics
import subprocess
import sys
import threading
import time
import urllib.parse

DEFAULT_URL = "https://maas.apps.ai.lab.local/v1/chat/completions"
DEFAULT_LOCAL = "publishers/sr-a2-evalhub-maas/models/llama-32-3b-instruct"
DEFAULT_CLOUD = "nvidia-llama-33-70b"
DEFAULT_CA = "/tmp/ocp-a2-ingress-ca.crt"

GOLD_PROMPTS = [
    "Explain why token rate limits protect shared GPUs in 2 sentences.",
    "Summarize Kubernetes Gateway API vs OpenShift Route in 2 sentences.",
    "Describe why trailing-edge token accounting can overshoot under bursts.",
    "Explain how ExternalModel aliases decouple apps from vendor retirements.",
    "State two benefits of OpenShift Service CA TLS for internal Postgres.",
]


def ensure_ca_bundle(ca_path: str) -> str:
    if os.path.exists(ca_path) and os.path.getsize(ca_path) > 0:
        return ca_path
    out = subprocess.check_output(
        [
            "oc", "get", "cm", "default-ingress-cert",
            "-n", "openshift-config-managed", "-o", "json",
        ],
        text=True,
    )
    bundle = json.loads(out)["data"]["ca-bundle.crt"]
    with open(ca_path, "w", encoding="utf-8") as fh:
        fh.write(bundle)
    return ca_path


def make_ctx(ca_path: str) -> ssl.SSLContext:
    return ssl.create_default_context(cafile=ca_path)


def post_json(
    url: str,
    ctx: ssl.SSLContext,
    api_key: str,
    payload: dict,
    timeout: float = 90.0,
) -> dict:
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path or "/"
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Connection": "close",
    }
    conn_cls = (
        http.client.HTTPSConnection
        if parsed.scheme == "https"
        else http.client.HTTPConnection
    )
    conn = (
        conn_cls(host, port, context=ctx, timeout=timeout)
        if parsed.scheme == "https"
        else conn_cls(host, port, timeout=timeout)
    )
    t0 = time.perf_counter()
    try:
        conn.request("POST", path, body=body, headers=headers)
        resp = conn.getresponse()
        status = resp.status
        if not payload.get("stream"):
            raw = resp.read().decode("utf-8", errors="replace")
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            data = {}
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                pass
            return {
                "http": status,
                "elapsed_ms": round(elapsed_ms, 1),
                "ttft_ms": round(elapsed_ms, 1),
                "data": data,
                "raw": raw[:200],
            }

        ttft_ms = None
        usage = None
        finish_reason = None
        chunks = []
        if status != 200:
            raw = resp.read().decode("utf-8", errors="replace")
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "http": status,
                "elapsed_ms": round(elapsed_ms, 1),
                "ttft_ms": None,
                "usage": None,
                "finish_reason": None,
                "content": "",
                "raw": raw[:200],
            }

        while True:
            raw_line = resp.readline()
            if not raw_line:
                break
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line.startswith("data: "):
                continue
            item = line[6:]
            if item == "[DONE]":
                resp.read()
                break
            try:
                obj = json.loads(item)
            except json.JSONDecodeError:
                continue
            if obj.get("usage"):
                usage = obj["usage"]
            choices = obj.get("choices") or []
            if choices:
                delta = choices[0].get("delta") or {}
                piece = delta.get("content")
                if piece:
                    if ttft_ms is None:
                        ttft_ms = (time.perf_counter() - t0) * 1000.0
                    chunks.append(piece)
                if choices[0].get("finish_reason"):
                    finish_reason = choices[0]["finish_reason"]
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "http": status,
            "elapsed_ms": round(elapsed_ms, 1),
            "ttft_ms": round(ttft_ms, 1) if ttft_ms is not None else None,
            "usage": usage,
            "finish_reason": finish_reason,
            "content": "".join(chunks),
        }
    finally:
        conn.close()


def pct(vals: list, p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, math.ceil((p / 100.0) * len(s)) - 1))
    return round(s[idx], 1)


def run_gold_series(
    url: str,
    ctx: ssl.SSLContext,
    gold_key: str,
    local_model: str,
    runs: int,
    max_tokens: int,
) -> dict:
    ttfts = []
    e2es = []
    codes = []
    for i in range(runs):
        payload = {
            "model": local_model,
            "max_tokens": max_tokens,
            "temperature": 0.0,
            "stream": True,
            "messages": [
                {"role": "user", "content": GOLD_PROMPTS[i % len(GOLD_PROMPTS)]}
            ],
        }
        res = post_json(url, ctx, gold_key, payload)
        codes.append(res["http"])
        if res["http"] == 200 and res["ttft_ms"] is not None:
            ttfts.append(res["ttft_ms"])
            e2es.append(res["elapsed_ms"])
    ok = sum(1 for c in codes if c == 200)
    return {
        "runs": runs,
        "http_200": ok,
        "codes": codes,
        "ttft_p50_ms": round(statistics.median(ttfts), 1) if ttfts else 0.0,
        "ttft_p95_ms": pct(ttfts, 95),
        "ttft_max_ms": round(max(ttfts), 1) if ttfts else 0.0,
        "e2e_p50_ms": round(statistics.median(e2es), 1) if e2es else 0.0,
    }


def run_suite(args) -> dict:
    free_key = os.environ["FREE_KEY"]
    gold_key = os.environ["GOLD_KEY"]
    ca_path = ensure_ca_bundle(args.ca)
    ctx = make_ctx(ca_path)

    print("=== [1/4] Streaming Token Cap (stream=true, NO stream_options) ===")
    stream_payload = {
        "model": args.local_model,
        "max_tokens": 60,
        "temperature": 0.0,
        "stream": True,
        "messages": [
            {"role": "user", "content": "Define Model-as-a-Service in 2 short sentences."}
        ],
    }
    s1 = post_json(args.url, ctx, free_key, stream_payload)
    if s1["http"] == 429 and args.wait_bucket:
        print("  Free bucket currently hot (HTTP 429); waiting 62s for clean 1m window...")
        time.sleep(62)
        s1 = post_json(args.url, ctx, free_key, stream_payload)
    time.sleep(1.0)
    s2 = post_json(args.url, ctx, free_key, stream_payload)
    s1_tot = (s1.get("usage") or {}).get("total_tokens", 0)
    stream_pass = s1["http"] == 200 and s1_tot > 100 and s2["http"] == 429
    print(f"  Stream #1: HTTP {s1['http']} | forced usage.total_tokens={s1_tot} | finish={s1.get('finish_reason')}")
    print(f"  Stream #2: HTTP {s2['http']} | edge reject={s2['elapsed_ms']} ms | PASS={stream_pass}")

    print("\n=== [2/4] Access Control & External 120B Non-Empty Reasoning Check ===")
    cloud_payload = {
        "model": args.cloud_model,
        "max_tokens": 1500,
        "temperature": 0.0,
        "messages": [
            {"role": "user", "content": "Reply with one concise sentence defining Model-as-a-Service."}
        ],
    }
    p3 = post_json(args.url, ctx, free_key, cloud_payload)
    p4 = post_json(args.url, ctx, "sk-oai-invalid-test-key", stream_payload)
    p6 = post_json(args.url, ctx, gold_key, cloud_payload)
    p6_choice = ((p6.get("data") or {}).get("choices") or [{}])[0]
    p6_msg = p6_choice.get("message") or {}
    p6_content = (p6_msg.get("content") or "").strip()
    p6_finish = p6_choice.get("finish_reason")
    p6_model = (p6.get("data") or {}).get("model", "")
    p6_usage = (p6.get("data") or {}).get("usage") or {}
    cloud_pass = p6["http"] == 200 and bool(p6_content) and p6_finish == "stop"
    print(f"  FREE -> Cloud 120B : HTTP {p3['http']} (expected 403)")
    print(f"  BAD  -> Any Model  : HTTP {p4['http']} (expected 403)")
    print(f"  GOLD -> Cloud 120B : HTTP {p6['http']} | model={p6_model}")
    print(f"    finish={p6_finish} | tok={p6_usage.get('total_tokens')} | content={p6_content[:72]}")
    print(f"    non_empty_content={bool(p6_content)} | PASS={cloud_pass}")

    print("\n=== [3/4] Gold Solo Baseline (Warm-up + n={} on Local 3B) ===".format(args.gold_runs))
    for _ in range(2):
        post_json(
            args.url, ctx, gold_key,
            {"model": args.local_model, "max_tokens": 16, "stream": True,
             "messages": [{"role": "user", "content": "Say ready."}]},
        )
    gold_solo = run_gold_series(
        args.url, ctx, gold_key, args.local_model, args.gold_runs, args.max_tokens
    )
    print(
        f"  Gold Solo  : {gold_solo['http_200']}/{gold_solo['runs']} HTTP 200 | "
        f"TTFT p50={gold_solo['ttft_p50_ms']} ms | p95={gold_solo['ttft_p95_ms']} ms | "
        f"e2e p50={gold_solo['e2e_p50_ms']} ms"
    )

    print("\n=== [4/4] Concurrent Noisy-Neighbor Test (4 Free Flood Workers vs Gold) ===")
    stop_evt = threading.Event()
    free_stats = {"http_200": 0, "http_429": 0, "http_other": 0, "reject_ms": []}
    lock = threading.Lock()

    def free_flood_worker():
        while not stop_evt.is_set():
            r = post_json(args.url, ctx, free_key, stream_payload, timeout=30.0)
            with lock:
                if r["http"] == 200:
                    free_stats["http_200"] += 1
                elif r["http"] == 429:
                    free_stats["http_429"] += 1
                    free_stats["reject_ms"].append(r["elapsed_ms"])
                else:
                    free_stats["http_other"] += 1
            time.sleep(0.05)

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.free_workers) as pool:
        futs = [pool.submit(free_flood_worker) for _ in range(args.free_workers)]
        time.sleep(0.5)
        gold_flood = run_gold_series(
            args.url, ctx, gold_key, args.local_model, args.gold_runs, args.max_tokens
        )
        stop_evt.set()
        for f in futs:
            f.result()

    rej_p50 = round(statistics.median(free_stats["reject_ms"]), 1) if free_stats["reject_ms"] else 0.0
    free_total = free_stats["http_200"] + free_stats["http_429"] + free_stats["http_other"]
    ttft_delta = round(gold_flood["ttft_p50_ms"] - gold_solo["ttft_p50_ms"], 1)
    print(
        f"  Free Flood : {free_total} reqs ({args.free_workers} workers) -> "
        f"200={free_stats['http_200']} | 429={free_stats['http_429']} (edge p50={rej_p50} ms) | "
        f"other={free_stats['http_other']}"
    )
    print(
        f"  Gold Flood : {gold_flood['http_200']}/{gold_flood['runs']} HTTP 200 | "
        f"TTFT p50={gold_flood['ttft_p50_ms']} ms (delta={ttft_delta:+.1f} ms) | "
        f"p95={gold_flood['ttft_p95_ms']} ms"
    )

    result = {
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "endpoint": args.url,
        "tls_verified": True,
        "streaming_cap": {
            "stream_1_http": s1["http"],
            "stream_1_total_tokens": s1_tot,
            "stream_1_finish_reason": s1.get("finish_reason"),
            "stream_2_http": s2["http"],
            "stream_2_reject_ms": s2["elapsed_ms"],
            "pass": stream_pass,
        },
        "authz_and_cloud": {
            "free_to_cloud_http": p3["http"],
            "bad_key_http": p4["http"],
            "gold_cloud_http": p6["http"],
            "gold_cloud_response_model": p6_model,
            "gold_cloud_finish_reason": p6_finish,
            "gold_cloud_usage": p6_usage,
            "gold_cloud_content": p6_content,
            "pass": p3["http"] == 403 and p4["http"] == 403 and cloud_pass,
        },
        "noisy_neighbor": {
            "free_workers": args.free_workers,
            "gold_runs": args.gold_runs,
            "max_tokens": args.max_tokens,
            "gold_solo": gold_solo,
            "gold_under_flood": gold_flood,
            "ttft_p50_delta_ms": ttft_delta,
            "free_flood": {
                "total_reqs": free_total,
                "http_200": free_stats["http_200"],
                "http_429": free_stats["http_429"],
                "http_other": free_stats["http_other"],
                "reject_429_p50_ms": rej_p50,
            },
        },
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
    print(f"\nSaved -> {args.out}")
    return result


def run_verify():
    def oc_json(cmd):
        return json.loads(subprocess.check_output(["oc"] + cmd + ["-o", "json"], text=True))

    sec = oc_json(["get", "secret", "nvidia-nim-api-key", "-n", "sr-a2-evalhub-maas"])
    lbl = (sec.get("metadata") or {}).get("labels", {}).get("inference.llm-d.ai/ipp-managed", "MISSING")
    em = oc_json(["get", "externalmodel", "nvidia-llama-33-70b", "-n", "sr-a2-evalhub-maas"])
    em_spec = em.get("spec") or {}
    refs = em_spec.get("externalProviderRefs") or [{}]
    tm = em_spec.get("targetModel") or refs[0].get("targetModel", "")
    mr = oc_json(["get", "maasmodelref", "nvidia-llama-33-70b", "-n", "sr-a2-evalhub-maas"])
    cond = ((mr.get("status") or {}).get("conditions") or [{}])[0]
    gw = oc_json(["get", "gateway", "maas-default-gateway", "-n", "openshift-ingress"])
    ar = gw["spec"]["listeners"][0]["allowedRoutes"]["namespaces"]
    pg_sec = oc_json(["get", "secret", "maas-db-config", "-n", "redhat-ai-gateway-infra"])
    db_url = base64.b64decode(pg_sec["data"]["DB_CONNECTION_URL"]).decode("utf-8")
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(db_url).query)
    sslmode = (qs.get("sslmode") or ["unset"])[0]
    rootcert = os.path.basename((qs.get("sslrootcert") or ["none"])[0])
    pg_pod = subprocess.check_output(
        ["oc", "get", "pod", "-n", "redhat-ods-applications", "-l", "app=postgres", "-o", "name"],
        text=True,
    ).strip().splitlines()[0]
    ssl_rows = subprocess.check_output(
        [
            "oc", "exec", pg_pod, "-n", "redhat-ods-applications", "-c", "postgres", "--",
            "psql", "-U", "postgres", "-d", "maas", "-tAc",
            "SELECT count(*) FILTER (WHERE ssl), count(*) FROM pg_stat_ssl "
            "JOIN pg_stat_activity USING (pid) WHERE usename='maas';",
        ],
        text=True,
    ).strip()

    print("=== Lab A2: IPP Label, Gateway Selector, ExternalModel, & PG TLS ===")
    print("")
    print("[1] ExternalModel & IPP Secret Isolation (sr-a2-evalhub-maas)")
    print(f"  Secret Label : inference.llm-d.ai/ipp-managed={lbl}")
    print(f"  targetModel  : {tm}")
    print(f"  MaaSModelRef : {cond.get('reason')} ({cond.get('message')})")
    print("")
    print("[2] Gateway allowedRoutes Selector (RHOAIENG-80360)")
    print(f"  Gateway      : openshift-ingress/maas-default-gateway")
    print(f"  allowedRoutes: from={ar.get('from')} | selector={ar.get('selector', {}).get('matchLabels')}")
    print("")
    print("[3] PostgreSQL 16 OpenShift Service CA TLS (redhat-ods-applications)")
    print(f"  Live Secret  : sslmode={sslmode} (sslrootcert={rootcert})")
    print(f"  pg_stat_ssl  : maas TLS sessions (ssl_on|total) = {ssl_rows}")


def run_summary(path: str):
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    sc = d["streaming_cap"]
    ac = d["authz_and_cloud"]
    nn = d["noisy_neighbor"]
    ff = nn["free_flood"]
    gs = nn["gold_solo"]
    gf = nn["gold_under_flood"]
    u = ac["gold_cloud_usage"]
    r_tok = (u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
    vis_tok = u.get("completion_tokens", 0) - r_tok
    print("=== Lab A2: Live MaaS Governance & Noisy-Neighbor Proof ===")
    print("")
    print("[1] Streaming Token Cap (stream=true, NO stream_options)")
    print(f"  FREE Call #1 : HTTP {sc['stream_1_http']} | forced usage={sc['stream_1_total_tokens']} tok | finish={sc['stream_1_finish_reason']}")
    print(f"  FREE Call #2 : HTTP {sc['stream_2_http']} | Envoy edge reject={sc['stream_2_reject_ms']} ms | PASS={sc['pass']}")
    print("")
    print("[2] Access Control & External 120B Reasoning Output")
    print(f"  FREE->120B / BAD KEY : HTTP {ac['free_to_cloud_http']} / HTTP {ac['bad_key_http']} (Authorino)")
    print(f"  GOLD->120B           : HTTP {ac['gold_cloud_http']} | finish={ac['gold_cloud_finish_reason']} | {u['total_tokens']} tok ({r_tok} think + {vis_tok} text)")
    print(f"  Response model       : {ac['gold_cloud_response_model']}")
    print(f"  Visible content      : {ac['gold_cloud_content'][:48]}...")
    print("")
    print(f"[3] Concurrent Noisy Neighbor ({nn['free_workers']} Free Workers vs Gold)")
    print(f"  Free Flood ({ff['total_reqs']} req) : 200={ff['http_200']} (reset) | 429={ff['http_429']} (p50={ff['reject_429_p50_ms']}ms) | other={ff['http_other']}")
    print(f"  Gold Solo  (n={gs['runs']})    : {gs['http_200']}/{gs['runs']} 200 | TTFT p50={gs['ttft_p50_ms']}ms | max={gs['ttft_max_ms']}ms")
    print(f"  Gold Flood (n={gf['runs']})    : {gf['http_200']}/{gf['runs']} 200 | TTFT p50={gf['ttft_p50_ms']}ms ({nn['ttft_p50_delta_ms']:+.1f}ms) | max={gf['ttft_max_ms']}ms")


def main():
    default_out = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "lab_a2_results.json"
    )
    ap = argparse.ArgumentParser(description="Lab A2 MaaS Streaming & Noisy-Neighbor Suite")
    ap.add_argument("--verify", action="store_true", help="Print compact cluster verification proof")
    ap.add_argument("--summary", action="store_true", help="Print compact results summary from JSON")
    ap.add_argument("--url", default=os.environ.get("MAAS_URL", DEFAULT_URL))
    ap.add_argument("--local-model", default=os.environ.get("MAAS_LOCAL_MODEL", DEFAULT_LOCAL))
    ap.add_argument("--cloud-model", default=os.environ.get("MAAS_CLOUD_MODEL", DEFAULT_CLOUD))
    ap.add_argument("--ca", default=os.environ.get("CA_BUNDLE", DEFAULT_CA))
    ap.add_argument("--gold-runs", type=int, default=10)
    ap.add_argument("--free-workers", type=int, default=4)
    ap.add_argument("--max-tokens", type=int, default=80)
    ap.add_argument("--wait-bucket", action="store_true", default=True)
    ap.add_argument("--no-wait-bucket", dest="wait_bucket", action="store_false")
    ap.add_argument("--out", default=default_out)
    args = ap.parse_args()
    if args.verify:
        run_verify()
    elif args.summary:
        run_summary(args.out)
    else:
        run_suite(args)


if __name__ == "__main__":
    main()
